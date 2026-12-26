"""Work done several games at once: a few JVMs kept for one game after another, and jobs that stop together."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

from .worker import ForgeWorker

Job = TypeVar("Job")
Result = TypeVar("Result")


class WorkerPool:
    """At most `size` Forge JVMs. One is started when a game wants it and none is idle, and then kept for the games after:
    a run that plays its games one by one, each a batch of its own, booted Forge for every one of them until 2026-12-25.

    `apart`: seconds between two starts. A JVM compiles its code beside its first games, on another core."""

    def __init__(self, size: int, forge_root: str | Path | None = None, *, heap_mb: int = 2048, apart: float = 0.0) -> None:
        self.size = max(1, size)
        self.apart = apart
        self._new = lambda: ForgeWorker(forge_root, heap_mb=heap_mb)
        self._workers: list[ForgeWorker] = []
        self._idle: list[ForgeWorker] = []
        self._next_start = 0.0
        self._changed = threading.Condition()

    @contextmanager
    def worker(self) -> Iterator[ForgeWorker]:
        """A JVM to oneself, waited for if all are at work."""
        worker = self._take()
        try:
            yield worker
        finally:
            with self._changed:
                self._idle.append(worker)
                self._changed.notify()

    def _take(self) -> ForgeWorker:
        with self._changed:
            while not self._idle:
                wait = None
                if len(self._workers) < self.size:
                    wait = self._next_start - time.monotonic()
                    if wait <= 0:
                        self._workers.append(self._new())
                        self._next_start = time.monotonic() + self.apart
                        return self._workers[-1]
                self._changed.wait(wait)
            return self._idle.pop()

    def close(self) -> None:
        for worker in self._workers:
            worker.close()

    def __enter__(self) -> WorkerPool:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def each(jobs: Sequence[Job], work: Callable[[Job], Result], *, at_once: int, stop: threading.Event | None = None) -> list[Result | None]:
    """`work` on every job, `at_once` of them together; the results in the jobs' order. Once `stop` is set no job is begun,
    and one not begun has None for a result. What a job raises stops the others too: those begun are finished, then it is
    raised."""
    stop = stop or threading.Event()

    def one(job: Job) -> Result | None:
        if stop.is_set():
            return None
        try:
            return work(job)
        except BaseException:
            stop.set()
            raise

    if at_once <= 1 or len(jobs) <= 1:
        return [one(job) for job in jobs]
    with ThreadPoolExecutor(min(at_once, len(jobs))) as threads:
        try:
            return list(threads.map(one, jobs))
        except BaseException:
            stop.set()
            raise
