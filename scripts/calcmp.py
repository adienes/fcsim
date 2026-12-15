"""Compare two pilots on the same pods: paired wins and pilot-quality measures. Usage: calcmp.py LABEL=GLOB [LABEL=GLOB ...]"""
import glob, json, re, sys, statistics as st
from collections import Counter
def games(pattern):
    out = {}
    for d in glob.glob(pattern + "/*/games/game-001"):
        try: r = json.load(open(d + "/result.json"))
        except Exception: continue
        out[r["seed"]] = (d, r)
    return out
def quality(d, r):
    g = next(s for s in r["stats"]["seats"] if s["name"] == "Gandalf")
    L = open(d + "/log.txt", errors="replace").read().splitlines()
    trig = cast = 0
    for i, l in enumerate(L):
        if l.startswith("Gandalf triggered Gandalf, Party Guest"):
            trig += 1
            cast += any(re.match(r"Gandalf cast ", k) for k in L[i + 1:i + 6])
    first = next((row["round"] for row in (g.get("turns_log") or []) if row.get("combat_board") and any("Gandalf, Party Guest" in x for x in row["combat_board"])), None)
    ext = sum(1 for l in L if re.search(r" - Gandalf takes an extra turn after this one\.", l))
    return dict(trig=trig, cast=cast, spells=g.get("spells_cast") or 0, first=first, extra=ext,
                calls=(r.get("llm") or {}).get("calls") or 0, cost=(r.get("llm") or {}).get("estimated_cost_usd") or 0,
                secs=r["elapsed_ms"] / 1000, fallbacks=g.get("ai_fallbacks") or 0, dropped=sum((g.get("dropped_casts") or {}).values()))
sets = {}
for arg in sys.argv[1:]:
    lab, pat = arg.split("=", 1); sets[lab] = games(pat)
labs = list(sets)
for lab in labs:
    gs = sets[lab]; q = [quality(d, r) for d, r in gs.values()]
    w = sum(r.get("winner") == "Gandalf" for _, r in gs.values())
    f = [x["first"] for x in q if x["first"]]
    print(f"{lab:>8}: {len(gs)} games, won {w}; trigger cast {sum(x['cast'] for x in q)}/{sum(x['trig'] for x in q)} "
          f"({sum(x['cast'] for x in q)/max(1,sum(x['trig'] for x in q)):.0%}); spells/game {st.mean(x['spells'] for x in q):.1f}; "
          f"Gandalf in play by round {st.median(f) if f else '-'} (median); extra turns {sum(x['extra'] for x in q)}; "
          f"calls/game {st.mean(x['calls'] for x in q):.0f}; ${sum(x['cost'] for x in q):.2f}; wall/game {st.median(x['secs'] for x in q):.0f}s; "
          f"fallbacks {sum(x['fallbacks'] for x in q)}, dropped {sum(x['dropped'] for x in q)}")
if len(labs) == 2:
    a, b = labs; common = sorted(set(sets[a]) & set(sets[b]))
    c = Counter((sets[a][s][1].get("winner") == "Gandalf", sets[b][s][1].get("winner") == "Gandalf") for s in common)
    print(f"paired on {len(common)} pods: both won {c[(True, True)]}, only {a} {c[(True, False)]}, only {b} {c[(False, True)]}, neither {c[(False, False)]}")
