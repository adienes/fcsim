"""Everything here that plays games takes one of three slots first, so that all of it together keeps to three processes; and
`slots.py` run by itself holds two of them while other programs keep the machine busy (2026-12-24: a screen of the owner's and
a compiler beside it left a fifth of the machine). `slots.py COMMAND ...` runs that nicely in a slot; with LONG=1, in one of the
two for what takes over a minute."""
import fcntl
import os
import subprocess
import sys
import time
from contextlib import contextmanager

from common import DATA

PLACE = DATA / "slots"
SLOTS, BUSY = 3, 600  # per cent of a core used by others


PLACE.mkdir(parents=True, exist_ok=True)


def claimed() -> bool:
    if fh := take("first"):
        fh.close()
    return not fh


def take(n: int | str):
    fh = open(PLACE / str(n), "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except OSError:
        fh.close()


@contextmanager
def slot(of: int = SLOTS, first: bool = False):
    """One of the first `of` slots. Proofs of more than a minute take one of two; the third is for what takes seconds, which would
    wait minutes behind them. `first`: the next to be free, before all that wait like others."""
    claim = None
    while first and not (claim := take("first")):
        time.sleep(1)
    while True:
        open_to_me = range(of) if first or not claimed() else range(2, of)
        if got := next((fh for n in reversed(open_to_me) if (fh := take(n))), None):
            break
        time.sleep(0.1 if first else 1)
    if claim:
        claim.close()
    try:
        yield
    finally:
        got.close()


def others() -> float:
    """What other programs use, in per cent of a core."""
    told = subprocess.run(["top", "-l", "2", "-s", "3", "-n", "60", "-o", "cpu", "-stats", "pid,cpu"], capture_output=True, text=True).stdout
    used = {int(p[0].rstrip("*")): float(p[1]) for line in told[told.rindex("PID"):].splitlines()[1:] if len(p := line.split()) == 2}
    mine = {int(line.split()[0]) for line in subprocess.run(["ps", "-Awwo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
            if "/puzzles/" in line or "slots.py" in line}
    return sum(cpu for pid, cpu in used.items() if pid not in mine and pid)


if __name__ == "__main__":
    if sys.argv[1:]:
        with slot(2 if os.environ.get("LONG") else SLOTS):
            sys.exit(subprocess.run(["nice", "-n", "8", *sys.argv[1:]]).returncode)
    held: dict[int, object] = {}
    calm = 0
    while True:
        load = others()
        calm = 0 if load > BUSY else calm + 1
        if load > BUSY:
            for n in (1, 2):
                if n not in held and (fh := take(n)):
                    held[n] = fh
                    print(time.strftime("%H:%M"), f"others use {load:.0f}%: slot {n} held", flush=True)
        elif held and calm >= 4:
            for fh in held.values():
                fh.close()
            held.clear()
            print(time.strftime("%H:%M"), f"others use {load:.0f}%: all slots free", flush=True)
        time.sleep(12)
