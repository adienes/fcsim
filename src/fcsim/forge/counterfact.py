"""Multi-Slot Amortized Branch-at-Draw ("Ghost-Card Counterfactuals") orchestration and analysis."""

from __future__ import annotations

import json
import math
import queue
import random
import secrets
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from ..cards import CardDatabase
from ..play.gamedir import slug
from .pod import _load_seat_specs, search_payload
from .runtime import ForgeTimeoutError, ForgeWorker
from .stats import latin_square_schedule, msprt_paired


def parse_swap_spec(raw: str) -> tuple[str, str]:
    """Parse a swap specification like ``'Card A -> Card B'`` or ``'Card A=>Card B'``."""
    for sep in ("->", "=>", "::"):
        if sep in raw:
            left, right = raw.split(sep, 1)
            out_card = left.strip()
            in_card = right.strip()
            if out_card and in_card:
                return out_card, in_card
    raise ValueError(f"Invalid swap spec {raw!r}: expected 'Out Card -> In Card'.")


def _mean_se(values: list[float]) -> tuple[float, float]:
    n = len(values)
    if n == 0:
        return 0.0, 0.0
    m = sum(values) / n
    if n < 2:
        return m, 0.0
    var = sum((x - m) ** 2 for x in values) / (n - 1)
    return m, math.sqrt(var / n)


def summarize_counterfactuals(
    records: list[dict],
    *,
    alpha: float = 0.05,
    tau: float = 0.15,
    min_n: int = 10,
) -> dict:
    """Aggregate Branch-at-Draw counterfactual game records with unbiased Neyman estimation and mSPRT."""
    valid_games = [r for r in records if not (r.get("base") or {}).get("error")]
    n_games = len(valid_games)
    base_wins = sum(1 for r in valid_games if (r.get("base") or {}).get("target_won"))
    base_borda = (
        sum(float((r.get("base") or {}).get("target_borda", 0.5)) for r in valid_games) / n_games
        if n_games
        else 0.0
    )
    total_elapsed_ms = sum(int(r.get("elapsed_ms") or 0) for r in records)

    # Group branch records by swap id
    swap_meta: dict[str, dict] = {}
    overall_wr_diffs: dict[str, list[float]] = {}
    overall_borda_diffs: dict[str, list[float]] = {}
    touched_wr_diffs: dict[str, list[float]] = {}
    touched_borda_diffs: dict[str, list[float]] = {}
    touch_rounds: dict[str, list[int]] = {}
    touch_reasons: dict[str, Counter[str]] = {}
    fork_modes: dict[str, Counter[str]] = {}
    wlt: dict[str, list[int]] = {}  # [gained, lost, tied]
    branch_errors: Counter[str] = Counter()

    for r in valid_games:
        base = r.get("base") or {}
        base_won = 1.0 if base.get("target_won") else 0.0
        base_b = float(base.get("target_borda", 0.5))

        for br in r.get("branches") or []:
            sid = str(br.get("id") or f"{br.get('out')}->{br.get('in')}")
            if sid not in swap_meta:
                swap_meta[sid] = {"id": sid, "out": br.get("out", ""), "in": br.get("in", "")}
                overall_wr_diffs[sid] = []
                overall_borda_diffs[sid] = []
                touched_wr_diffs[sid] = []
                touched_borda_diffs[sid] = []
                touch_rounds[sid] = []
                touch_reasons[sid] = Counter()
                fork_modes[sid] = Counter()
                wlt[sid] = [0, 0, 0]

            if br.get("error"):
                branch_errors[sid] += 1
                continue

            if not br.get("touched"):
                # Under CRN, an untouched card produces identical base and variant outcomes -> exact 0 diff
                overall_wr_diffs[sid].append(0.0)
                overall_borda_diffs[sid].append(0.0)
                continue

            br_won = 1.0 if br.get("target_won") else 0.0
            br_b = float(br.get("target_borda", 0.5))
            d_wr = br_won - base_won
            d_b = br_b - base_b

            overall_wr_diffs[sid].append(d_wr)
            overall_borda_diffs[sid].append(d_b)
            touched_wr_diffs[sid].append(d_wr)
            touched_borda_diffs[sid].append(d_b)
            touch_rounds[sid].append(int(br.get("touch_round") or 0))
            touch_reasons[sid][str(br.get("touch_reason") or "unknown")] += 1
            fork_modes[sid][str(br.get("fork_mode") or "unknown")] += 1

            if d_wr > 0:
                wlt[sid][0] += 1
            elif d_wr < 0:
                wlt[sid][1] += 1
            else:
                wlt[sid][2] += 1

    swaps_summary: list[dict] = []
    for sid, meta in swap_meta.items():
        owr = overall_wr_diffs[sid]
        ob = overall_borda_diffs[sid]
        twr = touched_wr_diffs[sid]
        tb = touched_borda_diffs[sid]
        n_eff = len(owr)
        n_touched = len(twr)

        owr_m, owr_se = _mean_se(owr)
        ob_m, ob_se = _mean_se(ob)
        twr_m, twr_se = _mean_se(twr)
        tb_m, tb_se = _mean_se(tb)

        swaps_summary.append(
            {
                **meta,
                "games": n_eff,
                "touched": n_touched,
                "touch_rate": round(n_touched / n_eff, 4) if n_eff else 0.0,
                "wins_gained": wlt[sid][0],
                "wins_lost": wlt[sid][1],
                "ties": wlt[sid][2],
                "mean_touch_round": round(sum(touch_rounds[sid]) / n_touched, 2) if n_touched else None,
                "touch_reasons": dict(touch_reasons[sid].most_common()),
                "fork_modes": dict(fork_modes[sid].most_common()),
                "branch_errors": branch_errors[sid],
                "overall_wr_delta": round(owr_m, 4),
                "overall_wr_se": round(owr_se, 4),
                "overall_borda_delta": round(ob_m, 4),
                "overall_borda_se": round(ob_se, 4),
                "touched_wr_delta": round(twr_m, 4),
                "touched_wr_se": round(twr_se, 4),
                "touched_borda_delta": round(tb_m, 4),
                "touched_borda_se": round(tb_se, 4),
                "msprt_wr": msprt_paired(twr, alpha=alpha, tau=tau, min_n=min_n),
                "msprt_borda": msprt_paired(tb, alpha=alpha, tau=tau, min_n=min_n),
                "msprt_overall_wr": msprt_paired(owr, alpha=alpha, tau=tau, min_n=min_n),
            }
        )

    swaps_summary.sort(key=lambda s: (-s["overall_borda_delta"], -s["overall_wr_delta"], s["id"]))
    return {
        "games": n_games,
        "total_records": len(records),
        "base_wins": base_wins,
        "base_win_rate": round(base_wins / n_games, 4) if n_games else 0.0,
        "base_borda": round(base_borda, 4),
        "elapsed_seconds": round(total_elapsed_ms / 1000.0, 2),
        "swaps": swaps_summary,
    }


def render_counterfactual_report(summary: dict) -> str:
    """Render a compact terminal summary of Branch-at-Draw counterfactual results."""
    n = summary["games"]
    if n == 0:
        return "No valid counterfactual games completed."
    lines = [
        f"BRANCH-AT-DRAW COUNTERFACTUAL REPORT  {n} base game(s) | "
        f"Base WR: {summary['base_win_rate'] * 100:.1f}% ({summary['base_wins']}/{n}) | "
        f"Base Borda: {summary['base_borda'] * 100:.1f}% | Engine time: {summary['elapsed_seconds']:.1f}s",
        "",
        "SWAP (out -> in)                           touch    W/L/T   drawnΔ    allΔ    bordaΔ   av-p   status",
    ]
    for s in summary["swaps"]:
        label = f"{s['out']} -> {s['in']}"
        touch = f"{s['touched']:>3}/{s['games']:<3}"
        wlt_s = f"{s['wins_gained']}/{s['wins_lost']}/{s['ties']}"
        d_wr = f"{s['touched_wr_delta'] * 100:+5.1f}%"
        o_wr = f"{s['overall_wr_delta'] * 100:+5.1f}%"
        o_b = f"{s['overall_borda_delta'] * 100:+5.1f}%"
        av_p = f"{s['msprt_borda']['always_valid_p']:.3f}"
        dec = s["msprt_borda"]["decision"]
        lines.append(
            f"  {label[:40]:<40} {touch}  {wlt_s:<7} {d_wr}   {o_wr}   {o_b}   {av_p}  {dec}"
        )
    return "\n".join(lines)


def run_counterfactual_batch(
    deck_paths: list[str | Path],
    swaps: list[tuple[str, str]],
    database: CardDatabase,
    *,
    games: int = 20,
    workers: int = 1,
    seed: int | None = None,
    target_index: int = 0,
    pilot: str = "ai",
    search: dict | None = None,
    max_rounds: int = 15,
    timeout_seconds: int = 600,
    branch_timeout_seconds: int = 300,
    watchdog_seconds: float | None = None,
    latin_square: bool = False,
    shuffle_seats: bool = True,
    allow_illegal: bool = False,
    ai_simulation: bool = False,
    forge_root: str | Path | None = None,
    heap_mb: int = 2048,
    out_root: str | Path = "games",
    alpha: float = 0.05,
    tau: float = 0.15,
    echo: Callable[[str], None] = lambda line: print(line, flush=True),
) -> dict:
    """Run ``games`` amortized Branch-at-Draw counterfactual pods across persistent Forge JVM workers."""
    if pilot not in ("ai", "search"):
        raise ValueError(f"Counterfactual runner supports pilot 'ai' or 'search', got {pilot!r}.")
    if not 2 <= len(deck_paths) <= 4:
        raise ValueError("A Forge Commander pod takes 2 to 4 decks.")
    if not swaps:
        raise ValueError("Provide at least one (out_card, in_card) swap.")

    specs = _load_seat_specs(deck_paths, database, allow_illegal=allow_illegal)
    if not 0 <= target_index < len(specs):
        raise ValueError(f"target_index {target_index} out of range (0..{len(specs) - 1}).")

    base_seed = seed if seed is not None else secrets.randbelow(2**31)
    names = [s["name"] for s in specs]
    swap_payloads = [{"id": f"swap-{i}", "out": a, "in": b} for i, (a, b) in enumerate(swaps)]

    label = "cf_" + names[target_index]
    stamp = f"{datetime.now():%Y-%m-%d_%H%M%S}"
    batch_dir = Path(out_root) / f"{stamp}_{slug(label)}_{base_seed % 10000:04d}"
    batch_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = batch_dir / "counterfactuals.jsonl"

    # Build seat rotation jobs
    jobs: list[tuple[int, int, list[int]]] = []
    if latin_square:
        n_seats = len(specs)
        n_blocks = max(1, (games + n_seats - 1) // n_seats)
        sched = latin_square_schedule(n_seats, [base_seed + b for b in range(n_blocks)])
        for entry in sched[:games]:
            jobs.append((entry["game_num"], entry["seed"], entry["seat_order"]))
    else:
        for idx in range(games):
            g_seed = base_seed + idx
            order = list(range(len(specs)))
            if shuffle_seats:
                random.Random(f"forge-seating-{g_seed}").shuffle(order)
            jobs.append((idx + 1, g_seed, order))

    n_workers = max(1, min(workers, len(jobs)))
    worker_pool: queue.Queue[ForgeWorker] = queue.Queue()
    write_lock = threading.Lock()
    t_batch = time.monotonic()

    def safe_echo(msg: str) -> None:
        with write_lock:
            echo(msg)

    safe_echo(
        f"Starting {n_workers} Forge worker(s) for {len(jobs)} Branch-at-Draw game(s) "
        f"watching {len(swaps)} swap(s) on {names[target_index]} ({pilot.upper()})"
    )

    workers_created: list[ForgeWorker] = []
    with ThreadPoolExecutor(max_workers=n_workers) as boot_exec:
        futs = [boot_exec.submit(_boot_cf_worker, forge_root, heap_mb) for _ in range(n_workers)]
        for f in as_completed(futs):
            w = f.result()
            workers_created.append(w)
            worker_pool.put(w)

    search_arg = search_payload(search) if pilot == "search" else None

    def run_one(job: tuple[int, int, list[int]]) -> dict:
        game_num, g_seed, order = job
        game_id = f"cf-{game_num:04d}"
        seat_payloads = []
        target_pos = 0
        for seat_pos, orig_idx in enumerate(order):
            s = specs[orig_idx]
            if orig_idx == target_index:
                target_pos = seat_pos
            seat_payloads.append(
                {
                    "name": s["name"],
                    "mode": pilot,
                    "commanders": s["commanders"],
                    "main": s["main"],
                }
            )
        worker = worker_pool.get()
        try:
            res = worker.run_counterfactual(
                game_id=game_id,
                seed=g_seed,
                seats=seat_payloads,
                swaps=swap_payloads,
                target_seat=target_pos,
                max_rounds=max_rounds,
                timeout_seconds=timeout_seconds,
                branch_timeout_seconds=branch_timeout_seconds,
                watchdog_seconds=watchdog_seconds,
                ai_simulation=ai_simulation,
                search=search_arg,
            )
        except ForgeTimeoutError as exc:
            try:
                worker.start()
            except Exception:  # noqa: BLE001
                pass
            res = {
                "kind": "counterfactual_result",
                "game_id": game_id,
                "seed": g_seed,
                "target_seat": target_pos,
                "target_name": names[target_index],
                "elapsed_ms": 0,
                "base": {"error": str(exc), "is_draw": True, "win_condition": "WatchdogTimeout"},
                "branches": [],
            }
        finally:
            worker_pool.put(worker)

        with write_lock:
            with jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(res, ensure_ascii=False) + "\n")
            base = res.get("base") or {}
            touched_n = sum(1 for b in (res.get("branches") or []) if b.get("touched"))
            winner = base.get("winner") or "DRAW"
            rounds = base.get("rounds", 0)
            sec = (res.get("elapsed_ms") or 0) / 1000.0
            echo(
                f"  [{game_num:>3}/{len(jobs)}] seed={g_seed} -> {winner:<16} R{rounds:<2} "
                f"| {touched_n}/{len(swaps)} touched ({sec:.1f}s)"
            )
        return res

    records: list[dict] = []
    try:
        if n_workers == 1:
            for job in jobs:
                records.append(run_one(job))
        else:
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                futs = [pool.submit(run_one, job) for job in jobs]
                for f in as_completed(futs):
                    records.append(f.result())
    finally:
        for w in workers_created:
            w.close()

    summary = summarize_counterfactuals(records, alpha=alpha, tau=tau)
    summary["directory"] = str(batch_dir)
    summary["wall_seconds"] = round(time.monotonic() - t_batch, 2)
    summary["base_seed"] = base_seed
    summary["pilot"] = pilot
    summary["target_deck"] = names[target_index]

    (batch_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (batch_dir / "report.md").write_text(render_counterfactual_report(summary) + "\n", encoding="utf-8")
    return summary


def _boot_cf_worker(forge_root: str | Path | None, heap_mb: int) -> ForgeWorker:
    w = ForgeWorker(forge_root, heap_mb=heap_mb)
    w.start()
    return w
