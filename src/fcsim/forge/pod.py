"""Custom pod orchestration and parallel bulk simulation on MTG Forge + LLM agents."""

from __future__ import annotations

import json
import queue
import random
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from ..agents import Budget, LimitReached, Runner
from ..cards import CardDatabase, read_decklist, resolve, validate_deck
from ..play.gamedir import slug
from ..workshop.project import deck_argument
from .agent import Pilot, RandomPilot, SeatAgent, build_system_prompt
from .report import aggregate_forge, render_report
from .runtime import ForgeError, ForgeWorker, bridge_root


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
        specs.append(
            {
                "original_index": idx,
                "name": name,
                "path": str(path),
                "commanders": [c.name for c in deck.commanders],
                "main": [{"name": c.name, "qty": count} for c, count in deck.cards],
                "decklist_text": dl.to_mtgo(),
                "primer": primer_text,
            }
        )
    return specs


EVAL_WEIGHTS = {"gbm": "eval/position-gbm.json", "linear": "eval/position-weights.json"}


def search_payload(search: dict | None) -> dict:
    """The search budget as the bridge takes it. With a learned evaluator, its fitted model goes with it, the same for
    every seat: `"evaluator": "gbm"` (the default; monotone gradient-boosted trees, forge-bridge/eval/position-gbm.json,
    from scripts/fit_search_eval_gbm.py) or `"linear"` (forge-bridge/eval/position-weights.json, from
    scripts/fit_search_eval.py); `"weights"` names another file of either kind. `"evaluator": "forge"` keeps Forge's
    GameStateEvaluator and the softmax temperature."""
    payload = dict(search or {})
    kind = payload.get("evaluator") or "gbm"
    weights_file = payload.pop("weights", None)
    if kind != "forge":
        if kind not in EVAL_WEIGHTS:
            raise ForgeError(f"Unknown search evaluator {kind!r}: gbm, linear or forge.")
        path = Path(weights_file) if weights_file else bridge_root() / EVAL_WEIGHTS[kind]
        if not path.exists():
            raise ForgeError(f"No evaluator model at {path}: fit one with scripts/fit_search_eval_gbm.py "
                             "(or fit_search_eval.py), or pass --search-eval forge.")
        weights = json.loads(path.read_text(encoding="utf-8"))
        payload["evaluator"] = kind
        payload["eval_weights"] = {k: v for k, v in weights.items() if k != "fit"}
    return payload


def play_forge_batch(
    deck_paths: list[str | Path],
    database: CardDatabase,
    *,
    games: int = 1,
    workers: int = 1,
    seed: int | None = None,
    llm_seats: str = "none",
    scope: str = "tactical",
    runner_factory: Callable[[int, str], Runner] | None = None,
    budget: Budget | None = None,
    max_rounds: int = 15,
    timeout_seconds: int = 1800,
    shuffle_seats: bool = True,
    deck_primers: bool | frozenset[str] = False,
    allow_illegal: bool = False,
    ai_simulation: bool = False,
    save_logs: bool | None = None,
    forge_root: str | Path | None = None,
    heap_mb: int = 2048,
    out_root: str | Path = "games",
    wait_for_limit: bool = False,
    pilot: str = "llm",
    search: dict | None = None,
    search_seats: str | None = None,
    hybrid: dict | None = None,
    positions: bool = False,
    llm_facts: str = "none",
    echo: Callable[[str], None] = lambda line: print(line, flush=True),
) -> dict:
    """Run 1 to N games of a custom Commander pod on MTG Forge with optional LLM-piloted seats.

    Spawns `min(workers, games)` persistent Forge JVM workers so card-database boot time (~3-4s)
    is amortized across the whole batch. Saves per-game JSON results, LLM decision logs, and a
    batch summary report under `out_root`.

    A subscription limit reached by a pilot stops the batch: the game it came in is recorded as stopped and left out of
    the win rates, and the games not yet begun are not played. With `wait_for_limit`, the pilot waits for the limit to
    reset and the game goes on.

    `pilot` says who answers the seats `llm_seats` names: "llm" (a model, through `runner_factory`) or "random" (a seeded
    random choice among the legal options, no model calls). "search" plays every seat, whatever `llm_seats` says, with
    the same search program and budget (`search`: candidates, rollouts, temperature), inside Forge: no seat is played
    differently from another. `search_seats` (as `llm_seats`: '0', '0,1', a deck name) makes only those seats search and
    leaves the rest to Forge's heuristic AI: an asymmetric game, for measuring the pilot's strength, never a deck's.
    """
    if pilot not in ("llm", "random", "search", "hybrid"):
        raise ValueError(f"Unknown pilot {pilot!r}: 'llm', 'random', 'search' or 'hybrid'.")
    if llm_facts not in ("none", "sim"):
        raise ValueError(f"Unknown llm_facts {llm_facts!r}: 'none' or 'sim'.")
    # `llm_facts` "sim": every LLM seat's options carry the search's simulated chance to win, with the `search` budget.
    # Hybrid seats always attach precomputed search facts to escalated frames.
    facts = (llm_facts == "sim" and pilot == "llm") or pilot == "hybrid"
    if not 2 <= len(deck_paths) <= 4:
        raise ValueError("A Forge Commander pod takes 2 to 4 decks.")
    specs = _load_seat_specs(deck_paths, database, deck_primers=deck_primers, allow_illegal=allow_illegal)
    names = [s["name"] for s in specs]
    if pilot == "search":
        search_indices = set(range(len(names))) if search_seats is None else resolve_llm_seats(search_seats, names)
        llm_original_indices: set[int] = set()

        def seat_mode(is_llm: bool, orig: int) -> str:
            return "search" if orig in search_indices else "ai"
    elif pilot == "hybrid":
        llm_original_indices = resolve_llm_seats(llm_seats, names)

        def seat_mode(is_llm: bool, orig: int) -> str:
            return "hybrid" if is_llm else "ai"
    else:
        llm_original_indices = resolve_llm_seats(llm_seats, names)

        def seat_mode(is_llm: bool, orig: int) -> str:
            return "llm" if is_llm else "ai"
    if llm_original_indices and pilot in ("llm", "hybrid") and runner_factory is None:
        raise ValueError(f"{pilot.upper()} seats requested but no runner_factory was provided.")

    base_seed = seed if seed is not None else secrets.randbelow(2**31)
    include_log = (bool(llm_original_indices) or games <= 5) if save_logs is None else save_logs

    # Create output directory
    label = "forge_" + "-".join(names)
    stamp = f"{datetime.now():%Y-%m-%d_%H%M%S}"
    batch_dir = Path(out_root) / f"{stamp}_{slug(label)}_{base_seed % 10000:04d}"
    (batch_dir / "games").mkdir(parents=True, exist_ok=True)

    meta = {
        "engine": "forge",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "games_requested": games,
        "workers": min(workers, games),
        "base_seed": base_seed,
        "max_rounds": max_rounds,
        "scope": scope,
        "pilot": pilot,
        **({"llm_facts": llm_facts} if llm_facts == "sim" and pilot == "llm" else {}),
        **({"search": search or {}} if pilot in ("search", "hybrid") or facts else {}),
        **({"hybrid": hybrid or {}} if pilot == "hybrid" else {}),
        "ai_simulation": ai_simulation,
        "shuffle_seats": shuffle_seats,
        "seats": [
            {
                "name": s["name"],
                "path": s["path"],
                "commanders": s["commanders"],
                "mode": seat_mode(s["original_index"] in llm_original_indices, s["original_index"]),
                "has_primer": bool(s["primer"]),
            }
            for s in specs
        ],
    }
    (batch_dir / "batch.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # Pre-build per-game jobs
    jobs = []
    for idx in range(games):
        g_seed = base_seed + idx
        order = list(range(len(specs)))
        if shuffle_seats:
            random.Random(f"forge-seating-{g_seed}").shuffle(order)
        jobs.append((idx + 1, g_seed, order))

    n_workers = max(1, min(workers, games))
    worker_pool: queue.Queue[ForgeWorker] = queue.Queue()
    print_lock = threading.Lock()
    halted: list[str] = []  # why the batch stopped early, once a pilot has reached a subscription limit
    t_batch = time.monotonic()

    def safe_echo(msg: str) -> None:
        with print_lock:
            echo(msg)

    safe_echo(
        f"Starting {n_workers} Forge worker(s) for {games} game(s): "
        + ", ".join(f"{s['name']}({seat_mode(s['original_index'] in llm_original_indices, s['original_index']).upper()})" for s in specs)
    )

    # Boot workers in parallel so JVM startup overlaps
    workers_created: list[ForgeWorker] = []
    with ThreadPoolExecutor(max_workers=n_workers) as boot_exec:
        futs = [boot_exec.submit(_boot_worker, forge_root, heap_mb) for _ in range(n_workers)]
        for f in as_completed(futs):
            w = f.result()
            workers_created.append(w)
            worker_pool.put(w)

    def run_one(job: tuple[int, int, list[int]]) -> dict | None:
        game_num, g_seed, order = job
        if halted:
            return None
        game_id = f"game-{game_num:03d}"
        game_dir = batch_dir / "games" / game_id
        game_dir.mkdir(parents=True, exist_ok=True)
        decisions_path = game_dir / "decisions.jsonl"

        seat_payloads = []
        agents: dict[int, Pilot] = {}
        for seat_pos, orig_idx in enumerate(order):
            s = specs[orig_idx]
            is_llm = orig_idx in llm_original_indices
            seat_payloads.append(
                {
                    "name": s["name"],
                    "mode": seat_mode(is_llm, orig_idx),
                    "scope": scope,
                    "commanders": s["commanders"],
                    "main": s["main"],
                }
            )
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
                sys_prompt = build_system_prompt(s["name"], s["commanders"], s["decklist_text"], s["primer"], facts=facts)
                agents[seat_pos] = SeatAgent(
                    seat_index=seat_pos,
                    name=s["name"],
                    runner=runner_factory(orig_idx, s["name"]),
                    system_prompt=sys_prompt,
                    decisions_log=decisions_path,
                    echo=safe_echo if games == 1 else None,
                    notify=safe_echo,
                    wait_for_limit=wait_for_limit,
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
                include_log=include_log,
                ai_simulation=ai_simulation,
                search=search_payload(search) if pilot in ("search", "hybrid") or facts else None,
                hybrid=hybrid if pilot == "hybrid" else None,
                positions=positions,
                llm_facts=llm_facts == "sim" and pilot == "llm",
                on_decision=handle_decision if agents else None,
            )
        except LimitReached as exc:
            hours, minutes = divmod(exc.seconds // 60, 60)
            halted.append(f"game {game_num}: subscription limit reached, resets in about {hours}h{minutes:02d}m: {str(exc)[:300].rstrip('.')}")
            res = {"kind": "game_result", "game_id": game_id, "seed": g_seed, "stopped": f"subscription limit: {str(exc)[:500]}",
                   "resets_in_seconds": exc.seconds}
        finally:
            worker_pool.put(worker)
            for agent in agents.values():
                close = getattr(getattr(agent, "runner", None), "close", None)
                if callable(close):
                    close()

        # Save log, positions, and hybrid disagreements separately to keep result.json compact
        log_lines = res.pop("log", None)
        position_table = res.pop("positions", None)
        disagreements = res.pop("disagreements", None)
        if position_table:
            (game_dir / "positions.json").write_text(json.dumps(position_table), encoding="utf-8")
        if log_lines:
            (game_dir / "log.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        if disagreements is not None:
            lines = [json.dumps(d, ensure_ascii=False) for d in disagreements]
            (game_dir / "disagreements.jsonl").write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")

        hybrid_seats = [st["hybrid"] for st in (res.get("stats") or {}).get("seats", []) if st.get("hybrid")]
        if hybrid_seats:
            handled = sum(int(h.get("handled_locally") or 0) for h in hybrid_seats)
            escalated = sum(int(h.get("escalated") or 0) for h in hybrid_seats)
            agreements = sum(int(h.get("agreements") or 0) for h in hybrid_seats)
            disagree_n = sum(int(h.get("disagreements") or 0) for h in hybrid_seats)
            esc_reasons: dict[str, int] = {}
            for h in hybrid_seats:
                for rk, rv in (h.get("escalation_reasons") or {}).items():
                    esc_reasons[rk] = esc_reasons.get(rk, 0) + int(rv)
            total_dec = handled + escalated
            res["hybrid"] = {
                "handled_locally": handled,
                "escalated": escalated,
                "escalation_reasons": esc_reasons,
                "agreements": agreements,
                "disagreements": disagree_n,
                "local_rate": round(handled / total_dec, 4) if total_dec else 1.0,
            }

        if agents:
            res["llm"] = {
                "calls": sum(a.calls for a in agents.values()),
                "seconds": round(sum(a.seconds for a in agents.values()), 2),
                "estimated_cost_usd": round(sum(a.cost_usd for a in agents.values()), 4),
                "fallbacks": sum(a.fallbacks for a in agents.values()),
                "by_seat": {
                    a.name: {
                        "calls": a.calls,
                        "seconds": round(a.seconds, 2),
                        "estimated_cost_usd": round(a.cost_usd, 4),
                        "fallbacks": a.fallbacks,
                        "fallback_reasons": dict(a.fallback_reasons.most_common()),
                    }
                    for a in agents.values()
                },
            }

        (game_dir / "result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        if res.get("stopped"):
            safe_echo(f"  [{game_num:>3}/{games}] seed={g_seed} -> STOPPED: {res['stopped'][:200]}")
            return res

        winner = res.get("winner") or "DRAW"
        rounds = (res.get("stats") or {}).get("rounds", 0)
        elapsed_s = (res.get("elapsed_ms") or 0) / 1000.0
        llm_note = ""
        if "llm" in res:
            llm_note = f" | LLM {res['llm']['calls']} calls (${res['llm']['estimated_cost_usd']:.2f})"
        if "hybrid" in res:
            h = res["hybrid"]
            tot = h["handled_locally"] + h["escalated"]
            pct = (100.0 * h["escalated"] / tot) if tot else 0.0
            llm_note += f" | hybrid {h['escalated']}/{tot} escalated ({pct:.0f}%), {h['disagreements']} disagreements"
        searched = [st["search"] for st in (res.get("stats") or {}).get("seats", []) if st.get("search")]
        if searched:
            llm_note += (f" | search {sum(x['priority_searched'] + x['attack_searched'] for x in searched)} decisions, "
                         f"{sum(x['rollouts'] for x in searched)} rollouts, {sum(x['rollout_failures'] for x in searched)} failed, "
                         f"{sum(x['fallbacks'] for x in searched)} fallbacks")
        safe_echo(f"  [{game_num:>3}/{games}] seed={g_seed} -> {winner:<16} R{rounds:<2} ({elapsed_s:.1f}s){llm_note}")
        return res

    results: list[dict] = []
    try:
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
                  + ". Run again after the reset, or with --wait-for-limit to wait for it.")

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
