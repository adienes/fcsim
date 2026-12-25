"""Forge JVM lifecycle: locate Java 21+ and Forge, compile the Java bridge, and run persistent workers."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import selectors
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..agents import Halt

JAVA_SEARCH_PATHS = (
    "/opt/homebrew/opt/openjdk@21/bin",
    "/opt/homebrew/opt/openjdk/bin",
    "/usr/local/opt/openjdk@21/bin",
    "/usr/local/opt/openjdk/bin",
)


FORGE_JAR = "forge.jar"  # Forge as it was, in a build of the bridge
BUILDS_KEPT_DAYS = 7  # since the last command that used one


class ForgeError(RuntimeError):
    """A Forge installation, bridge compilation, or worker protocol error."""


class ForgeTimeoutError(ForgeError):
    """Raised when the Forge JVM fails to emit a frame before the wall-clock watchdog deadline."""


class ForgeCrashError(ForgeError):
    """The JVM died in a game, or ran out of memory or stack: the game is lost, and a fresh JVM can play the next."""


def find_java_bin(tool: str = "java") -> str:
    """Locate a Java 17+ executable (`java` or `javac`), checking Homebrew kegs before PATH."""
    if env_home := os.environ.get("FCSIM_JAVA_HOME") or os.environ.get("JAVA_HOME"):
        candidate = Path(env_home) / "bin" / tool
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    for directory in JAVA_SEARCH_PATHS:
        candidate = Path(directory) / tool
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which(tool)
    if found:
        # On macOS, /usr/bin/java is a stub that fails if no system JVM is registered
        check = subprocess.run([found, "-version"], capture_output=True, text=True, check=False)
        if check.returncode == 0:
            return found
    raise ForgeError(
        f"Java 17+ (`{tool}`) not found. Install OpenJDK 21 (`brew install openjdk@21`) or set JAVA_HOME."
    )


def default_forge_dir() -> Path:
    """Default MTG Forge checkout: `../forge-fcsim`, a sibling of this repo, the fork's `fcsim` branch (adienes/forge),
    where fixes to Forge that fcsim needs are committed."""
    return Path(__file__).resolve().parents[4] / "forge-fcsim"


def forge_dir(override: str | Path | None = None) -> Path:
    """Locate the local MTG Forge fork checkout (strict: no silent fallbacks)."""
    if override:
        path = Path(override).expanduser()
    elif env := os.environ.get("FCSIM_FORGE_DIR"):
        path = Path(env).expanduser()
    else:
        path = default_forge_dir()

    if not path.is_dir():
        raise ForgeError(
            f"MTG Forge fork checkout not found at {path}. "
            "Clone your Forge fork there, set FCSIM_FORGE_DIR, or pass --forge-dir."
        )
    root = path.resolve()
    # Validate both workdir (forge-gui/res) and built shaded desktop jar eagerly.
    forge_workdir(root)
    forge_jar(root)
    return root


def forge_workdir(root: Path) -> Path:
    """Return Forge's runtime working directory (`<fork>/forge-gui`, which contains `res/`)."""
    workdir = root / "forge-gui"
    if not (workdir / "res").is_dir():
        raise ForgeError(
            f"Forge resources directory not found at {workdir / 'res'}. "
            f"Expected a MTG Forge source checkout at {root}."
        )
    return workdir


def forge_jar(root: Path) -> Path:
    """Return the Maven-built shaded Forge desktop jar inside `<fork>/forge-gui-desktop/target/`."""
    target = root / "forge-gui-desktop" / "target"
    jars = sorted(target.glob("forge-gui-desktop-*-jar-with-dependencies.jar")) if target.is_dir() else []
    if not jars:
        raise ForgeError(
            f"Built Forge desktop jar not found in {target}. Build your fork first:\n"
            f"  cd {root} && mvn package -pl forge-gui-desktop -am -DskipTests -Dcheckstyle.skip=true"
        )
    return jars[-1]


def bridge_root() -> Path:
    """Path to `forge-bridge/` in the checkout."""
    checkout = Path(__file__).resolve().parents[3]
    path = checkout / "forge-bridge"
    if not (path / "src" / "fcsim" / "forge").is_dir():
        raise ForgeError(f"Java bridge source directory not found at {path}.")
    return path


def ensure_bridge_compiled(forge_root: Path | None = None) -> Path:
    """The build of the bridge's sources as they are now with Forge's jar as it is now: `forge-bridge/builds/<hash of both>/`,
    the classes and a copy of the jar. None is ever changed, so neither an edit nor a new jar reaches a game that is
    running; until 2026-12-24 there was one build, compiled anew under whatever was playing on it."""
    jar = forge_jar(forge_dir(forge_root))
    broot = bridge_root()
    sources = sorted((broot / "src" / "fcsim" / "forge").glob("*.java"))
    if not sources:
        raise ForgeError(f"No Java sources found in {broot}.")
    digest = hashlib.sha256()
    for path in (*sources, jar):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    builds = broot / "builds"
    build = builds / digest.hexdigest()[:12]
    if not build.is_dir():
        builds.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=builds, prefix=".") as made:
            cmd = [find_java_bin("javac"), "-nowarn", "-cp", str(jar), "-d", made, *(str(s) for s in sources)]
            done = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if done.returncode != 0:
                raise ForgeError(f"Failed to compile Forge bridge:\n{done.stderr or done.stdout}")
            shutil.copyfile(jar, Path(made) / FORGE_JAR)
            with contextlib.suppress(OSError):  # another command got there first, and its build is as good
                os.rename(made, build)
        _drop_old_builds(builds)
    os.utime(build)
    return build


def _drop_old_builds(builds: Path) -> None:
    for old in builds.iterdir():
        if old.stat().st_mtime < time.time() - BUILDS_KEPT_DAYS * 86400:
            shutil.rmtree(old, ignore_errors=True)


def pinned_build(forge_root: Path | None = None) -> Path:
    """The build this command plays on, from its first game to its last, and all that it starts (FCSIM_BRIDGE)."""
    if not os.environ.get("FCSIM_BRIDGE"):
        os.environ["FCSIM_BRIDGE"] = str(ensure_bridge_compiled(forge_root))
    return Path(os.environ["FCSIM_BRIDGE"])


_KEYWORDS = re.compile(r"\[([^\[\]]*, [^\[\]]*)\]")


def in_order(words: str) -> str:
    """A label with its keywords in alphabetical order."""
    return _KEYWORDS.sub(lambda m: f"[{', '.join(sorted(m[1].split(', ')))}]", words) if "[" in words else words


def keywords_in_order(frame: dict) -> dict:
    """The question with every creature's keywords in alphabetical order. Forge lists them as they were gained, so a creature
    given haste and then double strike read otherwise than one given them the other way round, and a proof that had seen
    only the one did not know the other (2026-12-23)."""
    for thing in (*(frame.get("options") or ()), *(frame.get("groups") or ())):
        thing["label"] = in_order(thing["label"])
    return frame


BROKE_DOWN = re.compile(r": bridge: .*?(\w+\.)+\w*(Exception|Error)\b")  # of the reasons why Forge's AI answered: something in the bridge was thrown


class ForgeWorker:
    """A persistent headless Forge JVM process communicating via newline-delimited JSON-RPC.

    One worker initializes Forge's card database once (~3-4s), then runs any number of games
    in sequence with zero JVM startup overhead per game.
    """

    def __init__(self, forge_root: str | Path | None = None, *, heap_mb: int = 2048, boot_timeout_seconds: float = 180.0,
                 one_core: bool = False, bridge: str | Path | None = None):
        self.one_core = one_core  # a JVM runs its collector and compiler beside the game, on as many cores as it finds
        self.forge_root = forge_dir(forge_root)
        self.workdir = forge_workdir(self.forge_root)
        self.jar = forge_jar(self.forge_root)
        # `bridge`: another build, to replay a game played on it
        self.build_dir = Path(bridge) if bridge else pinned_build(self.forge_root)
        if (self.build_dir / FORGE_JAR).is_file():
            self.jar = self.build_dir / FORGE_JAR
        self.heap_mb = heap_mb
        self.boot_timeout_seconds = boot_timeout_seconds
        self.proc: subprocess.Popen[bytes] | None = None
        self._selector: selectors.BaseSelector | None = None
        self._read_buf = bytearray()
        self._stderr_lines: list[str] = []
        self._stderr_thread: threading.Thread | None = None
        self.boot_ms: int = 0

    def start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        java = find_java_bin("java")
        cp = f"{self.build_dir}{os.pathsep}{self.jar}"
        cmd = [
            java,
            f"-Xmx{self.heap_mb}m",
            *(("-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC", "-XX:+DisableExplicitGC") if self.one_core else ()),
            "-Dio.netty.tryReflectionSetAccessible=true",
            "-Dfile.encoding=UTF-8",
            "-cp",
            cp,
            "fcsim.forge.BridgeMain",
        ]
        stderr_lines: list[str] = []
        self._stderr_lines = stderr_lines
        self._read_buf = bytearray()
        proc = subprocess.Popen(
            cmd,
            cwd=str(self.workdir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self.proc = proc
        self._selector = selectors.DefaultSelector()
        assert proc.stdout is not None
        self._selector.register(proc.stdout.fileno(), selectors.EVENT_READ)
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr, args=(proc, stderr_lines), daemon=True
        )
        self._stderr_thread.start()
        try:
            ready = self._read_frame(deadline=time.monotonic() + self.boot_timeout_seconds)
            if ready is None or ready.get("kind") != "ready":
                err = "\n".join(stderr_lines[-30:])
                self.kill()
                raise ForgeError(f"Forge worker failed to boot (got {ready!r}).\n{err}")
            self.boot_ms = int(ready.get("boot_ms") or 0)
        except BaseException:
            self.kill()
            raise

    @staticmethod
    def _drain_stderr(proc: subprocess.Popen[bytes], lines_out: list[str]) -> None:
        if proc.stderr is None:
            return
        try:
            for raw_line in proc.stderr:
                line = raw_line.decode("utf-8", errors="replace").rstrip()
                lines_out.append(line)
                if len(lines_out) > 200:
                    del lines_out[:-100]
        except Exception:  # noqa: BLE001
            pass

    def _send(self, obj: dict) -> None:
        assert self.proc is not None and self.proc.stdin is not None
        payload = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise ForgeCrashError(f"Forge worker gone before it could be written to: {exc}") from exc  # it died while a pilot thought

    def _read_frame(self, *, deadline: float | None = None) -> dict | None:
        """Read one newline-delimited JSON frame from stdout with optional monotonic watchdog deadline.

        Uses raw ``os.read`` + a persistent ``selectors.DefaultSelector`` so Python's buffered I/O
        never hides already-read bytes from ``select``, and a wedged Forge JVM is interrupted promptly
        (macOS/POSIX pipes; Windows pipes are not selectable).
        """
        assert self.proc is not None and self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        while True:
            nl = self._read_buf.find(b"\n")
            if nl != -1:
                raw_line = bytes(self._read_buf[:nl])
                del self._read_buf[: nl + 1]
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    return json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ForgeError(f"Malformed JSON frame from Forge worker: {line[:200]!r}") from exc

            timeout: float | None = None
            if deadline is not None:
                timeout = deadline - time.monotonic()
                if timeout <= 0.0:
                    raise ForgeTimeoutError("Forge worker watchdog timeout while waiting for frame.")

            sel = self._selector
            if sel is not None:
                events = sel.select(timeout=timeout)
            else:
                with selectors.DefaultSelector() as tmp_sel:
                    tmp_sel.register(fd, selectors.EVENT_READ)
                    events = tmp_sel.select(timeout=timeout)
            if not events:
                raise ForgeTimeoutError("Forge worker watchdog timeout while waiting for frame.")

            chunk = os.read(fd, 65536)
            if not chunk:
                tail = self._read_buf.decode("utf-8", errors="replace").strip()
                self._read_buf.clear()
                if not tail:
                    return None
                try:
                    return json.loads(tail)
                except json.JSONDecodeError as exc:
                    raise ForgeError(f"Truncated JSON frame from Forge worker on EOF: {tail[:200]!r}") from exc
            self._read_buf.extend(chunk)

    def check_cards(self, names: list[str]) -> dict:
        self.start()
        self._send({"cmd": "check_cards", "names": names})
        resp = self._read_frame(deadline=time.monotonic() + 60.0)
        if resp is None or resp.get("kind") != "check_cards_result":
            raise ForgeError(f"Unexpected check_cards response: {resp!r}")
        return resp

    def run_game(
        self,
        *,
        game_id: str,
        seed: int,
        seats: list[dict],
        max_rounds: int = 15,
        timeout_seconds: int = 1800,
        watchdog_seconds: float | None = None,
        include_log: bool = True,
        ai_simulation: bool = False,
        on_decision: Callable[[dict], dict] | None = None,
    ) -> dict:
        """Run one Commander game to completion inside this JVM worker.

        ``watchdog_seconds`` enforces a real wall-clock timeout via ``selectors`` (excluding time
        spent inside ``on_decision``): if the JVM wedges mid-decision, it is killed and respawned
        cleanly, returning a ``WatchdogTimeout`` draw result. A JVM that crashes in the game is likewise replaced, and the
        game returned with its ``error``: one game out of memory ended a run of 480 (2026-12-21).
        """
        self.start()
        t0 = time.monotonic()
        effective_watchdog = (
            watchdog_seconds
            if watchdog_seconds is not None
            else (float(timeout_seconds) + 60.0 if timeout_seconds > 0 else None)
        )
        self._send(
            {
                "cmd": "run_game",
                "game_id": game_id,
                "seed": seed,
                "max_rounds": max_rounds,
                "timeout_seconds": timeout_seconds,
                "include_log": include_log,
                "ai_simulation": ai_simulation,
                "seats": seats,
            }
        )
        try:
            return self._converse("game_result", game_id, on_decision, watchdog_seconds=effective_watchdog)
        except (ForgeTimeoutError, ForgeCrashError) as exc:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            timed_out = isinstance(exc, ForgeTimeoutError)
            stderr_tail = self._stderr_lines[-60:]
            self.kill()
            # Respawn a clean JVM so this worker can safely run subsequent games in the pool
            try:
                self.start()
            except Exception:  # noqa: BLE001
                pass
            return {
                "kind": "game_result",
                "game_id": game_id,
                "seed": seed,
                "elapsed_ms": elapsed_ms,
                "is_draw": True,
                "win_condition": "WatchdogTimeout" if timed_out else "Crash",
                "watchdog_killed": timed_out,
                "error": f"Watchdog timeout after {effective_watchdog:.1f}s: {exc}" if timed_out and effective_watchdog else str(exc),
                "stderr_tail": stderr_tail,
                "stats": {
                    "rounds": 0,
                    "total_turns": 0,
                    "hit_turn_cap": False,
                    "timed_out": timed_out,
                    "finish_order": [[s["name"] for s in seats]],
                    "seats": [
                        {
                            "name": s["name"],
                            "mode": s.get("mode", "ai"),
                            "alive": True,
                            "turns": 0,
                            "spells_cast": 0,
                            "commander_casts": 0,
                            "lands_played": 0,
                            "eliminated_round": 0,
                        }
                        for s in seats
                    ],
                },
            }

    def run_counterfactual(
        self,
        *,
        game_id: str,
        seed: int,
        seats: list[dict],
        swaps: list[dict],
        target_seat: int = 0,
        max_rounds: int = 15,
        timeout_seconds: int = 600,
        branch_timeout_seconds: int = 300,
        watchdog_seconds: float | None = None,
        ai_simulation: bool = False,
    ) -> dict:
        """Run a multi-slot amortized Branch-at-Draw counterfactual game + triggered suffixes in this JVM."""
        self.start()
        effective_watchdog = (
            watchdog_seconds
            if watchdog_seconds is not None
            else (
                float(timeout_seconds + max(1, len(swaps)) * branch_timeout_seconds + 60)
                if timeout_seconds > 0
                else None
            )
        )
        self._send(
            {
                "cmd": "run_counterfactual",
                "game_id": game_id,
                "seed": seed,
                "target_seat": target_seat,
                "max_rounds": max_rounds,
                "timeout_seconds": timeout_seconds,
                "branch_timeout_seconds": branch_timeout_seconds,
                "ai_simulation": ai_simulation,
                "seats": seats,
                "swaps": swaps,
            }
        )
        try:
            return self._converse("counterfactual_result", game_id, None, watchdog_seconds=effective_watchdog)
        except ForgeTimeoutError:
            self.kill()
            raise

    def probe(self, cmd: dict, on_decision: Callable[[dict], dict], *, watchdog_seconds: float | None = 180.0) -> dict:
        """Ask one of the bridge's questions in a game set up by hand (see BridgeProbe.java): the frames the pilot sees go
        to `on_decision`, and the bridge's result comes back."""
        self.start()
        self._send({"cmd": "probe", **cmd})
        return self._converse("probe_result", f"probe {cmd.get('probe')}", on_decision, watchdog_seconds=watchdog_seconds)

    def run_puzzle(self, cmd: dict, on_decision: Callable[[dict], dict], *, watchdog_seconds: float | None = 240.0) -> dict:
        """Play a saved position (see BridgePuzzle.java): every seat's questions go to `on_decision`. What it raises ends the
        game and is raised here. In a whole game Forge's AI answers instead, so that the game goes on; in a puzzle that would
        be an answer no one gave, in a proof or in a model's attempt. So it is where the bridge itself broke down on a question:
        such a game is not won, and its "error" says why. Until 2026-12-25 a defence that was never asked for counted as beaten."""
        failed: list[Exception] = []
        broken_off = False

        def answer(frame: dict) -> dict:
            nonlocal broken_off
            if not failed:
                try:
                    reply = on_decision(keywords_in_order(frame))
                    broken_off |= "end_game" in reply
                    return reply
                except Halt:
                    raise
                except Exception as exc:  # noqa: BLE001 - raised again below, once the worker is ready for the next game
                    failed.append(exc)
            return {"end_game": True}

        self.start()
        self._send({"cmd": "run_puzzle", **cmd})
        result = self._converse("puzzle_result", "puzzle", answer, watchdog_seconds=watchdog_seconds)
        if failed:
            raise failed[0]
        if broken_off:  # Forge may have called it a win on the way out
            result |= {"won": False, "ended": "broken off"}
        broke_down = next((why for why in result.get("fallback_reasons") or {} if BROKE_DOWN.search(why)), None)
        if broke_down and not result.get("error"):
            result |= {"won": False, "error": broke_down}
        return result

    def _converse(
        self,
        until: str,
        what: str,
        on_decision: Callable[[dict], dict] | None,
        *,
        watchdog_seconds: float | None = None,
    ) -> dict:
        """Answer the bridge's decisions until the frame of kind `until` arrives."""
        deadline = (
            time.monotonic() + watchdog_seconds
            if (watchdog_seconds is not None and watchdog_seconds > 0)
            else None
        )
        while True:
            try:
                frame = self._read_frame(deadline=deadline)
            except ForgeTimeoutError:
                self.kill()  # it is still at the game that hangs, and would leave the next one waiting as long (2026-12-24)
                raise
            if frame is None:
                tail = "\n".join(self._stderr_lines[-30:])
                self.close()
                raise ForgeCrashError(f"Forge worker exited unexpectedly during {what}.\n{tail}")
            kind = frame.get("kind")
            if kind == "decision":
                t_dec = time.monotonic()
                if on_decision is None:
                    reply = {"fallback_ai": True}
                else:
                    try:
                        reply = on_decision(frame)
                    except Halt:
                        # Forge cannot stop a game half played, and a `quit` now would be read as the answer it waits
                        # for: the JVM goes, and the game with it. The next game boots a fresh one.
                        self.kill()
                        raise
                    except Exception as exc:  # noqa: BLE001 - fall back to Forge AI so the game completes
                        reply = {"fallback_ai": True, "reason": f"bridge error: {type(exc).__name__}: {exc}"[:300]}
                if deadline is not None:
                    # Exclude external pilot decision time from Forge's JVM watchdog budget
                    deadline += time.monotonic() - t_dec
                self._send(reply)
            elif kind == until:
                if frame.get("error"):
                    # The bridge printed the stack trace to stderr before it sent the result; keep it, since the worker's
                    # stderr is otherwise only held in memory (an OutOfMemoryError in a Sonnet game, 2026-12-19, left no
                    # trace of where). A worker that ran out of memory is not reused.
                    time.sleep(0.2)
                    frame["stderr_tail"] = self._stderr_lines[-60:]
                    if "OutOfMemoryError" in str(frame["error"]):
                        self.close()
                return frame
            elif kind == "error":
                message = f"Forge worker error ({frame.get('code')}): {frame.get('message')}"
                if re.search(r"\b(OutOfMemory|StackOverflow)Error\b", message):
                    time.sleep(0.2)  # the stack trace is on its way to stderr
                    raise ForgeCrashError(message)
                raise ForgeError(message)
            else:
                raise ForgeError(f"Unknown frame from Forge worker: {frame!r}")

    def _close_pipes_and_selector(self) -> None:
        if self._selector is not None:
            try:
                self._selector.close()
            except Exception:  # noqa: BLE001
                pass
            self._selector = None
        if self.proc is not None:
            for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:  # noqa: BLE001
                        pass

    def kill(self) -> None:
        """Stop the JVM at once, in the middle of a game if need be, closing all pipes and selector fds."""
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
            self._close_pipes_and_selector()
            self.proc = None
            self._read_buf.clear()

    def close(self) -> None:
        if self.proc is not None:
            try:
                if self.proc.poll() is None and self.proc.stdin is not None:
                    self._send({"cmd": "quit"})
                    self.proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    pass
            self._close_pipes_and_selector()
            self.proc = None
            self._read_buf.clear()

    def __enter__(self) -> ForgeWorker:
        self.start()
        return self

    def __exit__(self, *args) -> None:
        self.close()
