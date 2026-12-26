"""Keeps the owner's games from running into the five-hour limit on neon's account: while less than LOW per cent of it is left,
the scripts here that use Gemini begin nothing new (they are paused; what they have begun goes on), and go on above HIGH."""
import os
import re
import signal
import subprocess
import time

LOW, HIGH = 45, 55
paused = False
while True:
    running = subprocess.run(["ps", "-Awwo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
    # the program itself, and not a shell that only names it
    mine = [int(line.split()[0]) for line in running
            if re.match(r"\s*\d+ (uv run( --\S+)* python|\S*[Pp]ython[0-9.]*) (-u )?\S*puzzles/(play|published)\.py", line)]
    if not mine:
        print("nothing left to guard", flush=True)
        break
    told = re.search(r"Gemini Models\s+Five Hour Limit Remaining\s+(\d+)%", subprocess.run(["agy", "usage"], capture_output=True, text=True).stdout)
    if told:
        left = int(told[1])
        if left < LOW or (paused and left <= HIGH):
            for pid in mine:
                os.kill(pid, signal.SIGSTOP)
            if not paused:
                print(time.strftime("%H:%M"), f"paused at {left}%", flush=True)
            paused = True
        elif paused:
            for pid in mine:
                os.kill(pid, signal.SIGCONT)
            paused = False
            print(time.strftime("%H:%M"), f"goes on at {left}%", flush=True)
    time.sleep(60)
