"""Batch counterparts of the Databento adapter, for the Rust engine.

:func:`iter_batches` gives the same events as
:func:`mbobook.databento.iter_events`, as columns. :func:`iter_mbp_records`
gives the same records as :func:`mbobook.databento.mbp.iter_mbp`, as arrays.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import numpy as np
from numpy.typing import NDArray

from mbobook.batch import EventBatch
from mbobook.databento import _F_LAST, _F_SNAPSHOT, _F_TOB, _UNDEF_PRICE
from mbobook.rust import MbpBuilder, MbpUpdates


def to_batch(records: NDArray[Any]) -> EventBatch:
    """Map MBO records, as returned by ``DBNStore.to_ndarray``, to a batch."""
    flags = records["flags"]
    price = records["price"]
    return EventBatch(
        # One-character byte strings, read as their character codes.
        action=np.ascontiguousarray(records["action"]).view(np.uint8),
        side=np.ascontiguousarray(records["side"]).view(np.uint8),
        order_id=records["order_id"],
        price=price,
        has_price=price != _UNDEF_PRICE,
        size=records["size"],
        instrument_id=records["instrument_id"],
        publisher_id=records["publisher_id"],
        is_tob=(flags & _F_TOB) != 0,
        is_last=(flags & _F_LAST) != 0,
        is_snapshot=(flags & _F_SNAPSHOT) != 0,
    )


def iter_batches(store: Any, count: int = 1_000_000) -> Iterator[EventBatch]:
    """Yield an ``mbo`` ``databento.DBNStore`` in batches of up to ``count``."""
    for records in store.to_ndarray(count=count):
        yield to_batch(records)


def mbp_dtype(depth: int) -> np.dtype[Any]:
    """The layout of a Databento ``MBP1Msg`` or ``MBP10Msg``."""
    if depth not in (1, 10):
        raise ValueError(f"Databento MBP records have depth 1 or 10, not {depth}")
    fields = [
        ("length", "u1"),
        ("rtype", "u1"),
        ("publisher_id", "<u2"),
        ("instrument_id", "<u4"),
        ("ts_event", "<u8"),
        ("price", "<i8"),
        ("size", "<u4"),
        ("action", "S1"),
        ("side", "S1"),
        ("flags", "u1"),
        ("depth", "u1"),
        ("ts_recv", "<u8"),
        ("ts_in_delta", "<i4"),
        ("sequence", "<u4"),
    ]
    for i in range(depth):
        fields += [(f"{side}_px_{i:02d}", "<i8") for side in ("bid", "ask")]
        fields += [(f"{side}_sz_{i:02d}", "<u4") for side in ("bid", "ask")]
        fields += [(f"{side}_ct_{i:02d}", "<u4") for side in ("bid", "ask")]
    return np.dtype(fields)


def to_mbp_records(records: NDArray[Any], updates: MbpUpdates) -> NDArray[Any]:
    """Build Databento MBP records from updates and the MBO records behind them.

    Timestamps, sequence and flags come from the MBO record that triggered each
    update. The result has the layout of :func:`mbp_dtype`, so its bytes are the
    body of a DBN file.
    """
    levels = updates.levels
    depth = levels.bid_px.shape[1]
    out = np.zeros(len(levels.rows), dtype=mbp_dtype(depth))
    out["length"] = out.dtype.itemsize // 4
    out["rtype"] = depth
    source = records[levels.rows.astype(np.intp)]
    for name in (
        "publisher_id",
        "instrument_id",
        "ts_event",
        "flags",
        "ts_recv",
        "ts_in_delta",
        "sequence",
    ):
        out[name] = source[name]
    out["price"] = np.where(updates.has_price, updates.price, _UNDEF_PRICE)
    out["size"] = updates.size
    out["action"] = updates.action.view("S1")
    out["side"] = updates.side.view("S1")
    out["depth"] = updates.depth
    largest = np.iinfo(np.uint32).max
    for side, has, px, sz, ct in (
        ("bid", levels.has_bid, levels.bid_px, levels.bid_sz, levels.bid_ct),
        ("ask", levels.has_ask, levels.ask_px, levels.ask_sz, levels.ask_ct),
    ):
        if sz.size and int(sz.max()) > largest:
            raise OverflowError(f"{side} size does not fit a Databento MBP record")
        for i in range(depth):
            out[f"{side}_px_{i:02d}"] = np.where(has[:, i], px[:, i], _UNDEF_PRICE)
            out[f"{side}_sz_{i:02d}"] = sz[:, i]
            out[f"{side}_ct_{i:02d}"] = ct[:, i]
    return out


def iter_mbp_records(
    store: Any, depth: int = 1, count: int = 1_000_000
) -> Iterator[NDArray[Any]]:
    """Yield the MBP-``depth`` records generated from an ``mbo`` ``DBNStore``.

    ``count`` is the number of MBO records read at a time.
    """
    mbp_dtype(depth)  # reject an unsupported depth before reading anything
    builder = MbpBuilder(depth)
    for records in store.to_ndarray(count=count):
        yield to_mbp_records(records, builder.apply(to_batch(records)))
