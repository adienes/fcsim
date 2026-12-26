"""A game marked void, as a whole or from an event: the mark, and what every reader of a played game makes of it.

The game written here is shaped like the one that taught the lesson: a player is put to 0 life by play that stands;
then the auditor queues a trigger that had already been dealt with, and the trigger takes out the last opponent. The
journal replays, and says Bob won."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from journals import card, dealt_in_order, in_play, main_phase, play_until, write_game

from fcsim.agents import Reply
from fcsim.cli import main
from fcsim.play import void
from fcsim.play.aggregate import aggregate, render_against
from fcsim.play.aggregate import compare as compare_games
from fcsim.play.aggregate import render as render_report
from fcsim.play.cardlog import card_record
from fcsim.play.cardlog import render as render_cards
from fcsim.play.findings import became, findings, held_against_play
from fcsim.play.gamedir import GameDirectory
from fcsim.play.narrative import summarize
from fcsim.play.pilotlog import pilot_record, render_pilot
from fcsim.play.recap import recap
from fcsim.play.recap import render as render_recap
from fcsim.play.rubric import measure
from fcsim.play.rubric import render as render_rubric
from fcsim.play.status import render as render_status
from fcsim.play.status import status
from fcsim.table import ScriptedRunner, Table
from fcsim.workshop.review import game_facts, game_material, played_in

ANN, BOB, CAT = 0, 1, 2
CARDS = {made.name: made for made in (card("Hill Giant", "Creature — Giant", "{R}", power="3"), card("Ann's Champion", "Legendary Creature — Human", "{R}", power="4"),
                                      card("Shock", "Instant", "{R}"), card("Mountain", "Basic Land — Mountain"))}
WRONG = "The copy was never put on the stack: each opponent loses 40 life."
BECAUSE = "the auditor queued a trigger that had already resolved"


def _shock(table: Table, runner: ScriptedRunner, at: int, life: int) -> None:
    runner.step(BOB, "cast", {"card": "@Shock", "targets": [{"seat": at}]})
    play_until(table, runner, lambda holder, kind: (holder, kind) == (BOB, "resolution"))
    runner.step(BOB, "resolve", {"mutations": [{"op": "life", "seat": at, "delta": -life}]})
    runner.step(BOB, "finish_resolution")


@pytest.fixture(scope="module")
def played(tmp_path_factory) -> dict:
    """Ann casts a creature and attacks Cat with it on her second turn. On his second turn Bob Shocks Cat to 0, and the
    table says she has lost. At the checkpoint the auditor queues the trigger that never was (`cut`, the event the
    game is void from): Cat is removed as the checkpoint is released, Bob scripts the trigger for 40 from each opponent,
    Ann goes out, and the journal ends with Bob the winner. Bob's notes are written before the trigger and after it."""
    seats = [{"name": "Ann", "commanders": ["Ann's Champion"], "library": ["Hill Giant"] * 40},
             {"name": "Bob", "commanders": [], "library": ["Shock"] * 40}, {"name": "Cat", "commanders": [], "library": ["Mountain"] * 40}]
    table = dealt_in_order(seats, CARDS, first=ANN, gated="turn")
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB, CAT):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    runner.step(ANN, "cast", {"card": "@Hill Giant", "resolves": "auto_permanent"})
    main_phase(table, runner, 4)
    play_until(table, runner, lambda holder, kind: kind == "declare_attackers")
    runner.step(ANN, "declare_attackers", {"attacks": [{"attacker": in_play(table, ANN, "Hill Giant"), "target": {"seat": CAT}}]})
    main_phase(table, runner, 5)
    _shock(table, runner, CAT, 37)
    runner.step(BOB, "write_notes", {"text": "Cat is at 0. Ann next."})
    assert table.pending_losses() == [(CAT, "0 life, rule 704.5a")]
    table.checkpoint()
    cut = len(table.events)
    table.queue_trigger(BOB, WRONG)
    table.release()
    assert table.game.seats[CAT].status == "eliminated"
    wake = len(table.events)
    runner.step(BOB, "add_trigger", {"script": [{"op": "life", "who": "each_opponent", "delta": -40}]})
    play_until(table, runner, lambda holder, kind: not table.game.stack)
    runner.step(BOB, "write_notes", {"text": "The auditor's trigger killed Ann. I won."})
    table.checkpoint()
    table.release()
    assert table.game.control.kind == "over" and table.game.winner == BOB

    usage = {"calls": 10, "seconds": 100.4, "estimated_cost_usd": 1.25, "reported_cost_usd": 1.25, "unpriced_calls": 0}
    audits = "".join(json.dumps(row) + "\n" for row in (
        {"turn": 4, "events": [1, 9], "verdict": "findings", "findings": [{"kind": "misresolved", "seat": ANN, "summary": "A point of damage too many."}]},
        {"turn": 5, "events": [9, cut - 1], "verdict": "findings", "findings": [{"kind": "trigger", "seat": BOB, "event": cut - 3, "summary": WRONG}]},
        {"turn": 5, "events": [cut, len(table.events)], "verdict": "ok", "findings": [{"kind": "illegal", "seat": BOB, "summary": "Found after the game was void."}]}))
    wakes = "".join(json.dumps(row) + "\n" for row in (
        {"seat": BOB, "turn": 5, "kind": "priority", "summary": "I Shocked Cat to 0.", "events": [cut - 8, cut - 1], "tool_calls": 2, "tool_errors": [], "seconds": 5.0, "calls": []},
        {"seat": BOB, "turn": 5, "kind": "triggers", "summary": "I put the auditor's trigger on the stack and won.", "events": [wake, len(table.events)], "tool_calls": 1,
         "tool_errors": [], "seconds": 5.0, "calls": []}))
    root = tmp_path_factory.mktemp("games")
    path = write_game(root, "2026-01-01_000000_pod-ann-bob-cat_0009", table, CARDS, audits_jsonl=audits, state_json=table.game.to_dict(), usage_json=usage, **{
        "transcript-seat-1_jsonl": wakes, "notes-seat-1_md": "The auditor's trigger killed Ann. I won.",
        "report_json": {"turns_played": 5, "wall_seconds": 600, "usage": usage, "stopped": None, "ending": "stands: everything had been audited"}})
    return {"path": path, "cut": cut, "events": len(table.events)}


@pytest.fixture
def game(played, tmp_path) -> Path:
    """A copy of the game, to mark."""
    return Path(shutil.copytree(played["path"], tmp_path / played["path"].name))


def test_unmarked_the_journal_is_believed_to_its_end(played):
    told = recap(played["path"])
    assert told["winner"] == "Bob" and told["void"] is None and [out["name"] for out in told["eliminations"]] == ["Cat", "Ann"]
    assert measure(played["path"])["winner"] == "Bob" and "VOID" not in render_recap(told)
    assert aggregate([played["path"]])["decks"]["Bob"]["wins"] == 1


def test_the_mark_says_who_when_from_where_and_why_and_is_lifted_the_same_way(played, game, capsys):
    cut = played["cut"]
    assert main(["game", "void", str(game)]) == 0 and "carries no mark" in capsys.readouterr().out
    assert main(["game", "void", str(game), "--from", str(cut), "--because", BECAUSE, "--by", "andy"]) == 0
    out = capsys.readouterr().out
    assert f"VOID from event {cut} (round 2, table turn 5): {BECAUSE} (marked by andy, " in out
    assert f"The event it is void from: `{cut}` turn 5 main1, queue_trigger: A trigger is waiting for Bob: {WRONG}" in out
    mark = json.loads((game / "void.json").read_text(encoding="utf-8"))
    assert {key: mark[key] for key in ("from", "turn", "round", "step", "because", "by")} == {"from": cut, "turn": 5, "round": 2, "step": "main1", "because": BECAUSE, "by": "andy"}
    assert mark["at"][:2] == "20" and void.read(game) == mark
    assert main(["game", "void", str(game)]) == 0 and f"VOID from event {cut}" in capsys.readouterr().out          # shown
    assert main(["game", "void", str(game), "--lift"]) == 0 and "read whole again" in capsys.readouterr().out
    assert void.read(game) is None and recap(game)["winner"] == "Bob"
    assert main(["game", "void", str(game), "--lift"]) == 0 and "carries no mark" in capsys.readouterr().out


def test_a_mark_is_refused_without_a_reason_or_for_an_event_that_is_not_there_or_does_not_stand(game, played, capsys):
    assert main(["game", "void", str(game), "--from", "12"]) == 2 and "--because" in capsys.readouterr().err
    for event in (0, played["events"], -3):
        with pytest.raises(ValueError, match="has events 0 to"):
            void.mark(game, because="x", from_event=event)
    with pytest.raises(ValueError, match="for a reason"):
        void.mark(game, because="  ")
    # A line of play a rewind took back happened to nobody already: the event named has to stand.
    table = void.Believed.open(game).replay()
    taken_back = len(table.events) - 1
    table.rewind(taken_back - 2, "played again")
    (game / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in table.events), encoding="utf-8")
    with pytest.raises(ValueError, match="taken back by a rewind"):
        void.mark(game, because="x", from_event=taken_back)
    assert void.read(game) is None


def test_void_from_an_event_the_game_stopped_there_for_every_reader(played, game):
    cut = played["cut"]
    void.mark(game, because=BECAUSE, from_event=cut, by="andy")
    mark = f"VOID from event {cut} (round 2, table turn 5): {BECAUSE} (marked by andy, "
    # The recap: nobody won; Cat, whom the table said had lost before the event, is out, and Ann is not.
    told = recap(game)
    assert (told["winner"], told["over"], [out["name"] for out in told["eliminations"]]) == (None, False, ["Cat"])
    cat, = told["eliminations"]
    assert cat["reason"] == "0 life, rule 704.5a" and cat["not_yet_removed"] and cat["last"]["cause"]["source"] == "Shock"
    assert [(s["name"], s["status"], s["life"]) for s in told["standings"]] == [("Ann", "alive", 40), ("Bob", "alive", 40), ("Cat", "lost", 0)]
    assert all(row["life"] != 40 for row in told["swings"]["life_lost"])                       # the 40 the trigger took happened to nobody
    text = render_recap(told)
    assert mark in text and "Bob won" not in text
    assert "As far as it is believed, not finished: it stands in round 2, table turn 5, Bob's turn, main1, with 2 of 3 players alive." in text
    assert f"The journal goes on for {played['events'] - cut} more event(s), to a win by Bob: none of that is believed." in text
    assert "Cat, round 2, table turn 5, Bob's turn: 0 life, rule 704.5a (the table had still to remove the player where this reading of the journal ends)." in text
    # What the run cost was spent, and is said to be the whole run's; what the driver said of the ending is of a part that is not believed.
    assert "10 min on the clock; 10 model calls, 100 s of model time" in " ".join(text.split()) and "(the whole run, the part that is void included)" in text
    assert "The driver recorded of the ending" not in text
    # The finding that was put to Bob at the event is no finding; the audit of what came after is no audit.
    assert told["audits"] == {"audits": 2, "findings_held_against_play": 1, "findings_that_did_not_stand": 1}
    assert "2 audit(s), 1 finding(s) held against play (notes aside), and 1 more that did not stand." in text

    scored = measure(game)
    assert (scored["winner"], scored["over"], scored["rounds"]) == (None, False, 2)
    assert [(s["name"], s["status"], s["left_in_round"]) for s in scored["seats"]] == [("Ann", "alive", None), ("Bob", "alive", None), ("Cat", "eliminated", 2)]
    assert {s["measure"]: s["verdict"] for s in scored["scores"]}["length"] == "unfinished" and "ending" not in {s["measure"] for s in scored["scores"]}
    assert render_rubric(scored).startswith(mark) and ", unfinished" in render_rubric(scored)

    piloted = pilot_record(game)
    bob = piloted["seats"][BOB]
    assert bob["turns"][-1]["cut_short"] == f"the game is void from event {cut}, in this turn" and bob["turns"][-1]["cast"] == ["Shock"]
    assert piloted["seats"][CAT]["left"] == {"turn": 5, "round": 2, "on_the_turn_of": "Bob"} and piloted["seats"][ANN]["left"] is None
    assert render_pilot(piloted, BOB).startswith(mark)
    assert card_record(game)["void"]["from"] == cut and render_cards(card_record(game), BOB).startswith(mark)

    seen = status(game)
    assert seen["events"] == cut and seen["run"] == {"events": played["events"], "table_turn": 5} and seen["winner"] is None
    assert [(s["name"], s["status"]) for s in seen["standings"]] == [("Ann", "alive"), ("Bob", "alive"), ("Cat", "lost (0 life, rule 704.5a)")]
    assert seen["time"]["wakes"] == 2                                                          # both wakes were paid for
    shown = render_status(seen)
    assert mark in shown and "winner" not in shown and f"the journal runs on to event {played['events'] - 1}, table turn 5" in shown
    assert "FINDINGS THAT DID NOT STAND" in shown and f"NOT BELIEVED: it was put to its player at event {cut}, in the part of the game that is void" in shown


def test_a_rewind_that_takes_back_the_event_a_game_is_void_from_puts_the_mark_out_of_force(played, game, capsys):
    """The other remedy for a wrong ruling is the journal's own: take the game back to before it and play on. The line
    that was taken back is then counted by nobody, as after any rewind, and the game as it was played on is believed."""
    cut = played["cut"]
    void.mark(game, because=BECAUSE, from_event=cut, by="andy")
    assert recap(game)["winner"] is None
    table = void.Believed.open(game).replay()                 # the game as far as it is believed: just before the trigger was queued
    assert len(table.events) == cut
    whole = GameDirectory.open(game).events()
    table = Table.replay(table.config, whole, card_lookup=table.card_lookup)
    table.rewind(cut - 1, "the trigger had resolved already: played on from before it was queued")
    table.release()                                           # the checkpoint the rewind went back to: Cat, at 0 life, is removed, and Bob has only Ann left
    (game / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in table.events), encoding="utf-8")
    assert void.written(game)["from"] == cut and void.read(game) is None
    told = recap(game)
    assert told["void"] is None and "VOID" not in render_recap(told) and [out["name"] for out in told["eliminations"]] == ["Cat"] and told["standings"][ANN]["life"] == 40
    assert main(["game", "void", str(game)]) == 0
    assert f"carries a mark that is no longer in force: it is void from event {cut}, which a rewind has since taken back" in capsys.readouterr().out
    assert main(["game", "void", str(game), "--lift"]) == 0 and void.written(game) is None


def test_void_from_an_event_it_is_added_up_as_the_game_that_stopped_and_said_to_be(played, game):
    void.mark(game, because=BECAUSE, from_event=played["cut"], by="andy")
    report = aggregate([game])
    assert report["games"][0]["winner"] is None and report["games"][0]["void"]["from"] == played["cut"] and report["void"] == []
    assert report["decks"]["Bob"]["wins"] == 0 and report["decks"]["Cat"]["left_in_rounds"] == [2] and report["decks"]["Ann"]["left_in_rounds"] == []
    assert report["games"][0]["pace"]["findings"] == 1
    text = render_report(report)
    assert f"unfinished  VOID from event {played['cut']} (round 2, table turn 5): counted as the game that stopped there" in text
    assert f"0009 (2 rounds, unfinished, VOID from event {played['cut']} (round 2, table turn 5))" in render_against(compare_games([game], [played["path"]]))


def test_void_as_a_whole_it_is_shown_under_the_mark_and_is_in_no_total(played, game, capsys):
    assert main(["game", "void", str(game), "--because", "the wrong decks were dealt", "--by", "andy"]) == 0
    mark = "VOID  Nothing of this game is to be believed: the wrong decks were dealt (marked by andy, "
    assert mark in capsys.readouterr().out
    for shown in (render_recap(recap(game)), render_rubric(measure(game)), render_pilot(pilot_record(game), BOB), render_status(status(game))):
        assert mark in shown
    assert recap(game)["winner"] == "Bob"                                                       # shown as its journal has it
    report = aggregate([game, played["path"]])
    assert [g["directory"] for g in report["games"]] == [played["path"].name] and report["decks"]["Bob"] | {"games": 1, "wins": 1} == report["decks"]["Bob"]
    assert [g["directory"] for g in report["void"]] == [game.name]
    assert "0009  VOID and is in none of the numbers below: the wrong decks were dealt (marked by andy, " in render_report(report)
    both = render_against(compare_games([played["path"]], [game]))
    assert "B: 0 game(s), 0 seat-game(s): " in both and "0009  VOID and is in none of the numbers below: the wrong decks were dealt" in both
    # A study is given none of it, and says which game it left out; with nothing left there is nothing to study.
    said = []
    assert played_in(Path("nowhere.txt"), [game, played["path"]], {"Ann's Champion"}, echo=said.append) == [(played["path"], ANN)]
    assert said == [f"left out, void: {game.name}: the wrong decks were dealt"]
    with pytest.raises(ValueError, match="Every game given is marked void"):
        played_in(Path("nowhere.txt"), [game], {"Ann's Champion"}, echo=said.append)


def test_what_a_study_is_given_of_a_game_void_from_an_event_stops_there_and_says_so(played, game):
    cut = played["cut"]
    (game / "narrative.md").write_text("# A game\n\n## Appendix: the round accounts this was written from\n\n### Round 1\n\nAnn cast a Giant.\n\n### Round 2\n\nBob won with a trigger.\n",
                                       encoding="utf-8")
    whole = game_material(game, BOB)
    assert "Round 2: Bob won with a trigger." in whole and "I put the auditor's trigger on the stack and won." in whole and "The auditor's trigger killed Ann. I won." in whole
    assert f"- turn 5, trigger: {WRONG}\n" in whole + "\n" and "VOID" not in whole
    void.mark(game, because=BECAUSE, from_event=cut, by="andy")
    header = game_facts(game, BOB)[0]
    assert f"VOID from event {cut} (round 2, table turn 5): {BECAUSE}" in header and "It has no winner: conclude nothing from how its journal went on." in header
    given = game_material(game, BOB)
    # The account of the round the event falls in tells what is not believed: that round is given from the log, up to the event.
    assert "Round 1: Ann cast a Giant." in given and "Bob won with a trigger" not in given and "[turn 5 main1] Bob casts Shock" in given and "is out of the game" not in given
    assert "I Shocked Cat to 0." in given and "I put the auditor's trigger on the stack and won." not in given
    assert "THE PILOT'S NOTES AT THE END\nCat is at 0. Ann next." in given and "I won" not in given
    assert f"- turn 5, trigger: {WRONG} [NOT BELIEVED: it was put to its player at event {cut}, in the part of the game that is void]" in given
    assert "Found after the game was void" not in given and "RUBRIC  2 rounds, unfinished" in given


def test_the_story_of_a_game_void_from_an_event_is_told_as_far_as_it_is_believed(played, game):
    void.mark(game, because=BECAUSE, from_event=played["cut"], by="andy")
    asked = []

    class Writer:
        def ask(self, system, prompt, **_):
            asked.append(prompt)
            return Reply(data=None, text="An account.")
    summarize(game, Writer(), None, style="recap", echo=lambda *_: None)
    rounds, story = asked[:-1], asked[-1]
    assert len(rounds) == 2 and "I Shocked Cat to 0." in rounds[1] and "won" not in rounds[1] and "is out of the game" not in "".join(rounds)
    assert f"[NOT BELIEVED: it was put to its player at event {played['cut']}" in rounds[1]
    assert "The game was stopped before anyone won." in story and f"VOID from event {played['cut']}" in story and "Bob won" not in story


def test_a_finding_is_told_with_what_became_of_it(tmp_path):
    """Overruled by the judge, taken back on a dispute, held to by the auditor that made it, or simply applied: read from
    audits.jsonl and the journal. Only the last two were held against play, and the third on one auditor's word."""
    def event(n: int, tool: str, said: str, **args) -> dict:
        return {"n": n, "seat": None, "tool": tool, "args": args, "turn": 1, "step": "main1", "round": 1, "public": [said], "private": {}, "lints": []}
    events = [event(0, "setup", ""), event(1, "open_correction", "The auditor asks Ann to correct the table: Ann declared no blocks. Basis: 509.1."),
              event(2, "rule", "The judge overrules the auditor."), event(3, "queue_trigger", "A trigger is waiting for Bob: Bob declined the drain."),
              event(4, "add_trigger", "Bob puts a trigger on the stack (a triggered ability): Bob declined the drain."),
              event(5, "open_correction", "The auditor asks Cat to correct the table: Cat drew a card too many."),
              event(6, "dispute", "Ann disputes event 5.", event=5), event(7, "open_correction", "The auditor asks Ann to correct the table: Ann's Treasure was not sacrificed.")]
    audits = [{"turn": 1, "events": [1, 8], "disputes": [{"event": 4, "upheld": False, "answer": "It stands."}, {"event": 6, "upheld": True, "answer": "Ann is right."}], "findings": [
                  {"kind": "illegal", "seat": 0, "summary": "Ann declared no blocks."}, {"kind": "trigger", "seat": 1, "summary": "Bob declined the drain."},
                  {"kind": "misresolved", "seat": 2, "summary": "Cat drew a card too many."}, {"kind": "illegal", "seat": 0, "summary": "Ann's Treasure was not sacrificed."},
                  {"kind": "note", "seat": 0, "summary": "A note."}]},
              {"kind": "ruling", "turn": 1, "seat": 0, "finding": "Ann declared no blocks. Basis: 509.1.", "decision": "overrule", "explanation": "The blocks were declared."}]
    (tmp_path / "config.json").write_text(json.dumps({"table": {"seats": [{"name": name} for name in ("Ann", "Bob", "Cat")]}}), encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(row) + "\n" for row in events), encoding="utf-8")
    (tmp_path / "audits.jsonl").write_text("".join(json.dumps(row) + "\n" for row in audits), encoding="utf-8")
    blocks, drain, draw, treasure, note = findings(void.Believed.open(tmp_path))
    assert [f["applied"] for f in (blocks, drain, draw, treasure, note)] == [1, 3, 5, 7, None]
    assert [f["stands"] for f in (blocks, drain, draw, treasure, note)] == [False, True, False, True, False]
    assert became(blocks) == "CONTESTED, AND THE JUDGE OVERRULED IT: it is evidence of nothing (\"The blocks were declared.\")"
    assert became(drain) == "disputed at event 4; the auditor that made the finding answered that it stands, and no judge ruled on it"
    assert became(draw) == "DISPUTED at event 6, AND THE AUDITOR TOOK IT BACK: it is evidence of nothing"
    assert became(treasure) == "" and became(note) == ""
    seen = status(tmp_path)
    assert [f["summary"] for f in seen["findings"]] == ["Bob declined the drain.", "Ann's Treasure was not sacrificed."] == [f["summary"] for f in held_against_play([blocks, drain, draw, treasure, note])]
    assert [f["summary"] for f in seen["findings_undone"]] == ["Ann declared no blocks.", "Cat drew a card too many."]
    assert "FINDINGS THAT DID NOT STAND, and are counted nowhere" in render_status(seen)


def test_an_audit_of_play_a_rewind_took_back_has_no_findings(tmp_path):
    """A game taken up again from before a wrong ruling (`pod --resume GAME --rewind-to EVENT`) keeps the abandoned line in
    its journal, and its audits in audits.jsonl: a finding about play that happened to nobody is held against nobody. The
    mark the game was resumed past is out of force by the same reading of the journal (`void.read`)."""
    def event(n: int, tool: str, **args) -> dict:
        return {"n": n, "seat": None, "tool": tool, "args": args, "turn": 1, "step": "main1", "round": 1, "public": ["x"], "private": {}, "lints": []}
    events = [event(0, "setup"), *(event(n, "release") for n in range(1, 7)), event(7, "rewind", to=3, because="taken up again from here"), event(8, "release")]
    audits = [{"turn": 1, "events": [1, 4], "findings": [{"kind": "illegal", "seat": 0, "summary": "Of play that stands."}]},
              {"turn": 1, "events": [3, 6], "findings": [{"kind": "illegal", "seat": 0, "summary": "Of a stretch the rewind cut into."}]},
              {"turn": 1, "events": [4, 7], "findings": [{"kind": "illegal", "seat": 0, "summary": "Of play that was taken back."}]},
              {"turn": 1, "events": [8, 9], "findings": [{"kind": "illegal", "seat": 0, "summary": "Of the line played since."}]}]
    (tmp_path / "config.json").write_text(json.dumps({"table": {"seats": [{"name": name} for name in ("Ann", "Bob")]}}), encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(row) + "\n" for row in events), encoding="utf-8")
    (tmp_path / "audits.jsonl").write_text("".join(json.dumps(row) + "\n" for row in audits), encoding="utf-8")
    (tmp_path / "void.json").write_text(json.dumps({"from": 5, "turn": 1, "because": "a wrong ruling", "by": "andy", "at": "2026-11-10 12:00"}), encoding="utf-8")
    assert void.read(tmp_path) is None and void.written(tmp_path)["from"] == 5                    # the rewind took event 5 back: the mark lies there, and is in force no longer
    assert [f["summary"] for f in findings(void.Believed.open(tmp_path))] == ["Of play that stands.", "Of the line played since."]
