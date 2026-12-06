"""Tag blink/untap/re-prepare engines: a trigger on a repeatable event whose effect resets a permanent.

usage: python3 engines.py [engines|etb|all]   (run from the repo root)

engines: "Whenever <repeatable event> ... <reset>" where reset is a blink (exile ... return), an
         untap of a permanent, or "becomes prepared"; also activated abilities that do the same
         with no tap symbol in the cost. Cards with once-per-turn limits are flagged, not dropped.
etb:     permanents whose resource refreshes on entering: enters prepared, enters with counters
         that a cost removes, "when this enters, you may cast", "when this enters, add / untap /
         create a Treasure", loyalty (planeswalkers), exhaust / once-only activations, Sagas.
"""
import re, sys
from cards import cards, text, fmt

REPEATABLE = (r"whenever (you cast|you copy|you activate|you sacrifice|you discard|you draw|you gain life|"
              r"you lose life|you cycle|you scry|you surveil|you create|you tap|you untap|you expend|"
              r"you commit|you exert|you crew|you saddle|you mill|you put|you return|you exile|you search|"
              r"you play|you attack|a player|an opponent|another|one or more|a |an )")
RESET = (r"(exile (up to one )?(another |other )?(target|it|that|them|this|each|up to)[^.]{0,80}?(then )?return"
         r"|return (that card|those cards|it|them) to the battlefield"
         r"|untap (target|another|up to|each other|all|that|it|them|this)"
         r"|becomes prepared|blink|flicker)")
LIMIT = r"(only once each turn|first time each turn|second spell|third spell|once each turn|this ability triggers only)"


def sentences(t):
    return re.split(r"(?<=[.])\s+|\n| / ", t)


def engines():
    out = []
    for c in cards():
        t = text(c)
        hit = False
        for s in sentences(t):
            sl = s.lower()
            if re.search(r"\bwhenever\b", sl) and re.search(RESET, sl):
                if re.search(REPEATABLE, sl):
                    hit = True
            # activated ability without {T}/{Q} whose effect resets a permanent
            m = re.match(r"^([^:\"]{1,80}):\s*(.*)$", s)
            if m and re.search(RESET, m.group(2).lower()) and "{t}" not in m.group(1).lower() and "{q}" not in m.group(1).lower() \
                    and "loyalty" not in m.group(1).lower() and not re.match(r"^[+−-]\d", m.group(1)):
                hit = True
        if hit:
            out.append(c)
    return out


ETB = [
    ("prepared", r"enters prepared"),
    ("enters-may-cast", r"when [^.]{0,60}enters[^.]{0,80}you may (cast|play)"),
    ("enters-add-mana", r"when [^.]{0,60}enters[^.]{0,40}, add \{"),
    ("enters-untap", r"when [^.]{0,60}enters[^.]{0,40}, untap"),
    ("enters-treasure", r"when [^.]{0,60}enters[^.]{0,60}create[^.]{0,40}(treasure|gold|powerstone|lotus)"),
    ("enters-with-counters-removed", r"enters with [^.]{0,60}counters?.*remove (a|an|one|x|two|three)[^:]{0,40}counters?[^:]{0,40}:"),
    ("exhaust", r"exhaust —"),
    ("once-only", r"activate (this ability )?only once\b(?! each turn)"),
    ("once-each-turn-activation", r"activate only once each turn"),
    ("saga-ch1", r"^\(as this saga enters"),
]


def etb():
    out = {k: [] for k, _ in ETB}
    for c in cards():
        t = text(c).lower()
        for k, rx in ETB:
            if re.search(rx, t, re.S | re.M):
                out[k].append(c)
    return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "engines"
    if mode in ("engines", "all"):
        es = engines()
        for c in sorted(es, key=lambda c: c.get("edhrec_rank") or 99999):
            lim = " [LIMIT]" if re.search(LIMIT, text(c).lower()) else ""
            print(fmt(c) + lim)
        print(f"# {len(es)} engine cards")
    if mode in ("etb", "all"):
        for k, cs in etb().items():
            print(f"\n## {k}: {len(cs)}")
            for c in sorted(cs, key=lambda c: c.get("edhrec_rank") or 99999):
                print(fmt(c))


if __name__ == "__main__":
    main()
