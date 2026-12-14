"""Forge JVM lifecycle: locate Java 21+ and Forge, compile the Java bridge, and run persistent workers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from ..agents import LimitReached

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


def default_forge_dir() -> Path:
    """Default local MTG Forge fork checkout (`../forge` sibling of this repo)."""
    return Path(__file__).resolve().parents[4] / "forge"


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


def _patch_classes(build_dir: Path, patches_dir: Path) -> tuple[list[Path], list[Path]]:
    """The compiled overlay classes in `build_dir` (everything outside `fcsim/`), split into those a source in
    `patches_dir` accounts for and stale ones whose source is gone (`Foo$1.class` belongs to `Foo.java`)."""
    current, stale = [], []
    for cls in build_dir.rglob("*.class") if build_dir.is_dir() else []:
        rel = cls.relative_to(build_dir)
        if rel.parts[0] == "fcsim":
            continue
        source = patches_dir / rel.parent / (rel.name.split("$")[0].removesuffix(".class") + ".java")
        (current if source.is_file() else stale).append(cls)
    return current, stale


def ensure_bridge_compiled(forge_root: Path | None = None, *, force: bool = False) -> Path:
    """Compile `forge-bridge/src/fcsim/forge/*.java`, and the Forge classes patched in `forge-bridge/forge-patches/`,
    into `forge-bridge/build` if stale or missing. The build directory comes before the Forge jar on the classpath, so
    a patched class replaces the jar's (see the header of each file in forge-patches for what it changes)."""
    root = forge_dir(forge_root)
    jar = forge_jar(root)
    broot = bridge_root()
    src_dir = broot / "src" / "fcsim" / "forge"
    patches_dir = broot / "forge-patches"
    build_dir = broot / "build"
    sources = sorted(src_dir.glob("*.java"))
    if not sources:
        raise ForgeError(f"No Java sources found in {src_dir}.")
    patches = sorted(patches_dir.rglob("*.java")) if patches_dir.is_dir() else []

    newest_input = max(*(p.stat().st_mtime for p in [*sources, *patches]), jar.stat().st_mtime)
    classes = list((build_dir / "fcsim" / "forge").glob("*.class")) if (build_dir / "fcsim" / "forge").is_dir() else []
    patch_classes, stale_patch_classes = _patch_classes(build_dir, patches_dir)
    compiled_patches = {c.relative_to(build_dir).parent / (c.name.split("$")[0].removesuffix(".class") + ".java") for c in patch_classes}
    missing_patch = any(p.relative_to(patches_dir) not in compiled_patches for p in patches)
    oldest_cls = min((p.stat().st_mtime for p in [*classes, *patch_classes]), default=0.0)

    if force or not classes or missing_patch or stale_patch_classes or newest_input > oldest_cls:
        build_dir.mkdir(parents=True, exist_ok=True)
        for cls in stale_patch_classes:  # a patch that was removed must stop replacing the jar's class
            cls.unlink()
        javac = find_java_bin("javac")
        cmd = [javac, "-nowarn", "-cp", str(jar), "-d", str(build_dir), *(str(s) for s in [*sources, *patches])]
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
        self.workdir = forge_workdir(self.forge_root)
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
            cwd=str(self.workdir),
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
        timeout_seconds: int = 1800,
        include_log: bool = True,
        ai_simulation: bool = False,
        search: dict | None = None,
        positions: bool = False,
        on_decision: Callable[[dict], dict] | None = None,
    ) -> dict:
        """Run one Commander game to completion inside this JVM worker. `search` is the budget of the seats whose mode is
        "search" (candidates, rollouts, temperature), the same for all of them. `positions` has the result carry every
        player's position features at the end of each turn (for fitting the search evaluator)."""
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
                **({"search": search} if search is not None else {}),
                **({"positions": True} if positions else {}),
            }
        )
        return self._converse("game_result", game_id, on_decision)

    def probe(self, cmd: dict, on_decision: Callable[[dict], dict]) -> dict:
        """Ask one of the bridge's questions in a game set up by hand (see BridgeProbe.java): the frames the pilot sees go
        to `on_decision`, and the bridge's result comes back."""
        self.start()
        self._send({"cmd": "probe", **cmd})
        return self._converse("probe_result", f"probe {cmd.get('probe')}", on_decision)

    def _converse(self, until: str, what: str, on_decision: Callable[[dict], dict] | None) -> dict:
        """Answer the bridge's decisions until the frame of kind `until` arrives."""
        while True:
            frame = self._read_frame()
            if frame is None:
                tail = "\n".join(self._stderr_lines[-30:])
                self.close()
                raise ForgeError(f"Forge worker exited unexpectedly during {what}.\n{tail}")
            kind = frame.get("kind")
            if kind == "decision":
                if on_decision is None:
                    reply = {"fallback_ai": True}
                else:
                    try:
                        reply = on_decision(frame)
                    except LimitReached:
                        # Forge cannot stop a game half played, and a `quit` now would be read as the answer it waits
                        # for: the JVM goes, and the game with it. The next game boots a fresh one.
                        self.kill()
                        raise
                    except Exception as exc:  # noqa: BLE001 - fall back to Forge AI so the game completes
                        reply = {"fallback_ai": True, "reason": f"bridge error: {type(exc).__name__}: {exc}"[:300]}
                self._send(reply)
            elif kind == until:
                return frame
            elif kind == "error":
                raise ForgeError(f"Forge worker error ({frame.get('code')}): {frame.get('message')}")
            else:
                raise ForgeError(f"Unknown frame from Forge worker: {frame!r}")

    def kill(self) -> None:
        """Stop the JVM at once, in the middle of a game if need be."""
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
            self.proc = None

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
