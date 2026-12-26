"""Has Gemini play the proven puzzles that nobody published once each, in a sandbox, to see how hard they are:
filter/played.jsonl. It does not decide which of them go into the suite (`candidates.generated`).

play.py [--at-once N] [--most N] [--only TEXT] : the ones not played yet, those of the newest designs first."""
import argparse
import hashlib
import json
import os
import random
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import DATA, build, quota
from common import rows as read
from slots import slot

from fcsim.files import add_line, read_lines
from fcsim.forge.engine.worker import ForgeWorker
from fcsim.forge.puzzles.library import admit, proved_again
from fcsim.forge.puzzles.position import commander_of

F = DATA / "filter"
MODEL, EASY = "gemini-4-neon-medium", "gemini-helium-medium"  # what Helium solves, Neon need not play


def handed(r: dict) -> bool:
    """Whether a tested draft is one its designer handed in."""
    path = DATA / "designs" / f"{r['by']}.json"
    sides = [json.dumps([d["me"], d["them"]], sort_keys=True) for d in json.loads(path.read_text())] if path.exists() else []
    return json.dumps([r["design"]["me"], r["design"]["them"]], sort_keys=True) in sides


def rows() -> dict[str, dict]:
    last: dict[str, dict] = {}
    for name in ("designed.jsonl", "tested.jsonl"):
        for r in read(name):
            if "name" in r and (name == "designed.jsonl" or r["by"] in ("claude", "pub", "column") or handed(r)):
                last[f"{r.get('by')}/{r['name']}"] = r
    for r in read("published.jsonl"):
        if r.get("won") and r.get("book"):
            last.setdefault(f"pub/{r['name']}", r | {"by": "pub", "result": ", won"})
    for r in read("counts.jsonl"):  # composed, a theme with its seed
        if "puzzle" in r:
            last[f"composed/{r['theme']} {r['seed']}"] = r["puzzle"] | {"by": "composed", "name": f"{r['theme']} {r['seed']}", "result": ", won"}
    for r in read("older_books.jsonl"):  # ends of our own games that have a whole strategy
        if r.get("won") and r["checked"][0]:
            last[f"game/{r['key']}"] = r | {"by": "game", "name": r["key"], "result": ", won"}
    return {k: r for k, r in last.items() if ", won" in r["result"] and r.get("book") and r.get("checked")}


def note(row: dict) -> None:
    add_line(F / "played.jsonl", row)


def without_clock(position: dict) -> dict:
    """Positions were dealt with an emblem that wins the opponent the game at their next upkeep; one who waits has missed the
    win, and is not to be warned (the owner, 2026-12-24)."""
    return {k: v for k, v in position.items() if k != "clock"}


def out_of(pid: str, model: str) -> Path:
    return F / ("out" if model == MODEL else "out-" + model) / pid


def attempts(pid: str, model: str = MODEL) -> list[dict]:
    return read_lines(out_of(pid, model) / "attempts.jsonl")


def face(key: str, r: dict, model: str = MODEL) -> tuple[str, dict | None]:
    """The model plays a proven position once: what came of it, and the attempt. One that is no puzzle for the library has none."""
    r = r | {"position": without_clock(r["position"])}
    pid = "p" + hashlib.sha1(json.dumps(r["position"]).encode()).hexdigest()[:6]
    if not (F / "library" / f"{pid}.json").exists():
        commander = commander_of(r["position"])
        with slot(3), ForgeWorker() as w:
            proof, why = proved_again(w, r)
            if not proof:
                note({"key": key, "id": pid, "admitted": why})
                return f"not proved again: {why}"[:300], None
            made = {"position": r["position"], "theme": pid, "seed": 0, "commander": commander} | proof
            puzzle, why = admit(w, made)
        if not puzzle:
            note({"key": key, "id": pid, "admitted": why})
            return "not admitted: " + why[:300], None
        puzzle["id"] = pid
        (F / "library" / f"{pid}.json").write_text(json.dumps(puzzle, ensure_ascii=False, indent=1))
    env = os.environ | {"PATH": f"{F / 'bin'}:{os.environ['PATH']}", "TMPDIR": str(F / "tmp")}
    began, before = time.time(), len(attempts(pid, model))
    done = subprocess.run(["nice", "-n", "10", "uv", "run", "--no-sync", "fcsim", "forge", "puzzles", "play", pid, "--library", str(F / "library"),
                           "--backend", "agy", "--model", model, "--effort", "medium", "--out", str(out_of(pid, model)), "--max-cost", "none", "--max-calls", "400",
                           "--workers", "1", "--repeat", str(before + 1)], capture_output=True, text=True, env=env, timeout=5400)
    said = next((line for line in done.stdout.splitlines() if line.startswith("[1/1]")), "")
    if not said:
        return "no result: " + (done.stdout + done.stderr)[-300:], None
    came = {"solved": True} if ": SOLVED" in said else {"solved": False} if ": missed" in said else {"broke": said[6:]}  # a crash is no miss
    note({"key": key, "id": pid, "model": model, **came, "said": said[6:], "minutes": round((time.time() - began) / 60, 1), "score": (r.get("measure") or {}).get("score")})
    return said[6:], attempts(pid, model)[-1]


def came_of() -> dict[str, dict[str, bool]]:
    """For each puzzle, whether each model that played it solved it; None where it is no puzzle for the library."""
    out: dict[str, dict[str, bool]] = {}
    for r in read("filter/played.jsonl"):
        if "broke" not in r:
            out.setdefault(r["key"], {})[r.get("model") or ""] = r.get("solved")
    return out


def over(came: dict[str, bool]) -> bool:
    return MODEL in came or "" in came or came.get(EASY) is True


def one(key: str, r: dict) -> None:
    """Helium first, and Neon only where Helium does not solve it: Neon's games are what the week's quota goes on."""
    for model in (EASY, MODEL):
        if not quota():
            return
        os.environ["FCSIM_BRIDGE"] = build()
        if model in came_of().get(key, {}):
            continue
        try:
            said, attempt = face(key, r, model)
            print(time.strftime("%H:%M"), key, model.split("-")[-2] + ":", said[:200], flush=True)
        except Exception as exc:  # noqa: BLE001 - said, and the next puzzle is played
            print(time.strftime("%H:%M"), key, "broke off:", type(exc).__name__, str(exc)[:300], flush=True)
            return
        if attempt is None or ": missed" not in said:
            return


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--at-once", type=int, default=2)
    p.add_argument("--most", type=int, default=1000)
    p.add_argument("--only", default="")
    p.add_argument("--score", type=float, default=0)  # the least difficulty
    p.add_argument("--mixed", action="store_true")  # in any order, so that what the missed ones have in common can be read off
    a = p.parse_args()

    def left() -> list[tuple[str, dict]]:
        played = {k for k, came in came_of().items() if over(came)}
        pool = rows()
        return [(k, pool[k]) for k in reversed(pool) if k not in played and pool[k]["by"] not in ("pub", "column") and a.only in k and ((pool[k].get("measure") or {}).get("score") or 0) >= a.score]

    todo = left()
    if a.mixed:
        random.Random(24).shuffle(todo)
    todo = todo[: a.most]
    print(len(todo), "to play", flush=True)
    with ThreadPoolExecutor(a.at_once) as pool:
        list(pool.map(lambda kr: one(*kr), todo))


if __name__ == "__main__":
    main()
