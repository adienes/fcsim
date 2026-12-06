"""Find low-count cards whose triggered EFFECT matches a known combo piece's, from another trigger point.

usage: python3 -I effect_twins.py [--known-min 10] [--query-max 2] [--before 2025-01-01]
                                  [--sim 0.5] [--known-from sb_top.jsonl] [--grep REGEX]
                                  [--common-ok]

Infernal Captor is the model: its exploit trigger has Zealous Conscripts' enters effect word for
word. Each ability is split into a trigger clause (to the first comma; for an activated ability, the
cost before the colon) and an effect. Effects are loosened as in role-swaps' lookalikes.py (own name
and "this creature" to ~, mana symbols, numbers and colour words to placeholders) and compared as
word-3-gram sets (Jaccard). A pair is kept when the effects are alike and the trigger points differ
by triggers.py's classifier; with --common-ok the query side may also use a common trigger point.
The known side is every card in at least --known-min Spellbook combos (or the pieces of the combos
in --known-from); the query side is every card in at most --query-max, first printed before
--before when given.
"""
import collections, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import triggers as T  # noqa: E402

TRIG = re.compile(r"^(?:[A-Z][\w' ]+ — )?((?:When|Whenever|At)\b[^,]*),\s*(.*)$")
ACT = re.compile(r"^([^:\"]{1,80}):\s*(.*)$")


def loose(a):
    a = a.lower()
    a = re.sub(r"\{[wubrgcs]\}|\{[wubrg]/[wubrgp]\}|\{\d+/[wubrg]\}", " {m} ", a)
    a = re.sub(r"\{\d+\}|\{x\}", " {n} ", a)
    a = re.sub(r"\b(white|blue|black|red|green|colorless)\b", "colour", a)
    a = re.sub(r"\b(\d+|one|two|three|four|five|six|seven|x)\b", "n", a)
    a = re.sub(r"[^a-z0-9{}~+/\- ]", " ", a)
    return a.split()


def shingles(words, k=3):
    return {" ".join(words[i:i + k]) for i in range(len(words) - k + 1)} if len(words) >= k else set()


def split_abilities(c):
    """yield (kind, trigger_point, clause, effect, shingles)"""
    for line in T.norm_text(c).split("\n"):
        line = line.strip()
        for sent in re.split(r"(?<=\.) (?=(?:When|Whenever|At) )", line):
            m = TRIG.match(sent)
            if m:
                clause, eff = m.group(1), m.group(2)
                kind, tp = "trig", T.classify_trigger(clause)
            else:
                m = ACT.match(sent)
                if not m or not re.search(r"\{|tap|sacrifice|discard|exile|pay|remove", m.group(1), re.I):
                    continue
                clause, eff = m.group(1), m.group(2)
                kind, tp = "act", "activated"
            sh = shingles(loose(eff))
            if len(sh) >= 3:
                yield kind, tp, clause, eff, sh


def arg(name, default=None, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def main():
    known_min = arg("--known-min", 10, int)
    query_max = arg("--query-max", 2, int)
    before = arg("--before", "", str)
    sim_min = arg("--sim", 0.5, float)
    grep = arg("--grep", "")
    common_ok = "--common-ok" in sys.argv
    known_file = arg("--known-from", "")
    known_names = None
    if known_file:
        known_names = set()
        for line in open(known_file):
            known_names.update(json.loads(line)["cards"])
    vc = T.load_counts()
    known, query = [], []
    for c in T.cards():
        n = vc.get(c["name"], vc.get(c["name"].split(" // ")[0], 0))
        c["_vc"] = n
        ab = list(split_abilities(c))
        if not ab:
            continue
        c["_ab"] = ab
        if n >= known_min and (known_names is None or c["name"] in known_names):
            known.append(c)
        if n <= query_max and (not before or c.get("released_at", "") < before):
            query.append(c)
    df = collections.Counter()
    index = collections.defaultdict(list)
    for ki, c in enumerate(known):
        for ai, a in enumerate(c["_ab"]):
            for s in a[4]:
                df[s] += 1
                index[s].append((ki, ai))
    out = []
    for c in query:
        best = {}
        for kind, tp, clause, eff, sh in c["_ab"]:
            if kind != "trig":
                continue
            if tp in T.COMMON and not common_ok:
                continue
            hits = collections.Counter()
            for s in sh:
                if df[s] > 600:
                    continue
                for key in index.get(s, ()):
                    hits[key] += 1
            for (ki, ai), h in hits.items():
                if h < 2:
                    continue
                kc = known[ki]
                if kc["name"] == c["name"]:
                    continue
                kkind, ktp, kclause, keff, ksh = kc["_ab"][ai]
                if ktp == tp:
                    continue
                sim = len(sh & ksh) / len(sh | ksh)
                if sim < sim_min:
                    continue
                if grep and not re.search(grep, eff + " " + keff, re.I):
                    continue
                k = kc["name"]
                if k not in best or best[k][0] < sim:
                    best[k] = (sim, tp, clause, eff, ktp, kclause, keff, kc)
        for k, v in best.items():
            out.append((v[0], c, v))
    out.sort(key=lambda r: (-r[0], r[1]["name"]))
    for sim, c, (s, tp, clause, eff, ktp, kclause, keff, kc) in out:
        print(f"{sim:.2f}  {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost', '')} "
              f"{c.get('released_at', '')[:7]} vc={c['_vc']}] <{tp}>  ~  {kc['name']} "
              f"[{''.join(kc.get('color_identity', []))} vc={kc['_vc']}] <{ktp}>")
        print(f"      new:   {clause}, {eff[:200]}")
        print(f"      known: {kclause}{',' if ktp != 'activated' else ':'} {keff[:200]}")


if __name__ == "__main__":
    main()
