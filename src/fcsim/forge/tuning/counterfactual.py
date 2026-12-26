"""What a swap would have done in the same game: the game is cloned where the card is drawn, and both cards are played on."""

from __future__ import annotations

import hashlib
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

from ...cards import CardDatabase
from ...play.gamedir import slug
from ..analysis.significance import ebh_reject, msprt_paired
from ..batch.pod import load_seat_specs
from ..batch.seating import latin_square_schedule
from ..engine.install import ForgeError
from ..engine.worker import ForgeTimeoutError, ForgeWorker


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


PILOT = "Forge's AI in every seat"


def _deck_key(record: dict) -> str:
    """The target deck's identity: the hash of its list, else its path, else its name (records from before either)."""
    deck = record.get("target_deck") or {}
    return str(deck.get("list_hash") or deck.get("path") or record.get("target_name") or "?")


def _deck_labels(records: list[dict]) -> dict[str, str]:
    """A name for each deck key: the deck's name, with its path or hash added when two different lists share it."""
    names: dict[str, dict] = {}
    for r in records:
        deck = r.get("target_deck") or {}
        names.setdefault(_deck_key(r), {"name": str(deck.get("name") or r.get("target_name") or "?"), "path": deck.get("path")})
    by_name = Counter(v["name"] for v in names.values())
    return {
        key: v["name"] if by_name[v["name"]] == 1 else f"{v['name']} ({v['path'] or key[:8]})"
        for key, v in names.items()
    }


def _list_hash(commanders: list[str], main: list[dict]) -> str:
    """A short hash of a deck's list, independent of line order."""
    lines = sorted(f"C {c}" for c in commanders) + sorted(f"{int(e.get('qty', 1))} {e['name']}" for e in main)
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()[:12]


def mean_se(values: list[float]) -> tuple[float, float]:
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
    - A swap is keyed by its deck (the list's hash, else its path, else its name) and its two cards, never by the
      positional id the runner gives it (``swap-0``), which two runs with different swaps share.
    - A game where the base never touched the swapped card is not assumed unchanged: Forge's AI plans from the whole
      decklist, so a swap can change play before the card is drawn. In a random share of such games (the record's
      ``untouched_rate``) the runner also plays the swap from the start; each such difference, divided by that share,
      stands for all the untouched games it was drawn from (Horvitz-Thompson), so the overall delta stays unbiased.
      Games from a run that checked none count as unchanged, and the summary says so (``untouched_assumed_unchanged``).
    - The e-value given to e-BH is each swap's e-process at the stopping time (the last game), which is a valid
      e-value; its running maximum is not.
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

    untouched_wr: dict[tuple, list[float]] = {}
    untouched_borda: dict[tuple, list[float]] = {}
    untouched_assumed: Counter[tuple] = Counter()
    deck_labels = _deck_labels(valid_games)

    for r in valid_games:
        base = r.get("base") or {}
        base_won = 1.0 if base.get("target_won") else 0.0
        base_b = float(base.get("target_borda", 0.5))
        deck = _deck_key(r)
        rate = float(r.get("untouched_rate") or 0.0)

        for br in r.get("branches") or []:
            sid = (deck, str(br.get("out", "")).casefold(), str(br.get("in", "")).casefold())
            if sid not in swap_meta:
                label = f"{deck_labels[deck]}: {br.get('out', '')} -> {br.get('in', '')}"
                swap_meta[sid] = {"id": label, "deck": deck_labels[deck], "out": br.get("out", ""), "in": br.get("in", "")}
                overall_wr_diffs[sid] = []
                overall_borda_diffs[sid] = []
                touched_wr_diffs[sid] = []
                touched_borda_diffs[sid] = []
                untouched_wr[sid] = []
                untouched_borda[sid] = []
                touch_rounds[sid] = []
                touch_reasons[sid] = Counter()
                fork_modes[sid] = Counter()
                wlt[sid] = [0, 0, 0]

            if br.get("error") or br.get("control_error"):
                branch_errors[sid] += 1
                continue

            if not br.get("touched"):
                if br.get("untouched_checked") and "target_won" in br and rate > 0.0:
                    if br.get("win_condition") in ("Timeout", "WatchdogTimeout"):
                        branch_timeouts[sid] += 1
                        continue
                    d_wr = (1.0 if br.get("target_won") else 0.0) - base_won
                    d_b = float(br.get("target_borda", 0.5)) - base_b
                    untouched_wr[sid].append(d_wr)
                    untouched_borda[sid].append(d_b)
                    overall_wr_diffs[sid].append(d_wr / rate)
                    overall_borda_diffs[sid].append(d_b / rate)
                else:
                    if rate <= 0.0:
                        untouched_assumed[sid] += 1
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

        owr_m, owr_se = mean_se(owr)
        ob_m, ob_se = mean_se(ob)
        twr_m, twr_se = mean_se(twr)
        tb_m, tb_se = mean_se(tb)
        uwr_m, uwr_se = mean_se(untouched_wr[sid])
        ub_m, ub_se = mean_se(untouched_borda[sid])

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
                "untouched_checked": len(untouched_wr[sid]),
                "untouched_changed": sum(1 for d in untouched_borda[sid] if d != 0.0),
                "untouched_wr_delta": round(uwr_m, 4) if untouched_wr[sid] else None,
                "untouched_wr_se": round(uwr_se, 4) if untouched_wr[sid] else None,
                "untouched_borda_delta": round(ub_m, 4) if untouched_borda[sid] else None,
                "untouched_borda_se": round(ub_se, 4) if untouched_borda[sid] else None,
                "untouched_assumed_unchanged": untouched_assumed[sid],
                "msprt_wr": msprt_paired(twr, alpha=alpha, tau=tau, min_n=min_n),
                "msprt_borda": msprt_paired(tb, alpha=alpha, tau=tau, min_n=min_n),
                "msprt_overall_wr": msprt_paired(owr, alpha=alpha, tau=tau, min_n=min_n),
            }
        )

    # Wang & Ramdas e-BH across all K swaps, on each e-process's value at the stopping time (the last game): that value
    # is an e-value, while its running maximum is not and would let noise through.
    borda_ebh = ebh_reject([float(s["msprt_borda"]["e_value"]) for s in swaps_summary], alpha=alpha)
    wr_ebh = ebh_reject([float(s["msprt_wr"]["e_value"]) for s in swaps_summary], alpha=alpha)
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
        # Every counterfactual game is Forge's AI in every seat (the runner takes no other seat): never an LLM result.
        "pilot": PILOT,
        "games": n_games,
        "total_records": len(ordered),
        "untouched_assumed_unchanged": sum(untouched_assumed.values()),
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
    pilot_line = f"PILOTED BY {summary.get('pilot', PILOT).upper()}: a Forge AI result, not an LLM one."
    n = summary["games"]
    if n == 0:
        return pilot_line + "\nNo valid counterfactual games completed."
    fid = summary.get("fork_fidelity") or {}
    fid_note = ""
    if fid.get("game_copier_controls"):
        fid_note = (
            f" | Copy fidelity: {fid['diverged_from_base']}/{fid['game_copier_controls']} "
            f"({fid['divergence_rate'] * 100:.1f}%) control diverged"
        )
    lines = [
        pilot_line,
        f"BRANCH-AT-DRAW COUNTERFACTUAL REPORT  {n} base game(s) | "
        f"Base WR: {summary['base_win_rate'] * 100:.1f}% ({summary['base_wins']}/{n}) | "
        f"Base Borda: {summary['base_borda'] * 100:.1f}% | Engine time: {summary['elapsed_seconds']:.1f}s{fid_note}",
    ]
    if summary.get("untouched_assumed_unchanged"):
        lines.append(
            f"  BIASED: {summary['untouched_assumed_unchanged']} swap-game(s) where the swapped card was never touched are "
            "counted as unchanged, but Forge's AI plans from the whole list and may play differently anyway; allΔ and "
            "bordaΔ leave that out (rerun with --untouched-rate above 0 to measure it)."
        )
    lines += [
        "  drawnΔ: win rate change in games that touched the card; allΔ, bordaΔ: over all games; untouched: games that",
        "  never touched it, replayed from the start (n, how many came out different, their Borda change).",
        "",
        "SWAP (out -> in)                           touch    W/L/T   drawnΔ    allΔ    bordaΔ   untouched           "
        "Borda: av-p  e-BH  status       Wins: av-p  e-BH  status",
    ]
    for s in summary["swaps"]:
        label = f"{s['out']} -> {s['in']}" if len({x.get("deck") for x in summary["swaps"]}) <= 1 else s["id"]
        touch = f"{s['touched']:>3}/{s['games']:<3}"
        wlt_s = f"{s['wins_gained']}/{s['wins_lost']}/{s['ties']}"
        d_wr = f"{s['touched_wr_delta'] * 100:+5.1f}%"
        o_wr = f"{s['overall_wr_delta'] * 100:+5.1f}%"
        o_b = f"{s['overall_borda_delta'] * 100:+5.1f}%"
        if s.get("untouched_checked"):
            untouched = f"{s['untouched_checked']:>3} {s['untouched_changed']:>2}x {s['untouched_borda_delta'] * 100:+5.1f}%"
        else:
            untouched = "  - (assumed 0)"
        cols = []
        for key, ebh in (("msprt_borda", "ebh_borda_rejected"), ("msprt_wr", "ebh_wr_rejected")):
            m = s[key]
            cols.append(f"{m['always_valid_p']:.3f}  {'YES' if s.get(ebh) else 'no '}   {m['decision']:<11}")
        lines.append(
            f"  {label[:40]:<40} {touch}  {wlt_s:<7} {d_wr}   {o_wr}   {o_b}   {untouched:<18}        "
            f"{cols[0]}       {cols[1]}"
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
    max_rounds: int = 15,
    timeout_seconds: int = 600,
    branch_timeout_seconds: int = 300,
    untouched_rate: float = 0.2,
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
    """Run ``games`` amortized Branch-at-Draw counterfactual pods across persistent Forge JVM workers, Forge's AI in every
    seat. In a random ``untouched_rate`` share of games, each swap the base game never touches is also played from the
    start (see ``summarize_counterfactuals``)."""
    if not 0.0 <= untouched_rate <= 1.0:
        raise ValueError("untouched_rate is a share of games, between 0 and 1.")
    if not 2 <= len(deck_paths) <= 4:
        raise ValueError("A Forge Commander pod takes 2 to 4 decks.")
    if not swaps:
        raise ValueError("Provide at least one (out_card, in_card) swap.")

    specs = load_seat_specs(deck_paths, database, allow_illegal=allow_illegal)
    if not 0 <= target_index < len(specs):
        raise ValueError(f"target_index {target_index} out of range (0..{len(specs) - 1}).")

    base_seed = seed if seed is not None else secrets.randbelow(2**31)
    names = [s["name"] for s in specs]
    swap_payloads = [{"id": f"swap-{i}", "out": a, "in": b} for i, (a, b) in enumerate(swaps)]
    target = specs[target_index]
    target_deck = {"name": target["name"], "path": target["path"], "list_hash": _list_hash(target["commanders"], target["main"])}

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
        f"watching {len(swaps)} swap(s) on {names[target_index]}, piloted by {PILOT}"
    )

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
                        "mode": "ai",
                        "commanders": s["commanders"],
                        "main": s["main"],
                    }
                )
            # which untouched swaps this game checks: drawn before play, so independent of how the game goes
            pick = random.Random(f"untouched-{g_seed}")
            game_swaps = [{**sw, "check_if_untouched": pick.random() < untouched_rate} for sw in swap_payloads]
            worker = worker_pool.get()
            try:
                res = worker.run_counterfactual(
                    game_id=game_id,
                    seed=g_seed,
                    seats=seat_payloads,
                    swaps=game_swaps,
                    target_seat=target_pos,
                    max_rounds=max_rounds,
                    timeout_seconds=timeout_seconds,
                    branch_timeout_seconds=branch_timeout_seconds,
                    watchdog_seconds=watchdog_seconds,
                    ai_simulation=ai_simulation,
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
            res.update(pilot=PILOT, target_deck=target_deck, untouched_rate=untouched_rate)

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
    summary["target_deck"] = target_deck

    (batch_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (batch_dir / "report.md").write_text(render_counterfactual_report(summary) + "\n", encoding="utf-8")
    return summary


def _boot_cf_worker(forge_root: str | Path | None, heap_mb: int) -> ForgeWorker:
    w = ForgeWorker(forge_root, heap_mb=heap_mb)
    w.start()
    return w
