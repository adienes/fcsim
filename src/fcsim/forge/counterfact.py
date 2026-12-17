"""Multi-Slot Amortized Branch-at-Draw ("Ghost-Card Counterfactuals") orchestration and analysis."""

from __future__ import annotations

import json
import math
import queue
import random
import secrets
import sys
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
from .runtime import ForgeError, ForgeTimeoutError, ForgeWorker
from .stats import ebh_reject, latin_square_schedule, msprt_paired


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


def load_counterfactuals(paths: list[str | Path]) -> list[dict]:
    """Load counterfactual records from one or more directories or ``counterfactuals.jsonl`` files."""
    records: list[dict] = []
    seen: set[Path] = set()
    for raw in paths:
        p = Path(raw)
        files = [p] if p.is_file() else sorted(p.rglob("counterfactuals*.jsonl"))
        for f in files:
            rp = f.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            lines = f.read_text(encoding="utf-8").splitlines()
            for idx, line in enumerate(lines):
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except json.JSONDecodeError:
                    if idx == len(lines) - 1:
                        print(f"Warning: skipping truncated trailing JSONL line in {f}", file=sys.stderr)
                        continue
                    raise
                if isinstance(obj, dict) and obj.get("kind") == "counterfactual_result":
                    records.append(obj)
    return records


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
    """Aggregate Branch-at-Draw counterfactual game records with matched-control differencing, mSPRT, and e-BH FDR control.

    - Records are sorted deterministically by ``(game_id, seed)`` before sequential testing so mSPRT
      results are invariant to parallel worker completion order.
    - For ``game_copier`` branches, diffs are computed against the matched control fork (``variant - control``)
      to cancel fork artifacts; for ``from_start`` / ``from_start_fallback`` branches, diffs are computed
      against the exact CRN ``base`` outcome.
    - Reports measured fork fidelity (``control_diverged_from_base`` rate broken down by ``touch_reason``).
    - Pairs where either arm errored or timed out are excluded cleanly and counted separately.
    """
    ordered = sorted(records, key=lambda r: (str(r.get("game_id", "")), int(r.get("seed") or 0)))

    base_errors = 0
    base_timeouts = 0
    valid_games: list[dict] = []
    for r in ordered:
        base = r.get("base") or {}
        if base.get("error"):
            base_errors += 1
        elif base.get("win_condition") in ("Timeout", "WatchdogTimeout"):
            base_timeouts += 1
        else:
            valid_games.append(r)

    n_games = len(valid_games)
    base_wins = sum(1 for r in valid_games if (r.get("base") or {}).get("target_won"))
    base_borda = (
        sum(float((r.get("base") or {}).get("target_borda", 0.5)) for r in valid_games) / n_games
        if n_games
        else 0.0
    )
    total_elapsed_ms = sum(int(r.get("elapsed_ms") or 0) for r in ordered)

    swap_meta: dict[str, dict] = {}
    overall_wr_diffs: dict[str, list[float]] = {}
    overall_borda_diffs: dict[str, list[float]] = {}
    touched_wr_diffs: dict[str, list[float]] = {}
    touched_borda_diffs: dict[str, list[float]] = {}
    touch_rounds: dict[str, list[int]] = {}
    touch_reasons: dict[str, Counter[str]] = {}
    fork_modes: dict[str, Counter[str]] = {}
    wlt: dict[str, list[int]] = {}
    branch_errors: Counter[str] = Counter()
    branch_timeouts: Counter[str] = Counter()

    # Fork fidelity tracking: how often matched control copy diverged from base
    fidelity_total_by_reason: Counter[str] = Counter()
    fidelity_div_by_reason: Counter[str] = Counter()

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

            if br.get("error") or br.get("control_error"):
                branch_errors[sid] += 1
                continue

            if not br.get("touched"):
                overall_wr_diffs[sid].append(0.0)
                overall_borda_diffs[sid].append(0.0)
                continue

            if br.get("win_condition") in ("Timeout", "WatchdogTimeout") or br.get("control_win_condition") in (
                "Timeout",
                "WatchdogTimeout",
            ):
                branch_timeouts[sid] += 1
                continue

            reason = str(br.get("touch_reason") or "unknown")
            fmode = str(br.get("fork_mode") or "unknown")
            if fmode == "game_copier" and "control_target_won" in br:
                ref_won = 1.0 if br.get("control_target_won") else 0.0
                ref_b = float(br.get("control_target_borda", 0.5))
                fidelity_total_by_reason[reason] += 1
                if br.get("control_diverged_from_base"):
                    fidelity_div_by_reason[reason] += 1
            else:
                ref_won = base_won
                ref_b = base_b

            br_won = 1.0 if br.get("target_won") else 0.0
            br_b = float(br.get("target_borda", 0.5))
            d_wr = br_won - ref_won
            d_b = br_b - ref_b

            overall_wr_diffs[sid].append(d_wr)
            overall_borda_diffs[sid].append(d_b)
            touched_wr_diffs[sid].append(d_wr)
            touched_borda_diffs[sid].append(d_b)
            touch_rounds[sid].append(int(br.get("touch_round") or 0))
            touch_reasons[sid][reason] += 1
            fork_modes[sid][fmode] += 1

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
                "branch_timeouts": branch_timeouts[sid],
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

    # Apply Wang & Ramdas e-BH FDR control across all K swaps
    borda_e_vals = [float(s["msprt_borda"]["max_e_value"]) for s in swaps_summary]
    wr_e_vals = [float(s["msprt_wr"]["max_e_value"]) for s in swaps_summary]
    borda_ebh = ebh_reject(borda_e_vals, alpha=alpha)
    wr_ebh = ebh_reject(wr_e_vals, alpha=alpha)
    for s, rb, rw in zip(swaps_summary, borda_ebh, wr_ebh, strict=True):
        s["ebh_borda_rejected"] = rb
        s["ebh_wr_rejected"] = rw

    swaps_summary.sort(key=lambda s: (-s["overall_borda_delta"], -s["overall_wr_delta"], s["id"]))

    total_fid = sum(fidelity_total_by_reason.values())
    total_div = sum(fidelity_div_by_reason.values())
    fork_fidelity = {
        "game_copier_controls": total_fid,
        "diverged_from_base": total_div,
        "divergence_rate": round(total_div / total_fid, 4) if total_fid else 0.0,
        "by_reason": {
            reason: {
                "controls": cnt,
                "diverged": fidelity_div_by_reason[reason],
                "divergence_rate": round(fidelity_div_by_reason[reason] / cnt, 4),
            }
            for reason, cnt in sorted(fidelity_total_by_reason.items())
        },
    }

    return {
        "games": n_games,
        "total_records": len(ordered),
        "base_errors": base_errors,
        "base_timeouts": base_timeouts,
        "base_wins": base_wins,
        "base_win_rate": round(base_wins / n_games, 4) if n_games else 0.0,
        "base_borda": round(base_borda, 4),
        "elapsed_seconds": round(total_elapsed_ms / 1000.0, 2),
        "fork_fidelity": fork_fidelity,
        "swaps": swaps_summary,
    }


def render_counterfactual_report(summary: dict) -> str:
    """Render a compact terminal summary of Branch-at-Draw counterfactual results."""
    n = summary["games"]
    if n == 0:
        return "No valid counterfactual games completed."
    fid = summary.get("fork_fidelity") or {}
    fid_note = ""
    if fid.get("game_copier_controls"):
        fid_note = (
            f" | Copy fidelity: {fid['diverged_from_base']}/{fid['game_copier_controls']} "
            f"({fid['divergence_rate'] * 100:.1f}%) control diverged"
        )
    lines = [
        f"BRANCH-AT-DRAW COUNTERFACTUAL REPORT  {n} base game(s) | "
        f"Base WR: {summary['base_win_rate'] * 100:.1f}% ({summary['base_wins']}/{n}) | "
        f"Base Borda: {summary['base_borda'] * 100:.1f}% | Engine time: {summary['elapsed_seconds']:.1f}s{fid_note}",
        "",
        "SWAP (out -> in)                           touch    W/L/T   drawnΔ    allΔ    bordaΔ   av-p   e-BH  status",
    ]
    for s in summary["swaps"]:
        label = f"{s['out']} -> {s['in']}"
        touch = f"{s['touched']:>3}/{s['games']:<3}"
        wlt_s = f"{s['wins_gained']}/{s['wins_lost']}/{s['ties']}"
        d_wr = f"{s['touched_wr_delta'] * 100:+5.1f}%"
        o_wr = f"{s['overall_wr_delta'] * 100:+5.1f}%"
        o_b = f"{s['overall_borda_delta'] * 100:+5.1f}%"
        av_p = f"{s['msprt_borda']['always_valid_p']:.3f}"
        ebh_s = "YES" if s.get("ebh_borda_rejected") else "no "
        dec = s["msprt_borda"]["decision"]
        lines.append(
            f"  {label[:40]:<40} {touch}  {wlt_s:<7} {d_wr}   {o_wr}   {o_b}   {av_p}  {ebh_s}   {dec}"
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

    search_arg = search_payload(search) if pilot == "search" else None
    workers_created: list[ForgeWorker] = []
    records: list[dict] = []

    try:
        # Boot workers inside try/finally so partial boot failure never leaks already-started JVMs
        with ThreadPoolExecutor(max_workers=n_workers) as boot_exec:
            futs = [boot_exec.submit(_boot_cf_worker, forge_root, heap_mb) for _ in range(n_workers)]
            for f in as_completed(futs):
                w = f.result()
                workers_created.append(w)
                worker_pool.put(w)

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
            except (ForgeTimeoutError, ForgeError) as exc:
                is_to = isinstance(exc, ForgeTimeoutError)
                try:
                    worker.kill()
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
                    "base": {
                        "error": str(exc),
                        "is_draw": True,
                        "win_condition": "WatchdogTimeout" if is_to else "WorkerError",
                    },
                    "branches": [],
                }
            finally:
                worker_pool.put(worker)

            with write_lock:
                with jsonl_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(res, ensure_ascii=False) + "\n")
                base = res.get("base") or {}
                touched_n = sum(1 for b in (res.get("branches") or []) if b.get("touched"))
                winner = base.get("winner") or ("ERROR" if base.get("error") else "DRAW")
                rounds = base.get("rounds", 0)
                sec = (res.get("elapsed_ms") or 0) / 1000.0
                echo(
                    f"  [{game_num:>3}/{len(jobs)}] seed={g_seed} -> {winner:<16} R{rounds:<2} "
                    f"| {touched_n}/{len(swaps)} touched ({sec:.1f}s)"
                )
            return res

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
