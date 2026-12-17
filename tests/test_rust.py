"""The compiled extension, and that using it stays an explicit choice."""

from __future__ import annotations

import subprocess
import sys

from mbobook import PRICE_SCALE
from mbobook.rust import price_scale


def test_both_engines_use_the_same_price_scale() -> None:
    assert price_scale() == PRICE_SCALE


def test_importing_the_package_does_not_load_the_rust_engine() -> None:
    code = (
        "import sys, mbobook; "
        "print([m for m in sys.modules if m in ('mbobook.rust', 'mbobook._rust')])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"
