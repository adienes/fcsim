"""Tag every Commander-legal card within WUB (colourless, W, U, B and their combinations) by role
in the draw / drain / lich engine, and print each role's cards ordered by EDHREC rank.

usage: python3 -I lich_roles.py [role ...]      (no args: every role)
"""
import gzip, json, re, sys
ROOT = "/Users/andy/Documents/code/fcsim"
OK = set("WUB")
SKIP = ("art_series", "token", "double_faced_token", "emblem", "vanguard", "scheme", "planar")

ROLES = {
    # resource in -> resource out
    "draw->opp_loses": r"whenever you draw (a|your [a-z]+) card[^.]*(each opponent|target opponent|target player|any target|opponent)[^.]*(loses? \w+ life|damage)",
    "draw->you_gain": r"whenever you draw (a|your [a-z]+) card[^.]*you gain",
    "draw->you_lose": r"whenever you draw (a|your [a-z]+) card[^.]*you lose",
    "gain->draw": r"(whenever you gain life|if you would gain life)[^.]*draw",
    "gain->opp_loses": r"whenever you gain life[^.]*(opponent|player)[^.]*(loses|damage)",
    "opp_loses->gain": r"whenever (an|each|a) (opponent|player) loses life[^.]*you gain",
    "opp_loses->draw": r"whenever (an|each|a) (opponent|player) loses life[^.]*draw",
    "lose->draw": r"whenever you lose life[^.]*draw",
    "lose->opp_loses": r"whenever you lose life[^.]*(opponent|player)[^.]*(loses|damage)",
    "empty_library_win": r"(library has no cards in it|no cards in your library|draw a card while your library has no cards)[^.]*win the game|win the game[^.]*library",
    "cant_lose": r"you can't lose the game|you don't lose the game",
    "lich": r"lich",
}


def legal(c):
    return c.get("legalities", {}).get("commander") == "legal" and set(c.get("color_identity", [])) <= OK


def text(c):
    if c.get("card_faces"):
        return "\n".join((f.get("oracle_text") or "") for f in c["card_faces"])
    return c.get("oracle_text") or ""


def main():
    want = sys.argv[1:] or list(ROLES)
    hits = {r: [] for r in want}
    for l in gzip.open(f"{ROOT}/data/scryfall/oracle-cards.jsonl.gz", "rt"):
        c = json.loads(l)
        if c.get("layout") in SKIP or not legal(c):
            continue
        t = text(c).lower().replace(c["name"].lower(), "~")
        for r in want:
            pat = ROLES[r]
            if r == "lich":
                if "lich" in c["name"].lower() or "lich" in c.get("type_line", "").lower():
                    hits[r].append(c)
            elif re.search(pat, t):
                hits[r].append(c)
    for r in want:
        print(f"===== {r}: {len(hits[r])}")
        for c in sorted(hits[r], key=lambda c: c.get("edhrec_rank") or 10**6):
            t = text(c).replace("\n", " / ")
            print(f"- {c['name']} {c.get('mana_cost','')} [{''.join(c.get('color_identity', [])) or 'C'}] "
                  f"${(c.get('prices') or {}).get('usd')} GC={c.get('game_changer')} edh={c.get('edhrec_rank')}: {t[:260]}")


if __name__ == "__main__":
    main()
