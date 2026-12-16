"""Plain LLM pilot against the same pilot with simulated facts on its options, on the same pods (run_batch.py output).
Usage: tally_facts.py PLAIN_DIR FACTS_DIR (each a games/<run> directory)

Paired wins with the SE of the difference, Gandalf's trigger cast rate, the casts of the cards named in CARDS, how often
the pilot took the option the simulation rated highest (by kind of decision, with examples where it did not), and cost,
time and fallbacks per game."""
import glob, json, math, re, statistics as st, sys
from collections import Counter

CARDS = ["Surge to Victory", "Savage Beating", "Narset's Reversal"]


def games(root):
    out = {}
    for d in glob.glob(root + "/*/games/game-001"):
        try:
            r = json.load(open(d + "/result.json"))
        except Exception:
            continue
        if r.get("stopped") or r.get("error"):
            continue
        out[r["seed"]] = (d, r)
    return out


def measures(d, r):
    g = next(s for s in r["stats"]["seats"] if s["name"] == "Gandalf")
    lines = open(d + "/log.txt", errors="replace").read().splitlines()
    trig = cast = 0
    for i, line in enumerate(lines):
        if line.startswith("Gandalf triggered Gandalf, Party Guest"):
            trig += 1
            cast += any(re.match(r"Gandalf cast ", k) for k in lines[i + 1:i + 6])
    llm = r.get("llm") or {}
    facts = g.get("facts") or {}
    return dict(win=r.get("winner") == "Gandalf", trig=trig, cast=cast,
                cards=Counter(c for c in CARDS for line in lines if line == f"Gandalf cast {c}" or line.startswith(f"Gandalf cast {c} ")),
                cost=llm.get("estimated_cost_usd") or 0, calls=llm.get("calls") or 0, secs=r["elapsed_ms"] / 1000,
                fallbacks=g.get("ai_fallbacks") or 0, reasons=Counter(g.get("fallback_reasons") or {}),
                fact_decisions=facts.get("fact_decisions", 0), fact_secs=facts.get("fact_seconds", 0.0))


def agreement(d):
    """Decisions whose options carried facts: whether the pilot took the option rated highest, by kind."""
    rows = []
    for line in open(d + "/decisions.jsonl", errors="replace"):
        rec = json.loads(line)
        opts = rec.get("options") or []
        sim = [o for o in opts if o.get("sim")]
        if len(sim) < 2 or not rec.get("choices"):
            continue
        best = next(o for o in sim if o["sim"].get("best"))
        chosen = next((o for o in opts if o["index"] == rec["choices"][0]), None)
        rows.append(dict(kind=rec["decision"], agree=chosen is best, chosen=chosen, best=best, rec=rec))
    return rows


def show(o):
    if o is None:
        return "?"
    s = o.get("simulated_win_chance")
    return f"{o['label'][:60]} [{s}]" if s else f"{o['label'][:60]} [not simulated]"


def main(plain_dir, facts_dir):
    arms = {"plain": games(plain_dir), "facts": games(facts_dir)}
    m = {k: {seed: measures(d, r) for seed, (d, r) in v.items()} for k, v in arms.items()}
    print("| arm | games | wins | trigger cast | " + " | ".join(CARDS) + " | $/game | s/game | calls/game | fallbacks |")
    print("|---|---|---|---|" + "---|" * len(CARDS) + "---|---|---|---|")
    for k, ms in m.items():
        xs = list(ms.values())
        if not xs:
            print(f"| {k} | 0 |")
            continue
        t, c = sum(x["trig"] for x in xs), sum(x["cast"] for x in xs)
        cards = sum((x["cards"] for x in xs), Counter())
        print(f"| {k} | {len(xs)} | {sum(x['win'] for x in xs)} | {c}/{t} ({c / max(1, t):.0%}) | "
              + " | ".join(str(cards[c_]) for c_ in CARDS)
              + f" | {st.mean(x['cost'] for x in xs):.3f} | {st.mean(x['secs'] for x in xs):.0f} | "
              f"{st.mean(x['calls'] for x in xs):.0f} | {sum(x['fallbacks'] for x in xs)} |")
    common = sorted(set(m["plain"]) & set(m["facts"]))
    if len(common) > 1:
        diff = [m["facts"][s]["win"] - m["plain"][s]["win"] for s in common]
        mean, sd = st.mean(diff), st.stdev(diff)
        c = Counter((m["plain"][s]["win"], m["facts"][s]["win"]) for s in common)
        print(f"\npaired on {len(common)} pods: facts - plain = {mean:+.3f} ± {sd / math.sqrt(len(common)):.3f} (SE) "
              f"wins per game; both won {c[(True, True)]}, only plain {c[(True, False)]}, only facts {c[(False, True)]}, "
              f"neither {c[(False, False)]}")
    for k, ms in m.items():
        reasons = sum((x["reasons"] for x in ms.values()), Counter())
        if reasons:
            print(f"{k} fallback reasons: {dict(reasons.most_common(5))}")
    fx = list(m["facts"].values())
    if fx:
        print(f"\nfacts: {sum(x['fact_decisions'] for x in fx)} decisions simulated, "
              f"{st.mean(x['fact_secs'] for x in fx):.0f}s of rollouts per game")
    rows = [row for d, _ in arms["facts"].values() for row in agreement(d)]
    if rows:
        print(f"took the option rated highest: {sum(r['agree'] for r in rows)}/{len(rows)} "
              f"({sum(r['agree'] for r in rows) / len(rows):.0%})")
        for kind, n in Counter(r["kind"] for r in rows).most_common():
            a = sum(r["agree"] for r in rows if r["kind"] == kind)
            print(f"  {kind}: {a}/{n}")
        against = [r for r in rows if not r["agree"]]
        # the clearest disagreements first: the chosen option's gap to the highest, in standard errors
        def z(r):
            s = (r["chosen"] or {}).get("sim") or {}
            return s.get("behind", 0) / s["behind_se"] if s.get("behind_se") else 0
        print("\nagainst the highest (largest gap in SEs first):")
        for r in sorted(against, key=z, reverse=True)[:8]:
            rec = r["rec"]
            print(f"- R{rec['round']} {rec['decision']} ({rec.get('source') or rec['title'][:50]}): chose "
                  f"{show(r['chosen'])}; highest {show(r['best'])}. why: {rec['why'][:140]}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
