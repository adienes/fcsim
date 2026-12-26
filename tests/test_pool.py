"""Several games at once: JVMs booted when one is wanted and kept, and jobs that stop together."""

import threading
import time

import pytest

from fcsim.forge.engine.pool import WorkerPool, each
from fcsim.forge.engine.worker import ForgeCrashError


class _Worker:
    def __init__(self) -> None:
        self.at_work = self.closed = self.killed = False

    def kill(self) -> None:
        self.killed = True

    def close(self) -> None:
        self.closed = True


def _pool(size: int) -> tuple[WorkerPool, list[_Worker]]:
    pool, made = WorkerPool(size), []

    def new() -> _Worker:
        made.append(_Worker())
        return made[-1]

    pool._new = new
    return pool, made


def _use(pool: WorkerPool, seconds: float = 0.01) -> None:
    with pool.worker() as worker:
        assert not worker.at_work
        worker.at_work = True
        time.sleep(seconds)
        worker.at_work = False


def test_a_pool_boots_no_more_than_are_wanted_and_keeps_them():
    pool, made = _pool(3)
    with pool:
        for _ in range(5):
            _use(pool)
        assert len(made) == 1  # one game after another needs one
        each(range(30), lambda _: _use(pool), at_once=6)
        assert len(made) == 3
        with pytest.raises(RuntimeError), pool.worker():
            raise RuntimeError
        _use(pool)  # it was given back
        assert len(made) == 3 and not any(worker.closed or worker.killed for worker in made)
    assert all(worker.closed for worker in made)


def test_a_worker_that_forge_broke_down_in_is_ended_before_the_next_has_it():
    """The puzzles' second JVM, which the opponents think in, went back to work out of memory (found in a review, 2026-12-25)."""
    pool, made = _pool(1)
    with pytest.raises(ForgeCrashError), pool.worker():
        raise ForgeCrashError("OutOfMemoryError")
    assert made[0].killed
    _use(pool)
    assert len(made) == 1


def test_once_stopped_no_job_is_begun_and_a_fault_is_raised_after_the_others_finish():
    stop, begun = threading.Event(), []

    def work(job: int) -> int:
        begun.append(job)
        if job == 3:
            stop.set()
        return job * 10

    assert each(range(6), work, at_once=1, stop=stop) == [0, 10, 20, 30, None, None] and begun == [0, 1, 2, 3]
    finished = []

    def fault(job: int) -> None:
        if job == 0:
            raise RuntimeError("no Java")
        time.sleep(0.05)
        finished.append(job)

    with pytest.raises(RuntimeError, match="no Java"):
        each(range(20), fault, at_once=2)
    assert len(finished) <= 1
