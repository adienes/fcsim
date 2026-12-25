"""Custom pod orchestration and parallel bulk simulation on MTG Forge + LLM agents."""

from __future__ import annotations

import json
import queue
import random
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from ..agents import Budget, Halt, LimitReached, Runner
from ..cards import CardDatabase, read_decklist, resolve, validate_deck
from ..play.gamedir import slug
from ..workshop.project import deck_argument
from .agent import Pilot, RandomPilot, SeatAgent, build_system_prompt, recorded_answers
from .report import aggregate_forge, render_report
from .runtime import ForgeWorker
from .stats import latin_square_schedule
from .tags import read_deck_tags


def _deck_names(decks: list) -> list[str]:
    names = []
    for idx, deck in enumerate(decks):
        short = deck.commanders[0].name.split(",")[0].split(" the ")[0]
        names.append(short if short not in names else f"{short} {idx}")
    return names


def resolve_llm_seats(spec: str | None, names: list[str]) -> set[int]:
    """Parse `--llm` specification into a set of 0-based seat indices.

    Accepts:
      - None / "" / "none" / "ai"  -> empty set (pure Forge AI bulk sim)
      - "all"                      -> every seat
      - comma-separated indices or name substrings, e.g. "0", "0,2", "gandalf"
    """
    if not spec or spec.strip().lower() in ("none", "ai", "off"):
        return set()
    cleaned = spec.strip()
    if cleaned.lower() == "all":
        return set(range(len(names)))
    chosen: set[int] = set()
    for token in (part.strip() for part in cleaned.split(",") if part.strip()):
        if token.isdigit():
            idx = int(token)
            if not 0 <= idx < len(names):
                raise ValueError(f"--llm seat index {idx} out of range (0..{len(names) - 1}).")
            chosen.add(idx)
        else:
            matches = [i for i, n in enumerate(names) if token.casefold() in n.casefold()]
            if not matches:
                raise ValueError(f"--llm token {token!r} matched no seat name in {names}.")
            chosen.update(matches)
    return chosen


def seat_order(seed: int, n: int) -> list[int]:
    """Who sits where in the game of this seed: the decks, by their place in the pod as given, in turn order."""
    order = list(range(n))
    random.Random(f"forge-seating-{seed}").shuffle(order)
    return order


def _load_seat_specs(
    deck_paths: list[str | Path],
    database: CardDatabase,
    *,
    deck_primers: bool | frozenset[str] = False,
    allow_illegal: bool = False,
) -> list[dict]:
    given = [deck_argument(p) for p in deck_paths]
    paths = [p for p, _ in given]
    projects = [proj for _, proj in given]
    resolved = [resolve(read_decklist(p), database, online=True) for p in paths]
    for path, deck in zip(paths, resolved, strict=True):
        if deck.unknown or not deck.commanders:
            raise ValueError(f"{path} has unrecognized cards or no commander; run `fcsim deck check` first.")
    if not allow_illegal:
        broken = []
        for path, deck in zip(paths, resolved, strict=True):
            issues = [i for i in validate_deck(deck, database) if i.severity == "error"]
            if issues:
                broken.append(f"{path}: " + " ".join(i.message for i in issues))
        if broken:
            raise ValueError("Not a legal Commander deck: " + " | ".join(broken) + " (or pass --allow-illegal)")

    names = _deck_names(resolved)
    specs = []
    for idx, (path, proj, deck, name) in enumerate(zip(paths, projects, resolved, names, strict=True)):
        use_primer = proj is not None and (
            deck_primers is True or (not isinstance(deck_primers, bool) and proj.path.name in deck_primers)
        )
        primer_text = proj.primer() if use_primer else ""
        dl = read_decklist(path)
        tags = proj.tags() if proj is not None else read_deck_tags(path)
        specs.append(
            {
                "original_index": idx,
                "name": name,
                "path": str(path),
                "commanders": [c.name for c in deck.commanders],
                "main": [{"name": c.name, "qty": count} for c, count in deck.cards],
                "decklist_text": dl.to_mtgo(),
                "primer": primer_text,
                "tags": tags,
            }
        )
    return specs


def play_forge_batch(
    deck_paths: list[str | Path],
    database: CardDatabase,
    *,
    games: int = 1,
    workers: int = 1,
    seed: int | None = None,
    llm_seats: str = "none",
    runner_factory: Callable[[int, str], Runner] | None = None,
    budget: Budget | None = None,
    max_rounds: int = 15,
    timeout_seconds: int = 1800,
    watchdog_seconds: float | None = None,
    shuffle_seats: bool = True,
    latin_square: bool = False,
    deck_primers: bool | frozenset[str] = False,
    allow_illegal: bool = False,
    ai_simulation: bool = False,
    save_logs: bool | None = None,
    compact_jsonl: bool = False,
    shard_size: int = 5000,
    forge_root: str | Path | None = None,
    heap_mb: int = 2048,
    out_root: str | Path = "games",
    wait_for_limit: bool = False,
    pilot: str = "llm",
    library_keys: Mapping[str, str] | None = None,
    recorded: Path | None = None,
    echo: Callable[[str], None] = lambda line: print(line, flush=True),
) -> dict:
    """Run 1 to N games of a custom Commander pod on MTG Forge with optional LLM-piloted seats.

    Spawns `min(workers, games)` persistent Forge JVM workers so card-database boot time (~3-4s)
    is amortized across the whole batch. Saves per-game JSON results, LLM decision logs, and a
    batch summary report under `out_root`.

    A pilot that can go no further (`Halt`: a subscription limit, the run's budget spent, an API that refuses every
    request) stops the batch: the game it came in is recorded as stopped and left out of the win rates, and the games not
    yet begun are not played. With `wait_for_limit`, a pilot waits for a subscription limit to reset and the game goes on.

    `pilot` says who answers the seats `llm_seats` names: "llm" (a model, through `runner_factory`) or "random" (a seeded
    random choice among the legal options, no model calls).

    `library_keys` names, for cards of the first deck, the card whose place in the shuffled library each takes: the card it
    replaced, so that a list and its swapped version are shuffled alike on one seed.

    `recorded` is the decisions log of this same game (one game, on its seed) broken off before its end: the models' answers
    in it are given again, and the game goes on from there.
    """
    if pilot not in ("llm", "random"):
        raise ValueError(f"Unknown pilot {pilot!r}: 'llm' or 'random'.")
    if recorded is not None and (games != 1 or seed is None or pilot != "llm"):
        raise ValueError("A recorded game goes on as one game, on its own seed, with models for pilots.")
    if not 2 <= len(deck_paths) <= 4:
        raise ValueError("A Forge Commander pod takes 2 to 4 decks.")

    specs = _load_seat_specs(
        deck_paths,
        database,
        deck_primers=deck_primers,
        allow_illegal=allow_illegal,
    )
    names = [s["name"] for s in specs]
    llm_original_indices = resolve_llm_seats(llm_seats, names)

    def seat_mode(is_llm: bool) -> str:
        return "llm" if is_llm else "ai"

    if llm_original_indices and pilot == "llm" and runner_factory is None:
        raise ValueError("LLM seats requested but no runner_factory was provided.")

    answers = recorded_answers(recorded) if recorded is not None else {}
    base_seed = seed if seed is not None else secrets.randbelow(2**31)
    include_log = (bool(llm_original_indices) or (games <= 5 and not compact_jsonl)) if save_logs is None else save_logs

    # Create output directory
    label = "forge_" + "-".join(names)
    stamp = f"{datetime.now():%Y-%m-%d_%H%M%S}"
    batch_dir = Path(out_root) / f"{stamp}_{slug(label)}_{base_seed % 10000:04d}"
    if compact_jsonl:
        batch_dir.mkdir(parents=True, exist_ok=True)
    else:
        (batch_dir / "games").mkdir(parents=True, exist_ok=True)

    meta = {
        "engine": "forge",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "games_requested": games,
        "workers": min(workers, games),
        "base_seed": base_seed,
        "max_rounds": max_rounds,
        "pilot": pilot,
        "ai_simulation": ai_simulation,
        "shuffle_seats": shuffle_seats,
        "latin_square": latin_square,
        "compact_jsonl": compact_jsonl,
        "seats": [
            {
                "name": s["name"],
                "path": s["path"],
                "commanders": s["commanders"],
                "tags": list(s.get("tags") or []),
                "mode": seat_mode(s["original_index"] in llm_original_indices),
                "has_primer": bool(s["primer"]),
            }
            for s in specs
        ],
    }
    (batch_dir / "batch.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # Pre-build per-game jobs
    jobs = []
    if latin_square:
        n_seats = len(specs)
        n_blocks = max(1, (games + n_seats - 1) // n_seats)
        sched = latin_square_schedule(n_seats, [base_seed + b for b in range(n_blocks)])
        for entry in sched[:games]:
            jobs.append((entry["game_num"], entry["seed"], entry["seat_order"]))
    else:
        for idx in range(games):
            g_seed = base_seed + idx
            jobs.append((idx + 1, g_seed, seat_order(g_seed, len(specs)) if shuffle_seats else list(range(len(specs)))))

    n_workers = max(1, min(workers, games))
    worker_pool: queue.Queue[ForgeWorker] = queue.Queue()
    print_lock = threading.Lock()
    jsonl_lock = threading.Lock()
    jsonl_written = [0]
    halted: list[str] = []  # why the batch stopped early, once a pilot could go no further (`Halt`)
    t_batch = time.monotonic()

    def safe_echo(msg: str) -> None:
        with print_lock:
            echo(msg)

    safe_echo(
        f"Starting {n_workers} Forge worker(s) for {games} game(s): "
        + ", ".join(f"{s['name']}({seat_mode(s['original_index'] in llm_original_indices).upper()})" for s in specs)
    )

    # Boot workers in parallel inside try/finally so partial boot failure never leaks JVMs
    workers_created: list[ForgeWorker] = []
    results: list[dict] = []

    def run_one(job: tuple[int, int, list[int]]) -> dict | None:
        game_num, g_seed, order = job
        if halted:
            return None
        game_id = f"game-{game_num:03d}"
        game_dir = batch_dir / "games" / game_id
        if not compact_jsonl:
            game_dir.mkdir(parents=True, exist_ok=True)
        decisions_path = game_dir / "decisions.jsonl" if not compact_jsonl else (batch_dir / "decisions" / f"{game_id}.jsonl")
        if compact_jsonl and llm_original_indices:
            decisions_path.parent.mkdir(parents=True, exist_ok=True)

        seat_payloads = []
        agents: dict[int, Pilot] = {}
        for seat_pos, orig_idx in enumerate(order):
            s = specs[orig_idx]
            is_llm = orig_idx in llm_original_indices
            payload = {"name": s["name"], "mode": seat_mode(is_llm), "commanders": s["commanders"], "main": s["main"]}
            if library_keys and orig_idx == 0:
                payload["main_keys"] = [{**card, "name": library_keys.get(card["name"], card["name"])} for card in s["main"]]
            seat_payloads.append(payload)
            if is_llm and pilot == "random":
                agents[seat_pos] = RandomPilot(
                    seat_index=seat_pos,
                    name=s["name"],
                    seed=f"pilot-{g_seed}-{seat_pos}",
                    decisions_log=decisions_path,
                    echo=safe_echo if games == 1 else None,
                    notify=safe_echo,
                )
            elif is_llm:
                assert runner_factory is not None
                sys_prompt = build_system_prompt(s["name"], s["commanders"], s["decklist_text"], s["primer"])
                agents[seat_pos] = SeatAgent(
                    seat_index=seat_pos,
                    name=s["name"],
                    runner=runner_factory(orig_idx, s["name"]),
                    system_prompt=sys_prompt,
                    decisions_log=decisions_path,
                    echo=safe_echo if games == 1 else None,
                    notify=safe_echo,
                    wait_for_limit=wait_for_limit,
                    recorded=answers.get(s["name"]) or deque(),
                )

        def handle_decision(frame: dict) -> dict:
            seat_pos = int(frame.get("seat", -1))
            agent = agents.get(seat_pos)
            if agent is None:
                return {"fallback_ai": True}
            return agent.decide(frame)

        worker = worker_pool.get()
        try:
            res = worker.run_game(
                game_id=game_id,
                seed=g_seed,
                seats=seat_payloads,
                max_rounds=max_rounds,
                timeout_seconds=timeout_seconds,
                watchdog_seconds=watchdog_seconds,
                include_log=include_log,
                ai_simulation=ai_simulation,
                on_decision=handle_decision if agents else None,
            )
        except LimitReached as exc:
            hours, minutes = divmod(exc.seconds // 60, 60)
            halted.append(f"game {game_num}: subscription limit reached, resets in about {hours}h{minutes:02d}m: {str(exc)[:300].rstrip('.')}")
            res = {"kind": "game_result", "game_id": game_id, "seed": g_seed, "stopped": f"subscription limit: {str(exc)[:500]}",
                   "resets_in_seconds": exc.seconds}
        except Halt as exc:
            halted.append(f"game {game_num}: {str(exc)[:300].rstrip('.')}")
            res = {"kind": "game_result", "game_id": game_id, "seed": g_seed, "stopped": f"{type(exc).__name__}: {str(exc)[:500]}"}
        finally:
            worker_pool.put(worker)
            for agent in agents.values():
                close = getattr(getattr(agent, "runner", None), "close", None)
                if callable(close):
                    close()

        # Attach multi-label deck tags to each seat record so game results are self-describing
        stats_seats = (res.get("stats") or {}).get("seats")
        if isinstance(stats_seats, list):
            tags_by_name = {specs[orig_idx]["name"]: list(specs[orig_idx].get("tags") or []) for orig_idx in order}
            for seat_idx, seat_stat in enumerate(stats_seats):
                if isinstance(seat_stat, dict):
                    sname = seat_stat.get("name")
                    if sname in tags_by_name:
                        seat_stat["tags"] = tags_by_name[sname]
                    elif seat_idx < len(order):
                        seat_stat["tags"] = list(specs[order[seat_idx]].get("tags") or [])

        # Save log separately to keep result.json compact
        log_lines = res.pop("log", None)
        if compact_jsonl:
            if log_lines and (include_log or res.get("error")):
                log_dir = batch_dir / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                (log_dir / f"{game_id}.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        else:
            if log_lines:
                (game_dir / "log.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

        if agents:
            res["llm"] = {
                "calls": sum(a.calls for a in agents.values()),
                "seconds": round(sum(a.seconds for a in agents.values()), 2),
                # None, not a low figure, when any call had no price
                "estimated_cost_usd": None if any(a.unpriced_calls for a in agents.values())
                else round(sum(a.cost_usd for a in agents.values()), 4),
                "fallbacks": sum(a.fallbacks for a in agents.values()),
                "by_seat": {
                    a.name: {
                        "model": getattr(getattr(a, "runner", None), "model", None),
                        "effort": getattr(getattr(a, "runner", None), "effort", None),
                        "calls": a.calls,
                        "seconds": round(a.seconds, 2),
                        "estimated_cost_usd": None if a.unpriced_calls else round(a.cost_usd, 4),
                        "unpriced_calls": a.unpriced_calls,
                        "fallbacks": a.fallbacks,
                        "fallback_reasons": dict(a.fallback_reasons.most_common()),
                    }
                    for a in agents.values()
                },
            }

        if compact_jsonl:
            line = json.dumps(res, ensure_ascii=False, separators=(",", ":")) + "\n"
            with jsonl_lock:
                shard_idx = jsonl_written[0] // max(1, shard_size)
                jsonl_written[0] += 1
                shard_file = batch_dir / f"results-{shard_idx:03d}.jsonl"
                with shard_file.open("a", encoding="utf-8") as fh:
                    fh.write(line)
        else:
            (game_dir / "result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        if res.get("stopped"):
            safe_echo(f"  [{game_num:>3}/{games}] seed={g_seed} -> STOPPED: {res['stopped'][:200]}")
            return res

        winner = res.get("winner") or "DRAW"
        rounds = (res.get("stats") or {}).get("rounds", 0)
        elapsed_s = (res.get("elapsed_ms") or 0) / 1000.0
        llm_note = ""
        if "llm" in res:
            cost = res["llm"]["estimated_cost_usd"]
            llm_note = f" | LLM {res['llm']['calls']} calls ({'cost unknown' if cost is None else f'${cost:.2f}'})"
        safe_echo(f"  [{game_num:>3}/{games}] seed={g_seed} -> {winner:<16} R{rounds:<2} ({elapsed_s:.1f}s){llm_note}")
        return res

    try:
        with ThreadPoolExecutor(max_workers=n_workers) as boot_exec:
            futs = [boot_exec.submit(_boot_worker, forge_root, heap_mb) for _ in range(n_workers)]
            for f in as_completed(futs):
                w = f.result()
                workers_created.append(w)
                worker_pool.put(w)
        if n_workers == 1:
            for job in jobs:
                if (res := run_one(job)) is not None:
                    results.append(res)
        else:
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                futs = [pool.submit(run_one, job) for job in jobs]
                for f in as_completed(futs):
                    if (res := f.result()) is not None:
                        results.append(res)
    finally:
        for w in workers_created:
            w.close()
    if halted:
        safe_echo(f"Stopped early, {games - len(results)} game(s) not played: " + "; ".join(halted)
                  + (". Run again after the reset, or with --wait-for-limit to wait for it." if any("subscription limit" in h for h in halted) else "."))

    wall_seconds = round(time.monotonic() - t_batch, 2)
    summary = aggregate_forge([batch_dir])
    summary["directory"] = str(batch_dir)
    summary["wall_seconds"] = wall_seconds
    if halted:
        summary["halted"] = halted
    if budget is not None:
        summary["budget"] = budget.to_dict()

    report_text = render_report(summary)
    (batch_dir / "report.md").write_text(report_text + "\n", encoding="utf-8")
    meta["wall_seconds"] = wall_seconds
    meta["summary"] = {k: v for k, v in summary.items() if k != "cards"}
    (batch_dir / "batch.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return summary


def _boot_worker(forge_root: str | Path | None, heap_mb: int) -> ForgeWorker:
    w = ForgeWorker(forge_root, heap_mb=heap_mb)
    w.start()
    return w
