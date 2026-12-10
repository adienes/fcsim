"""Forge JVM lifecycle: locate Java 21+ and Forge, compile the Java bridge, and run persistent workers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from ..cards.database import default_data_dir

JAVA_SEARCH_PATHS = (
    "/opt/homebrew/opt/openjdk@21/bin",
    "/opt/homebrew/opt/openjdk/bin",
    "/usr/local/opt/openjdk@21/bin",
    "/usr/local/opt/openjdk/bin",
)


class ForgeError(RuntimeError):
    """A Forge installation, bridge compilation, or worker protocol error."""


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


def forge_dir(override: str | Path | None = None) -> Path:
    """Locate the extracted MTG Forge directory containing forge-gui-desktop-*.jar and res/."""
    candidates = []
    if override:
        candidates.append(Path(override).expanduser())
    if env := os.environ.get("FCSIM_FORGE_DIR"):
        candidates.append(Path(env).expanduser())
    candidates.append(default_data_dir() / "forge")
    for path in candidates:
        if path.is_dir() and any(path.glob("forge-gui-desktop-*-jar-with-dependencies.jar")):
            return path.resolve()
    raise ForgeError(
        f"MTG Forge not found in {candidates[0]}. Download a Forge desktop release/snapshot into data/forge/ "
        "or set FCSIM_FORGE_DIR."
    )


def forge_jar(root: Path) -> Path:
    jars = sorted(root.glob("forge-gui-desktop-*-jar-with-dependencies.jar"))
    if not jars:
        raise ForgeError(f"No forge-gui-desktop-*-jar-with-dependencies.jar found in {root}.")
    return jars[-1]


def bridge_root() -> Path:
    """Path to `forge-bridge/` in the checkout."""
    checkout = Path(__file__).resolve().parents[3]
    path = checkout / "forge-bridge"
    if not (path / "src" / "fcsim" / "forge").is_dir():
        raise ForgeError(f"Java bridge source directory not found at {path}.")
    return path


def ensure_bridge_compiled(forge_root: Path | None = None, *, force: bool = False) -> Path:
    """Compile `forge-bridge/src/fcsim/forge/*.java` into `forge-bridge/build` if stale or missing."""
    root = forge_dir(forge_root)
    jar = forge_jar(root)
    broot = bridge_root()
    src_dir = broot / "src" / "fcsim" / "forge"
    build_dir = broot / "build"
    sources = sorted(src_dir.glob("*.java"))
    if not sources:
        raise ForgeError(f"No Java sources found in {src_dir}.")

    newest_src = max(p.stat().st_mtime for p in sources)
    classes = list((build_dir / "fcsim" / "forge").glob("*.class")) if (build_dir / "fcsim" / "forge").is_dir() else []
    oldest_cls = min((p.stat().st_mtime for p in classes), default=0.0)

    if force or not classes or newest_src > oldest_cls:
        build_dir.mkdir(parents=True, exist_ok=True)
        javac = find_java_bin("javac")
        cmd = [javac, "-cp", str(jar), "-d", str(build_dir), *(str(s) for s in sources)]
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise ForgeError(f"Failed to compile Forge bridge:\n{done.stderr or done.stdout}")
    return build_dir


class ForgeWorker:
    """A persistent headless Forge JVM process communicating via newline-delimited JSON-RPC.

    One worker initializes Forge's card database once (~3-4s), then runs any number of games
    in sequence with zero JVM startup overhead per game.
    """

    def __init__(self, forge_root: str | Path | None = None, *, heap_mb: int = 2048):
        self.forge_root = forge_dir(forge_root)
        self.jar = forge_jar(self.forge_root)
        self.build_dir = ensure_bridge_compiled(self.forge_root)
        self.heap_mb = heap_mb
        self.proc: subprocess.Popen[str] | None = None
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
            "-Dio.netty.tryReflectionSetAccessible=true",
            "-Dfile.encoding=UTF-8",
            "-cp",
            cp,
            "fcsim.forge.BridgeMain",
        ]
        self._stderr_lines = []
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(self.forge_root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()
        ready = self._read_frame()
        if ready is None or ready.get("kind") != "ready":
            err = "\n".join(self._stderr_lines[-30:])
            self.close()
            raise ForgeError(f"Forge worker failed to boot (got {ready!r}).\n{err}")
        self.boot_ms = int(ready.get("boot_ms") or 0)

    def _drain_stderr(self) -> None:
        assert self.proc is not None and self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr_lines.append(line.rstrip())
            if len(self._stderr_lines) > 200:
                self._stderr_lines = self._stderr_lines[-100:]

    def _send(self, obj: dict) -> None:
        assert self.proc is not None and self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _read_frame(self) -> dict | None:
        assert self.proc is not None and self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                continue
            return json.loads(line)

    def check_cards(self, names: list[str]) -> dict:
        self.start()
        self._send({"cmd": "check_cards", "names": names})
        resp = self._read_frame()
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
        timeout_seconds: int = 300,
        include_log: bool = True,
        ai_simulation: bool = False,
        on_decision: Callable[[dict], dict] | None = None,
    ) -> dict:
        """Run one Commander game to completion inside this JVM worker."""
        self.start()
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
        while True:
            frame = self._read_frame()
            if frame is None:
                tail = "\n".join(self._stderr_lines[-30:])
                self.close()
                raise ForgeError(f"Forge worker exited unexpectedly during {game_id}.\n{tail}")
            kind = frame.get("kind")
            if kind == "decision":
                if on_decision is None:
                    reply = {"fallback_ai": True}
                else:
                    try:
                        reply = on_decision(frame)
                    except Exception as exc:  # noqa: BLE001 - fall back to Forge AI so the game completes
                        reply = {"fallback_ai": True, "error": str(exc)}
                self._send(reply)
            elif kind == "game_result":
                return frame
            elif kind == "error":
                raise ForgeError(f"Forge worker error ({frame.get('code')}): {frame.get('message')}")
            else:
                raise ForgeError(f"Unknown frame from Forge worker: {frame!r}")

    def close(self) -> None:
        if self.proc is not None:
            try:
                if self.proc.poll() is None and self.proc.stdin is not None:
                    self._send({"cmd": "quit"})
                    self.proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    self.proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self.proc = None

    def __enter__(self) -> ForgeWorker:
        self.start()
        return self

    def __exit__(self, *args) -> None:
        self.close()
