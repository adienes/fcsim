"""The command line around a pod game: several games as child processes, opponents drawn at random as deck projects, a
game that waits for the session limit, and the machine left to sleep unless its owner asks. Nothing here asks a model.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_hooks import anyone_could_act, at_the_command_line, wherever_bound  # noqa: F401 - `anyone_could_act` is a fixture
from test_pod import OK, ScriptedSeat, combat_game, decks  # noqa: F401 - `combat_game` is a fixture

from fcsim import cli
from fcsim.cli import shared
from fcsim.cli.play import rounds_begun


def test_several_games_of_one_pod_are_child_processes_with_their_own_seeds(combat_game, monkeypatch, capsys, tmp_path):  # noqa: F811
    commands = []

    def fake_run(command, stdout=None, **_):
        commands.append(command)
        if command[3] == "report":   # the closing report is a child too, on the code as it is on disk by then
            assert cli.main(command[3:]) == 0
            return subprocess.CompletedProcess(command, 0, stdout=capsys.readouterr().out, stderr="")
        stdout.write(f"turn 1 main1: ...\nEverything is in {combat_game[0]['directory']}\n")   # a child writes its progress to its own log
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    at_the_command_line(monkeypatch, "stay_awake", lambda: None)
    out = str(tmp_path / "games")
    assert cli.main(["pod", "a.txt", "b.txt", "--games", "3", "--parallel", "2", "--seed", "10", "--cycles", "8", "--effort", "medium", "--out", out]) == 0
    tails = sorted(command[3:] for command in commands if command[3] == "pod")
    assert tails == [["pod", "a.txt", "b.txt", "--cycles", "8", "--effort", "medium", "--out", out, "--seed", str(seed)] for seed in (10, 11, 12)]
    assert [command[3:] for command in commands if command[3] == "report"] == [["report"] + [combat_game[0]["directory"]] * 3]
    assert sorted(p.name for p in next((tmp_path / "games").glob("batch_*")).iterdir()) == ["game-1.log", "game-2.log", "game-3.log"]
    out = capsys.readouterr().out
    assert "game 3 of 3 (seed 12)" in out and "3 game(s). With so few" in out and "RUBRIC  how many games got each verdict" in out


def test_a_deck_project_can_be_given_to_the_pod_command_with_random_opponents(database, tmp_path, monkeypatch):
    from fcsim.workshop.project import DeckProject

    source = tmp_path / "talrand.txt"
    source.write_text("99 Island\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    project = DeckProject.init(source, database, root=tmp_path / "decks", name="talrand")
    drawn, played = [], {}
    at_the_command_line(monkeypatch, "random_commanders", lambda count, seed=None, exclude=(): drawn.append(exclude) or [])
    at_the_command_line(monkeypatch, "play_pod", lambda decks, *a, **k: played.update(decks=decks) or {"directory": str(tmp_path), "stopped": "stubbed"})
    at_the_command_line(monkeypatch, "CardDatabase", lambda: database)
    at_the_command_line(monkeypatch, "stay_awake", lambda: None)
    (tmp_path / "report.md").write_text("stub", encoding="utf-8")
    other = decks(tmp_path)[1]
    cli.main(["pod", str(project.path), str(other), "--random-opponents", "2", "--seed", "3"])
    assert drawn == [("Talrand, Sky Summoner", "Pir, Imaginative Rascal")] and played["decks"][0] == str(project.path)   # read from the project's list; the project goes on to the game


def test_a_game_stopped_by_the_session_limit_can_wait_for_the_reset_and_take_itself_up_again(combat_game, monkeypatch, capsys, tmp_path):  # noqa: F811
    directory = combat_game[0]["directory"]
    begun = rounds_begun(directory)
    calls, slept = [], []
    limit = "model error: Claude Code reported an error: You've hit your session limit · resets 3:30pm (America/New_York)"

    def fake_play(decks, *_, cycles, resume, rewind_to, **__):
        calls.append({"decks": list(decks), "cycles": cycles, "resume": resume, "rewind_to": rewind_to})
        return {"directory": directory, "stopped": limit if len(calls) == 1 else None, "seats": ["Talrand", "Pir", "Thrasios"]}
    at_the_command_line(monkeypatch, "play_pod", fake_play)
    at_the_command_line(monkeypatch, "CardDatabase", lambda: None)
    at_the_command_line(monkeypatch, "stay_awake", lambda: None)
    monkeypatch.setattr(time, "sleep", slept.append)
    assert cli.main(["pod", "a.txt", "b.txt", "c.txt", "--cycles", "10", "--wait-for-limit"]) == 0
    assert [c["resume"] for c in calls] == [None, directory] and calls[0]["cycles"] == 10 and calls[1]["cycles"] == 10 - (begun - 1)   # to the same round
    assert calls[1]["decks"] == ["Talrand", "Pir", "Thrasios"] and len(slept) == 1 and 120 <= slept[0] <= 24 * 3600 + 120
    assert "waiting" in capsys.readouterr().out
    calls.clear()
    assert cli.main(["pod", "a.txt", "b.txt", "c.txt", "--cycles", "10"]) == 1 and len(calls) == 1      # not asked to wait: it stops, as before


def test_an_opponent_drawn_at_random_is_a_deck_project_and_every_project_that_played_can_be_taught(database, tmp_path, monkeypatch, capsys):
    """The opponents' pilots met their decks as strangers every game, and a playtest is only as good as the table it is played at."""
    monkeypatch.chdir(tmp_path)
    mine = decks(tmp_path)[0]
    fetched, played, taught = [], [], []
    at_the_command_line(monkeypatch, "random_commanders", lambda count, seed=None, exclude=(): [{"name": "Pir, Imaginative Rascal", "slug": "pir-imaginative-rascal"}])
    at_the_command_line(monkeypatch, "average_deck", lambda name, page_slug=None: fetched.append(name) or "99 Forest\n\n1 Pir, Imaginative Rascal\n")
    at_the_command_line(monkeypatch, "play_pod", lambda given, *a, **k: played.append(list(given)) or {"directory": str(tmp_path), "stopped": "stubbed", "seats": []})
    at_the_command_line(monkeypatch, "CardDatabase", lambda: database)
    at_the_command_line(monkeypatch, "stay_awake", lambda: None)
    (tmp_path / "report.md").write_text("stub", encoding="utf-8")
    for _ in range(2):
        cli.main(["pod", str(mine), "--random-opponents", "1", "--seed", "3"])
    project = tmp_path / "decks" / "pir-imaginative-rascal"
    assert (project / "current.txt").is_file() and (project / "primer.md").is_file() and fetched == ["Pir, Imaginative Rascal"]   # drawn again, it plays what it has
    assert [given[1] for given in played] == [str(Path("decks") / "pir-imaginative-rascal")] * 2
    games = []
    for index, sat in enumerate(([{"deck_id": "pir-imaginative-rascal"}, None], [None, {"deck_id": "pir-imaginative-rascal"}, {"deck_id": "nobody-kept-this"}])):
        games.append(tmp_path / f"game-{index}")
        games[-1].mkdir()
        (games[-1] / "config.json").write_text(json.dumps({"projects": sat}), encoding="utf-8")
    # Whatever else the command hands the lesson-maker, and from whichever module of the command line: the project and the games it sat in.
    wherever_bound(monkeypatch, "learn_lessons", lambda project, game_dirs, *_, **__: taught.append((project, list(game_dirs))) or {"added": 1})
    wherever_bound(monkeypatch, "make_runner", lambda *a, **k: None)
    assert cli.main(["deck", "learn", "all", *map(str, games)]) == 0
    assert taught == [(str(Path("decks") / "pir-imaginative-rascal"), [str(g) for g in games])]      # from the games it sat in; a project that is gone teaches nobody
    rewrites = []
    wherever_bound(monkeypatch, "rewrite_generic", lambda guide, runner, **kw: rewrites.append(kw.get("why")))
    wherever_bound(monkeypatch, "learn_lessons", lambda project, game_dirs, *_, **kw: taught.append(kw) or {"added": 1, "general_added": 1})
    (tmp_path / "decks" / "zuko").mkdir(parents=True)
    (tmp_path / "decks" / "zuko" / "deck.toml").write_text('id = "zuko"\n', encoding="utf-8")
    (games[0] / "config.json").write_text(json.dumps({"projects": [{"deck_id": "pir-imaginative-rascal"}, {"deck_id": "zuko"}]}), encoding="utf-8")
    assert cli.main(["deck", "learn", "all", *map(str, games)]) == 0
    assert taught[-1].get("rewrite_guide") is False and len(rewrites) == 1 and "for 2 deck(s)" in rewrites[0]      # the general guide once, after every deck


def test_nothing_keeps_the_machine_awake_unless_its_owner_asks(monkeypatch, tmp_path, capsys):
    spawned = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: spawned.append(command))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    at_the_command_line(monkeypatch, "play_pod", lambda *a, **k: {"directory": str(tmp_path), "stopped": "stubbed"})
    at_the_command_line(monkeypatch, "CardDatabase", lambda: None)
    monkeypatch.delenv("FCSIM_STAY_AWAKE", raising=False)
    (tmp_path / "report.md").write_text("stub", encoding="utf-8")
    cli.main(["pod", "a.txt", "b.txt"])
    assert spawned == [] and "The machine may go to sleep while this runs" in capsys.readouterr().err and "--stay-awake" in shared.stay_awake.__doc__
    cli.main(["rubric", str(tmp_path)])                                # a command that asks no model says nothing about sleep
    assert "sleep" not in capsys.readouterr().err
    cli.main(["pod", "a.txt", "b.txt", "--stay-awake"])
    assert [command[:2] for command in spawned] == [["caffeinate", "-i"]] and "may go to sleep" not in capsys.readouterr().err
    monkeypatch.setenv("FCSIM_STAY_AWAKE", "1")
    cli.main(["pod", "a.txt", "b.txt"])
    assert len(spawned) == 2


def test_a_command_that_seats_pilots_asks_for_high_effort_and_gives_no_guidance_unless_told():
    """What a game is played with where the command line says nothing: measured, not left to the backend (FINDINGS.md, F49 and F50)."""
    made = cli.parser()
    pod = made.parse_args(["pod", "a.txt", "b.txt"])
    assert (pod.effort, pod.audit_effort, pod.guide, pod.primers) == ("high", "medium", "none", False)
    assert made.parse_args(["goldfish", "a.txt"]).effort == "high" and made.parse_args(["pilot-suite", "run"]).effort == "high"
    assert made.parse_args(["pilot-suite", "run"]).guide == "none"
    assert made.parse_args(["pod", "a.txt", "b.txt", "--effort", "medium", "--primers", "--guide", "g.md"]).effort == "medium"
    assert made.parse_args(["pod", "a", "b", "--primer", "decks/a", "--primer", "b"]).primer == ["decks/a", "b"] and pod.primer == []
    assert made.parse_args(["deck", "learn", "decks/zuko", "games/a"]).effort is None   # a command that seats nobody leaves it to the backend


def test_a_pod_may_make_more_model_calls_the_more_rounds_it_is_asked_to_play(monkeypatch):
    """A limit that stood at 120 whatever --cycles said stopped a ten-round game in its seventh round (FINDINGS.md, 2026-11-14)."""
    from fcsim.cli import play, shared
    seen = []
    monkeypatch.setattr(shared, "budget_of", lambda args: seen.append(args.max_calls) or (_ for _ in ()).throw(ValueError("far enough")))
    for words, limit in ([], 120), (["--cycles", "10"], 400), (["--cycles", "10", "--max-calls", "50"], 50):
        with pytest.raises(ValueError, match="far enough"):
            play._pod(cli.parser().parse_args(["pod", "a.txt", "b.txt", *words]))
        assert seen[-1] == limit
