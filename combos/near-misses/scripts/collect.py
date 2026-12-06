"""Print every near miss logged by the earlier searches, to rebuild the near-miss table.

usage: python3 -I collect.py

For each combos/*/findings.md it prints the "Near misses" section (up to the next "## " heading),
and for each combos/*/seeds.md the lines that mention a missing piece or a loop that falls short.
"""
import glob, os, re

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
MARK = re.compile(r"missing|breaks? even|break-even|one short|next search|short a pass|"
                  r"loses? \{|[−-]\d a pass|needs? an? (untapper|outlet)|near miss", re.I)

for path in sorted(glob.glob(os.path.join(ROOT, "*", "findings.md"))):
    if "near-misses" in path:
        continue
    text = open(path).read()
    m = re.search(r"^## Near misses.*?(?=^## |\Z)", text, re.M | re.S)
    if m:
        print(f"===== {os.path.relpath(path, ROOT)}\n{m.group(0).strip()}\n")

for path in sorted(glob.glob(os.path.join(ROOT, "*", "seeds.md"))):
    if "near-misses" in path:
        continue
    hits = [f"  {i}: {l.rstrip()}" for i, l in enumerate(open(path), 1) if MARK.search(l)]
    if hits:
        print(f"===== {os.path.relpath(path, ROOT)}")
        print("\n".join(hits) + "\n")
