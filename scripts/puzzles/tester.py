"""What the program makes of a position, told to its designer: tester.py puzzle.json [seconds | max | play | plan | solver]

`play`: only plays the line of the file's own "play" out against an opponent who does nothing, and tells every question on the way.

`max`: the most life the opponent can be at and still lose, and what the position is like there. Where every point is needed,
whatever is not the best line falls short.

`plan`: what the solver means to do when it first sees the position, asked three times over; proven or not.

`solver`: a strong model that knows nothing of the design plays a position already proven as won here, once: its plan, its moves with
their reasons, and whether it won.

One slot of SLOTS at a time, so that several designers together use no more cores than that. What is won is kept in
tested.jsonl, in the form of designed.jsonl, so a design handed in as it was tested need not be proved again."""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from common import DATA, rows
from slots import slot

from fcsim.cards import CardDatabase
from fcsim.files import add_line
from fcsim.forge.engine.install import forge_dir
from fcsim.forge.engine.worker import ForgeWorker
from fcsim.forge.puzzles.answers import TooWide
from fcsim.forge.puzzles.book import check_book
from fcsim.forge.puzzles.measure import measure
from fcsim.forge.puzzles.position import published_design, read_designs, unknown_cards
from fcsim.forge.puzzles.prove import proved
from fcsim.forge.puzzles.script import rehearsed
from fcsim.forge.puzzles.search import OutOfBudget
from fcsim.forge.puzzles.themes import playable

PEOPLE = ("column", "pub")  # who a puzzle published by a person is tested by


def longest(book: list[dict]) -> str:
    """The winning strategy against the opponent who holds out longest."""
    memo: dict[int, list[str]] = {}

    def walk(i: int, above: tuple[int, ...] = ()) -> list[str]:
        if i < 0 or i in above:
            return []
        if i not in memo:
            page = book[i]
            if "say" in page:
                memo[i] = [page["say"], *walk(page["then"], (*above, i))]
            else:
                memo[i] = max((["THEY: " + w, *walk(t, (*above, i))] for w, t in page["if"].items()), key=len, default=[])
        return memo[i]

    sys.setrecursionlimit(100000)
    said = [re.sub(r"\s*\((?!.*copies)[^)]*\)$", "", w) for w in walk(0) if not re.match(r"(THEY: )?(Pass|Don't)", w)]
    return " > ".join(said)[:900]


def steps(book, looked, unsure, most=14):
    """The strategy against the defence that asks most of it: each decision with how many of its answers keep the win."""
    lines = []
    for at, (of, lose, trap) in sorted(looked.items())[:most]:
        lines.append(f"  - {book[at]['ask'][3] or '?'}: \"{book[at]['say'][:110]}\"; of {of} answers {lose} lose" + (f", {trap} of them would win if the opponent did nothing" if trap else "")
                     + (f"; {unsure[at]} not decided" if unsure.get(at) else ""))
    return longest(book), lines


def highest(w, raw, read, seconds=240.0):
    """The opponent's highest life at which the position is known to be won, from the one given up or down, and what stopped it there."""
    end, life, best, seen = time.monotonic() + seconds, raw["them"].get("life", 20), None, {}
    step = 0
    while time.monotonic() < end and life > 0 and life not in seen:
        search, why = proved(w, read(raw | {"them": raw["them"] | {"life": life}, "loose": True}), min(80.0, end - time.monotonic()))
        seen[life] = "won" if search else why[:160]
        print(f"  at {life} life: {seen[life]}", flush=True)
        if search:
            best, step = life, 1 if step >= 0 else 0
        else:
            step = -1 if best is None else 0
        if not step:
            break
        life += step
    return best


def plans(design: dict, times: int = 3) -> None:
    """The solver's plans at its first look, each from nothing: one question, so cheap, and it needs no proof."""
    from concurrent.futures import ThreadPoolExecutor

    from play import MODEL, F

    from fcsim.agents import Budget, make_runner
    from fcsim.forge.puzzles.play import pilot_of
    os.environ |= {"PATH": f"{F / 'bin'}:{os.environ['PATH']}", "TMPDIR": str(F / "tmp")}
    position = design["position"]
    commander = next(line for line in position["board"] if line.startswith("p0command=")).split("=")[1].split("|")[0]
    asked: list[dict] = []
    with ForgeWorker() as w:
        w.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True, "show_hands": True, "show_library": True}, lambda f: asked.append(f) or {"end_game": True})

    def ask(_: int) -> tuple[str, str]:
        runner = make_runner("agy", model=MODEL, effort="medium", budget=Budget(20, None), timeout=900)
        pilot = pilot_of({"position": position, "to_move": position["names"][0], "commander": [commander]}, runner)
        reply = pilot.decide(json.loads(json.dumps(asked[0])))
        said = pilot.history[-1] if pilot.history else {}
        return said.get("plan") or said.get("why") or reply.get("reason", "?"), " + ".join(said.get("labels") or [])

    with ThreadPoolExecutor(times) as pool:
        for n, (plan, first) in enumerate(pool.map(ask, range(times)), 1):
            print(f"PLAN {n}: {plan}\n  first it would: {first[:200]}")


def faced(design: dict) -> None:
    """The solver's one attempt at a position proven before, in its own words."""
    from play import face
    for r in reversed(rows("tested.jsonl")):
        if r["position"] == design["position"]:
            break
    else:
        return print("Only a position that a test here has WON, exactly as it is in the file, can be given to the solver: test it first.")
    said, attempt = face(r["key"], r)
    if attempt is None:
        return print("The solver did not play it:", said)
    if attempt.get("solved") is None or attempt.get("error"):
        return print("The solver's game broke off, which says nothing of the puzzle; let it play again:", str(attempt.get("error") or attempt.get("why"))[:300])
    print("THE SOLVER WON, so it is too easy for it." if attempt["solved"] else "THE SOLVER MISSED IT: " + attempt["why"][:300], f"({attempt['moves']} moves)")
    moves = [m for game in attempt["games"][-1:] for m in game["answers"] if m.get("seat") == 0]
    for m in moves[:60]:
        did = " + ".join(m.get("labels") or [])[:160]
        if m.get("plan"):
            print("ITS PLAN:", m["plan"])
        print("-", did, "| because:", m.get("why") or "")


def main() -> None:
    path, how = Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv) > 2 else "120"
    seconds = 120.0 if how in ("max", "play", "solver", "plan") else float(how)
    raw = json.loads(path.read_text())
    raw = raw if isinstance(raw, list) else [raw]

    def read(it):
        d = dealt(it)
        return d | {"position": {k: v for k, v in d["position"].items() if k != "clock"}}

    def dealt(it):
        if "pzl" in it:  # a published position, which is not to be changed
            theirs = published_design(it["pzl"])
            return {k: v for k, v in it.items() if k in ("play", "answers", "loose")} | theirs | {
                "position": theirs["position"] | ({"tap_by_hand": True} if it.get("tap_by_hand") else {})}
        one = path.with_name(f".{path.stem}.{os.getpid()}.json")
        one.write_text(json.dumps([{"name": path.stem, "idea": ""} | it]))
        try:
            return read_designs(one)[0]
        finally:
            one.unlink()

    design = read(raw[0])
    wrong = "pzl" not in raw[0] and unknown_cards(design, CardDatabase(), playable(forge_dir()))
    if wrong:
        return print("NO SUCH CARD, or not legal in Commander, or not in the rules engine:", ", ".join(wrong))
    if how in ("solver", "plan"):
        return (faced if how == "solver" else plans)(design)
    with slot(3 if how == "play" or seconds <= 60 else 2), ForgeWorker() as w:
        began = time.time()
        if how == "play":
            for line in (None, *(design.get("answers") or [])):
                it = rehearsed(w, design, line)
                print(*(["", f"AGAINST {line.get('they')}:"] if line else []), *it.told, sep="\n")
                print(("THE LINE WINS " + ("against this" if line else "against an opponent who does nothing")) if it.won else "THE LINE DOES NOT WIN" + (f"; never offered: {it.missed!r}" if it.missed else ""))
            return
        if how == "max":
            life = highest(w, raw[0], read)
            if life is None:
                return print("NOT A WIN at any life that was tried")
            print(f"With the opponent at {life} life (set that in your file, if you keep it):")
            design = read(raw[0] | {"them": raw[0]["them"] | {"life": life}, "loose": True})
        search, why = proved(w, design, min(seconds, float(os.environ.get("PUZZLE_MOST", 400))))
        took = f"({time.time() - began:.0f}s)"
        if search is None:
            if why.startswith("not settled"):
                return print("NOT SETTLED", took, why + ". The program got through too few of the possibilities: fewer instants and activated abilities on both sides, or fewer creatures that can block; "
                             "or give it more time (up to 400 seconds as second argument).")
            return print("NOT A WIN", took, "The opponent survives:" if "can stop" in why else "", why)
        by = os.environ.get("PUZZLE_BY", "claude")
        row = {"key": f"{by}/{design['name']} {hashlib.sha1(json.dumps(design['position']).encode()).hexdigest()[:6]}", "name": design["name"], "by": by,
               "idea": design["idea"], "position": design["position"], "design": design, "allowed": seconds, "taken_back": []}
        if by in PEOPLE:  # it goes into the suite however hard it is, and is checked to the end as that is gathered
            row |= {"book": search.book(), "measure": {}, "result": f"{design['name']}, won"}
            sure = check_book(w, design["position"], 0, row["book"], most=200)
            if not sure[0]:
                return print("WON", took, "but the strategy did not hold when played out:", sure[1][:300])
            print(f"WON {took}: every defence loses.")
        else:
            search.allow(60)
            try:
                m = measure(search, None)
            except (OutOfBudget, TooWide) as exc:
                return print("WON", took, "but too big to look into:", exc)
            sure = check_book(w, design["position"], 0, m.book)
            told = m.told()
            longest, lines = steps(m.book, m.looked, m.unsure)
            if not sure[0]:
                return print("WON", took, "but the strategy did not hold when played out:", sure[1][:300])
            print(f"WON {took}. Difficulty {told['score']:.0f}: {told['decisions']} decisions, {told['losing']} of which can lose the game, "
                  f"{told['trapped']} have natural answers that only a good defence beats; "
                  f"{told['plays']} plays; {told['first'][0]} of {told['first'][1]} first moves keep the win; the next play depends on the opponent in {told['forks']} places.")
            if told["unsure"]:
                print(f"{told['unsure']} answers were not decided and count as if they kept the win, so it is at least this hard.")
            print("One way it goes:", longest)
            print("Decisions looked into:", *lines, sep="\n")
            row |= {"book": m.book, "measure": told,
                    "result": f"{design['name']}: {told['score']:.0f}, won; {told['trapped']} traps, "
                              f"{told['losing']} of {told['decisions']} choices can lose it, {told['forks']} forks, {told['plays']} plays"}
        add_line(DATA / "tested.jsonl", row | {"checked": sure[1:]})


main()
