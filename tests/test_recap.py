"""`fcsim recap` over a small game written here: a spell, an act, a combat, a scripted trigger, a trigger the auditor
asked for, a line of play that was rewound, an elimination the table made and one it was only told of.

The game is played twice: under the table's current rules, whose journal says what happened in each event and what
each thing was the doing of, and under rules version 14, whose journal says neither, so that the recap works the
cause of an event out. Both are told the same way, but for what only the newer journal knows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from journals import card, dealt_in_order, in_play, main_phase, play_until, write_game

from fcsim.cli import main
from fcsim.play.recap import _before, _cause, _read, recap, render, told_cause
from fcsim.table import ScriptedRunner, Table
from fcsim.table.model import MECHANICS

ANN, BOB, CAT = 0, 1, 2
CARDS = {made.name: made for made in (card("Hill Giant", "Creature — Giant", "{R}", power="3"), card("Ann's Champion", "Legendary Creature — Human", "{R}", power="4"),
                                      card("Shock", "Instant", "{R}"), card("Mountain", "Basic Land — Mountain"))}


def _resolving(table: Table, runner: ScriptedRunner, seat: int, spell: dict, mutations: list[dict]) -> None:
    """`seat` casts, everyone passes, and it carries the spell out with `mutations`."""
    runner.step(seat, "cast", spell)
    play_until(table, runner, lambda holder, kind: (holder, kind) == (seat, "resolution"))
    runner.step(seat, "resolve", {"mutations": mutations})
    runner.step(seat, "finish_resolution")


@pytest.fixture(scope="module", params=[MECHANICS, 14], ids=["the journal says what each thing was the doing of", "a journal from before it did"])
def games(tmp_path_factory, request) -> dict[str, Path]:
    """Ann casts a creature and her commander and later attacks Cat with both; in that combat Cat pays 3 life of her
    own. Bob's Shocks do what the test needs of a spell: 2 to Cat and two cards for Bob; later both of Ann's creatures.
    A Shock for 20 at Ann is played and rewound. Bob's own scripted trigger takes 1 from each opponent, twice, and a trigger
    the auditor queued, which Bob scripts for 30 from each, puts Cat at -4: the table removes her when the checkpoint is
    released. That is the `stopped` game; in the `finished` one the driver then strikes Ann down, and Bob has won."""
    seats = [{"name": "Ann", "commanders": ["Ann's Champion"], "library": ["Hill Giant"] * 40},
             {"name": "Bob", "commanders": [], "library": ["Shock"] * 40}, {"name": "Cat", "commanders": [], "library": ["Mountain"] * 40}]
    table = dealt_in_order(seats, CARDS, first=ANN, gated="turn", mechanics=request.param)
    assert ("facts" in table.events[0]) is (request.param == MECHANICS)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB, CAT):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    runner.step(ANN, "cast", {"card": "@Hill Giant", "resolves": "auto_permanent"})
    play_until(table, runner, lambda holder, kind: (holder, kind) == (ANN, "priority") and not table.game.stack)
    runner.step(ANN, "cast", {"card": "@Ann's Champion", "resolves": "auto_permanent"})
    main_phase(table, runner, 2)
    _resolving(table, runner, BOB, {"card": "@Shock", "targets": [{"seat": CAT}]}, [{"op": "life", "seat": CAT, "delta": -2}, {"op": "draw", "seat": BOB, "count": 2}])
    main_phase(table, runner, 4)
    play_until(table, runner, lambda holder, kind: kind == "declare_attackers")
    runner.step(ANN, "declare_attackers", {"attacks": [{"attacker": in_play(table, ANN, name), "target": {"seat": CAT}} for name in ("Hill Giant", "Ann's Champion")]})
    play_until(table, runner, lambda holder, kind: (holder, kind) == (CAT, "priority"))
    runner.step(CAT, "act", {"mutations": [{"op": "life", "seat": CAT, "delta": -3}], "because": "pays 3 life to draw a card"})
    main_phase(table, runner, 5)
    back = len(table.events) - 1
    _resolving(table, runner, BOB, {"card": "@Shock", "targets": [{"seat": ANN}]}, [{"op": "life", "seat": ANN, "delta": -20}])   # the line that is taken back
    table.rewind(back, "Bob's turn is played again")
    _resolving(table, runner, BOB, {"card": "@Shock"}, [{"op": "move", "objs": [in_play(table, BOB, name) for name in ("Hill Giant", "Ann's Champion")], "to": "graveyard"}])
    for _ in range(2):   # the same ability twice in the turn
        runner.step(BOB, "add_trigger", {"text": "Each opponent loses 1 life.", "script": [{"op": "life", "who": "each_opponent", "delta": -1}]})
        play_until(table, runner, lambda holder, kind: (holder, kind) == (BOB, "priority") and not table.game.stack)
    table.checkpoint()
    table.queue_trigger(BOB, "The copy was never put on the stack: each opponent loses 30 life.")
    table.release()
    runner.step(BOB, "add_trigger", {"script": [{"op": "life", "who": "each_opponent", "delta": -30}]})
    play_until(table, runner, lambda holder, kind: not table.game.stack)
    assert table.pending_losses() == [(CAT, "-4 life, rule 704.5a")]
    table.checkpoint()
    table.release()
    main_phase(table, runner, 6)
    runner.step(ANN, "cast", {"card": "@Ann's Champion", "resolves": "auto_permanent"})
    stopped = list(table.events)
    table.patch([{"op": "eliminate", "seat": ANN, "reason": "struck down for the test"}], "Ann goes out, and Bob has won")
    assert table.game.control.kind == "over" and table.game.winner == BOB

    root = tmp_path_factory.mktemp("games")
    usage = {"calls": 10, "seconds": 100.4, "estimated_cost_usd": 1.25, "reported_cost_usd": 1.25, "unpriced_calls": 0}
    audits = "".join(json.dumps(row) + "\n" for row in (
        {"turn": 2, "events": [1, 9], "verdict": "findings", "findings": [{"kind": "misresolved", "seat": 1, "summary": "wrong"}, {"kind": "note", "seat": 1, "summary": "fine"}]},
        {"kind": "deferred", "turn": 3, "events": [9, 12]}, {"turn": 3, "events": [9, 12], "verdict": "ok", "findings": []}))
    return {"says": request.param == MECHANICS,
            "stopped": write_game(root, "2026-01-01_000000_pod-ann-bob-cat_0007", table, CARDS, events=stopped, usage_json=usage),
            "finished": write_game(root, "2026-01-01_000001_pod-ann-bob-cat_0007", table, CARDS, audits_jsonl=audits, report_json={
                "turns_played": table.game.turn.number, "wall_seconds": 600, "usage": usage, "earlier_usage": [usage], "stopped": None,
                "ending": "stands: the stretch that ended the game was audited"})}


def test_a_finished_game_is_told_by_who_won_and_who_went_out_to_what(games):
    told = recap(games["finished"])
    assert (told["winner"], told["over"], told["at"]["round"], told["at"]["on_the_turn_of"]) == ("Bob", True, 3, "Ann")
    cat, ann = told["eliminations"]
    # The table removed Cat as the checkpoint was released: the reason is the table's, and the last of it is what the journal names.
    assert (cat["name"], cat["round"], cat["on_the_turn_of"], cat["reason"], cat["life"], cat["conceded"]) == ("Cat", 2, "Bob", "-4 life, rule 704.5a", -4, False)
    assert cat["last"]["life"] == 30 and cat["last"]["life_before"] == 26 and cat["last"]["cause"]["asked_for_by_the_auditor"] and cat["last"]["cause"]["controller"] == "Bob"
    # Ann was struck down by a correction that names no rule, at 8 life. The journal holds the reason whoever removed her gave, where it holds
    # reasons; an older one holds none, nothing is made up for it, and the log's last words of her are given.
    assert ann["reason"] == ("struck down for the test" if games["says"] else None) and ann["life"] == 8 and ann["last"]["life"] == 30
    assert ann["said"][-1] == "Ann is out of the game: struck down for the test."
    text = render(told)
    assert "Bob won in round 3, table turn 6, Ann's turn: 40 life" in text
    # An elimination is two short lines: who, when and why; and under it what last hurt them.
    assert "  Cat, round 2, table turn 5, Bob's turn: -4 life, rule 704.5a.\n      The last of it: 30 life to a trigger the auditor had Bob put on the stack: " \
           "\"The copy was never put on the stack: each opponent loses 30 life.\", from 26 life." in text
    assert "  Ann, round 3, table turn 6, its own turn: " + ("struck down for the test" if games["says"] else "the log says \"Ann is out of the game: struck down for the test.\"") \
           + ".\n      The last of it: 30 life to a trigger the auditor had Bob put on the stack: " in text and "from 38 life (in table turn 5)." in text


def test_a_swing_is_counted_from_what_stands_and_named_for_what_was_resolving_or_who_acted(games):
    told = recap(games["finished"])
    first, second, third = told["swings"]["life_lost"]
    assert (first["seat"], second["seat"], first["turn"], first["life"]) == ("Ann", "Cat", 5, 32) and second["life"] == 32
    # One line for the ability that resolved twice, and one for the trigger the auditor asked for: the same kind of thing, and not the same thing.
    assert [(part["life"], part["times"], part["cause"]["kind"], part["cause"]["controller"]) for part in second["to"]] == [(30, 1, "triggered", "Bob"), (2, 2, "triggered", "Bob")]
    assert told_cause(second["to"][1]["cause"], "Cat") == "a triggered ability (Bob's trigger: \"Each opponent loses 1 life.\")"
    assert (third["seat"], third["turn"], third["round"], third["on_the_turn_of"], third["life"]) == ("Cat", 4, 2, "Ann", 10)
    assert third["to"][0]["cause"]["hits"] == [{"source": "Hill Giant", "controller": "Ann", "commander": False, "amount": 3, "seat": CAT},
                                               {"source": "Ann's Champion", "controller": "Ann", "commander": True, "amount": 4, "seat": CAT}]
    assert told_cause(third["to"][1]["cause"], "Cat") == "its own act: \"pays 3 life to draw a card\""
    assert all(row["life"] != 20 for row in told["swings"]["life_lost"]) and told["standings"][ANN]["life"] == 8   # the Shock for 20 was rewound: it happened to nobody
    gone, = told["swings"]["permanents_gone"]
    assert (gone["turn"], gone["cause"]["source"], gone["cause"]["controller"], [card["name"] for card in gone["left"]]) == (5, "Shock", "Bob", ["Hill Giant", "Ann's Champion"])
    assert told["swings"]["spells_cast"] == [{"turn": 1, "round": 1, "on_the_turn_of": "Ann", "seat": "Ann", "spells": ["Hill Giant", "Ann's Champion"]}]
    assert told["swings"]["cards_taken_from_library"][0] == {"turn": 2, "round": 1, "on_the_turn_of": "Bob", "seat": "Bob", "cards": 3}   # its draw, and two more of the Shock
    assert told["commanders"] == [{"seat": "Ann", "commander": "Ann's Champion", "casts": [{"round": 1, "turn": 1, "from": "command"}, {"round": 3, "turn": 6, "from": "command"}]}]
    text = render(told)
    # A swing made of several things is told a thing to a line, and what is listed is parted by a semicolon: a card's name may have a comma.
    assert "     10  Cat, round 2, table turn 4, Ann's turn\n           7 to combat damage from Hill Giant 3 (Ann's); Ann's Champion 4 (Ann's commander)\n" \
           "           3 to its own act: \"pays 3 life to draw a card\"\n" in text
    assert "      2  round 2, table turn 5, Bob's turn: Shock (Bob's spell)\n           Ann's: Hill Giant; Ann's Champion\n" in text
    assert "\n           2 to a triggered ability (Bob's trigger: \"Each opponent loses 1 life.\"), 2 times\n" in text
    assert "Ann's Champion (Ann): cast 2 time(s), in round(s) 1, 3" in text and max(map(len, text.splitlines())) < 190   # no line is a paragraph
    # A line stays a line: a board of tokens is counted, a long list says how many more there were, and a line too long is folded at a semicolon.
    gone["left"] = [{"name": "Treasure", "controller": "Ann"}] * 4 + [{"name": f"Elf {n}", "controller": "Ann"} for n in range(8)]
    assert "           Ann's: Treasure x4; Elf 0; Elf 1; Elf 2; Elf 3; Elf 4; and 3 more" in render(told)
    gone["left"] = [{"name": f"A Creature with a Name as Long as a Card's Can Be, the {n}th", "controller": "Ann"} for n in range(6)]
    folded = render(told).splitlines()
    at = next(index for index, line in enumerate(folded) if line.startswith("           Ann's: A Creature"))
    assert folded[at].endswith("the 1th;") and folded[at + 1].startswith("               A Creature with a Name as Long as a Card's Can Be, the 2th; ")
    assert max(map(len, folded)) < 190


def test_the_clock_the_cost_and_the_findings_are_what_the_directory_records(games):
    told = recap(games["finished"])
    assert told["recorded"] == {"runs": 2, "model_calls": 20, "model_seconds": 201, "estimated_cost_usd": 2.5, "unpriced_calls": 0, "reported_cost_usd": 2.5,
                                "wall_seconds": 600, "ending": "stands: the stretch that ended the game was audited"}
    assert told["audits"] == {"audits": 2, "findings_held_against_play": 1, "findings_that_did_not_stand": 0}   # a deferred audit is no audit, and a note is held against nobody
    text = render(told)
    assert "\n6 table turns; 2 audit(s), 1 finding(s) held against play (notes aside).\n" \
           "10 min on the clock; 20 model calls, 201 s of model time, $2.50 estimated at list prices (subscription usage, not a charge), over 2 runs.\n" in text
    assert "The driver recorded of the ending: stands: the stretch that ended the game was audited." in text
    json.dumps(told)                                                                         # the same facts, as JSON


def test_a_game_that_was_stopped_says_who_stands_where(games, capsys):
    told = recap(games["stopped"])
    assert (told["winner"], told["over"], [out["name"] for out in told["eliminations"]]) == (None, False, ["Cat"])
    assert told["recorded"]["model_calls"] == 10 and "wall_seconds" not in told["recorded"]   # usage.json alone: no clock was recorded
    text = render(told)
    assert "Not finished: it stands in round 3, table turn 6, Ann's turn, main1, with 2 of 3 players alive." in text
    assert "  Ann                        8 life   9 in hand   0 permanent(s)" in text and "  Cat  " not in text
    assert "\n6 table turns; 0 audit(s), 0 finding(s) held against play (notes aside).\n10 model calls, 100 s of model time, $1.25 estimated" in text
    assert main(["recap", str(games["stopped"])]) == 0 and capsys.readouterr().out.strip() == text
    assert main(["recap", str(games["stopped"]), "--json"]) == 0 and json.loads(capsys.readouterr().out)["eliminations"][0]["name"] == "Cat"


def test_a_report_older_than_the_journal_is_said_to_be(games, tmp_path):
    """A game taken up again is being played past its last report: the clock is told with the turn it was read at, and
    what the report said of the stop is not repeated as if it were of the game as it stands."""
    events = [json.loads(line) for line in (games["stopped"] / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    config = json.loads((games["stopped"] / "config.json").read_text(encoding="utf-8"))
    path = tmp_path / "resumed"
    path.mkdir()
    for name, content in (("config.json", config), ("cards.json", {name: made.to_dict() for name, made in CARDS.items()}),
                          ("report.json", {"turns_played": 5, "wall_seconds": 120, "stopped": "the cap was reached", "usage": {"calls": 4, "seconds": 9, "estimated_cost_usd": None,
                                                                                                                               "reported_cost_usd": 0.5, "unpriced_calls": 2}})):
        (path / name).write_text(json.dumps(content), encoding="utf-8")
    (path / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    text = render(recap(path))
    assert "2 min on the clock; 4 model calls, 9 s of model time, USD estimate unavailable for 2 call(s); $0.50 reported for the remaining calls " \
           "(as recorded when it last stopped, at table turn 5)" in " ".join(text.split())                # a line too long is folded at a semicolon
    assert "Why it stopped" not in text


@pytest.mark.parametrize("mechanics", [MECHANICS, 14])
def test_what_a_player_gave_up_to_pay_for_its_own_spell_is_a_cost_and_no_swing(tmp_path, mechanics):
    """Four Treasures sacrificed for the mana of a spell were told as the third largest swing of a game, to "nothing the
    journal names". The journal does name it: the cast that was being paid for, by the cause each sacrifice carries
    since rules version 15, and before that by what the call was."""
    cards = {made.name: made for made in (card("Ogre", "Creature — Ogre", "{2}", power="3"), card("Mountain", "Basic Land — Mountain"))}
    seats = [{"name": "Ann", "commanders": [], "library": ["Ogre"] * 40}, {"name": "Bob", "commanders": [], "library": ["Mountain"] * 40}]
    table = dealt_in_order(seats, cards, first=ANN, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    runner.step(ANN, "act", {"mutations": [{"op": "create_token", "token": {"name": "Treasure", "types": "Artifact — Treasure"}, "count": 2}], "because": "a made-up effect"})
    paid = runner.step(ANN, "cast", {"card": "@Ogre", "payment": "auto", "resolves": "auto_permanent"})
    assert paid["log"].count("Treasure is sacrificed for its mana.") == 2
    at = len(table.events) - 1
    seen = {}
    for moment in Table.moments(table.config, table.events, card_lookup=table.card_lookup):
        if moment.event["n"] == at:
            was = _before(moment.table, moment.event)
            after = moment.after().game
            seen = _cause(moment.event, was, after, set()) if mechanics == 14 else _read(moment.event, was, after, ["Ann", "Bob"], set())[1][0][0]
    assert seen == {"kind": "payment", "controller": "Ann", "source": "Ogre", "how": "casting", "key": f"event {at}"}
    assert told_cause(seen, "Ann") == "the cost of casting Ogre (its own)" and told_cause({**seen, "how": "activating"}, "Bob") == "the cost of activating Ogre (Ann's)"
    told = recap(write_game(tmp_path, "paid", table, cards))
    assert told["swings"]["permanents_gone"] == [] and "nothing the journal names" not in render(told)
    # Told where it is a swing after all: somebody else's permanents going as a player pays.
    told["swings"]["permanents_gone"] = [{"turn": 1, "round": 1, "on_the_turn_of": "Ann", "n": at, "cause": seen, "left": [{"name": "Treasure", "controller": "Bob"}] * 2}]
    assert "      2  round 1, table turn 1, Ann's turn: the cost of casting Ogre (Ann's)\n           Bob's: Treasure x2" in render(told)


def test_what_the_journal_does_not_name_is_given_in_the_logs_own_words():
    cause = {"kind": "unnamed", "by": "Ann", "tool": "finish_step", "text": "Ann has finished the discard step.", "key": "event 9"}
    assert told_cause(cause, "Ann") == "nothing the journal names (the log of Ann's `finish_step`: \"Ann has finished the discard step.\")"
    assert told_cause({"kind": "correction", "controller": "Ann", "text": "a point too many", "key": "event 3"}, "Ann") == \
        "a correction it made itself after an audit: \"a point too many\""
    assert told_cause({"kind": "activated", "source": "Mire", "controller": "Bob", "text": "", "key": "item 4"}, "Ann") == "Mire (Bob's activated ability)"


def test_the_narrative_is_written_with_the_recaps_facts_before_it(games, tmp_path):
    """The model that tells the story is given who went out to what, as computed, and told that it outranks the round accounts."""
    import shutil

    from fcsim.agents import Reply
    from fcsim.play.narrative import summarize
    game = shutil.copytree(games["finished"], tmp_path / "told")       # the narrative is written into the game's directory
    asked = []

    class Writer:
        def ask(self, system, prompt, **_):
            asked.append((system, prompt))
            return Reply(data=None, text="An account.")
    summarize(game, Writer(), None, style="recap", echo=lambda *_: None)
    system, prompt = asked[-1]
    assert "what was computed from the journal" in system
    assert "WHAT HAPPENED, COMPUTED FROM THE JOURNAL" in prompt and prompt.index("WHAT HAPPENED, COMPUTED") < prompt.index("MEASURED FROM THE LOG") < prompt.index("ROUND 1\n")
    assert "Bob won in round 3, table turn 6, Ann's turn" in prompt and "a trigger the auditor had Bob put on the stack" in prompt


def test_a_rule_the_table_applies_is_told_with_the_spell_or_the_combat_it_followed_and_by_its_own_name_where_it_followed_none(tmp_path):
    """The journal says of a creature dead of lethal damage that a state-based action put it into the graveyard, and of
    the event that it was the end of a spell's resolution: the three creatures a spell marked damage on went to that
    spell. A creature that dies as its controller acts, with nothing resolving, went to the rule, which is named."""
    cards = {made.name: made for made in (card("Ogre", "Creature — Ogre", "{2}", power="3"), card("Mountain", "Basic Land — Mountain"), card("Blaze", "Sorcery", "{R}"))}
    seats = [{"name": "Ann", "commanders": [], "library": ["Ogre"] * 40}, {"name": "Bob", "commanders": [], "library": ["Blaze"] * 40}]
    table = dealt_in_order(seats, cards, first=BOB)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    table.patch([{"op": "move", "from": {"seat": ANN, "zone": "library", "position": "top", "count": 5}, "to": "battlefield", "because": "set-up"}], "five Ogres for Ann")
    ogres = [found["handle"] for found in table.view(BOB)["battlefield"]]
    runner.step(BOB, "cast", {"card": "@Blaze"})
    play_until(table, runner, lambda holder, kind: (holder, kind) == (BOB, "resolution"))
    runner.step(BOB, "resolve", {"mutations": [{"op": "damage", "objs": ogres[:3], "amount": 3}]})
    runner.step(BOB, "finish_resolution")
    assert [fact["cause"] for fact in table.events[-1]["facts"] if fact["event"] == "moved" and fact["from"] == "battlefield"] == [{"kind": "state_based", "rule": "704.5g"}] * 3
    assert table.events[-1]["cause"]["source"] == "Blaze"
    runner.step(BOB, "act", {"mutations": [{"op": "damage", "objs": ogres[3:], "amount": 3}], "because": "a made-up effect"})
    runner.step(BOB, "pass_priority")
    told = recap(write_game(tmp_path, "rules", table, cards))
    spell, rule = told["swings"]["permanents_gone"]
    assert (spell["cause"]["kind"], spell["cause"]["source"], len(spell["left"])) == ("spell", "Blaze", 3)
    assert rule["cause"]["kind"] == "rule" and [found["name"] for found in rule["left"]] == ["Ogre", "Ogre"] and told_cause(rule["cause"]) == "lethal damage (rule 704.5g)"
    assert "      2  round 1, table turn 1, Bob's turn: lethal damage (rule 704.5g)\n           Ann's: Ogre x2" in render(told)
