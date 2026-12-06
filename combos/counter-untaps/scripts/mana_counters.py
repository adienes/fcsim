"""Counter-bearing mana sources (round 9 seed): permanents whose mana ability sits on a permanent that
carries a counter by itself, so that "untap each permanent you control with a counter on it"
(Xolatoyac, the Smiling Flood) or "each creature you control with a counter on it" (The Thirteenth
Doctor) untaps it with no setup.

A row is printed for each Commander-legal permanent card with a "{T}...: Add" ability whose text also
puts, keeps or scales with counters on itself. Tags:

  ENTERS    enters with counters (or "this enters with")
  ONTAP     the mana ability (or its cost) puts a counter on itself (depletion, storage, charge)
  REMOVE    the mana ability removes counters as a cost (finite: the counters run out)
  SCALES    the amount of mana scales with counters or power ("for each ... counter", "equal to ... power")
  IFCOUNTER the ability changes if it has a counter ("if this creature has a +1/+1 counter")
  LEVEL     level up
  GROWS     puts +1/+1 counters on itself from another ability (Marwyn)
  SELFCOUNTER any ability puts a counter on itself (Coalition Relic's {T}: charge counter)
  MULTI     one activation adds two or more mana

usage: python3 -I combos/counter-untaps/scripts/mana_counters.py [--type creature|land|artifact] [--keep]
       --keep hides rows whose only counter tag is REMOVE.
"""
import gzip, json, re, sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"
MANA = re.compile(r"^([^:\n]*\{T\}[^:\n]*):\s*((?:Choose a colou?r\. )?Add [^\n]*)", re.M)
SYM = re.compile(r"\{([WUBRGC]|[0-9]+)\}")


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def amount(add):
    first = add.split(".")[0]
    n = max(sum(int(s) if s.isdigit() else 1 for s in SYM.findall(alt)) for alt in re.split(r",? or ", first))
    if re.search(r"add (two|three|four|five|x) mana", add, re.I) or re.search(r"for each|equal to|instead", add, re.I):
        n = max(n, 2)
    return n


def main():
    want = None
    if "--type" in sys.argv:
        want = sys.argv[sys.argv.index("--type") + 1].lower()
    keep = "--keep" in sys.argv
    rows = []
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            tl = c.get("type_line", "")
            if not re.search(r"Creature|Land|Artifact|Enchantment|Planeswalker|Battle", tl):
                continue
            if want and want not in tl.lower():
                continue
            t = re.sub(r"\([^)]*\)", "", text_of(c))
            if "counter" not in t.lower():
                continue
            ms = MANA.findall(t)
            if not ms:
                continue
            low = t.lower()
            tags = set()
            if re.search(r"enters? (the battlefield )?(tapped )?with [^.]*counters?", low):
                tags.add("ENTERS")
            for cost, add in ms:
                cl, al = cost.lower(), add.lower()
                if "remove" in cl and "counter" in cl:
                    tags.add("REMOVE")
                if re.search(r"put an? [^.]*counter on (this|it|~)", al) or ("put" in cl and "counter" in cl):
                    tags.add("ONTAP")
                if re.search(r"(for each|equal to)[^.]*(counter|power)", al):
                    tags.add("SCALES")
                if re.search(r"if (this|it|~)[^.]*has [^.]*counter", al):
                    tags.add("IFCOUNTER")
                if amount(add) >= 2:
                    tags.add("MULTI")
            if re.search(r"put an? [a-z+/1-]+ counter on (this|it\b)", low):
                tags.add("SELFCOUNTER")
            if re.search(r"\blevel up\b", low):
                tags.add("LEVEL")
            if re.search(r"put (a|an|one|two|x) \+1/\+1 counters? on (this creature|it|" + re.escape(c["name"].split(",")[0].lower()) + ")", low):
                tags.add("GROWS")
            core = tags - {"MULTI"}
            if not core:
                continue
            if keep and core == {"REMOVE"}:
                continue
            kind = "creature" if "Creature" in tl else ("land" if "Land" in tl else ("artifact" if "Artifact" in tl else "other"))
            rows.append((kind, c.get("edhrec_rank") or 99999, c["name"], c.get("mana_cost", "") or "",
                         "".join(c.get("color_identity", [])), ",".join(sorted(tags)),
                         " / ".join(f"{a}: {b}"[:110] for a, b in ms)[:240]))
    for r in sorted(rows):
        print(" | ".join(map(str, r[:1] + r[2:])))
    print(f"# {len(rows)} cards", file=sys.stderr)


if __name__ == "__main__":
    main()
