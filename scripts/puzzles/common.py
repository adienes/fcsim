"""What the scripts here share: where things are, the Gemini runs that solve puzzles, and how a line is written for the prover.

The data, solutions among it, stays in games/puzzles, which is not kept in git:
  columns/        puzzles of old web columns with their printed solutions (columns.json), what came of each, and changed.json: 91 of
                  128 were won as Gemini retold them, each then held against the print (the scripts went when that was done)
  published/      what came of each puzzle that comes with Forge
  tested.jsonl    every position that was proved, with its strategy; candidates.py makes the suite's candidates of it
  build           names the build of the bridge that is used; written once a repair is tested
"""
import json
import os
import re
import subprocess
from pathlib import Path

from fcsim.files import read_lines

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA, WORK = ROOT / "games/puzzles", ROOT / "games/puzzles/work"
FORGE = Path(os.environ.setdefault("FCSIM_FORGE_DIR", str(Path.home() / "Documents/code/forge-fcsim")))
os.environ.setdefault("FCSIM_DATA", str(ROOT / "data"))
os.chdir(ROOT)
NEON, FLOOR = "gemini-4-neon-high", 20  # nothing new is begun with less than FLOOR per cent of the week's limit left
CARD, TEST = HERE / "tools/card", HERE / "tools/test"


def build() -> str:
    """The build to use now: these scripts run for days, and a repair may come in between."""
    return (DATA / "build").read_text().strip()


def rows(name: str) -> list[dict]:
    return read_lines(DATA / name)


def quota() -> bool:
    told = subprocess.run(["agy", "usage"], capture_output=True, text=True).stdout
    week = re.search(r"Gemini Models\s+Weekly Limit Remaining\s+(\d+)%", told)
    return not week or int(week[1]) > FLOOR


def ask(prompt: str, by: str, name: str, minutes: int) -> dict | str:
    """Gives Gemini Neon a puzzle to work on, in a folder of its own: the JSON object it ends with, or why there is none."""
    here = WORK / by / name
    here.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(["agy", "-p", prompt, "--model", NEON, "--dangerously-skip-permissions", "--print-timeout", f"{minutes}m"],
                          capture_output=True, text=True, cwd=here, env={**os.environ, "PUZZLE_BY": by, "FCSIM_BRIDGE": build()})
    (WORK / by / f"{name}.txt").write_text(done.stdout + "\n" + done.stderr)
    try:
        return json.loads(done.stdout[done.stdout.rindex('{"name"'):done.stdout.rindex("}") + 1])
    except ValueError as exc:
        return f"no answer to use ({exc}): {(done.stdout + done.stderr)[-200:]}"


def filled(brief: str, **what: str) -> str:
    for k, v in ({"LINE": LINE, "TOOLS": TOOLS} | what | {"CARD": str(CARD), "TEST": str(TEST)}).items():
        brief = brief.replace(f"@{k}@", v)
    return brief


LINE = """"play" is the line against an opponent who does nothing. Each item is a part of the text of the answer to choose; "opponent" or "me" is a player as a
target; "Pass" lets the stack resolve or goes on to the next step; "A + B" where several things are chosen at once ("only A + B attack": these and no
others; "A attacks opponent 1 + B attacks opponent 2" where there are several to attack; "A blocks B"). What no item fits is passed, or answered with the first option there is. Before an item, "then " waits until the stack is empty, "in answer "
until something is on it, "after blocks " and "after combat " until then, "in their turn " until the opponent's turn, and "to theirs " until the
opponent has done what "they" says. In "answers", "they" says what the opponent does, in the same way. If lands are to be tapped before their mana is
needed, or it matters which land pays for what, add "tap_by_hand": true and items like "Activate Swamp". Where floating mana of several colours could
pay, you are asked: "keep {R}". Of targets or cards to choose, exactly those you name are chosen."""

TOOLS = """TOOLS. Two commands; run no others, and read or write no files but the ones you make in the current directory.
  @CARD@ "Name One" "Name Two" ...     the exact text of cards. Look up EVERY card of the position first, never trust your memory
  @TEST@ @NAME@.json play               plays your line out in the engine, once, and tells every question on the way with all the answers there were.
                                        It takes seconds: use it as often as you like, also to try how the engine handles a single interaction
  @TEST@ @NAME@.json [seconds]           plays the position out against every defence, looking along your lines first (up to 400 seconds)"""
