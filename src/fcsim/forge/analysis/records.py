"""What a game's record says of its seats: who played each, with which list, and how each ended."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path


def errored(game: dict) -> bool:
    """A game the engine broke off (an exception, or the watchdog killing a wedged JVM): it has no real outcome."""
    return bool(game.get("error") or game.get("watchdog_killed") or game.get("win_condition") == "WatchdogTimeout")


def winner_of(game: dict) -> str | None:
    """The seat that won; None for a draw, and for a game that ended at a cap."""
    return None if game.get("is_draw") else game.get("winner")


def seat_pilot(seat: dict, batch: dict) -> str:
    """Who played the seat. A batch's ``pilot`` names who answered its "llm" seats (a model, or a random pilot)."""
    mode = str(seat.get("mode") or ((batch.get("seats") or {}).get(seat.get("name")) or {}).get("mode") or "ai")
    pilot = batch.get("pilot")
    return str(pilot) if mode == "llm" and pilot and pilot != "llm" else mode


def seat_list(seat: dict, batch: dict) -> tuple[str | None, str | None]:
    """The seat's deck: an id of its list (the names of its library's cards, which the bridge records), else the path
    the batch played it from; and that path, for a label."""
    path = ((batch.get("seats") or {}).get(seat.get("name")) or {}).get("path")
    names = seat.get("card_initial_pos")
    if isinstance(names, dict) and names:
        digest = hashlib.sha1("\n".join(sorted(str(n) for n in names)).encode("utf-8")).hexdigest()[:10]
        return f"list:{digest}", path
    return (f"path:{path}" if path else None), path


def deck_labels(identities: dict[tuple[str, str, str | None], str | None]) -> dict[tuple[str, str, str | None], str]:
    """A row label for each (name, pilot, list) identity: the name, with the pilot added where one name was played by
    different pilots, and the list (its path's last two parts, else its id) where one name had different lists."""
    by_name: dict[str, list[tuple[str, str, str | None]]] = {}
    for key in identities:
        by_name.setdefault(key[0], []).append(key)
    labels: dict[tuple[str, str, str | None], str] = {}
    for name, keys in by_name.items():
        pilots = {k[1] for k in keys}
        lists = {k[2] for k in keys}

        def where(key: tuple[str, str, str | None]) -> str:
            path = identities[key]
            if not path:
                return ""
            # a deck project's list is its directory's current.txt: the directory names it
            return Path(path).parent.name if Path(path).name == "current.txt" else "/".join(Path(path).parts[-2:])

        # a path names a list only if no other list of this name came from the same path (a file edited in between)
        shared_path = len({where(k) for k in keys if k[2] is not None}) < len({k[2] for k in keys if k[2] is not None})
        for key in keys:
            parts = []
            if len(pilots) > 1:
                parts.append(key[1])
            if len(lists) > 1:
                list_id = (key[2] or "unknown list").split(":")[-1]
                parts.append(" ".join(p for p in (where(key), list_id[:6] if shared_path or not where(key) else "") if p))
            labels[key] = f"{name} ({', '.join(parts)})" if parts else name
    return labels


def relabeled(game: dict, label_of: dict[str, str]) -> dict:
    """The game with each seat's name replaced by its row label, in the winner, finish order and seats alike."""
    stats = dict(game.get("stats") or {})
    if isinstance(stats.get("finish_order"), list):
        stats["finish_order"] = [[label_of.get(str(n), str(n)) for n in group] for group in stats["finish_order"]]
    stats["seats"] = [{**seat, "name": label_of.get(str(seat.get("name")), seat.get("name"))} for seat in stats.get("seats") or []]
    out = {**game, "stats": stats}
    if game.get("winner") is not None:
        out["winner"] = label_of.get(str(game["winner"]), game["winner"])
    return out


def extract_finish_order(game: dict) -> list[list[str]]:
    """Extract 1st-to-last tie groups from a game result dict.

    Uses ``stats.finish_order`` when emitted by ``GameTracker``, and otherwise reconstructs
    tie groups from ``winner``, ``is_draw``, and per-seat elimination telemetry so older
    ``result.json`` files work seamlessly.
    """
    stats = game.get("stats") or {}
    fo = stats.get("finish_order")
    if isinstance(fo, list) and fo and all(isinstance(g, list) and g for g in fo):
        return [[str(name) for name in g] for g in fo]

    seats = stats.get("seats") or []
    if not seats:
        return []

    winner = winner_of(game)
    winners: list[str] = []
    other_survivors: list[str] = []
    elim_buckets: dict[tuple[int, int, int], list[str]] = {}

    for s in seats:
        name = str(s["name"])
        elim_order = int(s.get("eliminated_order") or 0)
        elim_turn = int(s.get("eliminated_turn") or 0)
        elim_round = int(s.get("eliminated_round") or 0)
        alive = s.get("alive")
        if alive is None:
            alive = elim_round == 0 and elim_order == 0

        if winner == name:
            winners.append(name)
        elif alive and elim_order == 0 and elim_round == 0:
            other_survivors.append(name)
        else:
            key = (elim_order, elim_turn, elim_round)
            elim_buckets.setdefault(key, []).append(name)

    groups: list[list[str]] = []
    if winners:
        groups.append(winners)
    if other_survivors:
        groups.append(other_survivors)
    for key in sorted(elim_buckets, reverse=True):
        groups.append(elim_buckets[key])
    return groups


def finish_ranks(finish_order: list[list[str]]) -> dict[str, float]:
    """Map each player name to their 1-based fractional/midrank (1.0 = 1st, 4.0 = 4th)."""
    ranks: dict[str, float] = {}
    pos = 1
    for group in finish_order:
        avg_rank = pos + (len(group) - 1) / 2.0
        for name in group:
            ranks[name] = avg_rank
        pos += len(group)
    return ranks


def borda_scores(finish_order: list[list[str]]) -> dict[str, float]:
    """Normalized Borda placement score in [0.0, 1.0]: 1st=1.0, 2nd=2/3, 3rd=1/3, 4th=0.0 (averaged on ties)."""
    n = sum(len(g) for g in finish_order)
    if n == 0:
        return {}
    if n == 1:
        return {finish_order[0][0]: 0.5}
    ranks = finish_ranks(finish_order)
    return {name: (n - rank) / (n - 1.0) for name, rank in ranks.items()}


def game_records(games: Sequence[dict], deck_name: str) -> list[dict]:
    """One record per finished game of `deck_name`: whether it won, its Borda score, and how often its own seat and the
    others fell back to Forge's AI (`ai_fallbacks` in the seat stats). A game a limit stopped is not finished."""
    records: list[dict] = []
    for game in games:
        if game.get("stopped"):
            continue
        seats = (game.get("stats") or {}).get("seats") or []
        own = next((seat for seat in seats if seat.get("name") == deck_name), None)
        if own is None:
            continue
        records.append({
            "game": str(game.get("game_id") or len(records)),
            "won": winner_of(game) == deck_name,
            "borda": borda_scores(extract_finish_order(game)).get(deck_name, 0.5),
            "own_fallbacks": int(own.get("ai_fallbacks") or 0),
            "other_fallbacks": sum(int(seat.get("ai_fallbacks") or 0) for seat in seats if seat is not own),
        })
    return sorted(records, key=lambda record: record["game"])
