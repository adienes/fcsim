"""Known self-directed Spellbook loops that a donation could aim at an opponent.

For each cached known combo (mirrors round's mir_loops.jsonl and mir_cardloops.jsonl), find a piece
that is a mandatory self-watcher (a trigger on its controller with no "may", no target and no
choice in its effect) or a static self-harm, and check whether every OTHER piece can still reach the
opponent: it says "target player", "each player", "any target", "target creature", "enchant
player", or triggers on an opponent. Prints candidates for reading, grouped by the donated piece.

usage: python3 -I known_mirror.py [--max-cards N] [--key NAME]
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load, abilities  # noqa: E402
from donate import self_watchers, sbn  # noqa: E402

SCR = Path("data/spellbook")
REACH = re.compile(r"target player|each player|any target|target creature|enchant player|target opponent|"
                   r"each opponent|an opponent|a player|that player|its controller|target permanent|"
                   r"each creature|all creatures|target artifact|target nonland", re.I)
STATIC_SELF = re.compile(r"^(?:If you would|You don't lose|You can't|If damage would be dealt to you|"
                         r"All damage that would be dealt to you|Your life total|You have no maximum)", re.I)


def main():
    maxc = int(sys.argv[sys.argv.index("--max-cards") + 1]) if "--max-cards" in sys.argv else 3
    key = sys.argv[sys.argv.index("--key") + 1] if "--key" in sys.argv else None
    cards = {c["name"]: c for c in load()}
    for c in list(cards.values()):
        cards.setdefault(c["name"].split(" // ")[0], c)
    W = defaultdict(list)
    for w in self_watchers(cards.values()):
        if w["may"] or re.search(r"\btarget\b|choose|of your choice|\bmay\b", w["eff"], re.I):
            continue
        W[w["card"]["name"]].append(w)
    statics = {}
    for c in cards.values():
        for a in abilities(c["_text"]):
            if STATIC_SELF.search(a):
                statics.setdefault(c["name"], []).append(a)
    combos = {}
    for fn in ("mir_loops.jsonl", "mir_cardloops.jsonl"):
        for line in (SCR / fn).open():
            r = json.loads(line)
            combos[r["id"]] = r
    out = defaultdict(list)
    for cid, r in combos.items():
        names = r["cards"]
        if len(names) > maxc or r.get("requires"):
            continue
        for n in names:
            c = cards.get(n)
            if not c or (n not in W and n not in statics):
                continue
            others = [cards.get(m) for m in names if m != n]
            if any(o is None for o in others):
                continue
            if all(REACH.search(o["_text"]) for o in others):
                out[n].append(r)
    keys = sorted(out, key=lambda n: -len(out[n]))
    for n in keys:
        if key and n != key:
            continue
        c = cards[n]
        print(f"## {n} sb={sbn(c)} combos={len(out[n])}")
        for w in W.get(n, []):
            print("   W:", w["ab"][:220])
        for a in statics.get(n, []):
            print("   S:", a[:220])
        for r in sorted(out[n], key=lambda r: -(r.get("popularity") or 0))[:12 if not key else 200]:
            print(f"   - {r['id']} pop={r.get('popularity')} [{r['identity']}] {' + '.join(r['cards'])} -> {', '.join(r['produces'][:4])}")
    print(len(keys), "donatable pieces in", sum(len(v) for v in out.values()), "combo rows")


if __name__ == "__main__":
    main()
