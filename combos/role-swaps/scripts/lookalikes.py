"""Pair cards Spellbook barely knows with known combo pieces whose abilities read alike.

usage: python3 -I lookalikes.py [--known-min 10] [--query-max 2] [--since 2025-01-01] [--sim 0.45]
                                [--all-text] [--grep REGEX] [--rare N]
                                [--known-from sb_top.jsonl]

Each card is split into abilities (one per line and face), reminder text dropped, its own name and
"this creature" replaced by ~, then loosened: mana symbols, numbers and colour words become
placeholders. Abilities are compared as sets of word 3-grams (Jaccard). The known side is every
Commander-legal card in at least --known-min Spellbook combos; the query side is every card in at
most --query-max, optionally first printed on or after --since (reprint false). Only abilities that
touch a loop resource are compared unless --all-text. Variant counts come from sb_allcards.py's
output; a card missing from it has fewer combos than that run's floor.

Prints one block per (lookalike, known piece) pair, best similarity first.
"""
import collections, gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")

RESOURCE = re.compile(
    r"\badd\b|untap|cop(y|ies)|exile[^.]*return|return[^.]*to the battlefield|less to|costs? \{|"
    r"whenever you cast|whenever [^.]* cast|treasure|sacrifice|counters? on|whenever[^.]*enters|"
    r"whenever[^.]*dies|becomes tapped|activated abilit|gain[s]? life|loses? life|token|draws?|"
    r"\{q\}|win the game|lose the game|extra (turn|combat)|damage|mana|graveyard|library|"
    r"phase|blink|flash|haste|instead|twice|double|for each|any number", re.I)


def faces(c):
    return c.get("card_faces") or [c]


def norm(text, name):
    names = {name}
    for n in name.split(" // "):
        names.add(n)
        names.add(n.split(",")[0])
    t = re.sub(r"\([^)]*\)", "", text)
    for n in sorted(names, key=len, reverse=True):
        if n and len(n) > 2:
            t = t.replace(n, "~")
    t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|card|vehicle|spacecraft|equipment|aura)\b",
               "~", t, flags=re.I)
    return t


def loose(a):
    a = a.lower()
    a = re.sub(r"\{[wubrgcs]\}|\{[wubrg]/[wubrgp]\}|\{\d+/[wubrg]\}", " {m} ", a)
    a = re.sub(r"\{\d+\}|\{x\}", " {n} ", a)
    a = re.sub(r"\b(white|blue|black|red|green|colorless)\b", "colour", a)
    a = re.sub(r"\b(\d+|one|two|three|four|five|six|seven|x)\b", "n", a)
    a = re.sub(r"[^a-z0-9{}~+/\- ]", " ", a)
    return a.split()


def shingles(words, k=3):
    if len(words) < k:
        return set()
    return {" ".join(words[i:i + k]) for i in range(len(words) - k + 1)}


def load_counts():
    vc = {}
    if COUNTS.exists():
        for line in COUNTS.open():
            d = json.loads(line)
            vc[d["name"]] = d["variantCount"]
            vc[d["name"].split(" // ")[0]] = d["variantCount"]
    return vc


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def main():
    known_min = arg("--known-min", 10, int)
    query_max = arg("--query-max", 2, int)
    since = arg("--since", "", str)
    sim_min = arg("--sim", 0.45, float)
    grep = arg("--grep", "", str)
    all_text = "--all-text" in sys.argv
    rare = arg("--rare", 10**9, int)  # drop abilities whose loose text appears on >= this many cards
    known_file = arg("--known-from", "", str)  # jsonl of combos (sb_top.py output): known side = their pieces
    known_names = None
    if known_file:
        known_names = set()
        for line in open(known_file):
            known_names.update(json.loads(line)["cards"])
    vc = load_counts()
    known, query = [], []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        n = vc.get(c["name"], vc.get(c["name"].split(" // ")[0], 0))
        c["_vc"] = n
        abil = []
        for f in faces(c):
            for ln in norm(f.get("oracle_text", ""), c["name"]).split("\n"):
                ln = ln.strip()
                if len(ln.split()) < 6:
                    continue
                if not all_text and not RESOURCE.search(ln):
                    continue
                lw = loose(ln)
                sh = shingles(lw)
                if len(sh) >= 3:
                    abil.append((ln, sh, " ".join(lw)))
        if not abil:
            continue
        c["_abil"] = abil
        if n >= known_min and (known_names is None or c["name"] in known_names):
            known.append(c)
        if n <= query_max and (not since or (c.get("released_at", "") >= since and not c.get("reprint"))):
            query.append(c)
    keyfreq = collections.Counter()
    for c in {id(c): c for c in known + query}.values():
        for ln, sh, key in c["_abil"]:
            keyfreq[key] += 1
    for c in known + query:
        c["_abil"] = [a for a in c["_abil"] if keyfreq[a[2]] < rare]
    df = collections.Counter()
    index = collections.defaultdict(list)
    for ki, c in enumerate(known):
        for ai, (ln, sh, key) in enumerate(c["_abil"]):
            for s in sh:
                df[s] += 1
                index[s].append((ki, ai))
    out = []
    for c in query:
        best = {}
        for ln, sh, key in c["_abil"]:
            hits = collections.Counter()
            for s in sh:
                if df[s] > 400:
                    continue
                for key in index.get(s, ()):
                    hits[key] += 1
            for (ki, ai), h in hits.items():
                if h < 2:
                    continue
                kc = known[ki]
                if kc["name"] == c["name"]:
                    continue
                kln, ksh, kkey = kc["_abil"][ai]
                sim = len(sh & ksh) / len(sh | ksh)
                if sim < sim_min:
                    continue
                if grep and not (re.search(grep, ln, re.I) or re.search(grep, kln, re.I)):
                    continue
                k = kc["name"]
                if k not in best or best[k][0] < sim:
                    best[k] = (sim, ln, kln, kc)
        for k, (sim, ln, kln, kc) in best.items():
            out.append((sim, c, kc, ln, kln))
    out.sort(key=lambda r: (-r[0], -r[2]["_vc"]))
    for sim, c, kc, ln, kln in out:
        print(f"{sim:.2f}  {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost', '')} "
              f"{c.get('released_at', '')[:7]} vc={c['_vc']}]  ~  {kc['name']} "
              f"[{''.join(kc.get('color_identity', []))} {kc.get('mana_cost', '')} vc={kc['_vc']}]")
        print(f"      new:   {ln[:220]}")
        print(f"      known: {kln[:220]}")


if __name__ == "__main__":
    main()
