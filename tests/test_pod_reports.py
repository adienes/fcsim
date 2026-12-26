"""What is read from a pod game once it has been played: where it stands, its story, its scores, how each seat was piloted, and what
the workshop makes of it. The games are played by scripted seats (tests/test_pod.py); nothing here asks a model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import Budget, FakeRunner, Reply, Roles
from fcsim.play import play_pod
from test_hooks import anyone_could_act, wherever_bound  # noqa: F401 - `anyone_could_act` is a fixture
from test_pod import OK, ScriptedSeat, combat_game, decks  # noqa: F401 - `combat_game` is a fixture


def test_status_reads_a_game_directory_while_it_is_being_written(database, tmp_path, anyone_could_act):  # noqa: F811
    from fcsim.cli import main
    from fcsim.play.status import render, status
    budget = Budget(max_calls=300)
    wrong = {"kind": "illegal", "seat": 0, "summary": "Talrand paid no life", "basis": "test", "fix": "set life to 39", "confidence": "high"}
    seats = [ScriptedSeat(budget, cast_commander=True, fidgets=True), ScriptedSeat(budget, fidgets=True), ScriptedSeat(budget)]
    report = play_pod(decks(tmp_path), Roles(seats, FakeRunner([{"verdict": "findings", "findings": [wrong], "hooks": []}] + [OK] * 80, budget)), database,
                      cycles=5, seed=4, out_root=tmp_path / "games", echo=lambda *_: None)
    seen = status(report["directory"])
    assert seen["seats"] == ["Talrand", "Pir", "Thrasios"] and seen["standings"][0]["life"] == 39 and seen["winner"] is None
    time = seen["time"]
    assert time["wakes"] == len(report["wakes"]) and time["audits"] == len(report["audits"]) and time["triage_questions"] == 2
    assert time["calls_by_tool"]["play_land"] == 15 and time["wakes_the_driver_finished"] == 0
    assert [(f["turn"], f["kind"], f["seat"], f["summary"]) for f in seen["findings"]] == [(1, "illegal", 0, "Talrand paid no life")]   # whatever else a row comes to say
    assert sum(row["wakes"] for row in seen["by_turn"].values()) == time["wakes"]
    text = render(seen)
    assert "BY TABLE TURN" in text and "respond-or-pass questions (0 said respond)" in text and "Talrand" in text
    assert main(["status", report["directory"]]) == 0 and main(["status", str(tmp_path)]) == 2


def test_summarize_condenses_each_round_once_and_writes_the_story(database, tmp_path):
    from fcsim.play.narrative import summarize

    class Writer:
        """Stands in for the model: answers with text and records what it was asked."""
        model, backend = "scripted", "fake"

        def __init__(self):
            self.asked, self.budget = [], Budget(max_calls=50)

        def ask(self, system, prompt, **_):
            self.budget.begin()
            self.asked.append((system, prompt))
            return Reply(data=None, text=f"An account ({len(self.asked)}).", cost_usd=0.01, seconds=0.1, model=self.model)

    budget = Budget(max_calls=300)
    game = play_pod(decks(tmp_path), Roles([ScriptedSeat(budget) for _ in range(3)], FakeRunner([OK] * 60, budget)), database,
                    cycles=2, seed=4, out_root=tmp_path / "games", echo=lambda *_: None)
    writer = Writer()
    result = summarize(game["directory"], writer, database, style="recap", echo=lambda *_: None)
    directory = Path(game["directory"])
    written = (directory / "narrative.md").read_text()
    assert result["rounds"] == 2 and written.startswith("An account (3).\n\n## Appendix")           # two rounds, then the story
    from fcsim.play.rubric import measure
    assert game["rounds"] == 2 and measure(directory)["rounds"] == 2   # the turn the cap stopped as it began is no round taken
    assert "### Round 1\n\nAn account (1).\n\n### Round 2\n\nAn account (2).\n" in written and not (directory / "narrative").exists()
    first = writer.asked[0][1]
    assert first.startswith("ROUND 1 (table turns 1 to 3)") and "Pir plays Forest" in first and "[private to Pir: Drew" in first
    assert "passes priority" not in first and "THE PLAYERS' OWN ACCOUNTS" in first and "- Pir (turn 1, priority): Played a land" in first
    story_system, story_prompt = writer.asked[-1]
    assert "A clear recap" in story_system and "4 to 10 rounds" in story_system
    assert "THE POD" in story_prompt and "- Talrand: alive, 40 life; commander: Talrand, Sky Summoner" in story_prompt and "ROUND 2\nAn account (2)." in story_prompt
    assert "MEASURED FROM THE LOG" in story_prompt and "unfinished    length" in story_prompt       # the judgement starts from numbers
    again = Writer()
    summarize(game["directory"], again, database, style="analysis", echo=lambda *_: None)
    assert len(again.asked) == 2          # round 1 is reused; the last round of an unfinished game and the story are rewritten
    with pytest.raises(ValueError, match="style"):
        summarize(game["directory"], again, database, style="epic")


def test_a_game_is_scored_against_the_rubric_from_its_log(combat_game, database, capsys):  # noqa: F811
    from fcsim.cli import main
    from fcsim.play.rubric import measure

    report = combat_game[0]
    directory = Path(report["directory"])
    scored = measure(directory)
    assert scored == report["rubric"] == json.loads((directory / "rubric.json").read_text())
    # A replay is handed what the table was told when the game was played, from the copy pinned in its directory:
    # triggers are queued by card type, so without it a rebuilt game can leave the path its journal records.
    from fcsim.play import pod
    from fcsim.play.gamedir import GameDirectory
    pinned = GameDirectory.open(directory).card_lookup()
    assert pinned("Talrand, Sky Summoner") == pod.table_lookup(database)("Talrand, Sky Summoner") and pinned("A card nobody played") is None
    talrand, pir, thrasios = scored["seats"]
    # Both attacks were dealt by the table itself, from the auditor's 4/4 stamp: every combat, not only the game's first.
    assert (talrand["attackers"], talrand["damage_to_players"], talrand["spells"], talrand["idle_turns"]) == (2, 8, 1, 1)
    assert pir["attacked_by_others"] == 2 and pir["blockers"] == 0 and thrasios["spells"] == 0
    assert (thrasios["turns"], thrasios["turns_from_third"], thrasios["idle_turns"]) == (6, 4, 4)   # lands and passes, all game
    verdicts = {s["measure"]: s["verdict"] for s in scored["scores"]}
    assert verdicts["length"] == "unfinished" and verdicts["participation"] == "bad" and verdicts["interaction"] == "bad"
    assert verdicts["threat rotation"] == "mixed" and "ending" not in verdicts                    # only Pir was ever leaned on
    assert "Thrasios" in next(s["finding"] for s in scored["scores"] if s["measure"] == "spotlight")
    assert "## Against the rubric" in (directory / "report.md").read_text()
    # Audited a turn at a time, the table stops only between turns: one release a turn, not one every time the pen moved.
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    releases = [e for e in events if e["tool"] == "release"]
    assert len(releases) == len({e["turn"] for e in releases}) and len(releases) >= report["turns_played"] - 1
    assert json.loads((directory / "config.json").read_text())["table"]["gated"] == "turn"
    assert main(["rubric", str(directory)]) == 0
    assert "Thrasios did nothing on 4 of 4 turns" in capsys.readouterr().out


def test_a_deck_is_reviewed_over_its_games_and_only_sound_swaps_are_offered(combat_game, database, tmp_path, capsys):  # noqa: F811
    from fcsim.cli import main
    from fcsim.play.cardlog import card_record
    from fcsim.workshop.review import apply, review

    report = combat_game[0]
    record = card_record(report["directory"])
    talrand = record["seats"][0]["cards"]
    assert [r["name"] for r in talrand if r["seen_round"] == 0] == ["Island"] * 7 and record["rounds"] == report["rounds"]
    commander = next(r for r in talrand if r["commander"])
    assert (commander["played_round"], commander["times_cast"], commander["ended_in"], commander["seen_round"]) == (4, 1, "battlefield", None)
    assert sum(1 for r in talrand if r["played_as"] == "land or put into play") == 6 and max(r["rounds_in_hand"] for r in talrand) >= 4

    deck = tmp_path / "talrand.txt"
    deck.write_text("98 Island\n1 Opt\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    proposed = [{"cut": "Island", "add": "counterspell", "reason": "No interaction.", "evidence": "Rounds 1 to 6: nothing but lands.", "expected_effect": "More interaction."},
                {"cut": "Island", "add": "Cultivate", "reason": "Ramp.", "evidence": "-", "expected_effect": "-"},
                {"cut": "Island", "add": "Black Lotus", "reason": "Speed.", "evidence": "-", "expected_effect": "-"},
                {"cut": "Talrand, Sky Summoner", "add": "Rhystic Study", "reason": "-", "evidence": "-", "expected_effect": "-"},
                {"cut": "Island", "add": "Opt", "reason": "-", "evidence": "-", "expected_effect": "-"},
                {"cut": "Island", "add": "Conterspell of Doom", "reason": "-", "evidence": "-", "expected_effect": "-"},
                {"cut": "Island", "add": "Time Warp", "reason": "One too many.", "evidence": "-", "expected_effect": "-"}]
    draft = {"review": "## What happened\nStuck on two lands all game.", "causes": {"deck": "All lands.", "pilot": "Fine.", "pod": "Quiet.", "variance": "None."},
             "lessons": ["Cast the commander sooner."], "swaps": proposed}
    wrong = {"claim": "Stuck on two lands all game.", "record": "The turn-by-turn lines show a land played on every turn."}
    reviewer = FakeRunner([draft, {"problems": [wrong]}, {**draft, "review": "## What happened\nLands, one a turn."}])
    result = review(deck, [report["directory"]], reviewer, database, swaps=6, echo=lambda *_: None)
    # The draft is checked against the record by a second pass, and written again when a claim does not hold.
    assert result["corrected"] == [wrong] and [a["schema"]["required"][0] for a in reviewer.asked] == ["review", "problems", "review"]
    assert "THE REVIEW TO CHECK" in reviewer.asked[1]["prompt"] and "Stuck on two lands" in reviewer.asked[1]["prompt"]
    assert "A FACT-CHECK OF THAT DRAFT FOUND\n- You wrote: Stuck on two lands all game." in reviewer.asked[2]["prompt"]
    assert [(s["cut"], s["add"]) for s in result["swaps"]] == [("Island", "Counterspell")]          # the Oracle name; the seventh was over the limit
    assert len(result["refused"]) == 5 and "outside the commander's color identity" in result["refused"][0]
    assert "not legal in Commander" in result["refused"][1] and "it is the commander" in result["refused"][2]
    assert "already in the list" in result["refused"][3] and "no card named" in result["refused"][4]
    asked = reviewer.asked[0]
    assert "not the strongest deck" in asked["system"] and "6 at most" in asked["system"]
    assert "round 4 (table turn 12): 3 lands; played Island; cast Talrand, Sky Summoner; attacked with 0" in asked["prompt"]
    assert "instants with mana value 2 or less: 1 (Opt)" in asked["prompt"] and "100 cards; 98 lands" in asked["prompt"]
    for heading in ("THE LIST", "THE LIST IN NUMBERS", "THIS SEAT TURN BY TURN", "MEASURED FROM THE LOG", "WHAT HAPPENED TO EACH CARD THE PILOT SAW", "THE GAME, ROUND BY ROUND",
                    "WHAT THE PILOT SAID IT WAS DOING", "RULES FINDINGS ABOUT THIS SEAT", "this deck sat at seat 0 as Talrand"):
        assert heading in asked["prompt"]
    written = Path(result["review"])
    assert written == tmp_path / "talrand.review.md" and "- [ ] cut **Island**, add **Counterspell**: No interaction." in written.read_text()
    assert "Lands, one a turn." in written.read_text() and "## Fact check" in written.read_text() and "- Draft: Stuck on two lands" in written.read_text()
    assert apply(deck, written, database)[1] == []                                                  # nothing is ticked yet
    written.write_text(written.read_text().replace("- [ ] cut **Island**", "- [x] cut **Island**"))
    assert main(["deck", "apply", str(deck), str(written), "-o", str(tmp_path / "next.txt")]) == 0
    assert (tmp_path / "next.txt").read_text() == "97 Island\n1 Counterspell\n1 Opt\n\n1 Talrand, Sky Summoner\n"
    assert deck.read_text().startswith("98 Island") and "cut Island, add Counterspell" in capsys.readouterr().out
    with pytest.raises(ValueError, match="did not play in"):
        other = tmp_path / "pirless.txt"
        other.write_text("99 Forest\n\n1 Wilson, Refined Grizzly\n", encoding="utf-8")
        review(other, [report["directory"]], reviewer, database, echo=lambda *_: None)
    sound = FakeRunner([draft, {"problems": []}])
    assert review(deck, [report["directory"]], sound, database, out=tmp_path / "second.md", echo=lambda *_: None)["corrected"] == []
    assert "found nothing to correct" in (tmp_path / "second.md").read_text() and len(sound.asked) == 2


def test_several_games_are_reported_side_by_side_with_their_sample_size(combat_game, capsys, tmp_path):  # noqa: F811
    from fcsim.cli import main
    from fcsim.play.aggregate import aggregate

    directory = combat_game[0]["directory"]
    report = aggregate([directory, directory])
    assert len(report["games"]) == 2 and report["verdicts"]["length"] == {"unfinished": 2} and report["verdicts"]["participation"] == {"bad": 2}
    talrand = report["decks"]["Talrand"]
    assert (talrand["games"], talrand["wins"], talrand["damage_to_players"], talrand["spells"]) == (2, 0, 16, 2)
    commander = report["cards"]["Talrand"]["Talrand, Sky Summoner"]
    assert (commander["seen"], commander["played"], commander["rounds_held"], commander["stuck_at_end"]) == (2, 2, 0, 0)   # whatever else a row comes to say
    assert main(["report", directory, "--deck", "thras"]) == 0
    out = capsys.readouterr().out
    assert "1 game(s). With so few" in out and "CARDS Thrasios saw" in out and "CARDS Talrand saw" not in out
    broken = aggregate([directory, str(tmp_path / "no-such-game")])   # one game that cannot be read does not cost the report of the others
    assert len(broken["games"]) == 1 and broken["unread"][0]["directory"] == "no-such-game"
    from fcsim.play.aggregate import render as render_report
    assert "COULD NOT BE READ and is in none of the numbers below" in render_report(broken)
    pace = report["games"][0]["pace"]   # in the models' own time, so games played side by side compare
    assert pace["table_turns"] >= 1 and pace["seconds_per_turn"] == round(pace["model_seconds"] / pace["table_turns"]) and "PACE" in out


def test_a_deck_project_teaches_its_pilot_what_earlier_games_learned(combat_game, database, tmp_path):  # noqa: F811
    from fcsim.cli import main
    from fcsim.workshop.learn import learn
    from fcsim.workshop.project import DeckProject, deck_argument

    source = tmp_path / "talrand.txt"
    source.write_text("99 Island\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    assert main(["deck", "init", str(source), "--name", "talrand drakes", "--root", str(tmp_path / "decks")]) == 0
    project = DeckProject(tmp_path / "decks" / "talrand-drakes")
    assert project.primer() == "" and project.deck_id == "talrand-drakes"
    assert deck_argument(project.path)[0] == project.list_path and deck_argument(project.path)[1].path == project.path and deck_argument(source) == (source, None)

    game = combat_game[0]["directory"]
    lesson = {"claim": "Cast Talrand, Sky Summoner as soon as you have four lands; attack from the turn after.", "kind": "commander_timing",
              "cards": ["Talrand, Sky Summoner"], "evidence": "Round 4: cast on four Islands; rounds 5 and 6: attacked Pir."}
    invented = {"claim": "Hold Counterspell for Pir's commander.", "kind": "interaction", "cards": ["Counterspell"], "evidence": "Round 3: Counterspell was cast."}
    teacher = FakeRunner([{"lessons": [lesson, invented]}, {"problems": [{"claim": "Hold Counterspell for Pir's commander.", "record": "No Counterspell is in the list."}]}])
    teacher.ask_text = None

    class Writes(FakeRunner):
        def ask(self, system, prompt, *, schema=None, **_):
            if schema is None:   # the primer is prose, not JSON
                self.asked.append({"system": system, "prompt": prompt, "schema": None})
                return Reply(data=None, text="## Gameplan\nCast Talrand on four lands and attack.", cost_usd=0.01, seconds=0.1, model="fake")
            return super().ask(system, prompt, schema=schema)
    teacher = Writes(teacher.answers)
    first = learn(project.path, [game], teacher, database, echo=lambda *_: None)
    assert (first["added"], first["validated"], first["dropped"]) == (1, 0, 1)                      # the invented lesson never reaches the file
    kept = project.lessons()
    assert [(k["id"], k["status"], k["games"], k["stale"]) for k in kept] == [("L001", "tentative", [Path(game).name], False)]
    assert "Cast Talrand on four lands" in project.primer() and "studied 1 game(s)" in (project.path / "CHANGELOG.md").read_text()
    assert "[tentative, 1 game(s), commander_timing]" in teacher.asked[-1]["prompt"]
    studied = teacher.asked[0]["prompt"]   # the learner starts from how the seat was piloted, which nobody has to guess at
    assert "HOW THIS SEAT WAS PILOTED, MEASURED" in studied and "opening hand kept after 0 mulligan(s):" in studied and "Start from HOW THIS SEAT WAS PILOTED" in teacher.asked[0]["system"]

    # the same games studied again are not a second witness; a different game is, and the lesson becomes validated
    again = Writes([{"lessons": [lesson]}, {"problems": []}])
    assert learn(project.path, [game], again, database, echo=lambda *_: None)["validated"] == 0
    # a count that is off by one does not undo a lesson the record bears out: it is put right, and only what falls is dropped
    counted = {"claim": "This list has about 98 Islands, so keep any hand.", "kind": "opening_hand", "cards": [], "evidence": "The list in numbers."}
    fixer = Writes([{"lessons": [counted, invented]}, {"problems": [
        {"lesson": 1, "claim": "about 98 Islands", "record": "THE LIST has 99 Islands.", "stands": True, "corrected": "This list has 99 Islands, so keep any hand."},
        {"lesson": 2, "claim": "Hold Counterspell", "record": "No Counterspell is in the list.", "stands": False}]}])
    fixed = learn(project.path, [game], fixer, database, echo=lambda *_: None)
    assert (fixed["added"], fixed["dropped"]) == (1, 1) and "lessons, numbered" in fixer.asked[1]["system"]
    assert [k["claim"] for k in project.lessons() if k["kind"] == "opening_hand"] == ["This list has 99 Islands, so keep any hand."]
    assert "Put right by the fact check: THE LIST has 99 Islands." in project.lessons()[-1]["evidence"][0]
    in_evidence = {"claim": "Cast Talrand before the second counter.", "kind": "sequencing", "cards": [], "evidence": "Round 3: it took 9 from three attackers."}
    checker = Writes([{"lessons": [in_evidence]}, {"problems": [
        {"lesson": 1, "claim": "took 9 from three attackers", "record": "It took 11.", "stands": True, "corrected": "Round 3: it took 11 from three attackers."}]}])
    learn(project.path, [game], checker, database, echo=lambda *_: None)
    assert any(k["claim"] == "Cast Talrand before the second counter." for k in project.lessons())      # the evidence was put right, not the advice
    assert not any(k["claim"].startswith("Round 3:") for k in project.lessons())

    class Rambles(Writes):   # a primer half again over its guide is asked for once more, with the count; one a third over is kept as it is
        def ask(self, system, prompt, *, schema=None, **_):
            if schema is None and "THE PRIMER YOU WROTE" not in prompt:
                self.asked.append({"system": system, "prompt": prompt, "schema": None})
                return Reply(data=None, text="## Gameplan\n" + "word " * 1000, cost_usd=0.01, seconds=0.1, model="fake")
            return super().ask(system, prompt, schema=schema)
    long = Rambles([{"lessons": [dict(lesson, claim="Hold Talrand until a counterspell is in hand.")]}, {"problems": []}])
    assert learn(project.path, [game], long, database, echo=lambda *_: None)["primer_words"] < 20 and "It is 1002 words against a guide of 600" in long.asked[-1]["prompt"]
    assert "Cast Talrand on four lands" in project.primer()

    # learned from another game it comes back in other words: whoever wrote it was shown the record and says which lesson it restates
    reworded = {"claim": "Get the commander down early, as soon as the fourth land is there.", "kind": "commander_timing", "cards": ["Talrand, Sky Summoner"],
                "evidence": "another game", "same_as": "L001"}
    assert "LESSONS ALREADY RECORDED" in again.asked[0]["prompt"] and "- L001 [tentative" in again.asked[0]["prompt"]
    assert project.record([reworded], games=["another-game"], database=database) == {"added": 0, "validated": 1, "total": 4}
    assert project.lessons()[0]["status"] == "validated" and project.lessons()[0]["games"] == [Path(game).name, "another-game"]

    # the next game's pilot is told where the game is asked to tell it, and the game keeps exactly what it was told
    budget = Budget(max_calls=60)
    seats = [ScriptedSeat(budget) for _ in range(3)]
    others = decks(tmp_path)[1:]
    report = play_pod([project.path, *others], Roles(seats, FakeRunner([OK] * 20, budget)), database, cycles=1, seed=4, out_root=tmp_path / "games", echo=lambda *_: None, deck_primers=True)
    directory = Path(report["directory"])
    assert (directory / "decks" / "seat-0.primer.md").read_text().startswith("## Gameplan") and not (directory / "decks" / "seat-1.primer.md").exists()
    config = json.loads((directory / "config.json").read_text())
    assert config["projects"][0]["deck_id"] == "talrand-drakes" and config["projects"][1] is None and len(config["projects"][0]["guidance_hash"]) == 16
    # a list revision keeps the identity and its lessons; a lesson about a card no longer in the list is flagged, not taught
    project.list_path.write_text("99 Island\n\n1 Shorikai, Genesis Engine\n", encoding="utf-8")
    project.record([], games=[], database=database)
    assert project.lessons()[0]["stale"] is True


def test_how_each_seat_was_piloted_is_measured_from_the_journal(combat_game):  # noqa: F811
    """A deck that loses has not shown it is weak. What its pilot kept, left unused and held back is in the journal."""
    from fcsim.play.pilotlog import pilot_record, render_pilot
    record = pilot_record(combat_game[0]["directory"])
    talrand, pir, thrasios = record["seats"]
    assert [s["name"] for s in record["seats"]] == ["Talrand", "Pir", "Thrasios"]
    assert talrand["kept"]["mulligans"] == 0 and len(talrand["kept"]["cards"]) == 7 and talrand["kept"]["lands"] == sum(1 for c in talrand["kept"]["cards"] if c in ("Island", "Forest"))
    cast = [name for turn in talrand["turns"] for name in turn["cast"]]
    assert "Talrand, Sky Summoner" in cast and sum(t["attacked_with"] for t in talrand["turns"]) >= 1          # it cast its commander and attacked with it
    assert all(t["played_land"] == (not t.get("skipped_land", False)) for t in talrand["turns"][:2]) and talrand["turns"][0]["lands"] == 0
    quiet = thrasios["totals"]                                                                                # the seat that only plays lands
    assert quiet["turns_with_attackers_and_no_attack"] == 0 and sum(t["attacked_with"] for t in thrasios["turns"]) == 0
    assert all("untapped_sources" in t for t in pir["turns"][:-1])                                            # every finished turn says what it left untapped
    swung = [t for t in talrand["turns"] if t["attacked_with"]]                                               # and what attacking cost: who stayed home, what came back
    assert swung and all(t["creatures_left_untapped"] == 0 and t["life_lost_before_next_turn"] >= 0 for t in swung if "creatures_left_untapped" in t)
    assert talrand["totals"]["turns_ended_with_creatures_but_none_untapped"] >= 1
    told = render_pilot(record, 0)
    assert "opening hand kept after 0 mulligan(s):" in told and "could attack with" in told and "in all:" in told
    # What each seat did to the game, from what the journal says happened: the turns it attacked of those it could, the spells
    # it cast, and the life its cards took off the others. The seat that only played lands did nothing, and is said to have.
    attacked = talrand["counted"]["attacked"]
    assert attacked["count"] == len(swung) and attacked["of"] >= attacked["count"] and talrand["totals"]["turns_it_attacked"] == attacked["count"]
    assert talrand["tempo"]["spells_cast"] == len(cast) and thrasios["tempo"] == {"spells_cast": 0, "life_taken_in_combat": 0, "life_taken_otherwise": 0}
    lost = 40 * 2 - pir_and_thrasios_life(combat_game)
    assert talrand["tempo"]["life_taken_in_combat"] + pir["tempo"]["life_taken_in_combat"] >= 1 and talrand["tempo"]["life_taken_in_combat"] <= lost
    assert f"it attacked on {attacked['count']} of the {attacked['of']} turn(s) it had a creature that could" in told
    assert f"over the game it cast {len(cast)} spell(s), and its cards took {talrand['tempo']['life_taken_in_combat']} life off other players in combat" in told
    assert ">> counted below: turns it attacked" not in told   # an attack is told on its turn's own line, and pointed at by nothing


def pir_and_thrasios_life(combat_game) -> int:  # noqa: F811
    state = json.loads((Path(combat_game[0]["directory"]) / "state.json").read_text())
    return sum(seat["life"] for seat in state["seats"][1:])


def test_a_general_lesson_goes_to_the_guide_every_pilot_reads_and_another_deck_can_bear_it_out(combat_game, database, tmp_path):  # noqa: F811
    from fcsim.workshop.learn import learn
    from fcsim.workshop.project import DeckProject, GenericGuide

    game = combat_game[0]["directory"]
    projects = []
    for name, (land, commander) in {"talrand": ("Island", "Talrand, Sky Summoner"), "pir": ("Forest", "Pir, Imaginative Rascal")}.items():
        source = tmp_path / f"{name}.txt"
        source.write_text(f"99 {land}\n\n1 {commander}\n", encoding="utf-8")
        projects.append(DeckProject.init(source, database, root=tmp_path / "decks", name=name))
    guide = GenericGuide(tmp_path / "decks")
    guide.path.mkdir(parents=True)
    (guide.path / "primer.md").write_text("## Attacking\nAttack the leader.\n", encoding="utf-8")

    class Teacher(FakeRunner):
        def ask(self, system, prompt, *, schema=None, **_):
            self.budget.begin()
            self.asked.append({"system": system, "prompt": prompt, "schema": schema})
            if schema is None:   # a primer or the guide: prose
                text = "## Keeping blockers\nCount the crack-back before an all-in attack." if "whatever deck it plays" in system else "## Gameplan\nDrakes."
                return Reply(data=None, text=text, cost_usd=0.01, seconds=0.1, model="fake")
            return super().ask(system, prompt, schema=schema)

    crack = {"claim": "Before attacking with everything, count what the others can swing back with.", "kind": "combat", "cards": [],
             "evidence": "Round 5: attacked with all, lost 20 before the next turn.", "general": True}
    own = {"claim": "Cast Talrand on four lands.", "kind": "commander_timing", "cards": ["Talrand, Sky Summoner"], "evidence": "Round 4.", "general": False}
    first = Teacher([{"piloting": [], "lessons": [crack, own]}, {"problems": []}])
    result = learn(projects[0].path, [game], first, database, echo=lambda *_: None)
    assert (result["added"], result["general_added"]) == (1, 1)
    assert [k["claim"] for k in projects[0].lessons()] == ["Cast Talrand on four lands."]                     # the deck keeps its own
    assert [(k["id"], k["status"], k["decks"]) for k in guide.lessons()] == [("G001", "tentative", ["talrand"])]
    assert guide.primer() == "## Keeping blockers\nCount the crack-back before an all-in attack." and "rewritten from talrand" in (guide.path / "CHANGELOG.md").read_text()
    assert "THE GENERAL GUIDE AS IT STANDS\n## Attacking\nAttack the leader." in first.asked[0]["prompt"]

    again = {**crack, "claim": "Keep a blocker home when the table can swing back.", "same_as": "G001"}
    second = Teacher([{"piloting": [], "lessons": [again]}, {"problems": []}])
    result = learn(projects[1].path, [game], second, database, echo=lambda *_: None)
    assert "GENERAL LESSONS ALREADY RECORDED\n- G001 [tentative, from 1 game(s) of 1 deck(s)" in second.asked[0]["prompt"]
    assert result["general_validated"] == 0                                                                  # the same game is not a second witness
    GenericGuide(tmp_path / "decks").record([again], games=["another-game"], deck_id="pir")
    assert [(k["status"], k["decks"]) for k in guide.lessons()] == [("validated", ["talrand", "pir"])]         # another game, from another deck
