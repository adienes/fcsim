"""List every Commander-legal card that copies an activated or triggered ability (broad regex).

usage: python3 -I combos/copier-gaps/scripts/find_copiers.py   (run from the repo root)
Prints name, cost, and each sentence mentioning copying an ability. Read every hit: the regex is loose.
"""
import gzip, json, re

DATA = "data/scryfall/oracle-cards.jsonl.gz"
PAT = re.compile(r"cop(y|ies)[^.]*abilit|abilit[^.]*cop(y|ies)|copy (that|it|this)\b", re.I)
SKIP = re.compile(r"copy of (a|an|target|that|it|this|each|the) (creature|artifact|permanent|card|token|land|spell)|"
                  r"becomes a copy|enter[^.]*as a copy|token that's a copy|copy target (instant|sorcery|spell)|copy (it|that spell) (for|twice|once)", re.I)


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def main():
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            t = re.sub(r"\([^)]*\)", "", text_of(c))
            hits = []
            for s in re.split(r"(?<=[.!])\s+|\n", t):
                if PAT.search(s) and "abilit" in s.lower() and not ("spell" in s.lower() and "abilit" not in s.lower()):
                    hits.append(s.strip())
            if hits:
                print(f"{c['name']} | {c.get('mana_cost','')} | {c.get('type_line','')} | {c.get('released_at','')}")
                for h in hits:
                    print("    " + h[:260])


if __name__ == "__main__":
    main()
