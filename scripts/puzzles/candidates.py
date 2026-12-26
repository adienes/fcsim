"""Writes candidates.jsonl, what `fcsim forge puzzles gather` makes the suite of: every published puzzle that is proved, then our own, chosen
for their ideas (ours.json) and for the cards they bring. Each has the strategy that the latest gathering found for it: with its first one, a puzzle is searched
anew for every change in what Forge asks."""
import json
import re
from collections import Counter
from functools import cache

from common import DATA, FORGE, ROOT
from common import rows as read

from fcsim.forge.puzzles.library import played_cards

COLUMNS = {"chimera": "Perplexing Chimera", "pauper": "Pauper Puzzles", "scg": "Star City Games"}
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
LEAST = 10  # the measure under which none of our own is taken unless ours.json names it: random play might win it
PUZZLES = FORGE / "forge-gui/res/puzzle"


@cache
def newest() -> dict[str, dict]:
    """What the latest gathering made of each: none where it did not get through, so that one proved by itself since is taken."""
    return {r["key"].rsplit(" ", 3)[0]: r.get("puzzle") for r in read("gathered/admitted.jsonl")}


def candidate(key: str, name: str, row: dict, source: dict) -> dict:
    position = {k: v for k, v in row["position"].items() if k != "clock"}
    made = newest().get(key)
    proof = made["proof"] if made and made["position"] == position else row
    return {"key": key, "name": name, "position": position, "measure": row.get("measure"), "source": source} | {k: proof[k] for k in ("book", "other_draws") if k in proof}


def published() -> list[dict]:
    """The columns' puzzles as they were retold, and those that come with Forge."""
    tested = {r["key"]: r for r in read("tested.jsonl") if r.get("book")}
    told = json.loads((DATA / "columns/columns.json").read_text())
    changed = json.loads((DATA / "columns/changed.json").read_text())  # what is otherwise than it was printed, noted by hand
    out = {}
    for path in sorted((DATA / "columns").glob("*-[0-9][0-9].json")):
        said, about = json.loads(path.read_text()), told[path.stem]
        if said.get("won") and said.get("key") in tested:
            column, n = path.stem.split("-")
            out[path.stem] = candidate(path.stem, about["title"], tested[said["key"]], {"published": f"{COLUMNS[column]} {int(n)}: {about['title']}", "url": about["url"]}
                                       | ({"changed": changed[path.stem]} if path.stem in changed else {}))
    twice = {about["forge"] for key, about in told.items() if "forge" in about and key in out}
    for row in (*(r for r in read("published.jsonl") if r.get("won") and r.get("book")), *(r for r in tested.values() if r["by"] == "pub")):
        if row["name"] not in twice:
            title = re.search(r"^Name:(.*)", (PUZZLES / f"{row['name']}.pzl").read_text(errors="replace"), re.M)[1].strip()
            url = re.search(r"^URL:(.*)", (PUZZLES / f"{row['name']}.pzl").read_text(errors="replace"), re.M)
            out[row["name"]] = candidate(row["name"], title, row, {"published": title} | ({"url": url[1].strip()} if url else {}))
    return list(out.values())


def spread(pool: dict[str, dict], first: list[str], known: set[str], *, most: int = 2, least: float = LEAST) -> list[str]:
    """`first`, then of the other boards the one that plays the most cards nothing plays yet, again and again, while no card is
    played in more than `most` of them: left to themselves designers take the same few (25 boards with Holy Day). None whose
    measure is under `least`, which random play might win."""
    plays = {k: played_cards(r["book"]) - BASICS for k, r in pool.items()}
    chosen, used, known = list(first), Counter(card for k in first for card in plays[k]), known.union(*(plays[k] for k in first))
    left = {k for k in pool if k not in first and (pool[k].get("measure") or {}).get("score", 0) >= least}
    while left := {k for k in left if plays[k] and all(used[card] < most for card in plays[k])}:
        best = max(left, key=lambda k: (len(plays[k] - known), pool[k]["measure"]["score"], k))
        chosen.append(best)
        left.remove(best)
        used.update(plays[best])
        known |= plays[best]
    return chosen


def generated(people: list[dict]) -> list[dict]:
    """Our own: those that ours.json names for their ideas, with their titles, and the `spread` of what else was designed and
    proved. What models make of one is a result and no reason to take it or leave it out, or the suite would measure what some
    model once got wrong (the owner, 2026-12-26)."""
    from play import rows

    pool, titles = rows(), json.loads((DATA / "ours.json").read_text())
    designed: dict[str, dict] = {}
    whose: dict[str, str] = {}  # by position: tested again by somebody else, a board is still its designer's, who comes first
    for k, r in pool.items():
        if k in titles or r["by"] not in ("pub", "column", "game", "composed") and whose.setdefault(json.dumps(r["position"]["board"]), k) == k:
            designed[k] = r
    known = set().union(*(played_cards(c["book"]) for c in people))
    there = [json.loads(path.read_text())["position"] for path in (ROOT / "puzzles").glob("*.json")]  # what is in stays in
    return [candidate(key, titles.get(key, pool[key]["name"]), pool[key],
                      {"played": pool[key]["source"]["batch"].split("/")[-1], "turn": pool[key]["source"]["turn"]} if pool[key]["by"] == "game"
                      else {"designed": titles.get(key, pool[key]["name"]), "by": pool[key]["by"]})
            for key in spread(designed, [*titles, *(k for k, r in designed.items() if k not in titles and candidate(k, "", r, {})["position"] in there)], known)]


if __name__ == "__main__":
    people = published()
    ours = generated(people)
    (DATA / "candidates.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in (*people, *ours)))
    print(len(people), "published,", len(ours), "of our own")
    print(", ".join(c["source"]["published"] for c in people))
    print(", ".join(c["name"] for c in ours))
