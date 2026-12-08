from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pytest

from fcsim.agents import Budget, FakeRunner, Reply
from fcsim.mcp import McpConnection
from fcsim.play import goldfish
from fcsim.play.goldfish import GOLDFISH

DECK = "1 Sol Ring\n1 Counterspell\n1 Opt\n96 Island\n\n1 Talrand, Sky Summoner\n"


class ScriptedPilot:
    """Stands in for the model: it plays through the real MCP server, as a headless agent would. Each turn it plays an
    Island if it holds one, does one thing an auditor has to read, and then passes until its wake is over. Asked
    something without tools, it keeps its hand, asks to be woken for its triggers and responds to nothing."""

    model = "scripted"

    def __init__(self, budget: Budget):
        self.budget, self.prompts, self.systems = budget, [], []

    def ask(self, system: str, prompt: str, *, tools: McpConnection | None = None, schema: dict | None = None, **_) -> Reply:
        self.budget.begin()
        if tools is None:
            asked = (schema or {}).get("properties", {})
            data = {"keep": True, "bottom": [], "why": "scripted"} if "keep" in asked else {"triggers": []} if "triggers" in asked else \
                {"respond": False, "ask_again": False, "act": False, "why": "scripted"}
            reply = Reply(data=data, text="", cost_usd=0.01, seconds=0.5, model=self.model)
            self.budget.record(reply)
            return reply
        self.prompts.append(prompt), self.systems.append(system)
        count = [0]

        def rpc(method: str, params: dict | None = None) -> dict:
            count[0] += 1
            request = urllib.request.Request(tools.url, data=json.dumps(
                {"jsonrpc": "2.0", "id": count[0], "method": method, "params": params or {}}).encode(),
                headers={**tools.headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.loads(response.read())["result"]

        def tool(tool_name: str, **arguments) -> dict:
            return json.loads(rpc("tools/call", {"name": tool_name, "arguments": arguments})["content"][0]["text"])

        assert rpc("initialize", {"protocolVersion": "2025-06-18"})["capabilities"] == {"tools": {}}
        offered = {t["name"] for t in rpc("tools/list")["tools"]}
        assert offered == set(tools.allowed_tools) and "lookup_card" in offered and "plan" in offered
        view = tool("get_view")
        assert tool("lookup_card", name="opt")["name"] == "Opt"
        island = next((c["handle"] for c in view["seats"][0]["hand"]["cards"] if c["name"] == "Island"), None)
        for _ in range(40):
            waiting_for = view["pen"].get("action") or view["pen"]["kind"]
            if waiting_for == "triggers":
                result = tool("add_trigger", pending=view["waiting_triggers"][0]["handle"])
            elif island and view["turn"]["step"] == "main1" and waiting_for == "priority" and view["turn"]["active"] == 0:
                result = tool("play_land", card=island)
                tool("act", because="A made-up effect, for the auditor to read.", mutations=[{"op": "life", "seat": 0, "delta": 0}])
            else:
                result = tool("resolve", finish=True) if waiting_for == "resolution" else \
                    tool({"priority": "pass_priority", "discard": "finish_step", "held_step": "finish_step"}.get(waiting_for, waiting_for))
            island = None if "ok" in result and result["log"][0].startswith("Pilot plays") else island
            if "wake" in result or "error" in result:
                assert tool("pass_priority")["error"]["code"] == "stale_wake" if "wake" in result else True
                break
            view = tool("get_view")
        reply = Reply(data=None, text="Played a land and passed.", cost_usd=0.02, seconds=1.0, model=self.model)
        self.budget.record(reply)
        return reply


def test_a_goldfish_run_plays_audits_and_writes_a_game_directory(database, tmp_path):
    deck = tmp_path / "talrand.txt"
    deck.write_text(DECK, encoding="utf-8")
    budget = Budget(max_calls=50)
    hook = {"kind": "hold", "source": "Island", "step": "untap", "text": "a test hook"}
    verdicts = [{"verdict": "ok", "findings": [], "hooks": [hook] if turn == 0 else []} for turn in range(3)]
    pilot = ScriptedPilot(budget)
    report = goldfish(deck, pilot, FakeRunner(verdicts, budget), database, turns=3, seed=11, out_root=tmp_path / "games",
                      echo=lambda *_: None)
    assert report["stopped"] is None and sorted({t["turn"] for t in report["turns"]}) == [0, 1, 2, 3]
    assert report["turns"][0]["kind"] == "mulligan" and report["turns"][0]["tool_calls"] == 0     # the opening hand is one question, as in any pod
    assert "YOUR DECK" in pilot.systems[0] and "Talrand, Sky Summoner {2}{U}{U}" in pilot.systems[0]
    assert "This game is a solo test of your deck. The other seat, Goldfish, never does anything" in pilot.systems[0]
    assert pilot.prompts[0].startswith("Round 1, Pilot's turn (table turn 1), main1 step. You have priority.") and "YOUR HAND" in pilot.prompts[0]
    assert any("Round 3, Pilot's turn (table turn 5)" in prompt for prompt in pilot.prompts)
    assert report["metrics"]["turns"][1]["lands"] == 1 and report["metrics"]["goldfish_life"] == [40]
    first = next(t for t in report["turns"] if t["turn"] == 1 and t.get("audit"))
    assert first["audit"]["verdict"] == "ok" and first["hooks_applied"]
    calls = [c for line in (Path(report["directory"]) / "transcript-seat-0.jsonl").read_text().splitlines() for c in json.loads(line).get("calls", [])]
    assert any(c["tool"] == "finish_step" for c in calls)   # the hook from turn 1's audit was applied in time to hold the pilot's very next untap step
    assert (3, "held_step") in {(t["table_turn"], t["kind"]) for t in report["turns"]}
    assert not any(t["forced_to_end"] for t in report["turns"])
    assert {e["error"] for t in report["turns"] for e in t["tool_errors"]} == {"stale_wake"}  # only the pilot's probe after its wake ended
    assert budget.calls < 16 and sum(1 for t in report["turns"] if t.get("audit")) == 3   # a question, the wakes and three audits

    directory = Path(report["directory"])
    assert "_goldfish-talrand-sky-summoner_" in directory.name
    files = {p.name for p in directory.iterdir()}
    assert {"config.json", "cards.json", "events.jsonl", "log.md", "state.json", "audits.jsonl", "report.md",
            "report.json", "usage.json", "transcript-seat-0.jsonl", "decks"} <= files
    assert not [name for name in files if name.endswith(".partial")] and "rubric.json" not in files
    config = json.loads((directory / "config.json").read_text())
    assert config["mode"] == "goldfish" and config["roles"]["seats"][GOLDFISH]["backend"] == "none"
    assert "rulings" in json.loads((directory / "cards.json").read_text())["Opt"]
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    assert [e["n"] for e in events] == list(range(len(events))) and "Pilot plays Island" in (directory / "log.md").read_text()
    goldfish_turns = {e["turn"] for e in events if e["seat"] == GOLDFISH and e["turn"] > 0}
    assert goldfish_turns and goldfish_turns <= {1, 2, 3, 4, 5}                           # nothing is played once the pilot's last turn is over
    assert all(e["tool"] in ("keep", "pass_priority", "declare_attackers", "declare_blockers", "finish_step")
               or (e["tool"] == "act" and "CR 514.1" in e["public"][0]) for e in events if e["seat"] == GOLDFISH)   # the driver's cleanup discard
    text = (directory / "report.md").read_text()
    assert "| 1 | 1 | - | - | ok |" in text and text.startswith("# Goldfish: Talrand, Sky Summoner") and "## Rules health" in text and "## Usage" in text
    assert report["journal"] == "replays to the same game"


def test_a_goldfish_run_stops_cleanly_at_its_budget(database, tmp_path):
    deck = tmp_path / "talrand.txt"
    deck.write_text(DECK.replace("96 Island", "100 Island"), encoding="utf-8")   # 104 cards: still playable
    budget = Budget(max_calls=2)
    report = goldfish(deck, ScriptedPilot(budget), FakeRunner([{"verdict": "ok", "findings": [], "hooks": []}] * 5, budget),
                      database, turns=5, seed=11, out_root=tmp_path / "games", echo=lambda *_: None)
    assert "limit of 2 model calls" in report["stopped"]
    assert "Played as listed although: The deck has 104 cards" in (Path(report["directory"]) / "report.md").read_text()


def test_a_pilot_trigger_on_goldfishs_turn_gets_its_own_wake_instead_of_a_loop(database, tmp_path):
    deck = tmp_path / "talrand.txt"
    deck.write_text(DECK, encoding="utf-8")
    budget = Budget(max_calls=60)
    hook = {"kind": "step_trigger", "source": "Island", "step": "upkeep", "whose": "each", "text": "an upkeep trigger"}
    verdicts = [{"verdict": "ok", "findings": [], "hooks": [hook] if n == 0 else []} for n in range(30)]
    report = goldfish(deck, ScriptedPilot(budget), FakeRunner(verdicts, budget), database, turns=2, seed=11, background_audits=False,
                      out_root=tmp_path / "games", echo=lambda *_: None)
    assert report["stopped"] is None and not any(t["forced_to_end"] for t in report["turns"])
    kinds = [(t["table_turn"], t["kind"]) for t in report["turns"]]
    assert (2, "triggers") in kinds                 # a decision on Goldfish's turn is a short wake of its own, in which the trigger also resolves
    assert kinds[-1][0] == 3 and budget.calls < 25
    log = (Path(report["directory"]) / "log.md").read_text()
    assert log.count("puts a trigger on the stack") == 2 and "turn 2 upkeep: Pilot puts a trigger" in log and log.count("has resolved") >= 2


def test_a_goldfish_with_three_opponents_counts_the_pilots_turns_by_round(database, tmp_path):
    # A deck that must beat a table, or acts in each opponent's upkeep, is tested against three goldfish.
    deck = tmp_path / "talrand.txt"
    deck.write_text(DECK, encoding="utf-8")
    budget = Budget(max_calls=80)
    hook = {"kind": "step_trigger", "source": "Island", "step": "upkeep", "whose": "each", "text": "an upkeep trigger"}
    verdicts = [{"verdict": "ok", "findings": [], "hooks": [hook] if n == 0 else []} for n in range(40)]
    pilot = ScriptedPilot(budget)
    report = goldfish(deck, pilot, FakeRunner(verdicts, budget), database, turns=2, seed=11, background_audits=False, opponents=3,
                      out_root=tmp_path / "games", echo=lambda *_: None)
    assert report["stopped"] is None
    assert "The other seats, Goldfish 1, Goldfish 2 and Goldfish 3, never do anything" in pilot.systems[0]
    assert any("Round 2, Pilot's turn (table turn 5)" in prompt for prompt in pilot.prompts)
    kinds = {(t["table_turn"], t["kind"]) for t in report["turns"]}
    assert {(2, "triggers"), (3, "triggers"), (4, "triggers")} <= kinds        # the pilot's trigger in each goldfish's upkeep
    assert {t["turn"] for t in report["turns"] if t["table_turn"] in (2, 3, 4)} == {1}   # and those wakes belong to round 1
    m = report["metrics"]
    assert sorted(m["turns"]) == [1, 2] and m["goldfish_life"] == [40, 40, 40] and len(m["goldfish_library"]) == 3
    config = json.loads((Path(report["directory"]) / "config.json").read_text())
    assert config["opponents"] == 3 and config["seats"] == ["Pilot", "Goldfish 1", "Goldfish 2", "Goldfish 3"]
    assert "Goldfish 3 at 40 life" in (Path(report["directory"]) / "report.md").read_text()
    events = [json.loads(line) for line in (Path(report["directory"]) / "events.jsonl").read_text().splitlines()]
    discards = [e for e in events if e["seat"] in (1, 2, 3) and e["tool"] == "act" and "CR 514.1" in e["public"][0]]
    assert discards and all(e["turn"] in (2, 3, 4) for e in discards)               # each goldfish drew its eighth card in round 1
    state = json.loads((Path(report["directory"]) / "state.json").read_text())
    assert [len(seat["hand"]) for seat in state["seats"][1:]] == [7, 7, 7]


def test_a_goldfish_gives_a_deck_projects_primer_only_when_asked(database, tmp_path):
    project = tmp_path / "talrand"
    project.mkdir()
    (project / "deck.toml").write_text('schema = 1\nid = "talrand"\nname = "talrand"\ncommanders = ["Talrand, Sky Summoner"]\n', encoding="utf-8")
    (project / "current.txt").write_text(DECK, encoding="utf-8")
    (project / "primer.md").write_text("## Gameplan\nCopy every instant with Talrand's drakes.\n", encoding="utf-8")
    told, plain = ScriptedPilot(Budget(max_calls=20)), ScriptedPilot(Budget(max_calls=20))
    report = goldfish(project, told, FakeRunner([{"verdict": "ok", "findings": [], "hooks": []}] * 5, told.budget), database, turns=1, seed=11,
                      primer=True, out_root=tmp_path / "games", echo=lambda *_: None)
    assert "Copy every instant with Talrand's drakes." in told.systems[0]
    assert (Path(report["directory"]) / "decks" / "seat-0.primer.md").is_file()
    goldfish(project, plain, FakeRunner([{"verdict": "ok", "findings": [], "hooks": []}] * 5, plain.budget), database, turns=1, seed=11,
             out_root=tmp_path / "games", echo=lambda *_: None)
    assert "Copy every instant" not in plain.systems[0]
    loose = tmp_path / "loose.txt"
    loose.write_text(DECK, encoding="utf-8")
    with pytest.raises(ValueError, match="not a deck project with a primer"):
        goldfish(loose, plain, FakeRunner([], plain.budget), database, primer=True, out_root=tmp_path / "games", echo=lambda *_: None)
