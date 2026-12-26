"""Replay a recorded Forge game at no model cost: every pilot answers from the game's decisions.jsonl, in order, each
answer checked against the question Forge asks now, and stops with where it went apart if one is not the same.

The game is dealt from its seed, so a replay is the same game as long as the code deals and asks as it did when the game
was played: run it from a checkout at that commit (seeds deal differently before and after forge-llm 3fcc795, and a
change to a frame's labels shows up as a mismatch). Use it to look inside a game after the fact: add logging to the
bridge, replay, read the log. Pod 1209 of the 2026-12-19 Sonnet suite was explained this way: Surge to Victory's free
copies were refused because God-Pharaoh's Statue made each cost {2}, which no record of the game showed.

Usage: uv run --directory CHECKOUT python scripts/replay_game.py GAME_DIR OUT_DIR [-- more fcsim forge pod arguments]
GAME_DIR is a game's own directory (BATCH/games/game-001), holding decisions.jsonl and result.json beside BATCH's
batch.json. FCSIM_REPLAY_DUMP=12,40 prints the questions asked at those lines of decisions.jsonl (counted from 0), board
and all, as the pilot saw them; FCSIM_REPLAY_DUMP=all prints every one.
"""
import collections
import json
import os
import sys
from pathlib import Path


def main() -> int:
    args = sys.argv[1:]
    extra = args[args.index("--") + 1:] if "--" in args else []
    args = args[:args.index("--")] if "--" in args else args
    if len(args) != 2:
        print(__doc__)
        return 2
    game_dir, out_dir = Path(args[0]), args[1]
    batch = json.loads((game_dir.parent.parent / "batch.json").read_text())
    result = json.loads((game_dir / "result.json").read_text())

    dump_arg = os.environ.get("FCSIM_REPLAY_DUMP", "")
    dump_all = dump_arg == "all"
    dump = set() if dump_all else {int(x) for x in dump_arg.split(",") if x.strip()}
    queues: dict[str, collections.deque] = collections.defaultdict(collections.deque)
    for i, line in enumerate((game_dir / "decisions.jsonl").read_text().splitlines()):
        d = json.loads(line)
        queues[d["seat_name"]].append((i, d))

    import fcsim.cli.forge as cli_forge
    import fcsim.forge.seat.pilots as agent

    def stop(message: str):
        print(message, flush=True)
        os._exit(3)

    def replayed(self, frame: dict) -> dict:
        queue = queues[self.name]
        if not queue:
            stop(f"REPLAY ENDED: {self.name} has no recorded answer left for {frame.get('decision')} {frame.get('title')!r}")
        i, d = queue.popleft()
        if dump_all or i in dump:  # the question as the pilot saw it, to read the board at that moment
            print(f"FRAME {i} ({self.name}): " + json.dumps(frame, ensure_ascii=False), flush=True)
        if "fallback" in d:  # Forge's AI answered this one in the game, and answers it again
            if frame.get("decision") != d["decision"]:
                stop(f"DIVERGED at record {i} ({self.name}): asked {frame.get('decision')}, recorded a fallback at {d['decision']}")
            return self._fallback(frame, d["fallback"])
        if (frame.get("decision"), frame.get("title")) != (d["decision"], d["title"]):
            stop(f"DIVERGED at record {i} ({self.name}): asked {frame.get('decision')} {frame.get('title')!r}, "
                 f"recorded {d['decision']} {d['title']!r}")
        if "number" in d:
            data = {"number": d["number"], "why": "replayed"}
        else:
            now = [o["label"] for o in frame.get("options") or []]
            then = [o["label"] for o in d.get("options") or []]
            if now != then:
                stop(f"DIVERGED at record {i} ({self.name}) {d['decision']}: options now {now[:8]}, recorded {then[:8]}")
            data = {"choices": d["choices"], "why": "replayed"}
        return self._record(frame, data, 0.0, 0.0)

    agent.SeatAgent._decide = replayed
    cli_forge.make_runner = lambda *a, **k: None  # no model is asked

    def deck(path: str) -> str:
        parent = Path(path).parent
        return str(parent) if (parent / "deck.toml").exists() else path

    seats = batch["seats"]
    llm = [str(i) for i, s in enumerate(seats) if s.get("mode") == "llm"]
    sys.argv = ["fcsim", "forge", "pod", *(deck(s["path"]) for s in seats), "--games", "1", "--workers", "1",
                "--llm", "all" if len(llm) == len(seats) else ",".join(llm) or "none", "--seed", str(result["seed"]),
                "--max-rounds", str(batch.get("max_rounds", 15)), "--allow-illegal", "--save-logs", "--out", out_dir, *extra]
    from fcsim.cli import main as fcsim_main
    return fcsim_main()


if __name__ == "__main__":
    sys.exit(main())
