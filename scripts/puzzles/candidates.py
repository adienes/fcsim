"""Writes candidates.jsonl, what `fcsim forge puzzles gather` makes the suite of: every published puzzle that is proved, then the
generated ones that a model got wrong, those that the stronger one missed too before the others. Each has the strategy that the
latest gathering found for it: with its first one, a puzzle is searched anew for every change in what Forge asks."""
import json
import re
from functools import cache

from common import DATA, FORGE
from common import rows as read

COLUMNS = {"chimera": "Perplexing Chimera", "pauper": "Pauper Puzzles", "scg": "Star City Games"}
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
    changed = json.loads((DATA / "columns/changed.json").read_text())  # what is otherwise than it was printed, by hand after same.py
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


def generated() -> list[dict]:
    from play import rows

    missed: dict[str, int] = {}
    for r in read("filter/played.jsonl"):
        if r.get("solved") is False:
            missed[r["key"]] = missed.get(r["key"], 0) + 1 + ("neon" in r["model"])
    pool = rows()
    return [candidate(key, pool[key]["name"], pool[key], {"played": pool[key]["source"]["batch"].split("/")[-1], "turn": pool[key]["source"]["turn"]} if pool[key]["by"] == "game"
                      else {"designed": pool[key]["name"], "by": pool[key]["by"]})
            for key in sorted(missed, key=lambda k: -missed[k]) if key in pool and pool[key]["by"] not in ("pub", "column")]


if __name__ == "__main__":
    people, ours = published(), generated()
    (DATA / "candidates.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in (*people, *ours)))
    print(len(people), "published,", len(ours), "generated and missed by a model")
    print(", ".join(c["source"]["published"] for c in people))
    print(", ".join(c["name"] for c in ours))
