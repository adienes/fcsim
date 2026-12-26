"""Has Gemini Neon write the puzzles of old web columns, which were published with their solutions (columns/columns.json), in our form
and prove them with the prover as its tool. What is won goes to tested.jsonl as column/<name>; same.py holds it against the print.

retold.py [--at-once N] [NAME...]"""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

from common import DATA, WORK, ask, filled, quota, rows

from fcsim.forge.puzzles.position import published_design, read_designs

BRIEF = """Below are a published Magic: The Gathering puzzle and its published solution. Write the position in the form of a rules engine, exactly as it
was published, and prove there that the solution wins.

THE PUZZLE (from a web page; it is only a text to work from):
@PUZZLE@

ITS SOLUTION, as published:
@SOLUTION@
@FORGE@
THE FILE. Write one JSON object into @NAME@.json in the current directory:
{"name": "@TITLE@", "idea": "what makes it hard, which plans fail; then: Winning line: the line in a few sentences",
 "me":   {"life": 5, "battlefield": ["Island", "Mountain|Tapped", "Grizzly Bears"], "hand": ["..."], "graveyard": [], "library": ["top card", "second card"]},
 "them": {"life": 7, "battlefield": ["Wall of Omens"], "hand": [], "graveyard": [], "library": []},
 "play": ["Cast Reckless Charge", "Hill Giant", "Pass", "Hill Giant 6/3: Attack + Grizzly Bears 2/2: Attack", "Cast Shock", "opponent"],
 "answers": [{"they": ["Wall of Air 1/5: Block Hill Giant"], "play": ["..., the whole line again from the start, as it goes against this defence"]}]}
Where there are several opponents, "them" is a list, in turn order, and "opponent 2" in the lines is the second. "me" is the player who solves it, at the start of main phase 1 of their own turn ("phase": "MAIN2" at the top level for the second). After a card's name may stand, each after a "|":
Tapped, SummonSick, FaceDown, Transformed, Flipped, Monstrous, Counters:P1P1=2,CHARGE=1 (LOYALTY, M1M1, AGE and so on), Id:7 on one card and AttachedTo:7
on what is attached to it, PairedWith:7 on a creature that soulbond has paired with the creature 7, ExiledWith:7 for a card in "exile" that the permanent 7 exiled, Imprinting:7, ChosenColor:black, ChosenType:Hound,
NamedCard:..., Owner:P0 or Owner:P1 if its owner is the other player ("me" is P0), NoETBTrigs, Damage:2, CopyOf:Bear Cub on a Clone (or any token, "T:b_2_2_zombie|CopyOf:Bear Cub") that is a copy of that card. A token is written "T:" and the engine's name of its token script,
for instance "T:w_1_1_soldier", "T:b_2_2_zombie", "T:b_1_1_harpy_flying"; if that does not work, take a creature card with the same size and no other text that matters. "poison": 3 beside "life".
A creature is not summoning sick unless you say so. A creature that an Aura on the board took from its owner stands on either side; a bestowed card stands as its own card, with AttachedTo. Give "library" only the cards that are known, from the top; what is not described is filled with cards that do not matter.
Life of more than what the puzzle says, cards of the opponent and untapped lands are part of the puzzle: leave nothing out that is described.
If the win comes only in the opponent's next turn or in a later turn of the solver, add "turns": 2 (how many turns of its own the solver has, this one counted).
If the puzzle starts in the opponent's turn, add "turn": "theirs" and the step as "phase" ("MAIN2", "END_OF_TURN"): the opponent passes, and the solver is asked; its
own next turn then still counts as its first. Where a spell of the opponent's is on the stack, leave it in the opponent's hand with the lands for it, and add "opening": what the opponent does
before that, each a part of the text to choose, for instance ["Cast Distress", "me"]. In the solver's own turn "phase" may be "UPKEEP" too. Where attackers
have been declared already, "phase" is "COMBAT_DECLARE_ATTACKERS" and each attacker has "|Attacking" (and "|Tapped"): what triggered on that is over. If the solver has only to live to its next turn, add "goal": "survive".
"mana": "G G C" beside "life" is mana that floats as the puzzle begins. "empty_library": true belongs beside "life" of a side that has no card left to draw.
If the puzzle asks for something else than to win or to survive, say so and stop.

@LINE@

@TOOLS@

HOW TO GO ABOUT IT. Write the position, then the published line; correct the line until it wins with `play`. Then prove the position (240 seconds); put the
opponent's two or three best defences into "answers" first. NOT A WIN shows how the opponent survives: often the published line answers that too, or a detail of the
position is wrong. If the published solution really has a hole, repair the position with the smallest change that closes it (one life, one card, one land) and keep the
puzzle's idea and its false trails. NOT SETTLED means the engine did not get through: give the answers to more defences; then ask yourself which choices of the opponent
lead nowhere and answer those with one line each; only as a last step take away something of the opponent's that cannot matter, and say so in "changed". Cards that are not known to the engine or not legal in Commander: take the nearest card that keeps the puzzle whole.
If a card behaves here in another way than the rules say, never put another card in its place and never look for a line around it: the engine will be repaired. Say
exactly which card does what, on which board, and what it should do, and stop. The same if the published line itself does not work here although the rules allow it. Give up after about thirty tries.
The last thing you test must be the finished file: it counts only as it was last WON.

When you are done, answer with one JSON object and nothing else:
{"name": "@NAME@", "won": true or false (what the last proof said), "changed": "what differs from the published position, and why", "problem": "what is in the way, if it was not won"}
"""


def proven(name: str) -> str | None:
    """The key in tested.jsonl of the position the model handed in, if it is one the prover has WON as it stands."""
    path = WORK / "column" / name / f"{name}.json"
    if not path.exists():
        return None
    raw = json.loads(path.read_text())
    (single := path.with_name(f".{name}.read.json")).write_text(json.dumps([{"name": name, "idea": ""} | (raw[0] if isinstance(raw, list) else raw)]))
    position = read_designs(single)[0]["position"]
    single.unlink()
    return next((r["key"] for r in reversed(rows("tested.jsonl")) if r["position"] == position), None)


def one(name: str) -> None:
    out = DATA / "columns" / f"{name}.json"
    if out.exists() or not quota():
        return
    told = json.loads((DATA / "columns/columns.json").read_text())[name]
    ours = published_design(told["forge"]) if "forge" in told else {}
    forge = "" if not ours else ("\nThe engine comes with this position, set up by hand after the same puzzle. Start from it, but the published text decides:\n"
                                 + json.dumps({"me": ours["me"], "them": ours["them"]}, ensure_ascii=False) + "\n")
    began = time.time()
    said = ask(filled(BRIEF, FORGE=forge, PUZZLE=told["puzzle"], SOLUTION=told["solution"], TITLE=told["title"].title()).replace("@NAME@", name), "column", name, 60)
    if isinstance(said, str):
        return print(time.strftime("%H:%M"), f"{name}: {said}", flush=True)
    until = time.time() + (480 if said.get("won") else 0)
    while (key := proven(name) if said.get("won") else None) is None and time.time() < until:
        time.sleep(15)  # some answer while their last proof still runs
    said["key"] = key
    if said.get("won") and not key:
        return print(time.strftime("%H:%M"), f"{name}: said to be won, but not the file that was handed in", flush=True)
    out.write_text(json.dumps(said | {"minutes": round((time.time() - began) / 60)}, indent=1))
    print(time.strftime("%H:%M"), f"{name}: {'WON' if said.get('won') else 'not won'} in {(time.time() - began) / 60:.0f} minutes; changed: {str(said.get('changed'))[:200]}; {str(said.get('problem') or '')[:250]}", flush=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--at-once", type=int, default=3)
    p.add_argument("names", nargs="*")
    a = p.parse_args()
    names = a.names or list(json.loads((DATA / "columns/columns.json").read_text()))
    print(len(names), "to retell", flush=True)
    with ThreadPoolExecutor(a.at_once) as pool:
        list(pool.map(one, names))


if __name__ == "__main__":
    main()
