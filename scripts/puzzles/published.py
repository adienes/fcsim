"""Has Gemini Neon find the winning lines of the published puzzles that come with Forge, with the prover as its tool. What is won
goes to tested.jsonl as pub/<name>.

published.py [--at-once N] [NAME...]   : those not proven yet, the hardest first"""
import argparse
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

from common import DATA, FORGE, ask, filled, quota, rows

from fcsim.forge.puzzles.position import published_design

# Set-ups held against the picture they were published as (2026-12-25), after a solver called each of them unwinnable; eight had
# lost lands, a hand, tokens or life totals on their way into Forge and are put right in its files.
COMPARED = """PS_LCI2 PS_HOU3 PS_HOU7 PS_RVR2 PS_ECL1 PS_WAR9 PS_M194 PS_DMU4 PS_SOS3 PS_MOM3 PS_GRN5 PS_KHM3 PS_MH31 PS_RNA1
PS_DOM9 PS_XLN9 PS_UMA PS_AER1 PS_AFR1 PS_DOM8 PS_RNA2 PS_RNA9""".split()
SURE = """The set-up was compared with the published picture and is right, and people have solved it: if it looks unwinnable, a card does
something you have not thought of."""

BRIEF = """Solve a published Magic: The Gathering puzzle, and prove the solution in a rules engine.

You are the player to move ("me"), at the start of the phase given. Win before the opponent takes a turn, whatever the opponent does: they
choose their blocks, use what they can activate or cast, and answer the choices your cards give them as well as can be. You know both
hands. The puzzle was published as solvable; the line is long and hard to see, the obvious ones fall short.

What was published with it: @TOLD@

The position, as the engine deals it ("p0" is you, "p1" the opponent; Forge's notation: "|Counters:P1P1=2", "|Attaching:3" with "|Id:3", and so on):
@BOARD@
Libraries that
were not described hold filler cards that do not matter. @SURE@

@TOOLS@

The file @NAME@.json holds your line and your answers to the opponent's other defences:
{"pzl": "@NAME@",
 "play": ["Cast Reckless Charge", "Hill Giant", "Pass", "Hill Giant 6/3: Attack + Grizzly Bears 2/2: Attack", "Cast Shock", "opponent"],
 "answers": [{"they": ["Wall of Air 1/5: Block Hill Giant"], "play": ["..., the whole line again from the start, as it goes against this defence"]}]}
@LINE@

HOW TO GO ABOUT IT. Read the cards, then think the position through before you try anything: what each piece can do besides the obvious, what
is one short in the plain lines, which odd card is there for a reason. Work out what the opponent can do to stop your line and what you do
then; put their two or three best defences into "answers". When the lines win with `play`, prove the position (400 seconds). NOT A WIN shows
how the opponent survives: answer that defence, or change the line. NOT SETTLED means the engine did not get through; add the answers to more
defences and try again. Some puzzles do not work in this engine (a card behaves differently, something of the set-up is missing); if you are
sure of that, say exactly what is wrong. Give up after about forty tries.

When you are done, answer with one JSON object and nothing else:
{"name": "@NAME@", "won": true or false (what the last proof said), "solution": "the idea and the line in a few sentences", "problem": "what is in the way, if it was not won"}
"""


def proven() -> set[str]:
    old = {r["key"] for r in rows("published.jsonl") if r.get("won") and (r.get("checked") or [0])[0]}
    return old | {r["name"] for r in rows("tested.jsonl") if r["by"] == "pub"}


def one(name: str) -> None:
    out = DATA / "published" / f"{name}.json"
    if out.exists() or name in proven() or not quota():
        return
    d = published_design(name)
    filled_up = [line for line in d["position"]["board"] if line.startswith(("p0library", "p1library")) and "Opt" in line and len(set(line.split("=")[1].split(";"))) < 8]
    board = "\n".join(line for line in d["position"]["board"] if "command=" not in line and line not in filled_up)
    began = time.time()
    told = ask(filled(BRIEF, TOLD=d["idea"] or "nothing", BOARD=board, SURE=SURE if name in COMPARED else "").replace("@NAME@", name), "pub", name, 100)
    if isinstance(told, str):
        return print(time.strftime("%H:%M"), f"{name}: {told}", flush=True)
    out.write_text(json.dumps(told, indent=1))
    print(time.strftime("%H:%M"), f"{name}: {'PROVEN' if name in proven() else 'not proven'} in {(time.time() - began) / 60:.0f} minutes; "
          f"{(told.get('problem') or told.get('solution') or '')[:220]}", flush=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--at-once", type=int, default=3)
    p.add_argument("names", nargs="*")
    a = p.parse_args()
    (DATA / "published").mkdir(exist_ok=True)
    names = a.names
    if not names:
        rank = {}
        for path in sorted((FORGE / "forge-gui/res/puzzle").glob("*.pzl")):
            about = dict(re.findall(r"^(\w+):(.*)$", path.read_text(errors="replace").split("[state]")[0], re.M))
            if about.get("Goal", "").strip() == "Win" and about.get("Turns", "").strip() == "1" and "HumanControl" not in about:
                rank[path.stem] = ["Mythic", "Rare", "Uncommon"].index(d) if (d := about.get("Difficulty", "").strip()) in ("Mythic", "Rare", "Uncommon") else 1
        names = sorted(rank)
        random.Random(5).shuffle(names)
        names.sort(key=rank.get)
    done = proven()
    retold = {r.get("forge") for r in json.loads((DATA / "columns/columns.json").read_text()).values()}  # with their solutions
    names = [n for n in names if n not in done and n not in retold]
    print(len(names), "to solve", flush=True)
    with ThreadPoolExecutor(a.at_once) as pool:
        list(pool.map(one, names))


if __name__ == "__main__":
    main()
