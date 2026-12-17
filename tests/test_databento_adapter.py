"""Mapping of databento.MBOMsg records onto MboEvent."""

from __future__ import annotations

from itertools import product
from pathlib import Path
from typing import Any

import pytest

db = pytest.importorskip("databento")
dbn = pytest.importorskip("databento_dbn")

from mbobook.databento import iter_events, to_event  # noqa: E402
from mbobook.databento.batch import iter_batches  # noqa: E402
from mbobook.event import MboEvent  # noqa: E402
from test_databento_mbp import write_mbo  # noqa: E402


def msg(
    action: Any,
    side: Any,
    price: int,
    flags: int = 0,
    order_id: int = 7,
    size: int = 3,
) -> Any:
    return db.MBOMsg(
        publisher_id=2,
        instrument_id=42,
        ts_event=1,
        order_id=order_id,
        price=price,
        size=size,
        action=action,
        side=side,
        ts_recv=2,
        flags=flags,
        channel_id=0,
        ts_in_delta=0,
        sequence=5,
    )


def test_maps_fields() -> None:
    event = to_event(
        msg(dbn.Action.ADD, dbn.Side.BID, 6_000_250_000_000, db.RecordFlags.F_LAST)
    )
    assert event == MboEvent(
        action="A",
        side="B",
        order_id=7,
        price=6_000_250_000_000,
        size=3,
        instrument_id=42,
        publisher_id=2,
        is_tob=False,
        is_last=True,
    )
    assert type(event.action) is str and type(event.side) is str


def test_undef_price_becomes_none_and_tob_flag() -> None:
    event = to_event(
        msg(dbn.Action.ADD, dbn.Side.ASK, db.UNDEF_PRICE, db.RecordFlags.F_TOB)
    )
    assert event.price is None
    assert event.is_tob and not event.is_last


def test_clear_with_side_none() -> None:
    event = to_event(msg(dbn.Action.CLEAR, dbn.Side.NONE, db.UNDEF_PRICE, size=0))
    assert (event.action, event.side, event.price) == ("R", "N", None)


def test_iter_events() -> None:
    records = [
        msg(dbn.Action.ADD, dbn.Side.BID, 100),
        msg(dbn.Action.TRADE, dbn.Side.ASK, 101),
    ]
    assert [e.action for e in iter_events(records)] == ["A", "T"]


def test_batches_hold_the_same_events_as_the_per_message_mapping(
    tmp_path: Path,
) -> None:
    sides = (dbn.Side.BID, dbn.Side.ASK, dbn.Side.NONE)
    flags = (0, *(int(f) for f in db.RecordFlags), 0xFF)
    records = [
        msg(action, side, price, flag, order_id=2**64 - 1, size=2**32 - 1)
        for action, side, price, flag in product(
            dbn.Action.variants(), sides, (-5, 100, db.UNDEF_PRICE), flags
        )
    ]
    path = tmp_path / "all.mbo.dbn"
    write_mbo(path, records)
    expected = list(iter_events(db.DBNStore.from_file(path)))
    assert len(expected) == len(records) > 400
    batches = list(iter_batches(db.DBNStore.from_file(path), count=100))
    assert [len(b) for b in batches][:-1] == [100] * (len(batches) - 1)
    assert [b.event(i) for b in batches for i in range(len(b))] == expected
