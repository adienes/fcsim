"""New lists from measured ones: which cards to cut, what takes their place, and two lists crossed."""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from ...cards import normalize_name
from .config import EvolutionConfig
from .lists import deck_diff_vs_base, deck_signature
from .rules import DeckRules

Swap = tuple[str, str]  # the card that goes, and the one that takes its place

# A card's effect on winning and its standard error, best estimand first: the initial-position ITT is unconfounded by
# draw speed, the draw-turn stratified delta is not. A delta that comes without its error is not used.
_CARD_EFFECTS = (("pos_itt_wr_delta", "pos_itt_wr_se"), ("stratified_wr_delta", "stratified_wr_se"))


def shrunk_card_effects(attribution: dict[str, dict] | None) -> dict[str, float]:
    """Each card's win-rate delta, shrunk toward zero by its standard error (empirical Bayes), by normalized name:
    delta * tau² / (tau² + se²), where tau², the spread of the cards' true effects, is how far the deck's deltas spread
    beyond their errors (method of moments). A card seen in three games has a wide error and keeps little of its delta.
    When the deltas spread no wider than their errors, tau² is 0 and every effect is 0: below the noise floor, single
    cards cannot be told apart, and the cut chances say so."""
    measured: dict[str, tuple[float, float]] = {}
    for name, stats in (attribution or {}).items():
        for delta_key, se_key in _CARD_EFFECTS:
            delta, se = stats.get(delta_key), stats.get(se_key)
            if delta is not None and se is not None and float(se) > 0.0:
                measured[normalize_name(name)] = (float(delta), float(se))
                break
    if not measured:
        return {}
    n = len(measured)
    tau2 = max(0.0, sum(d * d for d, _ in measured.values()) / n - sum(se * se for _, se in measured.values()) / n)
    return {norm: delta * tau2 / (tau2 + se * se) for norm, (delta, se) in measured.items()}


def cut_weights(main: Sequence[str], attribution: dict[str, dict] | None, rules: DeckRules) -> list[float]:
    """How likely each card is to be cut, by what it did (`stratified_card_attribution`).

    - A locked card is never cut. Without an attribution every other card is as likely as the next.
    - Otherwise a card's weight is `exp(-4 * effect)`, its win-rate delta shrunk by its standard error
      (`shrunk_card_effects`): measured losers are cut more, measured winners less, and noise moves nothing.
    - A card held dead in hand, or seen and never cast, is cut more, unless its job is to wait for something to answer
      (removal, counterspells, wipes, instant-speed protection): how often they are cast measures how often that came,
      not what they are worth.
    """
    stats_of = {normalize_name(name): stats for name, stats in (attribution or {}).items()}
    effects = shrunk_card_effects(attribution)
    weights: list[float] = []
    for name in main:
        fact = rules.facts[name]
        stats = stats_of.get(fact.norm)
        if fact.norm in rules.locked_norms:
            weights.append(0.0)
        elif not stats:
            weights.append(0.5 if attribution and fact.is_land else 1.0)
        else:
            weight = math.exp(-4.0 * effects.get(fact.norm, 0.0))
            if not fact.waits:
                seen, played, dead = stats.get("seen"), stats.get("played"), stats.get("avg_dead_turns")
                if dead is not None and float(dead) > 1.0:
                    weight *= 1.0 + 0.4 * min(float(dead) - 1.0, 5.0) * (min(1.0, float(seen) / 5.0) if seen else 1.0)
                if seen is not None and seen >= 2 and played == 0:
                    weight *= 1.3
            if fact.is_land:  # a land goes less easily than a spell, unless it did badly
                weight *= 0.5
            weights.append(max(0.05, min(10.0, round(weight, 6))))
    return weights


def mutate_deck(parent: Sequence[str], pool: Sequence[str], rules: DeckRules, *, rng: random.Random, swaps: int = 1,
                attribution: dict[str, dict] | None = None, preserve_roles: bool = True, attempts: int = 80) -> tuple[list[str], list[Swap]]:
    """The parent with up to `swaps` cards changed for cards of the pool, and which. A valid parent's child is valid; of an
    invalid one, a swap is taken that leaves fewer faults. With `preserve_roles` a card is replaced by one of the same job
    and near its mana value where the pool has one."""
    main, done = list(parent), []
    if not main or not pool:
        return main, done
    facts = rules.facts
    faults = len(rules.problems(main))
    fresh: set[int] = set()  # the places of cards that came in now: they are not cut again at once
    leading = {facts[name].norm for name in rules.commanders}
    for _ in range(swaps):
        weights = [0.0 if place in fresh else weight for place, weight in enumerate(cut_weights(main, attribution, rules))]
        if faults:  # what the bracket has too many of goes first
            surplus = rules.too_many(main)
            weights = [max(weight, 1.0) * 10.0 if facts[name].norm in surplus - rules.locked_norms and place not in fresh else weight
                       for place, (name, weight) in enumerate(zip(main, weights, strict=True))]
        places = [place for place, weight in enumerate(weights) if weight > 0.0]
        here = {facts[name].norm for name in main}
        offered = [name for name in pool if facts[name].norm not in leading and (facts[name].is_basic or facts[name].norm not in here)]
        if not places or not offered:
            break
        lands = rules.lands(main)
        for _attempt in range(attempts):
            place = rng.choices(places, weights=[weights[i] for i in places], k=1)[0]
            cut = facts[main[place]]
            fitting = offered
            if rules.land_bounds is not None:
                low, high = rules.land_bounds
                if cut.is_land and lands - 1 < low:
                    fitting = [name for name in offered if facts[name].is_land]
                elif not cut.is_land and lands + 1 > high:
                    fitting = [name for name in offered if not facts[name].is_land]
            if not fitting:
                continue
            added = _replacement(fitting, main[place], rules, rng) if preserve_roles else rng.choice(fitting)
            if facts[added].norm == cut.norm:
                continue
            trial = [*main[:place], added, *main[place + 1:]]
            left = len(rules.problems(trial))
            if not left or left < faults:
                done.append((main[place], added))
                main, faults = trial, left
                fresh.add(place)
                break
        else:
            break
    return main, done


def _replacement(offered: Sequence[str], cut: str, rules: DeckRules, rng: random.Random) -> str:
    """One of those that do the cut card's job; else a land for a land and a spell for a spell; else any of them. The nearer
    in mana value, the likelier."""
    facts = rules.facts
    old = facts[cut]
    tiers = [[name for name in offered if facts[name].is_land == old.is_land and facts[name].role == old.role],
             [name for name in offered if facts[name].is_land == old.is_land], list(offered)]
    names = next(filter(None, tiers))
    near = [1.0 if old.mana_value is None or (value := facts[name].mana_value) is None else 1.0 / (1.0 + 0.75 * abs(value - old.mana_value))
            for name in names]
    return rng.choices(names, weights=near, k=1)[0]


def _swaps_of(base: Sequence[str], main: Sequence[str], rules: DeckRules) -> list[Swap]:
    """How a list came from the base, one card for one: those of the same job are paired first."""
    before, after = Counter(base), Counter(main)
    gone, come = list((before - after).elements()), list((after - before).elements())
    pairs: list[Swap] = []
    for out in list(gone):
        old = rules.facts[out]
        same = next((i for i, name in enumerate(come) if (new := rules.facts[name]).role == old.role and new.is_land == old.is_land), None)
        if same is not None:
            pairs.append((out, come.pop(same)))
            gone.remove(out)
    return pairs + list(zip(gone, come, strict=False))


def _with_swaps(base: Sequence[str], swaps: Sequence[Swap]) -> list[str]:
    main = list(base)
    norms = [normalize_name(name) for name in main]
    for out, new in swaps:
        if (norm := normalize_name(out)) in norms:
            place = norms.index(norm)
            main[place], norms[place] = new, normalize_name(new)
    return main


def crossover_decks(parent_a: Sequence[str], parent_b: Sequence[str], base: Sequence[str], rules: DeckRules, *, rng: random.Random) -> tuple[list[str], dict]:
    """The base with what each parent changed in it, as far as the rules allow both; and what came from whom. Swaps are one
    for one, so the child keeps the base's size."""
    swaps_a, swaps_b = Counter(_swaps_of(base, parent_a, rules)), Counter(_swaps_of(base, parent_b, rules))
    shared = list((swaps_a & swaps_b).elements())
    from_a, from_b = [], []
    left_b = list((swaps_b - swaps_a).elements())
    for swap in (swaps_a - swaps_b).elements():
        out, new = map(normalize_name, swap)
        # The same card cut, or the same one added where a deck may have only one: a coin says whose swap it is
        rivals = [other for other in left_b if normalize_name(other[0]) == out
                  or (not rules.facts[swap[1]].is_basic and normalize_name(other[1]) == new)]
        for other in rivals:
            left_b.remove(other)
        if rivals and rng.random() >= 0.5:
            from_b.append(rivals[0])
        else:
            from_a.append(swap)
    from_b += left_b

    def some(swaps: list[Swap]) -> list[Swap]:
        """Of many, about three quarters, and never none."""
        if len(swaps) <= 2:
            return swaps
        return [swap for swap in swaps if rng.random() < 0.75] or [rng.choice(swaps)]

    from_a, from_b = some(from_a), some(from_b)
    # In turns, so that where not all of them fit, both parents keep some
    ordered = [("shared", swap) for swap in shared]
    for i in range(max(len(from_a), len(from_b))):
        ordered += [("from_a", swap) for swap in from_a[i:i + 1]] + [("from_b", swap) for swap in from_b[i:i + 1]]
    child = _with_swaps(base, [swap for _, swap in ordered])
    kept, dropped = ordered, []
    if rules.problems(child):  # then one after another, each that leaves the deck valid
        kept, child = [], list(base)
        for source, swap in ordered:
            trial = _with_swaps(base, [*(s for _, s in kept), swap])
            if rules.problems(trial):
                dropped.append(swap)
            else:
                kept.append((source, swap))
                child = trial
    return child, {**{source: [swap for by, swap in kept if by == source] for source in ("shared", "from_a", "from_b")},
                   "dropped": dropped, "valid": not rules.problems(child)}


def rank_key(candidate: dict) -> tuple:
    """Those that reached the later stages first, then by fitness."""
    return (-candidate["stage_reached"], -candidate["fitness"], -candidate["avg_borda"], -candidate["win_rate"], candidate["id"])


@dataclass
class _Brood:
    """A generation as it is made: no list twice, unless none other is to be had."""

    generation: int
    base: Sequence[str]
    rules: DeckRules
    lists: list[dict] = field(default_factory=list)
    signatures: set[tuple[str, ...]] = field(default_factory=set)

    def has(self, main: Sequence[str]) -> bool:
        return deck_signature(main) in self.signatures

    def add(self, main: Sequence[str], origin: str, parents: list[str], *, again: bool = False, **more: object) -> bool:
        if self.has(main) and not again:
            return False
        self.signatures.add(deck_signature(main))
        index = len(self.lists)
        self.lists.append({"id": f"gen-{self.generation:03d}-cand-{index:02d}", "generation": self.generation, "index": index, "origin": origin,
                           "parents": parents, "commanders": list(self.rules.commanders), "main": list(main),
                           "diff_vs_base": deck_diff_vs_base(self.base, main), **more})
        return True


def first_generation(base: Sequence[str], pool: Sequence[str], rules: DeckRules, config: EvolutionConfig, rng: random.Random) -> list[dict]:
    """The base deck as it is, and mutants of it."""
    brood = _Brood(0, base, rules)
    brood.add(base, "base", [])
    parents = [brood.lists[0]["id"]]
    while len(brood.lists) < config.population_size:
        for _ in range(15):
            main, swaps = mutate_deck(base, pool, rules, rng=rng, swaps=rng.randint(*config.swaps_per_mutation), preserve_roles=config.preserve_roles)
            if brood.add(main, "mutation", parents, swaps=swaps):
                break
        else:
            main, swaps = mutate_deck(base, pool, rules, rng=rng, preserve_roles=False)
            brood.add(main, "mutation", parents, again=True, swaps=swaps)
    return brood.lists


def next_generation(measured: Sequence[dict], base: Sequence[str], pool: Sequence[str], rules: DeckRules, config: EvolutionConfig,
                    rng: random.Random, generation: int) -> list[dict]:
    """The best lists of a measured generation as they are, and children of the better ones: two crossed, or one mutated,
    its cuts guided by what its cards did."""
    ranked = sorted(measured, key=rank_key)
    brood = _Brood(generation, base, rules)
    for elite in ranked[:config.elites]:
        brood.add(elite["main"], "elite", [elite["id"]], prior_fitness=elite["fitness"], prior_attribution=elite["attribution"])

    breeders = ranked[: max(2, config.elites + 2, math.ceil(len(ranked) * 0.6))]
    chances = [1.0 / (rank + 1) for rank in range(len(breeders))]
    pooled = _most_seen(ranked[: max(2, config.elites)])  # for a parent whose own cards were not measured

    def mutant(parent: dict, attribution: dict, **how) -> dict:
        main, swaps = mutate_deck(parent["main"], pool, rules, rng=rng, attribution=attribution or pooled, **how)
        return {"main": main, "origin": "mutation", "parents": [parent["id"]], "swaps": swaps}

    def child(crossed: bool) -> dict:
        (parent,) = rng.choices(breeders, weights=chances)
        if not crossed:
            count = rng.randint(*config.swaps_per_mutation)
            return mutant(parent, parent["attribution"] or parent.get("prior_attribution"), swaps=count, preserve_roles=config.preserve_roles)
        others = [(other, chance) for other, chance in zip(breeders, chances, strict=True) if other["id"] != parent["id"]]
        (partner,) = rng.choices([other for other, _ in others], weights=[chance for _, chance in others])
        main, meta = crossover_decks(parent["main"], partner["main"], base, rules, rng=rng)
        if brood.has(main):  # nudged, so that parents too alike still give something new
            main, meta["nudge_swaps"] = mutate_deck(main, pool, rules, rng=rng, attribution=parent["attribution"] or pooled,
                                                    preserve_roles=config.preserve_roles)
        return {"main": main, "origin": "crossover", "parents": [parent["id"], partner["id"]], "crossover": meta}

    while len(brood.lists) < config.population_size:
        for _ in range(12):
            if brood.add(**child(crossed=len(breeders) >= 2 and rng.random() < config.crossover_rate)):
                break
        else:  # the pool is used up, or the rules leave little: the best list with any card changed
            brood.add(**mutant(ranked[0], ranked[0]["attribution"], preserve_roles=False), again=True)
    return brood.lists


def _most_seen(candidates: Sequence[dict]) -> dict[str, dict]:
    """Each card's figures from the candidate whose games saw it most."""
    merged: dict[str, dict] = {}
    for candidate in candidates:
        for card, stats in candidate["attribution"].items():
            if card not in merged or stats.get("seen", 0) > merged[card].get("seen", 0):
                merged[card] = stats
    return merged
