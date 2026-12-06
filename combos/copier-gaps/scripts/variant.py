"""Print saved Spellbook variants in full by id: python3 -I variant.py COMBOS.json ID [ID ...]"""
import json, sys

data = json.load(open(sys.argv[1]))
byid = {v["id"]: v for vs in data.values() for v in vs}
for i in sys.argv[2:]:
    v = byid.get(i)
    if not v:
        print(i, "not saved"); continue
    print(f"### {v['id']} pop{v['pop']} [{v['identity']}] {' + '.join(v['cards'])}")
    if v["requires"]:
        print("REQ:", "; ".join(v["requires"]))
    print("PRE:", v["prereq"].replace("\n", " "))
    print("STEPS:\n  " + v["steps"].replace("\n", "\n  "))
    print("PRODUCES:", ", ".join(v["produces"]))
    print()
