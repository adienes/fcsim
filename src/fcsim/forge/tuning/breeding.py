"""New lists from measured ones: which cards to cut, what takes their place, and two lists crossed."""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from typing import Any

from ...cards import CardDatabase, normalize_name
from .config import EvolutionConfig
from .rules import _BRACKET_LIMITS, classify_deck_bracket, deck_diff_vs_base, deck_signature, extract_role_and_mv, is_basic_land, is_land_name, reactive_cards, validate_candidate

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
        if not isinstance(stats, dict):
            continue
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


def compute_cut_weights(
    main_cards: Sequence[str],
    attribution: dict[str, dict] | None,
    *,
    locked_cards: AbstractSet[str] = frozenset(),
    land_cards: AbstractSet[str] = frozenset(),
    reactive: AbstractSet[str] = frozenset(),
) -> list[float]:
    """Compute per-slot cut weights guided by `stratified_card_attribution`.

    - Locked cards always receive weight `0.0` (never cut).
    - When `attribution` is empty/None, all unlocked cards receive uniform weight `1.0`.
    - Otherwise a card's weight is `exp(-4 * effect)`, its win-rate delta shrunk by its standard error
      (`shrunk_card_effects`): measured losers are cut more, measured winners less, and noise moves nothing.
    - A card held dead in hand, or seen and never cast, is cut more, unless it is `reactive` (removal, counterspells,
      wipes, instant-speed protection): waiting for something to answer is their job, and how often they are cast
      measures how often that came, not what they are worth.
    """
    locked_norms = {normalize_name(c) for c in locked_cards}
    land_norms = {normalize_name(c) for c in land_cards}
    reactive_norms = {normalize_name(c) for c in reactive}

    if not attribution:
        return [0.0 if normalize_name(c) in locked_norms else 1.0 for c in main_cards]

    attr_by_norm: dict[str, dict] = {normalize_name(k): v for k, v in attribution.items() if isinstance(v, dict)}
    effects = shrunk_card_effects(attribution)

    weights: list[float] = []
    for name in main_cards:
        norm = normalize_name(name)
        if norm in locked_norms:
            weights.append(0.0)
            continue

        stats = attr_by_norm.get(norm)
        if not stats:
            weights.append(0.5 if norm in land_norms else 1.0)
            continue

        w = math.exp(-4.0 * effects.get(norm, 0.0))

        if norm not in reactive_norms:
            seen = stats.get("seen")
            conf = min(1.0, float(seen) / 5.0) if (seen is not None and seen > 0) else 1.0
            dead = stats.get("avg_dead_turns")
            if dead is not None and float(dead) > 1.0:
                w *= 1.0 + 0.4 * min(float(dead) - 1.0, 5.0) * conf
            played = stats.get("played")
            if seen is not None and seen >= 2 and played is not None and played == 0:
                w *= 1.3

        if norm in land_norms:
            # Dampen land churn relative to spells unless the land has poor stats
            w *= 0.5

        weights.append(max(0.05, min(10.0, round(w, 6))))

    return weights


def mutate_deck(
    parent_main: Sequence[str],
    pool_cards: Sequence[str],
    *,
    rng: random.Random,
    n_swaps: int = 1,
    attribution: dict[str, dict] | None = None,
    locked_cards: AbstractSet[str] = frozenset(),
    role_map: dict[str, Any] | None = None,
    preserve_roles: bool = True,
    target_bracket: int | None = 3,
    land_bounds: tuple[int, int] | None = None,
    commanders: Sequence[str] = (),
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
    max_attempts: int = 80,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Mutate `parent_main` by performing up to `n_swaps` valid swaps from `pool_cards`.

    Guarantees that if the parent is valid, the returned deck satisfies singleton, locked cards,
    land bounds, and Dec 14, 2026 WotC bracket rules. Prefers same-role and curve-adjacent
    replacements when `preserve_roles=True`.
    """
    current = list(parent_main)
    swaps: list[tuple[str, str]] = []
    if n_swaps <= 0 or not current or not pool_cards:
        return current, swaps

    cmd_norms = {normalize_name(c) for c in commanders}
    locked_norms = {normalize_name(c) for c in locked_cards}

    all_names = set(current) | set(pool_cards)
    land_cards = {
        name
        for name in all_names
        if is_land_name(name, card_db=card_db, role_map=role_map)
    }

    # Check whether the parent starts valid (so we can repair an invalid parent if needed)
    parent_valid, parent_issues = validate_candidate(
        commanders,
        current,
        target_bracket=target_bracket,
        locked_cards=locked_cards,
        land_bounds=land_bounds,
        card_db=card_db,
        land_cards=land_cards,
        role_map=role_map,
        combos=combos,
    )
    current_issue_count = len(parent_issues)

    protected_indices: set[int] = set()  # don't immediately re-cut cards added in this same mutation
    reactive = reactive_cards(all_names, role_map=role_map, card_db=card_db)

    for _ in range(n_swaps):
        weights = compute_cut_weights(
            current,
            attribution,
            locked_cards=locked_cards,
            land_cards=land_cards,
            reactive=reactive,
        )
        for idx in protected_indices:
            if 0 <= idx < len(weights):
                weights[idx] = 0.0

        # If parent currently violates bracket rules, strongly prioritize cutting violating cards
        if not parent_valid and target_bracket is not None:
            info = classify_deck_bracket([*commanders, *current], card_db=card_db, combos=combos)
            max_gc, max_pfm = _BRACKET_LIMITS[target_bracket]
            violating: set[str] = set()
            if max_pfm is not None and len(info.get("permanent_fast_mana") or []) > max_pfm:
                violating.update(normalize_name(c) for c in (info.get("permanent_fast_mana") or []))
            if max_gc is not None and len(info.get("game_changers") or []) > max_gc:
                violating.update(normalize_name(c) for c in (info.get("game_changers") or []))
            if violating:
                for i, name in enumerate(current):
                    if normalize_name(name) in violating and normalize_name(name) not in locked_norms and i not in protected_indices:
                        weights[i] = max(weights[i], 1.0) * 10.0

        eligible_indices = [i for i, w in enumerate(weights) if w > 0.0]
        if not eligible_indices:
            break

        current_norms = {normalize_name(c) for c in current}
        avail_pool = [
            c
            for c in pool_cards
            if normalize_name(c) not in cmd_norms
            and (is_basic_land(c, card_db=card_db) or normalize_name(c) not in current_norms)
        ]
        if not avail_pool:
            break

        current_lands = sum(1 for c in current if c in land_cards)
        swapped_this_step = False

        for _attempt in range(max_attempts):
            cut_idx = rng.choices(eligible_indices, weights=[weights[i] for i in eligible_indices], k=1)[0]
            cut_card = current[cut_idx]
            cut_role, cut_mv, cut_is_land = extract_role_and_mv(cut_card, role_map=role_map, card_db=card_db)

            # Respect land bounds proactively to avoid wasted retries
            pool_for_cut = avail_pool
            if land_bounds is not None:
                lo, hi = land_bounds
                if cut_is_land and current_lands - 1 < lo:
                    pool_for_cut = [c for c in avail_pool if c in land_cards]
                elif not cut_is_land and current_lands + 1 > hi:
                    pool_for_cut = [c for c in avail_pool if c not in land_cards]
            if not pool_for_cut:
                continue

            # Tiered role-preserving candidate selection
            add_card = _pick_replacement_card(
                pool_for_cut,
                cut_role=cut_role,
                cut_mv=cut_mv,
                cut_is_land=cut_is_land,
                preserve_roles=preserve_roles,
                role_map=role_map,
                card_db=card_db,
                rng=rng,
            )
            if add_card is None or normalize_name(add_card) == normalize_name(cut_card):
                continue

            trial = list(current)
            trial[cut_idx] = add_card
            ok, trial_issues = validate_candidate(
                commanders,
                trial,
                target_bracket=target_bracket,
                locked_cards=locked_cards,
                land_bounds=land_bounds,
                card_db=card_db,
                land_cards=land_cards,
                role_map=role_map,
                combos=combos,
            )
            if ok or (not parent_valid and len(trial_issues) < current_issue_count):
                current = trial
                swaps.append((cut_card, add_card))
                protected_indices.add(cut_idx)
                parent_valid = ok
                current_issue_count = len(trial_issues)
                swapped_this_step = True
                break

        if not swapped_this_step:
            break

    return current, swaps


def _pick_replacement_card(
    candidates: Sequence[str],
    *,
    cut_role: str,
    cut_mv: float | None,
    cut_is_land: bool,
    preserve_roles: bool,
    role_map: dict[str, Any] | None,
    card_db: CardDatabase | None,
    rng: random.Random,
) -> str | None:
    """Choose a replacement card from `candidates`, preferring same role & curve-adjacent MV when enabled."""
    if not candidates:
        return None
    if not preserve_roles or (role_map is None and card_db is None):
        return rng.choice(candidates)

    tier1: list[tuple[str, float]] = []  # exact same role + same land/nonland class
    tier2: list[tuple[str, float]] = []  # same land/nonland class, any role
    tier3: list[tuple[str, float]] = []  # fallback

    for cand in candidates:
        c_role, c_mv, c_is_land = extract_role_and_mv(cand, role_map=role_map, card_db=card_db)
        if cut_mv is not None and c_mv is not None:
            curve_w = 1.0 / (1.0 + 0.75 * abs(c_mv - cut_mv))
        else:
            curve_w = 1.0
        if c_is_land == cut_is_land and c_role == cut_role:
            tier1.append((cand, curve_w))
        elif c_is_land == cut_is_land:
            tier2.append((cand, curve_w))
        else:
            tier3.append((cand, curve_w))

    # Strongly prefer same-role tier when available, with small exploration fallback if tier1 is empty
    chosen_tier = tier1 or tier2 or tier3
    names = [c for c, _ in chosen_tier]
    wts = [w for _, w in chosen_tier]
    return rng.choices(names, weights=wts, k=1)[0]


def _extract_swap_packages(
    base_main: Sequence[str],
    parent_main: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    role_map: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """Pair a parent's `(removed, added)` multiset diffs into 1-for-1 `(out, in)` swap packages."""
    base_c = Counter(base_main)
    par_c = Counter(parent_main)
    removed = list((base_c - par_c).elements())
    added = list((par_c - base_c).elements())
    if not removed or not added:
        return []

    # Pair same-role / land-with-land swaps first so package semantics are preserved
    rem_pool = list(removed)
    add_pool = list(added)
    packages: list[tuple[str, str]] = []

    for out_card in list(rem_pool):
        out_role, _, out_land = extract_role_and_mv(out_card, role_map=role_map, card_db=card_db)
        match_idx: int | None = None
        for idx, in_card in enumerate(add_pool):
            in_role, _, in_land = extract_role_and_mv(in_card, role_map=role_map, card_db=card_db)
            if in_land == out_land and in_role == out_role:
                match_idx = idx
                break
        if match_idx is not None:
            packages.append((out_card, add_pool.pop(match_idx)))
            rem_pool.remove(out_card)

    for out_card, in_card in zip(rem_pool, add_pool, strict=False):
        packages.append((out_card, in_card))
    return packages


def crossover_decks(
    parent_a: Sequence[str],
    parent_b: Sequence[str],
    base_main: Sequence[str],
    *,
    rng: random.Random,
    locked_cards: AbstractSet[str] = frozenset(),
    target_bracket: int | None = 3,
    land_bounds: tuple[int, int] | None = None,
    commanders: Sequence[str] = (),
    card_db: CardDatabase | None = None,
    role_map: dict[str, Any] | None = None,
    combos: Sequence[Sequence[str]] | None = None,
) -> tuple[list[str], dict]:
    """Package-aware crossover combining non-overlapping diffs `(parent_a - base)` and `(parent_b - base)`.

    Swaps are one-for-one, so the child keeps the base's size; it is held to singleton, locked cards, land bounds and
    bracket compliance. Returns `(child_main, metadata)`.
    """
    swaps_a = _extract_swap_packages(base_main, parent_a, card_db=card_db, role_map=role_map)
    swaps_b = _extract_swap_packages(base_main, parent_b, card_db=card_db, role_map=role_map)

    all_names = set(base_main) | set(parent_a) | set(parent_b)
    land_cards = {
        name for name in all_names if is_land_name(name, card_db=card_db, role_map=role_map)
    }

    # Partition into shared swaps, A-only swaps, and B-only swaps
    ca = Counter(swaps_a)
    cb = Counter(swaps_b)
    shared = list((ca & cb).elements())
    only_a = list((ca - cb).elements())
    only_b = list((cb - ca).elements())

    # Resolve direct conflicts (cutting the same base card or adding the same non-basic card)
    chosen_a: list[tuple[str, str]] = []
    chosen_b: list[tuple[str, str]] = []

    b_remaining = list(only_b)
    for sw_a in only_a:
        out_a, in_a = normalize_name(sw_a[0]), normalize_name(sw_a[1])
        conflicts = [
            sw_b
            for sw_b in b_remaining
            if normalize_name(sw_b[0]) == out_a
            or (not is_basic_land(sw_a[1], card_db=card_db) and normalize_name(sw_b[1]) == in_a)
        ]
        if conflicts:
            for c_sw in conflicts:
                b_remaining.remove(c_sw)
            if rng.random() < 0.5:
                chosen_a.append(sw_a)
            else:
                chosen_b.append(conflicts[0])
        else:
            chosen_a.append(sw_a)
    chosen_b.extend(b_remaining)

    # Combine non-overlapping packages: when many exist, sample subsets while guaranteeing >= 1 from each parent
    def _sample_subset(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
        if len(items) <= 2:
            return list(items)
        picked = [it for it in items if rng.random() < 0.75]
        if not picked:
            picked = [rng.choice(items)]
        return picked

    sel_a = _sample_subset(chosen_a)
    sel_b = _sample_subset(chosen_b)

    # Interleave A and B swaps so greedy constraint enforcement keeps balanced contributions from both parents
    ordered_swaps: list[tuple[str, tuple[str, str]]] = [("shared", sw) for sw in shared]
    max_len = max(len(sel_a), len(sel_b))
    for i in range(max_len):
        if i < len(sel_a):
            ordered_swaps.append(("a", sel_a[i]))
        if i < len(sel_b):
            ordered_swaps.append(("b", sel_b[i]))

    def _apply_swaps(swap_list: Sequence[tuple[str, str]]) -> list[str]:
        deck = list(base_main)
        for out_c, in_c in swap_list:
            out_norm = normalize_name(out_c)
            for idx, existing in enumerate(deck):
                if normalize_name(existing) == out_norm:
                    deck[idx] = in_c
                    break
        return deck

    # First try applying all combined swaps at once (handles cancelling land count changes cleanly)
    all_selected = [sw for _, sw in ordered_swaps]
    candidate = _apply_swaps(all_selected)
    ok, _ = validate_candidate(
        commanders,
        candidate,
        target_bracket=target_bracket,
        locked_cards=locked_cards,
        land_bounds=land_bounds,
        card_db=card_db,
        land_cards=land_cards,
        role_map=role_map,
        combos=combos,
    )
    if ok:
        return candidate, {
            "shared": list(shared),
            "from_a": list(sel_a),
            "from_b": list(sel_b),
            "dropped": [],
            "valid": True,
        }

    # Greedy constraint-preserving assembly (retaining every swap that keeps the deck valid)
    accepted: list[tuple[str, tuple[str, str]]] = []
    dropped: list[tuple[str, str]] = []
    current_deck = list(base_main)
    for src, sw in ordered_swaps:
        trial_swaps = [s for _, s in accepted] + [sw]
        trial_deck = _apply_swaps(trial_swaps)
        trial_ok, _ = validate_candidate(
            commanders,
            trial_deck,
            target_bracket=target_bracket,
            locked_cards=locked_cards,
            land_bounds=land_bounds,
            card_db=card_db,
            land_cards=land_cards,
            role_map=role_map,
            combos=combos,
        )
        if trial_ok:
            accepted.append((src, sw))
            current_deck = trial_deck
        else:
            dropped.append(sw)

    final_ok, _ = validate_candidate(
        commanders,
        current_deck,
        target_bracket=target_bracket,
        locked_cards=locked_cards,
        land_bounds=land_bounds,
        card_db=card_db,
        land_cards=land_cards,
        role_map=role_map,
        combos=combos,
    )
    return current_deck, {
        "shared": [sw for src, sw in accepted if src == "shared"],
        "from_a": [sw for src, sw in accepted if src == "a"],
        "from_b": [sw for src, sw in accepted if src == "b"],
        "dropped": dropped,
        "valid": final_ok,
    }


def _candidate_rank_key(cand: dict) -> tuple:
    """Sort key putting higher-stage finalists and higher composite fitness first."""
    return (
        -int(cand.get("stage_reached", 0)),
        -float(cand.get("fitness", 0.0)),
        -float(cand.get("avg_borda", 0.0)),
        -float(cand.get("win_rate", 0.0)),
        str(cand.get("id", "")),
    )


def _merge_attributions(candidates: Sequence[dict]) -> dict[str, dict]:
    """Fallback pooled attribution across top candidates when a specific parent lacks card data."""
    merged: dict[str, dict] = {}
    for cand in candidates:
        attr = cand.get("attribution") or {}
        for card, stats in attr.items():
            if not isinstance(stats, dict):
                continue
            if card not in merged or int(stats.get("seen", 0)) > int(merged[card].get("seen", 0)):
                merged[card] = stats
    return merged


def select_next_generation(
    evaluated_population: Sequence[dict],
    base_main: Sequence[str],
    pool_cards: Sequence[str],
    *,
    config: EvolutionConfig,
    rng: random.Random,
    commanders: Sequence[str] = (),
    role_map: dict[str, Any] | None = None,
    card_db: CardDatabase | None = None,
    generation: int = 1,
    combos: Sequence[Sequence[str]] | None = None,
) -> list[dict]:
    """Produce generation `generation` of size `config.population_size` via elitism, crossover, and mutation."""
    ranked = sorted(evaluated_population, key=_candidate_rank_key)
    if not ranked:
        raise ValueError("Cannot select next generation from an empty evaluated population.")

    pooled_attr = _merge_attributions(ranked[: max(2, config.elites)])
    next_pop: list[dict] = []
    seen_sigs: set[tuple[str, ...]] = set()

    def _make_cand(
        idx: int,
        main: list[str],
        origin: str,
        parents: list[str],
        extra: dict | None = None,
    ) -> dict:
        cand = {
            "id": f"gen-{generation:03d}-cand-{idx:02d}",
            "generation": generation,
            "index": idx,
            "origin": origin,
            "parents": parents,
            "commanders": list(commanders),
            "main": list(main),
            "diff_vs_base": deck_diff_vs_base(base_main, main),
        }
        if extra:
            cand.update(extra)
        return cand

    # 1. Elites carried verbatim
    for elite in ranked[: config.elites]:
        sig = deck_signature(elite["main"])
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        next_pop.append(
            _make_cand(
                len(next_pop),
                list(elite["main"]),
                origin="elite",
                parents=[elite["id"]],
                extra={"prior_fitness": elite.get("fitness"), "prior_attribution": elite.get("attribution") or {}},
            )
        )

    # Breeding pool weighted by rank (top performers get higher parent probability)
    breeders = ranked[: max(2, min(len(ranked), max(config.elites + 2, math.ceil(len(ranked) * 0.6))))]
    breeder_weights = [1.0 / (rank + 1) for rank in range(len(breeders))]

    def _pick_parent() -> dict:
        return rng.choices(breeders, weights=breeder_weights, k=1)[0]

    # 2. Fill remaining slots with crossover children and attribution-guided mutants
    while len(next_pop) < config.population_size:
        idx = len(next_pop)
        made_unique = False

        for _retry in range(12):
            use_crossover = len(breeders) >= 2 and rng.random() < config.crossover_rate
            if use_crossover:
                pa = _pick_parent()
                other_breeders = [b for b in breeders if b["id"] != pa["id"]]
                other_weights = [1.0 / (r + 1) for r, b in enumerate(breeders) if b["id"] != pa["id"]]
                pb = rng.choices(other_breeders, weights=other_weights, k=1)[0]
                child_main, meta = crossover_decks(
                    pa["main"],
                    pb["main"],
                    base_main,
                    rng=rng,
                    locked_cards=config.locked_cards,
                    target_bracket=config.target_bracket,
                    land_bounds=config.land_bounds,
                    commanders=commanders,
                    card_db=card_db,
                    role_map=role_map,
                    combos=combos,
                )
                sig = deck_signature(child_main)
                if sig in seen_sigs:
                    # Slight nudge mutation so crossover duplicates still explore
                    child_main, extra_swaps = mutate_deck(
                        child_main,
                        pool_cards,
                        rng=rng,
                        n_swaps=1,
                        attribution=pa.get("attribution") or pooled_attr,
                        locked_cards=config.locked_cards,
                        role_map=role_map,
                        preserve_roles=config.preserve_roles,
                        target_bracket=config.target_bracket,
                        land_bounds=config.land_bounds,
                        commanders=commanders,
                        card_db=card_db,
                        combos=combos,
                    )
                    meta["nudge_swaps"] = extra_swaps
                    sig = deck_signature(child_main)
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    next_pop.append(
                        _make_cand(
                            idx,
                            child_main,
                            origin="crossover",
                            parents=[pa["id"], pb["id"]],
                            extra={"crossover": meta},
                        )
                    )
                    made_unique = True
                    break
            else:
                parent = _pick_parent()
                n_swaps = rng.randint(config.swaps_per_mutation[0], config.swaps_per_mutation[1])
                attr = parent.get("attribution") or parent.get("prior_attribution") or pooled_attr
                mutant_main, swaps = mutate_deck(
                    parent["main"],
                    pool_cards,
                    rng=rng,
                    n_swaps=n_swaps,
                    attribution=attr,
                    locked_cards=config.locked_cards,
                    role_map=role_map,
                    preserve_roles=config.preserve_roles,
                    target_bracket=config.target_bracket,
                    land_bounds=config.land_bounds,
                    commanders=commanders,
                    card_db=card_db,
                    combos=combos,
                )
                sig = deck_signature(mutant_main)
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    next_pop.append(
                        _make_cand(
                            idx,
                            mutant_main,
                            origin="mutation",
                            parents=[parent["id"]],
                            extra={"swaps": swaps},
                        )
                    )
                    made_unique = True
                    break

        if not made_unique:
            # Pool exhausted or tightly constrained: allow a fallback mutation from best parent
            parent = ranked[0]
            mutant_main, swaps = mutate_deck(
                parent["main"],
                pool_cards,
                rng=rng,
                n_swaps=1,
                attribution=parent.get("attribution") or pooled_attr,
                locked_cards=config.locked_cards,
                role_map=role_map,
                preserve_roles=False,
                target_bracket=config.target_bracket,
                land_bounds=config.land_bounds,
                commanders=commanders,
                card_db=card_db,
                combos=combos,
            )
            seen_sigs.add(deck_signature(mutant_main))
            next_pop.append(
                _make_cand(
                    idx,
                    mutant_main,
                    origin="mutation",
                    parents=[parent["id"]],
                    extra={"swaps": swaps},
                )
            )

    return next_pop


def _build_initial_population(
    commanders: Sequence[str],
    base_main: Sequence[str],
    pool_cards: Sequence[str],
    *,
    config: EvolutionConfig,
    rng: random.Random,
    role_map: dict[str, Any] | None,
    card_db: CardDatabase | None,
    combos: Sequence[Sequence[str]] | None = None,
) -> list[dict]:
    """Create Generation 0: Candidate 0 is the unmodified base deck; rest are valid mutants."""
    pop: list[dict] = [
        {
            "id": "gen-000-cand-00",
            "generation": 0,
            "index": 0,
            "origin": "base",
            "parents": [],
            "commanders": list(commanders),
            "main": list(base_main),
            "diff_vs_base": {"removed": [], "added": []},
        }
    ]
    seen_sigs = {deck_signature(base_main)}

    for idx in range(1, config.population_size):
        created: tuple[list[str], list[tuple[str, str]]] | None = None
        for _ in range(15):
            n_swaps = rng.randint(config.swaps_per_mutation[0], config.swaps_per_mutation[1])
            mutant_main, swaps = mutate_deck(
                base_main,
                pool_cards,
                rng=rng,
                n_swaps=n_swaps,
                attribution=None,
                locked_cards=config.locked_cards,
                role_map=role_map,
                preserve_roles=config.preserve_roles,
                target_bracket=config.target_bracket,
                land_bounds=config.land_bounds,
                commanders=commanders,
                card_db=card_db,
                combos=combos,
            )
            sig = deck_signature(mutant_main)
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                created = (mutant_main, swaps)
                break
        if created is None:
            mutant_main, swaps = mutate_deck(
                base_main,
                pool_cards,
                rng=rng,
                n_swaps=1,
                attribution=None,
                locked_cards=config.locked_cards,
                role_map=role_map,
                preserve_roles=False,
                target_bracket=config.target_bracket,
                land_bounds=config.land_bounds,
                commanders=commanders,
                card_db=card_db,
                combos=combos,
            )
            created = (mutant_main, swaps)
            seen_sigs.add(deck_signature(mutant_main))

        m_main, m_swaps = created
        pop.append(
            {
                "id": f"gen-000-cand-{idx:02d}",
                "generation": 0,
                "index": idx,
                "origin": "mutation",
                "parents": ["gen-000-cand-00"],
                "swaps": m_swaps,
                "commanders": list(commanders),
                "main": m_main,
                "diff_vs_base": deck_diff_vs_base(base_main, m_main),
            }
        )
    return pop
