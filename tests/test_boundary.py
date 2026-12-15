"""The core must not import any vendor package; only adapters may."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import mbobook

PACKAGE_DIR = Path(mbobook.__file__).parent
ADAPTER_DIRS = {PACKAGE_DIR / "databento"}
VENDORS = {"databento", "databento_dbn"}


def _imported_top_level(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_core_modules_do_not_import_vendors() -> None:
    core = [
        p
        for p in PACKAGE_DIR.rglob("*.py")
        if not any(d in p.parents for d in ADAPTER_DIRS)
    ]
    assert core, "no core modules found"
    offenders = {
        p.name: _imported_top_level(p) & VENDORS
        for p in core
        if _imported_top_level(p) & VENDORS
    }
    assert offenders == {}


def test_importing_package_does_not_load_databento() -> None:
    code = (
        "import sys, mbobook; "
        "from mbobook import Book, Market, MboEvent; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] in "
        f"{sorted(VENDORS)!r}))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"
