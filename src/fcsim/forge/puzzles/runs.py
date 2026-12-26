"""Many jobs on a few JVMs, each result a line of a journal: the same call again goes on with what is missing."""

from __future__ import annotations

import itertools
import math
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from ...agents import Halt
from ...files import add_line, read_lines
from ..engine.pool import WorkerPool, each
from ..engine.worker import ForgeWorker


def in_parallel[T](jobs: list[tuple[str, T]], journal: Path, work: Callable[[ForgeWorker, T], dict], *, workers: int,
                echo: Callable[[str], None], hours: float | None = None) -> None:
    """Does `work` on every job, some at once, and writes what it returns to `journal`, a line a job, under the job's key. A
    key with a line there is not done again, so a stopped run goes on. After `hours` no job is begun. A worker is one JVM, on
    one core."""
    end = time.monotonic() + hours * 3600 if hours is not None else math.inf
    done = {row["key"] for row in read_lines(journal)}
    jobs = [(key, job) for key, job in jobs if key not in done]
    saying, stop = threading.Lock(), threading.Event()
    count = itertools.count(1)
    halted: list[str] = []

    def one(item: tuple[str, T]) -> None:
        key, job = item
        row: dict = {"key": key}
        try:
            with pool.worker() as worker:
                if stop.is_set() or time.monotonic() > end:
                    return
                started = time.monotonic()
                row |= work(worker, job)
        except Halt as exc:  # a budget or a subscription limit: this job is left for the next run
            halted.append(str(exc))
            stop.set()
            return
        except Exception as exc:  # noqa: BLE001 - one job's failure is written down, and the others go on
            row["result"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        row["seconds"] = round(time.monotonic() - started, 1)
        with saying:
            add_line(journal, row)
            echo(f"[{next(count)}/{len(jobs)}] {row['result'][:300]} ({row['seconds']:.0f}s)")

    with WorkerPool(workers) as pool:
        each(jobs, one, at_once=workers, stop=stop)
    if halted:
        echo(f"Stopped early: {halted[0]} The same command goes on from here.")


def say(text: str) -> None:
    print(text, flush=True)  # these runs are watched through a file


LIMIT_GB = 5.0


def end_if_it_grows(limit_gb: float = LIMIT_GB) -> None:
    """Ends this program should it grow past what it has any use for: twice a bug here has taken the machine's memory."""

    def watch() -> None:
        while True:
            kb = int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, check=False).stdout or 0)
            if kb > limit_gb * 2**20:
                print(f"STOPPED: {kb / 2**20:.1f} GB in use. The same command goes on from here.", flush=True)
                os._exit(9)
            time.sleep(3)

    threading.Thread(target=watch, daemon=True).start()


def verdicts(journal: Path) -> dict[str, dict]:
    """The row that counts for each design: the last that settled it, or the last there is. Tried again with less time, a design
    that had been won read "not settled" (2026-12-23)."""
    found: dict[str, dict] = {}
    for row in read_lines(journal):
        key = re.sub(r", \d+s$", "", row["key"])  # tried again, it has the time it was given after it
        if key not in found or settled(row) or not settled(found[key]):
            found[key] = row
    return found


def settled(row: Mapping) -> bool:
    return "name" in row and "not settled" not in row["result"]
