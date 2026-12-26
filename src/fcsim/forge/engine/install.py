"""Where Java, Forge and the compiled bridge are, and the bridge compiled when its source has changed."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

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
    return Path(__file__).resolve().parents[5] / "forge-fcsim"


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
    checkout = Path(__file__).resolve().parents[4]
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
