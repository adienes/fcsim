"""Plays boards at random, both sides, to find what is wrong with the engine and our bridge before a puzzle or a model does:

  shake.py [--boards published|random] [--only NAME...] [--seconds 60] [--workers 2] [--seed 1]
  shake.py --against BUILD ...

`random` boards are of cards from all of Magic. It tells of games that broke down, with the stack trace; of plays that were
taken back after they had been chosen, with the answers that led there (too few creatures tapped for convoke is the player's
own mistake, a play that never works is ours); of questions that Forge's AI answered in a player's place; and of slow games.
`--against` an older build of the bridge it compares what the two offer first on each board, and makes every play that is no longer
offered on the older one: it should have been taken back each time."""
import argparse
import json
import multiprocessing
import os
import random
import re
import time
from collections import Counter, defaultdict

from common import FORGE, build
from slots import slot

BASICS = ("Plains", "Island", "Swamp", "Mountain", "Forest")
ENDLESS = {"PS_GRND"}  # 999 mana of every colour: a minute a game
LAND = re.compile(r"Activate [^:]*: \{T\}: Add")


def published(only: list[str]) -> list[tuple[str, dict]]:
    from fcsim.forge.puzzles.position import read_published

    files = sorted((FORGE / "forge-gui/res/puzzle").glob("*.pzl"))
    return [(f.stem, read_published(f)[1]) for f in files if f.stem not in ENDLESS and (not only or f.stem in only)]


def any_board(rng: random.Random, cards: dict[str, list[str]], n: int) -> tuple[str, dict]:
    from fcsim.forge.puzzles.position import seated

    lines = ["turn=1", "activeplayer=p0", "activephase=MAIN1"]
    for p in ("p0", "p1"):
        lines += [f"{p}life=20", f"{p}battlefield=" + ";".join([*BASICS * 2, *rng.sample(cards["permanent"], 6)]), f"{p}hand=" + ";".join(rng.sample(cards["any"], 6)),
                  f"{p}graveyard=" + ";".join(rng.sample(cards["any"], 5)), f"{p}library=" + ";".join(rng.sample(cards["any"], 8))]
    return f"random {n}", seated(lines)


def pool() -> dict[str, list[str]]:
    from fcsim.cards.database import CardDatabase
    from fcsim.cards.search import matching
    from fcsim.forge.puzzles.themes import playable

    known, database = playable(FORGE), CardDatabase()
    return {kind: sorted({c.front.name for c in matching(query, database) if c.front.name in known and not c.is_basic})
            for kind, query in (("any", "-t:land"), ("permanent", "is:permanent -t:land -t:aura -t:planeswalker"))}


class Player:
    """Answers at random, and notes what was chosen last."""

    def __init__(self, rng: random.Random, tell):
        self.rng, self.tell, self.asked = rng, tell, 0
        self.last: dict[int, str | None] = {}
        self.way: list = []

    def __call__(self, frame: dict) -> dict:
        from fcsim.forge.puzzles.play import first_answer

        self.asked += 1
        if self.asked > 150:
            return {"end_game": True}
        options, seat = frame.get("options") or [], frame["seat"]
        words = [str(o["label"]) for o in options]
        if frame.get("undone") and self.last.get(seat) and frame["decision"] != "declare_blockers":
            self.tell("undone", self.last[seat], self.way[-6:])
            self.last[seat] = None
        if frame["decision"] == "choose_action":
            self.last[seat] = None
            self.way.clear()
            plays = [i for i, w in enumerate(words) if re.match(r"(Cast|Activate|Play) ", w) and not LAND.match(w)]
            if plays and self.rng.random() < 0.85:
                i = self.rng.choice(plays)
                self.last[seat] = words[i]
                self.tell("chose", words[i], None)
                return {"choices": [i]}
            return first_answer(frame)
        lo, hi = frame.get("min", 1), min(frame.get("max", 1), len(options))
        if not options or hi < max(1, lo) or frame.get("groups") or frame.get("ordered") or "number_min" in frame:
            return first_answer(frame)
        got = sorted(self.rng.sample(range(len(options)), max(lo, min(hi, self.rng.choice((1, 1, 2, 3))))))
        self.way.append([str(frame.get("title"))[:46], [words[i][:40] for i in got]])
        return {"choices": got}


def deals(boards: str, only: list[str], part: int, parts: int, rng: random.Random):
    """One board after the other, without end."""
    cards = pool() if boards == "random" else {}
    stock = [] if cards else published(only)[part::parts]
    n = 0
    while cards or stock:
        yield any_board(rng, cards, n) if cards else stock[n % len(stock)]
        n += 1


def compare(job: tuple) -> dict:
    part, parts, boards, only, seconds, seed, old = job
    from fcsim.forge.engine.worker import ForgeWorker

    def play(worker: ForgeWorker, position: dict, choose=None, n: int = 0):
        """The first offers; or whether the play `choose` was taken back, None where the game ended before that was known."""
        told: list = []
        player = Player(random.Random(n), lambda *_: None)
        begun = []

        def answer(frame: dict) -> dict:
            words = [str(o["label"]) for o in frame.get("options") or []]
            if not begun and frame["decision"] != "choose_action":
                return player(frame)  # something is asked before the first play, by one of the builds or by both
            if not choose:
                told.append(words)
            elif not begun:
                begun.append(True)
                return {"choices": [words.index(choose)]}
            elif frame["decision"] in ("choose_action", "declare_attackers"):
                told.append(bool(frame.get("undone")))
            else:
                return player(frame)
            return {"end_game": True}

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
        return told[0] if told else None

    gone, wrong, new, games = [], [], [], 0
    with slot(), ForgeWorker(one_core=True, bridge=old) as before, ForgeWorker(one_core=True) as now:
        end = time.monotonic() + seconds
        for name, position in deals(boards, only, part, parts, random.Random(f"{seed} {part}")):
            if time.monotonic() > end:
                break
            games += 1
            offered, offers = play(before, position) or [], play(now, position) or []
            new += [(name, o) for o in offers if o not in offered]
            for o in set(offered) - set(offers):
                gone.append((name, o))
                back = [play(before, position, o, n) for n in range(4)]
                if False in back:
                    wrong.append((name, o, back))
    return {"games": games, "gone": gone, "wrong": wrong, "new": new}


def shake(job: tuple) -> dict:
    part, parts, boards, only, seconds, seed = job
    from fcsim.forge.engine.worker import ForgeWorker

    rng = random.Random(f"{seed} {part}")
    told: dict[str, list] = defaultdict(list)
    games = 0
    with slot(), ForgeWorker(one_core=True) as worker:
        end = time.monotonic() + seconds
        for name, position in deals(boards, only, part, parts, rng):
            if time.monotonic() > end:
                break
            games += 1
            player = Player(rng, lambda kind, what, way, name=name: told[kind].append((name, what, way)))
            began = time.monotonic()
            try:
                result = worker.run_puzzle({"state": position, "solver": 0, "seed": rng.randrange(9), "lean": True}, player)
            except Exception as exc:  # noqa: BLE001 - this is what we are here for
                result = {"error": f"{type(exc).__name__}: {exc}"}
                worker.close()
            if result.get("error"):
                time.sleep(0.2)
                trace = [line.strip() for line in worker._stderr_lines[-60:] if re.match(r"\s*at (forge|fcsim)|.*(Exception|Error)\b", line)]
                told["broke"].append((name, str(result["error"])[:200], {"last": player.last, "way": player.way[-4:], "trace": trace[:14]}))
            for why, n in (result.get("fallback_reasons") or {}).items():
                told["answered by Forge"] += [(name, why, None)] * n
            if (took := time.monotonic() - began) > 5:
                told["slow"].append((name, f"{took:.0f} s, {player.asked} questions", str(player.last)))
    return dict(told) | {"games": games}


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--boards", choices=("published", "random"), default="published")
    args.add_argument("--only", nargs="*", default=[])
    args.add_argument("--seconds", type=float, default=60)
    args.add_argument("--workers", type=int, default=2)
    args.add_argument("--seed", type=int, default=1)
    args.add_argument("--against", metavar="BUILD", help="the folder of an older build")
    a = args.parse_args()
    os.environ["JAVA_TOOL_OPTIONS"] = "-XX:-OmitStackTraceInFastThrow"  # or Java leaves the trace out after a while
    os.environ.setdefault("FCSIM_BRIDGE", build())
    jobs = [(i, a.workers, a.boards, a.only, a.seconds, a.seed) for i in range(a.workers)]
    with multiprocessing.get_context("spawn").Pool(a.workers) as many:
        parts = many.map(compare, [(*job, a.against) for job in jobs]) if a.against else many.map(shake, jobs)
    if a.against:
        gone, wrong, new = ([x for part in parts for x in part[k]] for k in ("gone", "wrong", "new"))
        print(f"{sum(p['games'] for p in parts)} boards, {len(gone)} plays no longer offered, {len(wrong)} of them WRONGLY, {len(new)} new ones")
        for title, found in (("WRONGLY GONE", wrong), ("GONE", gone), ("NEW", new)):
            print(f"\n{title}", *(" | ".join(map(str, x))[:200] for x in found[:40]), sep="\n  ")
        return
    found = {kind: [x for part in parts for x in part.get(kind, [])] for kind in ("chose", "undone", "broke", "answered by Forge", "slow")}
    short = lambda what: re.sub(r" \d+/\d+", "", what)[:80]
    chosen, undone = Counter(short(w) for _, w, _ in found["chose"]), Counter(short(w) for _, w, _ in found["undone"])
    print(f"{sum(p['games'] for p in parts)} games, {len(found['chose'])} plays of {len(chosen)} kinds, {len(found['undone'])} taken back, {len(found['broke'])} games broke down")
    seen = set()
    for name, error, more in found["broke"]:
        if (key := (error, *more["trace"][1:3])) not in seen:
            seen.add(key)
            print(f"\nBROKE {name}: {error}\n   last {more['last']} {json.dumps(more['way'])}\n   " + "\n   ".join(more["trace"]))
    ways = {short(w): (name, way) for name, w, way in found["undone"]}
    print("\nTAKEN BACK")
    for what, n in sorted(undone.items(), key=lambda x: -x[1] / max(1, chosen[x[0]])):
        print(f"  {n}/{chosen[what]} {what} | {ways[what][0]} {json.dumps(ways[what][1])[:200]}")
    print("\nANSWERED BY FORGE")
    for why, n in Counter(re.sub(r"\d+", "N", w)[:150] for _, w, _ in found["answered by Forge"]).most_common(40):
        print(f"  {n} {why}")
    print("\nSLOW", *found["slow"][:12], sep="\n  ")


if __name__ == "__main__":
    main()
