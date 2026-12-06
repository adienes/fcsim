"""For each saved copier combo, print the step sentences that mention the copier, to see what it copies.

usage: python3 -I combos/copier-gaps/scripts/roles.py COMBOS.json "Copier" [short-name] [--dedupe]
--dedupe groups variants whose copier step text is identical after removing card names of the
  variable piece (prints one representative per distinct role text).
"""
import json, re, sys


def main():
    data = json.load(open(sys.argv[1]))
    name = sys.argv[2]
    short = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else name.split(",")[0]
    seen = {}
    for v in sorted(data[name], key=lambda v: -(v["pop"] or 0)):
        steps = [s.strip() for s in v["steps"].split("\n") if short.lower() in s.lower()]
        key = " / ".join(steps)
        for c in v["cards"]:
            if c != name:
                key = key.replace(c, "*").replace(c.split(",")[0], "*")
        seen.setdefault(key, []).append(v)
    for key, vs in seen.items():
        v = vs[0]
        print(f"## {v['id']} pop{v['pop']} [{v['identity']}] {' + '.join(v['cards'])}"
              + (f" | REQ {'; '.join(v['requires'])}" if v["requires"] else "") + f"  (+{len(vs)-1} like it)")
        pr = v["prereq"].strip(" |").replace("\n", " ")
        if pr:
            print("   PRE:", pr[:400])
        for s in [s.strip() for s in v["steps"].split("\n") if short.lower() in s.lower()][:4]:
            print("   *", s[:300])


if __name__ == "__main__":
    main()
