"""What the table does by itself is adjusted by the replacement effects the ledger holds as data, and left to a
player where an effect it cannot apply speaks of it. From the game in which The Water Crystal ("if an opponent would
mill one or more cards, they mill that many cards plus four instead") made every rad trigger mill four too few."""

from __future__ import annotations

import pytest

from fcsim.table import ScriptedRunner, Table, ledger
from fcsim.table.model import MECHANICS
from test_table import combat_table, pass_until, seats, to_damage
from test_table_fixes import handle_of, replays

CRYSTAL = "If an opponent would mill one or more cards, they mill that many cards plus four instead."


def lookup(name: str) -> dict:
    return {"type_line": "Basic Land — Island"} if name == "Island" else {"type_line": "Sorcery"}


def with_permanent(hooks: list[dict], *, controller: int = 2, mechanics: int | None = None, rad: int = 0) -> tuple[Table, ScriptedRunner]:
    """Ann's first main phase, with a permanent of `controller`'s that the ledger describes by `hooks`, and rad counters on Bob."""
    table = Table(seats(), seed=5, first=0, card_lookup=lookup, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    table.patch([{"op": "create_token", "controller": controller, "token": {"name": "Crystal", "types": "Artifact"}},
                 *([{"op": "counters", "seat": 1, "kind": "rad", "delta": rad}] if rad else [])], "set up")
    table.apply_hooks([{**hook, "handle": handle_of(table, "Crystal")} for hook in hooks])
    return table, runner


def to_bobs_main(table: Table, runner: ScriptedRunner) -> None:
    pass_until(table, runner, "end", seat=0)
    for _ in range(80):
        seat, kind = table.expected()[0]
        if kind == "resolution" or (table.game.turn.active == 1 and table.game.turn.step == "main1" and not table.game.stack):
            return
        runner.step(seat, {"priority": "pass_priority", "discard": "finish_step"}.get(kind, kind))


def said(table: Table, words: str) -> str:
    return next((line for event in table.events for line in event["public"] if words in line), "")


def test_a_replacement_written_as_data_changes_what_the_table_mills_by_itself():
    table, runner = with_permanent([{"kind": "replacement", "text": CRYSTAL, "on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4}}], rad=2)
    assert "the table applies it" in said(table, "Ledger: Crystal")
    library = len(table.game.seats[1].library)
    to_bobs_main(table, runner)
    line = said(table, "resolves by script: Bob mills")
    assert "(2, plus 4 for Crystal)" in line
    bob = table.game.seats[1]
    assert len(bob.graveyard) == 6 and len(bob.library) == library - 1 - 6    # the draw for the turn, and six milled
    nonland = sum(table.game.objects[i].name != "Island" for i in bob.graveyard)
    assert bob.life == 40 - nonland and bob.counters.get("rad", 0) == max(0, 2 - nonland)
    assert replays(table)


def test_its_controller_is_not_its_opponent_and_a_player_who_writes_a_mill_is_taken_at_their_word():
    table, runner = with_permanent([{"kind": "replacement", "text": CRYSTAL, "on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4}}],
                                   controller=1, rad=2)
    runner.step(0, "act", {"because": "an effect I have read", "mutations": [{"op": "mill", "seat": 0, "count": 1}]})
    assert len(table.game.seats[0].graveyard) == 1      # written by a player who has read the cards: not adjusted again
    to_bobs_main(table, runner)
    assert len(table.game.seats[1].graveyard) == 2 and "plus 4" not in said(table, "resolves by script: Bob mills")


def test_an_effect_the_table_cannot_apply_hands_the_trigger_to_its_player_with_the_reason():
    table, runner = with_permanent([{"kind": "static", "text": CRYSTAL}], rad=2)
    to_bobs_main(table, runner)
    assert table.expected() == [(1, "resolution")] and not table.game.seats[1].graveyard
    line = said(table, "The table does not resolve")
    assert f'Crystal says "{CRYSTAL}"' in line and "theirs to resolve by hand" in line
    assert table.bearing("mill") == [{"source": "Crystal", "controller": 2, "text": CRYSTAL}] and table.bearing("draw") == []
    assert replays(table)
    # A journal from before the table asked replays as it was played: the table milled two.
    old, runner = with_permanent([{"kind": "static", "text": CRYSTAL}], rad=2, mechanics=10)
    to_bobs_main(old, runner)
    assert len(old.game.seats[1].graveyard) == 2 and MECHANICS >= 11 and replays(old)


def test_a_replacement_the_table_cannot_read_as_data_is_kept_as_text_and_still_stops_it():
    table, runner = with_permanent([{"kind": "replacement", "text": CRYSTAL, "on": {"event": "cast"}, "adjust": {"plus": 4}}], rad=1)
    assert "adjust" not in table.game.ledger[0] and ledger.bears_on(table.game.ledger[0], "mill")
    to_bobs_main(table, runner)
    assert table.expected() == [(1, "resolution")]


@pytest.mark.parametrize(("adjust", "drawn", "words"), [({"plus": 1}, 2, "1, plus 1 for Crystal"), ({"times": 3}, 3, "1, times 3 for Crystal"),
                                                        ({"instead": "nothing"}, 0, "nothing instead of 1, for Crystal")])
def test_the_draw_for_the_turn_is_adjusted_and_said(adjust, drawn, words):
    table, runner = with_permanent([{"kind": "replacement", "text": "If you would draw a card, ...", "on": {"event": "drawn", "who": "you"},
                                     "adjust": adjust}], controller=1)
    before = len(table.game.seats[1].hand)
    to_bobs_main(table, runner)
    assert len(table.game.seats[1].hand) == before + drawn and words in said(table, "for the turn")
    assert replays(table)


def test_a_step_an_effect_speaks_of_is_the_active_players_to_carry_out():
    table, runner = with_permanent([{"kind": "static", "text": "Players can't draw more than one card each turn."},
                                    {"kind": "static", "text": "Creatures you control have flying."}])
    pass_until(table, runner, "end", seat=0)
    for _ in range(20):
        seat, kind = table.expected()[0]
        if kind == "held_step":
            break
        runner.step(seat, {"priority": "pass_priority", "discard": "finish_step"}.get(kind, kind))
    pen = table.view(1)["pen"]
    assert table.expected() == [(1, "held_step")] and pen["step"] == "draw" and "can't draw more than one" in pen["because"]
    runner.step(1, "act", {"because": "my draw", "mutations": [{"op": "draw"}]})
    runner.step(1, "finish_step")
    assert table.expected() == [(1, "priority")] and replays(table)


def test_two_replacements_whose_order_matters_are_left_to_the_player():
    table, runner = with_permanent([{"kind": "replacement", "text": "plus one", "on": {"event": "drawn"}, "adjust": {"plus": 1}},
                                    {"kind": "replacement", "text": "twice", "on": {"event": "drawn"}, "adjust": {"times": 2}}])
    fact = ledger.would(table.game, "draw", seat=1, amount=1)
    assert "order is the affected player's to choose" in ledger.adjusted(table.game, fact).unsure
    assert ledger.adjusted(table.game, {**fact, "amount": 0}) == ledger.Adjusted(0)


def test_what_bears_on_a_kind_of_event_is_one_notion_read_from_data():
    def bears(text: str, kind: str, entry_kind: str = "static") -> bool:
        return ledger.bears_on({"kind": entry_kind, "text": text, "source": 1, "controller": 0}, kind)
    assert bears("If one or more +1/+1 counters would be put on a creature you control, that many plus one are put on it instead.", "counters")
    assert not bears("Creatures you control with +1/+1 counters on them have trample.", "counters")     # it changes nothing as it happens
    assert bears("Players can't gain life.", "life") and bears("If you would create one or more tokens, create twice that many instead.", "token")
    assert bears("If a card would be put into a graveyard from anywhere, exile it instead.", "mill")
    assert bears("Permanents don't untap during their controllers' untap steps.", "untap") and bears("You can't lose the game.", "loss")
    # The three the table and its driver each asked in words of their own: kept word for word, in one place.
    assert bears("Prevent all combat damage that would be dealt to you.", "combat") and bears("Creatures you control have indestructible.", "death")
    assert bears("You don't lose unspent red mana as steps and phases end.", "unspent_mana")
    assert not bears("Whenever you draw a card, you would gain 1 life instead.", "draw", "event_trigger")    # a trigger replaces nothing
    assert not bears("{T}, Pay 2 life: Draw a card. This creature can't be blocked.", "draw")              # the mark is in another sentence
    assert not bears("Creature cards in your graveyard can't be the targets of spells.", "mill")
    assert not bears("x", "draw") and set(ledger.CONCERNS) >= {"draw", "mill", "life", "counters", "token", "damage", "untap", "loss", "combat", "death"}
    # Since `rules.deaths_read_closely`, an "instead" bears on a death only in a sentence of dying, a graveyard or damage,
    # and a sacrifice only on where it goes: no indestructibility stops one (rule 701.21a).
    def closely(text: str, kind: str = "death") -> bool:
        return ledger.bears_on({"kind": "replacement", "text": text, "source": 1, "controller": 0}, kind, closely=True)
    abundance = "If you would draw a card, you may instead choose land or nonland and reveal cards from the top of your library."
    assert bears(abundance, "death", "replacement") and not closely(abundance) and not closely(abundance, "sacrifice")
    assert closely("If a creature would die, exile it instead.") and closely("If a card would be put into a graveyard from anywhere, exile it instead.", "sacrifice")
    assert closely("If enchanted creature would be destroyed, instead remove all damage from it and destroy this Aura.")
    assert closely("Creatures you control have indestructible.") and not closely("Creatures you control have indestructible.", "sacrifice")


def test_combat_damage_the_table_works_out_is_changed_as_it_is_dealt_and_says_what_it_is_unsure_of():
    facts = {"A1": {"power": "3", "toughness": "3", "keywords": ["Lifelink"]}, "B1": {"power": "1", "toughness": "1"}}
    table, runner, n = combat_table(facts)
    table.apply_hooks([{"kind": "replacement", "handle": handle_of(table, n["A1"]), "text": "If a source you control would deal damage, it deals double.",
                        "on": {"event": "deals_damage", "who": "you"}, "adjust": {"times": 2}}])
    to_damage(table, runner, [(n["A1"], 1)], [])
    proposal = table.proposed_damage(0)
    assert proposal["lines"][0].endswith("deals 6 to Bob") and proposal["changed"] == [f"{n['A1']}: 3, times 2 for {n['A1']}"] and proposal["unsure"] == []
    runner.step(0, "combat_damage", {"as_proposed": True})
    assert table.game.seats[1].life == 34 and table.game.seats[0].life == 46
    assert "times 2 for" in said(table, "Combat damage as the table worked it out")
    table, runner, n = combat_table(facts)
    table.apply_hooks([{"kind": "static", "handle": handle_of(table, n["B1"]), "text": "Prevent all combat damage that would be dealt to you."}])
    to_damage(table, runner, [(n["A1"], 1)], [])
    assert "Prevent all combat damage" in table.proposed_damage(0)["unsure"][0] and table.bearing("combat")
