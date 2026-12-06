"""Print a copier's saved Spellbook variants compactly.

usage: python3 -I combos/copier-gaps/scripts/show_combos.py COMBOS.json "Copier" [--steps N] [--grep REGEX]
"""
import json, re, sys


def main():
    data = json.load(open(sys.argv[1]))
    name = sys.argv[2]
    n = int(sys.argv[sys.argv.index("--steps") + 1]) if "--steps" in sys.argv else 0
    rx = re.compile(sys.argv[sys.argv.index("--grep") + 1], re.I) if "--grep" in sys.argv else None
    for v in sorted(data[name], key=lambda v: -(v["pop"] or 0)):
        line = (f"{v['id']} pop{v['pop']} [{v['identity']}] {' + '.join(v['cards'])}"
                + (f" | REQ {'; '.join(v['requires'])}" if v["requires"] else "")
                + f" | -> {', '.join(v['produces'][:4])}")
        if rx and not rx.search(line + v["steps"] + v["prereq"]):
            continue
        print(line)
        if n:
            print("    prereq:", v["prereq"][:300].replace("\n", " "))
            print("    steps:", v["steps"][:n].replace("\n", " | "))


if __name__ == "__main__":
    main()
