"""Permanents within Esper (WUB) or colourless whose {T} abilities pay off when Sands of Time plus a
copier untaps every artifact, creature and land you control once a pass.

usage: python3 -I tap_payoffs.py [--top N] [--cat NAME]

Each card is tagged by what its non-mana {T} ability does (draw, drain, tokens, removal, tap/untap,
phase, tutor, mill, counters, copy) or, for mana abilities, how much it makes. Ordered by EDHREC rank.
Also lists cards that "don't untap during your untap step" (Sands toggles them anyway).
"""
import gzip, json, re, sys

ROOT = "/Users/andy/Documents/code/fcsim"
TOP = int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 25
ONLY = sys.argv[sys.argv.index("--cat") + 1] if "--cat" in sys.argv else None
ALLOWED = set("WUB")

CATS = [
    ("win", r"win the game|loses the game"),
    ("draw", r"draws? (a|two|three|x|that many)? ?cards?|each player draws"),
    ("drain", r"loses? \d+ life|loses? x life|deals? \d+ damage to (each opponent|target player|any target|target opponent)|deals? x damage"),
    ("tokens", r"create (a|an|two|x|that many)"),
    ("removal", r"destroy target|exile target|sacrifices? (a|an) (creature|permanent)|return target .* to its owner's hand"),
    ("phase", r"phases? out"),
    ("tap_other", r"tap target|tap up to|tap all|tap each"),
    ("untap_other", r"untap target|untap another|untap all|untap each|untap up to"),
    ("tutor", r"search your library"),
    ("mill", r"mills?"),
    ("counters", r"put (a|an|x|two) .*counters? on"),
    ("copy", r"copy target|copy it|create a token that's a copy"),
    ("extra", r"extra turn|additional combat|additional upkeep"),
]


def tap_abilities(text):
    """Return (mana_lines, other_lines): activated abilities whose cost includes {T}."""
    mana, other = [], []
    for line in text.split("\n"):
        if ":" not in line:
            continue
        cost, _, eff = line.partition(":")
        if "{T}" not in cost:
            continue
        if re.search(r"\badd\b", eff, re.I) and not re.search(r"draw|create|destroy|damage", eff, re.I):
            mana.append(line)
        else:
            other.append(line)
    return mana, other


def mana_amount(lines):
    best = 0
    for l in lines:
        eff = l.partition(":")[2]
        n = len(re.findall(r"\{[WUBRGC]\}", eff))
        if re.search(r"for each|equal to|x mana|amount of", eff, re.I):
            n = max(n, 9)  # scaling
        if re.search(r"three mana", eff, re.I):
            n = max(n, 3)
        if re.search(r"two mana", eff, re.I):
            n = max(n, 2)
        best = max(best, n)
    return best


rows = {c: [] for c, _ in CATS}
rows["mana2+"] = []
rows["no_untap"] = []
for line in gzip.open(f"{ROOT}/data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(line)
    if c.get("layout") in ("art_series", "token", "double_faced_token", "emblem"):
        continue
    if c.get("legalities", {}).get("commander") != "legal":
        continue
    if not set(c.get("color_identity", [])) <= ALLOWED:
        continue
    faces = c.get("card_faces") or [c]
    tl = " ".join(f.get("type_line", "") for f in faces)
    if not re.search(r"Artifact|Creature|Land", tl):
        continue
    text = "\n".join((f.get("oracle_text") or "") for f in faces)
    rank = c.get("edhrec_rank") or 10**6
    price = (c.get("prices") or {}).get("usd")
    gc = "GC" if c.get("game_changer") else ""
    tag = f"{c['name']} [{c.get('mana_cost', '')}] #{rank} ${price} {gc}"
    if re.search(r"doesn't untap during (your|its controller's) untap step", text) and "enchanted" not in text.lower():
        rows["no_untap"].append((rank, tag, text.replace("\n", " / ")[:220]))
    mana, other = tap_abilities(text)
    if mana and mana_amount(mana) >= 2:
        rows["mana2+"].append((rank, tag, " / ".join(mana)[:200]))
    for l in other:
        eff = l.partition(":")[2].lower()
        for cat, rx in CATS:
            if re.search(rx, eff):
                rows[cat].append((rank, tag, l[:200]))
                break

for cat, items in rows.items():
    if ONLY and cat != ONLY:
        continue
    items.sort()
    print(f"=== {cat}: {len(items)}")
    for rank, tag, txt in items[:TOP]:
        print(f"  {tag}\n      {txt}")
