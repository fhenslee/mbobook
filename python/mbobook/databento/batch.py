"""Turn Databento MBO data into :class:`~mbobook.batch.EventBatch` columns.

This is the batch counterpart of :func:`mbobook.databento.to_event`, and gives
the same events.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import numpy as np
from numpy.typing import NDArray

from mbobook.batch import EventBatch
from mbobook.databento import _F_LAST, _F_SNAPSHOT, _F_TOB, _UNDEF_PRICE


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
