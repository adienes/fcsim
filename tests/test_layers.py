"""Which package may use which: each only those before it, so that none of them runs in a circle."""

import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent / "src" / "fcsim"
# Lowest first. Two in one row know nothing of each other.
LAYERS = [["files"], ["mcp", "cards", "rules"], ["agents", "table"], ["tools", "decks"], ["audit"], ["play"], ["pilot", "workshop"],
          ["forge.engine"], ["forge.seat"], ["forge.analysis", "forge.puzzles"], ["forge.batch"], ["forge.tuning"], ["cli"], ["__main__"]]
HEIGHT = {package: height for height, row in enumerate(LAYERS) for package in row}


def _package(parts: tuple[str, ...]) -> str:
    return ".".join(parts[:2] if parts[0] == "forge" and len(parts) > 1 else parts[:1])


def _imports(path: Path):
    """The package a module is of, and each package of the program it takes something from."""
    own = path.relative_to(ROOT).with_suffix("").parts
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = own[:len(own) - node.level] + tuple((node.module or "").split(".") if node.module else ())
            for target in [base] if node.module else [(*base, alias.name) for alias in node.names]:
                yield _package(own), _package(target)


def test_each_package_uses_only_those_below_it():
    upward = {(str(path.relative_to(ROOT)), used) for path in ROOT.rglob("*.py") for own, used in _imports(path)
              if own != used and own != "__init__" and HEIGHT[used] >= HEIGHT[own]}
    assert not upward
