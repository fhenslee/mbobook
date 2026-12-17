"""Event batches: nothing is lost or changed on the way to columns."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from mbobook import MboEvent  # noqa: E402
from mbobook.batch import EventBatch  # noqa: E402

EXTREMES = [
    MboEvent("A", "B", 2**64 - 1, -(2**63), 2**32 - 1, 2**32 - 1, 0, is_tob=True),
    MboEvent("R", "N", 0, None, 0, 0, 2**32 - 1, is_last=True),
    MboEvent("F", "A", 1, 2**63 - 1, 1, 1, 1, is_snapshot=True),
]


def test_events_survive_the_round_trip() -> None:
    batch = EventBatch.from_events(EXTREMES)
    assert [batch.event(i) for i in range(len(batch))] == EXTREMES


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("order_id", -1),
        ("order_id", 2**64),
        ("price", 2**63),
        ("size", -1),
        ("size", 2**32),
        ("instrument_id", 2**32),
        ("publisher_id", -1),
    ],
)
def test_values_that_do_not_fit_raise(field: str, value: int) -> None:
    event = EXTREMES[0]._replace(**{field: value})
    with pytest.raises(OverflowError, match=field):
        EventBatch.from_events([event])
    # The same values arriving as a column of a wider type.
    if -(2**63) <= value < 2**63:
        batch = EventBatch.from_events(EXTREMES[:1])
        with pytest.raises(OverflowError, match=field):
            dataclasses.replace(batch, **{field: np.array([value], dtype=np.int64)})


@pytest.mark.parametrize(
    ("column", "values", "error"),
    [
        ("size", np.array([1.5]), TypeError),
        ("is_last", np.array([1]), TypeError),
        ("size", np.array([[1]]), ValueError),
        ("size", np.array([1, 2]), ValueError),
    ],
)
def test_columns_of_the_wrong_kind_or_shape_raise(
    column: str, values: Any, error: type[Exception]
) -> None:
    batch = EventBatch.from_events(EXTREMES[:1])
    with pytest.raises(error):
        dataclasses.replace(batch, **{column: values})


def test_columns_need_not_be_contiguous() -> None:
    batch = EventBatch.from_events(EXTREMES[:1] * 2)
    spaced = np.array([1, 9, 2, 9], dtype=np.uint32)[::2]
    assert dataclasses.replace(batch, size=spaced).size.tolist() == [1, 2]
