"""Gandalf on Claude (any model), opponents on Forge's AI, N games at a time; resumable (skips pods whose log already shows a result).
Usage: run_batch.py OUT_DIR_NAME DECK_SUBDIR --model claude-haiku-5-5 --workers 12 [--pods FILE] [--effort low]"""
import argparse
import json
import os
import re
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = str(__import__("pathlib").Path(__file__).resolve().parents[1])
ap = argparse.ArgumentParser()
ap.add_argument("--repo", default=REPO, help="the checkout to run")
ap.add_argument("out"); ap.add_argument("deck")
ap.add_argument("--backend", default="claude", help="the pilots' model backend (claude, agy, codex, anthropic-api, gemini-api, "
                "openai-compat); claude and agy keep a stream-json conversation per seat")
ap.add_argument("--model", default="claude-haiku-5-5"); ap.add_argument("--effort", default="low")
ap.add_argument("--workers", type=int, default=12); ap.add_argument("--pods")
ap.add_argument("--max-cost", default="20")
ap.add_argument("--pilot", choices=["llm", "ai", "random"], default="llm", help="who plays Gandalf: a model, Forge's own AI, or random legal options")
ap.add_argument("--primers", action="store_true", help="put each deck's primer.md in its pilot's prompt (off: primers measured no better, 2026-12)")
ap.add_argument("--extra", default="", help="more fcsim forge pod arguments, space-separated")
ap.add_argument("--java-opts", default="", help="more JVM options (e.g. -Dflatmc.trace=true)")
ap.add_argument("--game-timeout", type=int, default=2400, help="seconds before a game is killed as hung, those it waits for a subscription limit to reset left out")
ap.add_argument("--watchdog", type=float, default=None, help="hard per-game Forge JVM watchdog timeout in seconds")
ap.add_argument("--compact-jsonl", action="store_true", help="emit sharded results-NNN.jsonl instead of per-game dirs and skip Forge text logs")
a = ap.parse_args()
REPO = a.repo
OUT = Path(REPO) / "games" / a.out
DECK = str(OUT / a.deck)

# every game of the batch plays on the build of the bridge there is now
if not os.environ.get("FCSIM_BRIDGE"):
    os.environ["FCSIM_BRIDGE"] = subprocess.run(["uv", "--directory", REPO, "run", "python", "-c", "from fcsim.forge.engine.install import pinned_build; print(pinned_build())"],
                                                capture_output=True, text=True, check=True).stdout.strip()

def done(log):
    return log.exists() and any(l.strip().startswith("[  1/1]") for l in log.read_text(errors="replace").splitlines())

def allowed(log):
    """The seconds a game may take. Waiting for a limit to reset was counted once, and 20 of 40 games were killed at it (2026-12-24)."""
    return a.game_timeout + sum(60 * (int(m) + 1) for m in re.findall(r"limit reached; waiting (\d+) minutes", log.read_text(errors="replace")))

def run_one(pod):
    log = OUT / f"pod-{pod['pod_idx']:03d}-seed-{pod['seed']}.log"
    if done(log):
        return 0
    if a.pilot == "llm":
        who = ["--llm", "0", "--backend", a.backend, "--model", a.model, "--effort", a.effort,
               *(["--stream-json", "--session-turns", "20"] if a.backend in ("claude", "agy") else []),
               "--max-calls", "600", "--max-cost", a.max_cost, "--wait-for-limit", *(["--primers"] if a.primers else [])]
    elif a.pilot == "random":
        who = ["--llm", "0", "--pilot", "random"]
    else:
        who = ["--llm", "none"]
    storage_flags = ["--compact-jsonl", "--no-logs"] if a.compact_jsonl else ["--save-logs"]
    watchdog_flags = ["--watchdog", str(a.watchdog)] if a.watchdog is not None else []
    cmd = ["uv", "--directory", REPO, "run", "fcsim", "forge", "pod", DECK, *pod["paths"], "--games", "1", "--workers", "1", *who,
           "--max-rounds", "15", "--timeout", "1800", "--seed", str(pod["seed"]), "--allow-illegal", *storage_flags, *watchdog_flags,
           "--out", str(OUT), *a.extra.split()]
    t0 = time.monotonic()
    with log.open("w") as fh:
        fh.write(f"{a.deck} pod {pod['pod_idx']} (seed {pod['seed']}) {a.model if a.pilot == 'llm' else a.pilot}: Gandalf vs {', '.join(pod['opponents'])}\n"); fh.flush()
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                env={**os.environ, "JAVA_TOOL_OPTIONS": ("-XX:ActiveProcessorCount=1 " + a.java_opts).strip()})  # about one core per game
        while (rc := proc.poll()) is None:
            if (over := time.monotonic() - t0 - allowed(log)) > 0:
                os.killpg(proc.pid, signal.SIGKILL)  # the whole group: uv, fcsim, the Forge JVM and the claude CLI
                proc.wait()
                rc = "hung"
                fh.write(f"\nKILLED: no result after {a.game_timeout}s, waits for a limit left out\n")
                break
            try:
                proc.wait(timeout=min(10, 1 - over))
            except subprocess.TimeoutExpired:
                pass
    line = next((l.strip() for l in log.read_text(errors="replace").splitlines() if l.strip().startswith("[  1/1]")), "check log")
    print(f"[pod {pod['pod_idx']:3d} seed {pod['seed']}] {time.monotonic() - t0:5.0f}s rc={rc} | {line}", flush=True)
    return rc

pods = json.loads(Path(a.pods or OUT / "pods.json").read_text())
with ThreadPoolExecutor(max_workers=a.workers) as ex:
    rcs = [f.result() for f in as_completed([ex.submit(run_one, p) for p in pods])]
print(f"done: {rcs.count(0)}/{len(pods)} exited cleanly, {rcs.count('hung')} killed as hung", flush=True)
