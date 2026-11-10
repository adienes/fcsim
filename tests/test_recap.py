"""`fcsim recap` over a small game written here: a spell, an act, a combat, a scripted trigger, a trigger the auditor
asked for, a line of play that was rewound, an elimination the table made and one it was only told of."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.cards.model import Card
from fcsim.cli import main
from fcsim.play.recap import recap, render, told_cause
from fcsim.table import ScriptedRunner, Table

ANN, BOB, CAT = 0, 1, 2
_DOES = {"priority": "pass_priority", "declare_attackers": "declare_attackers", "declare_blockers": "declare_blockers", "discard": "finish_step"}


def _card(name: str, type_line: str, cost: str = "", power: str | None = None) -> Card:
    return Card.from_scryfall({"oracle_id": name, "name": name, "type_line": type_line, "mana_cost": cost, "cmc": cost.count("{"), "power": power, "toughness": power})


CARDS = {card.name: card for card in (_card("Hill Giant", "Creature — Giant", "{R}", "3"), _card("Ann's Champion", "Legendary Creature — Human", "{R}", "4"),
                                      _card("Shock", "Instant", "{R}"), _card("Mountain", "Basic Land — Mountain"))}


def _until(table: Table, runner: ScriptedRunner, wanted) -> None:
    """Everyone does the least the table asks of them (audits are waved through) until `wanted(holder, kind)` is true."""
    for _ in range(600):
        if table.awaiting_audit:
            table.release()
            continue
        holder, kind = table.expected()[0]
        if wanted(holder, kind):
            return
        runner.step(holder, "combat_damage", {"as_proposed": True}) if kind == "combat_damage" else runner.step(holder, _DOES[kind])
    raise AssertionError("the table never came to it")


def _main(table: Table, runner: ScriptedRunner, turn: int) -> None:
    _until(table, runner, lambda holder, kind: kind == "priority" and (table.game.turn.number, table.game.turn.step, holder) == (turn, "main1", table.game.turn.active))


def _in_play(table: Table, seat: int, name: str) -> str:
    """`seat`'s handle for the permanent of that name: a hand full of the same card comes first for `@Name`."""
    return next(card["handle"] for card in table.view(seat)["battlefield"] if card.get("name") == name)


def _resolving(table: Table, runner: ScriptedRunner, seat: int, spell: dict, mutations: list[dict]) -> None:
    """`seat` casts, everyone passes, and it carries the spell out with `mutations`."""
    runner.step(seat, "cast", spell)
    _until(table, runner, lambda holder, kind: (holder, kind) == (seat, "resolution"))
    runner.step(seat, "resolve", {"mutations": mutations})
    runner.step(seat, "finish_resolution")


def _write(root: Path, name: str, table: Table, events: list[dict], **files) -> Path:
    path = root / name
    path.mkdir()
    (path / "config.json").write_text(json.dumps({"seats": ["Ann", "Bob", "Cat"], "table": table.config}), encoding="utf-8")
    (path / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    (path / "cards.json").write_text(json.dumps({name: card.to_dict() for name, card in CARDS.items()}), encoding="utf-8")
    for file, content in files.items():
        (path / file.replace("_", ".", 1)).write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def games(tmp_path_factory) -> dict[str, Path]:
    """Ann casts a creature and her commander and later attacks Cat with both; in that combat Cat pays 3 life of her
    own. Bob's Shocks do what the test needs of a spell: 2 to Cat and two cards for Bob; later both of Ann's creatures.
    A Shock for 20 at Ann is played and rewound. Bob's own scripted trigger takes 1 from each opponent, and a trigger the
    auditor queued, which Bob scripts for 30 from each, puts Cat at -3: the table removes her when the checkpoint is
    released. That is the `stopped` game; in the `finished` one the driver then strikes Ann down, and Bob has won."""
    seats = [{"name": "Ann", "commanders": ["Ann's Champion"], "library": ["Hill Giant"] * 40},
             {"name": "Bob", "commanders": [], "library": ["Shock"] * 40}, {"name": "Cat", "commanders": [], "library": ["Mountain"] * 40}]
    table = Table(seats, seed=7, first=ANN, gated="turn", card_lookup=lambda name: CARDS[name].table_facts() if name in CARDS else None)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB, CAT):
        runner.step(seat, "keep")
    _main(table, runner, 1)
    runner.step(ANN, "cast", {"card": "@Hill Giant", "resolves": "auto_permanent"})
    _until(table, runner, lambda holder, kind: (holder, kind) == (ANN, "priority") and not table.game.stack)
    runner.step(ANN, "cast", {"card": "@Ann's Champion", "resolves": "auto_permanent"})
    _main(table, runner, 2)
    _resolving(table, runner, BOB, {"card": "@Shock", "targets": [{"seat": CAT}]}, [{"op": "life", "seat": CAT, "delta": -2}, {"op": "draw", "seat": BOB, "count": 2}])
    _main(table, runner, 4)
    _until(table, runner, lambda holder, kind: kind == "declare_attackers")
    runner.step(ANN, "declare_attackers", {"attacks": [{"attacker": _in_play(table, ANN, name), "target": {"seat": CAT}} for name in ("Hill Giant", "Ann's Champion")]})
    _until(table, runner, lambda holder, kind: (holder, kind) == (CAT, "priority"))
    runner.step(CAT, "act", {"mutations": [{"op": "life", "seat": CAT, "delta": -3}], "because": "pays 3 life to draw a card"})
    _main(table, runner, 5)
    back = len(table.events) - 1
    _resolving(table, runner, BOB, {"card": "@Shock", "targets": [{"seat": ANN}]}, [{"op": "life", "seat": ANN, "delta": -20}])   # the line that is taken back
    table.rewind(back, "Bob's turn is played again")
    _resolving(table, runner, BOB, {"card": "@Shock"}, [{"op": "move", "objs": [_in_play(table, BOB, name) for name in ("Hill Giant", "Ann's Champion")], "to": "graveyard"}])
    runner.step(BOB, "add_trigger", {"text": "Each opponent loses 1 life.", "script": [{"op": "life", "who": "each_opponent", "delta": -1}]})
    _until(table, runner, lambda holder, kind: (holder, kind) == (BOB, "priority") and not table.game.stack)
    table.checkpoint()
    table.queue_trigger(BOB, "The copy was never put on the stack: each opponent loses 30 life.")
    table.release()
    runner.step(BOB, "add_trigger", {"script": [{"op": "life", "who": "each_opponent", "delta": -30}]})
    _until(table, runner, lambda holder, kind: not table.game.stack)
    assert table.pending_losses() == [(CAT, "-3 life, rule 704.5a")]
    table.checkpoint()
    table.release()
    _main(table, runner, 6)
    runner.step(ANN, "cast", {"card": "@Ann's Champion", "resolves": "auto_permanent"})
    stopped = list(table.events)
    table.patch([{"op": "eliminate", "seat": ANN, "reason": "struck down for the test"}], "Ann goes out, and Bob has won")
    assert table.game.control.kind == "over" and table.game.winner == BOB

    root = tmp_path_factory.mktemp("games")
    usage = {"calls": 10, "seconds": 100.4, "estimated_cost_usd": 1.25, "reported_cost_usd": 1.25, "unpriced_calls": 0}
    audits = "".join(json.dumps(row) + "\n" for row in (
        {"turn": 2, "events": [1, 9], "verdict": "findings", "findings": [{"kind": "misresolved", "seat": 1, "summary": "wrong"}, {"kind": "note", "seat": 1, "summary": "fine"}]},
        {"kind": "deferred", "turn": 3, "events": [9, 12]}, {"turn": 3, "events": [9, 12], "verdict": "ok", "findings": []}))
    return {"stopped": _write(root, "2026-01-01_000000_pod-ann-bob-cat_0007", table, stopped, usage_json=usage),
            "finished": _write(root, "2026-01-01_000001_pod-ann-bob-cat_0007", table, table.events, audits_jsonl=audits, report_json={
                "turns_played": table.game.turn.number, "wall_seconds": 600, "usage": usage, "earlier_usage": [usage], "stopped": None,
                "ending": "stands: the stretch that ended the game was audited"})}


def test_a_finished_game_is_told_by_who_won_and_who_went_out_to_what(games):
    told = recap(games["finished"])
    assert (told["winner"], told["over"], told["at"]["round"], told["at"]["on_the_turn_of"]) == ("Bob", True, 3, "Ann")
    cat, ann = told["eliminations"]
    # The table removed Cat as the checkpoint was released: the reason is the table's, and the last of it is what the journal names.
    assert (cat["name"], cat["round"], cat["on_the_turn_of"], cat["reason"], cat["life"], cat["conceded"]) == ("Cat", 2, "Bob", "-3 life, rule 704.5a", -3, False)
    assert cat["last"]["life"] == 30 and cat["last"]["life_before"] == 27 and cat["last"]["cause"]["asked_for_by_the_auditor"] and cat["last"]["cause"]["controller"] == "Bob"
    # Ann was struck down by a correction that names no rule: nothing is made up for it, and the log's own words are given.
    assert ann["reason"] is None and any("struck down for the test" in line for line in ann["said"]) and ann["last"]["life"] == 30
    text = render(told)
    assert "Bob won in round 3, table turn 6, Ann's turn: 40 life" in text
    assert "Cat, round 2, table turn 5, Bob's turn: -3 life, rule 704.5a. The last of it: 30 life to a trigger the auditor had Bob put on the stack: " \
           "\"The copy was never put on the stack: each opponent loses 30 life.\", from 27 life." in text
    assert "Ann, round 3, table turn 6, its own turn: the log says \"The judge corrects the table: Ann goes out, and Bob has won Ann is out of the game: struck down for the test.\". " \
           "The last of it: 30 life to a trigger the auditor had Bob put on the stack: " in text and "from 39 life (in table turn 5)." in text


def test_a_swing_is_counted_from_what_stands_and_named_for_what_was_resolving_or_who_acted(games):
    told = recap(games["finished"])
    first, second, third = told["swings"]["life_lost"]
    assert (first["seat"], second["seat"], first["turn"], first["life"]) == ("Ann", "Cat", 5, 31) and second["life"] == 31
    assert [(part["life"], part["cause"]["kind"], part["cause"]["controller"]) for part in second["to"]] == [(30, "triggered", "Bob"), (1, "triggered", "Bob")]
    assert second["to"][1]["to"] == "a triggered ability (Bob's trigger: \"Each opponent loses 1 life.\")"   # one a card's own, one the auditor asked for
    assert (third["seat"], third["turn"], third["round"], third["on_the_turn_of"], third["life"]) == ("Cat", 4, 2, "Ann", 10)
    assert third["to"][0]["cause"]["hits"] == [{"source": "Hill Giant", "controller": "Ann", "commander": False, "amount": 3, "seat": CAT},
                                               {"source": "Ann's Champion", "controller": "Ann", "commander": True, "amount": 4, "seat": CAT}]
    assert third["to"][1]["to"] == "its own act: \"pays 3 life to draw a card\""
    assert all(row["life"] != 20 for row in told["swings"]["life_lost"]) and told["standings"][ANN]["life"] == 9   # the Shock for 20 was rewound: it happened to nobody
    gone, = told["swings"]["permanents_gone"]
    assert (gone["turn"], gone["cause"]["source"], gone["cause"]["controller"], [card["name"] for card in gone["left"]]) == (5, "Shock", "Bob", ["Hill Giant", "Ann's Champion"])
    assert told["swings"]["spells_cast"] == [{"turn": 1, "round": 1, "on_the_turn_of": "Ann", "seat": "Ann", "spells": ["Hill Giant", "Ann's Champion"]}]
    assert told["swings"]["cards_taken_from_library"][0] == {"turn": 2, "round": 1, "on_the_turn_of": "Bob", "seat": "Bob", "cards": 3}   # its draw, and two more of the Shock
    assert told["commanders"] == [{"seat": "Ann", "commander": "Ann's Champion", "casts": [{"round": 1, "turn": 1, "from": "command"}, {"round": 3, "turn": 6, "from": "command"}]}]
    text = render(told)
    assert "10  Cat, round 2, table turn 4, Ann's turn: 7 to combat damage from Hill Giant 3 (Ann's), Ann's Champion 4 (Ann's commander); 3 to its own act: " in text
    assert "2  round 2, table turn 5, Bob's turn, Shock (Bob's spell): Ann's Hill Giant, Ann's Champion" in text
    assert "Ann's Champion (Ann): cast 2 time(s), in round(s) 1, 3" in text


def test_the_clock_the_cost_and_the_findings_are_what_the_directory_records(games):
    told = recap(games["finished"])
    assert told["recorded"] == {"runs": 2, "model_calls": 20, "model_seconds": 201, "estimated_cost_usd": 2.5, "unpriced_calls": 0, "reported_cost_usd": 2.5,
                                "wall_seconds": 600, "ending": "stands: the stretch that ended the game was audited"}
    assert told["audits"] == {"audits": 2, "findings_held_against_play": 1}                 # a deferred audit is no audit, and a note is held against nobody
    text = render(told)
    assert "6 table turns; 10 min on the clock; 20 model calls, 201 s of model time, $2.50 estimated at list prices (subscription usage, not a charge), over 2 runs; " \
           "2 audit(s), 1 finding(s) held against play (notes aside)." in text
    assert "The driver recorded of the ending: stands: the stretch that ended the game was audited." in text
    json.dumps(told)                                                                         # the same facts, as JSON


def test_a_game_that_was_stopped_says_who_stands_where(games, capsys):
    told = recap(games["stopped"])
    assert (told["winner"], told["over"], [out["name"] for out in told["eliminations"]]) == (None, False, ["Cat"])
    assert told["recorded"]["model_calls"] == 10 and "wall_seconds" not in told["recorded"]   # usage.json alone: no clock was recorded
    text = render(told)
    assert "Not finished: it stands in round 3, table turn 6, Ann's turn, main1, with 2 of 3 players alive." in text
    assert "  Ann                        9 life   9 in hand   0 permanent(s)" in text and "  Cat  " not in text
    assert "6 table turns; 10 model calls, 100 s of model time, $1.25 estimated" in text and "0 audit(s), 0 finding(s)" in text
    assert main(["recap", str(games["stopped"])]) == 0 and capsys.readouterr().out.strip() == text
    assert main(["recap", str(games["stopped"]), "--json"]) == 0 and json.loads(capsys.readouterr().out)["eliminations"][0]["name"] == "Cat"


def test_a_report_older_than_the_journal_is_said_to_be(games, tmp_path):
    """A game taken up again is being played past its last report: the clock is told with the turn it was read at, and
    what the report said of the stop is not repeated as if it were of the game as it stands."""
    events = [json.loads(line) for line in (games["stopped"] / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    config = json.loads((games["stopped"] / "config.json").read_text(encoding="utf-8"))
    path = tmp_path / "resumed"
    path.mkdir()
    for name, content in (("config.json", config), ("cards.json", {name: card.to_dict() for name, card in CARDS.items()}),
                          ("report.json", {"turns_played": 5, "wall_seconds": 120, "stopped": "the cap was reached", "usage": {"calls": 4, "seconds": 9, "estimated_cost_usd": None,
                                                                                                                               "reported_cost_usd": 0.5, "unpriced_calls": 2}})):
        (path / name).write_text(json.dumps(content), encoding="utf-8")
    (path / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    text = render(recap(path))
    assert "2 min on the clock; 4 model calls, 9 s of model time, USD estimate unavailable for 2 call(s); $0.50 reported for the remaining calls " \
           "(as recorded when it last stopped, at table turn 5)" in text
    assert "Why it stopped" not in text


def test_what_the_journal_does_not_name_is_given_in_the_logs_own_words():
    cause = {"kind": "unnamed", "by": "Ann", "tool": "finish_step", "text": "Ann has finished the discard step.", "key": "event 9"}
    assert told_cause(cause, "Ann") == "nothing the journal names (the log of Ann's `finish_step`: \"Ann has finished the discard step.\")"
    assert told_cause({"kind": "correction", "controller": "Ann", "text": "a point too many", "key": "event 3"}, "Ann") == \
        "a correction it made itself after an audit: \"a point too many\""
    assert told_cause({"kind": "activated", "source": "Mire", "controller": "Bob", "text": "", "key": "item 4"}, "Ann") == "Mire (Bob's activated ability)"
