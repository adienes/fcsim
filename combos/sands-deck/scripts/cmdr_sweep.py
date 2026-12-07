"""Sweep every legal commander within WUB for fit with the Sands of Time and Starving Revenant +
Lich's Mastery engines.

usage:
  python3 -I cmdr_sweep.py OUTDIR            # dump candidates (fcsim cards search) and tag them
  python3 -I cmdr_sweep.py OUTDIR --show TAG # list the commanders carrying a tag, one line each

Run from the repository root (it calls `uv run fcsim cards search`). Writes OUTDIR/all.json,
OUTDIR/bg.json and OUTDIR/tagged.json. The tags are regular expressions over oracle text; they
only narrow the field for reading, they decide nothing.
"""
import json, re, subprocess, sys
from collections import Counter
from pathlib import Path

TAGS = {
    # Sands loop: anything repeated once per untap in your upkeep
    "tap_ability": r"\{t\}(, [^:]*)?:",
    "untap_text": r"\buntap",
    "untap_trigger": r"whenever [^.]* becomes untapped|whenever you untap",
    "upkeep": r"upkeep",
    "no_untap": r"(doesn't|don't|can't|do not) untap|skip[s]? (their|your|its) untap",
    "mana_sink_x": r"\{x\}[^.]*:",
    "mana_ability_cost": r"(^|\n)\{[0-9wubcx/p]+\}(\{[0-9wubcx/p]+\})*(, [^:]*)?:",
    "copy_ability": r"copy (target|that|it|each|the next)[^.]*abilit",
    "colorless_matters": r"colorless",
    "artifact_matters": r"artifact",
    # parity breakers
    "flash_or_opp_turn": r"flash|during (each|an) opponent's turn|on each opponent's turn|at the beginning of each (opponent's |player's )?(end step|upkeep)",
    "tapped_punish": r"(tapped (creature|permanent|land|artifact)s? (an? )?(opponent|your opponents)|each opponent[^.]*tapped|untapped (creatures|permanents|lands) (your )?opponents)",
    "tapper": r"tap (target|up to|all|each)",
    "life_as_mana": r"pay (\d+|x) life|\{[wub]/p\}",
    "cost_reduce": r"cost[s]? (\{\d\}|\d|x|that much) less|costs? less",
    "vigilance": r"vigilance",
    # draw/drain engine
    "draw_trigger": r"whenever (you|a player|an opponent|each opponent|another player) draws?",
    "drain": r"(loses?|lose) (\d+|x|that much|life equal)",
    "lifegain_trigger": r"whenever you gain life|if you would gain life",
    "lifegain": r"gains? (\d+|x|that much) life|lifelink",
    "draw": r"draws? (a|two|three|x|that many|\d+) cards?",
    "cant_lose": r"can't lose the game|don't lose the game",
    "win": r"win(s)? the game",
    "library_empty": r"library (has no|is empty)|no cards in (your|their) library",
    # stax
    "stax": r"can't cast|can't (be )?activate|skips?|costs? (\{\d\}|\d|x) more|can't draw more|each player sacrifices|can't search|can't gain life|enter(s)? tapped|can't attack|can't block|can't untap",
    "symmetric": r"each player|all players|each opponent",
}
COMPILED = {k: re.compile(v, re.I | re.M) for k, v in TAGS.items()}


def search(q, out):
    r = subprocess.run(["uv", "run", "fcsim", "cards", "search", q, "--limit", "5000", "--json"],
                       capture_output=True, text=True, check=True)
    out.write_text(r.stdout)
    return json.loads(r.stdout)


def main():
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    if "--show" in sys.argv:
        tag = sys.argv[sys.argv.index("--show") + 1]
        rows = json.loads((outdir / "tagged.json").read_text())
        for c in rows:
            if tag in c["tags"]:
                txt = c["text"].replace("\n", " / ")
                print(f"{c['name']} [{c['color_identity'] or 'C'}] {c['mana_cost']} edh#{c['edhrec_rank']}"
                      f"{' GC' if c['game_changer'] else ''} :: {txt}")
        return
    cmd = search("is:commander id<=wub", outdir / "all.json")
    bg = search("t:background id<=wub", outdir / "bg.json")
    names = {c["name"] for c in cmd["cards"]}
    pool = cmd["cards"] + [c for c in bg["cards"] if c["name"] not in names]
    for c in pool:
        t = c.get("text") or ""
        c["tags"] = [k for k, rx in COMPILED.items() if rx.search(t)]
    (outdir / "tagged.json").write_text(json.dumps(pool, indent=1))
    print(f"{len(cmd['cards'])} commanders + {len(pool) - len(cmd['cards'])} Backgrounds = {len(pool)}")
    print("by identity:", dict(Counter(c["color_identity"] or "C" for c in pool)))
    print("tag counts:", dict(Counter(t for c in pool for t in c["tags"])))


if __name__ == "__main__":
    main()
