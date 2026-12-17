"""The Rust engine: same results as Python, and an explicit choice."""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from collections.abc import Callable

import pytest

np = pytest.importorskip("numpy")

from engine_compare import compare_random  # noqa: E402
from mbobook import (  # noqa: E402
    PRICE_SCALE,
    BookError,
    LevelPair,
    MboEvent,
    PriceLevel,
)
from mbobook._rust import PRICE_SCALE as RUST_PRICE_SCALE  # noqa: E402
from mbobook.batch import EventBatch  # noqa: E402
from mbobook.rust import Market  # noqa: E402


def ev(
    action: str, side: str, order_id: int, price: int | None, size: int, **kw: object
) -> MboEvent:
    return MboEvent(action, side, order_id, price, size, 7, 1, **kw)  # type: ignore


EVENTS = [
    ev("A", "B", 1, 100, 5, is_last=True),
    ev("A", "B", 2, 100, 3),
    ev("A", "A", 3, 101, 4, is_last=True),
    ev("C", "B", 1, 100, 2, is_last=True),
]


def test_both_engines_use_the_same_price_scale() -> None:
    assert RUST_PRICE_SCALE == PRICE_SCALE


def test_importing_the_package_loads_neither_the_rust_engine_nor_numpy() -> None:
    code = (
        "import sys, mbobook; print([m for m in "
        "('mbobook.rust', 'mbobook._rust', 'mbobook.batch', 'numpy') "
        "if m in sys.modules])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"


# ---- same results -----------------------------------------------------------


@pytest.mark.parametrize("seed", range(100))
def test_random_streams_match_the_python_engine(seed: int) -> None:
    compare_random(seed)


def test_random_streams_include_rejected_events() -> None:
    results = map(compare_random, range(20))
    checked, updates, rejected = (sum(x) for x in zip(*results, strict=True))
    assert checked > 1000 and updates > 1000 and rejected > 50


# ---- interface --------------------------------------------------------------


def test_levels_are_recorded_at_is_last_rows() -> None:
    market = Market()
    levels = market.apply_levels(EventBatch.from_events(EVENTS), depth=2)
    assert levels.rows.tolist() == [0, 2, 3]
    assert levels.bid_px.tolist() == [[100, 0]] * 3
    assert levels.bid_sz.tolist() == [[5, 0], [8, 0], [6, 0]]
    assert levels.bid_ct.tolist() == [[1, 0], [2, 0], [2, 0]]
    assert levels.has_bid.tolist() == [[True, False]] * 3
    assert levels.has_ask.tolist() == [[False, False], [True, False], [True, False]]
    assert market.aggregated_bbo(7) == (PriceLevel(100, 6, 2), PriceLevel(101, 4, 1))
    assert market.get_snapshot(7, 1, 2) == [
        LevelPair(100, 6, 2, 101, 4, 1),
        LevelPair(),
    ]
    assert market.get_queue_pos(7, 1, 2) == 3
    assert market.get_queue_pos(7, 1, 9) is None


def test_missing_books_have_no_orders_and_an_empty_snapshot() -> None:
    market = Market()
    assert market.get_orders(7, 1) is None
    assert market.get_snapshot(7, 1, 2) == [LevelPair(), LevelPair()]
    assert market.aggregated_bbo(7) == (None, None)
    assert market.publishers(7) == []


def test_empty_batch() -> None:
    levels = Market().apply_levels(EventBatch.from_events([]), depth=3)
    assert levels.rows.shape == (0,) and levels.bid_px.shape == (0, 3)


def test_depth_must_be_positive() -> None:
    with pytest.raises(ValueError, match="depth"):
        Market().apply_levels(EventBatch.from_events(EVENTS), depth=0)


@pytest.mark.parametrize("apply", [Market.apply, Market.apply_levels, Market.apply_bbo])
def test_a_bad_event_reports_its_row_and_keeps_earlier_rows(
    apply: Callable[[Market, EventBatch], object],
) -> None:
    market = Market()
    bad = [*EVENTS, ev("C", "B", 9, 100, 1), ev("A", "B", 4, 100, 1)]
    with pytest.raises(BookError, match="row 4: cancel of unknown order 9") as info:
        apply(market, EventBatch.from_events(bad))
    assert info.value.row == 4  # type: ignore[attr-defined]
    assert market.aggregated_bbo(7)[0] == PriceLevel(100, 6, 2)


@pytest.mark.parametrize(("column", "word"), [("action", "action"), ("side", "side")])
def test_an_unknown_code_is_a_value_error_not_a_book_error(
    column: str, word: str
) -> None:
    batch = EventBatch.from_events(EVENTS)
    codes = getattr(batch, column).copy()
    codes[1] = ord("X")
    batch = dataclasses.replace(batch, **{column: codes})
    with pytest.raises(ValueError, match=f"row 1: unknown {word} 'X'") as info:
        Market().apply(batch)
    assert not isinstance(info.value, BookError)
