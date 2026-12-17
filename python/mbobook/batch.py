"""Events as columns, for engines that process many at once.

An :class:`EventBatch` holds the same information as a list of
:class:`~mbobook.event.MboEvent`. It needs numpy (the ``rust`` extra), so
``import mbobook`` does not load this module.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Any, cast

import numpy as np
from numpy.typing import ArrayLike, NDArray

from mbobook.event import Action, MboEvent, Side

_DTYPES: dict[str, type[np.generic]] = {
    "action": np.uint8,
    "side": np.uint8,
    "order_id": np.uint64,
    "price": np.int64,
    "has_price": np.bool_,
    "size": np.uint32,
    "instrument_id": np.uint32,
    "publisher_id": np.uint32,
    "is_tob": np.bool_,
    "is_last": np.bool_,
    "is_snapshot": np.bool_,
}


def _column(name: str, values: ArrayLike) -> NDArray[Any]:
    """``values`` in the column's type. Raises instead of changing any value."""
    target = _DTYPES[name]
    array = np.asarray(values)
    if array.ndim != 1:
        raise ValueError(f"{name}: expected one dimension, got {array.ndim}")
    if array.size and array.dtype != target:
        if array.dtype.kind not in ("iu" if target is not np.bool_ else "b"):
            raise TypeError(f"{name}: cannot use {array.dtype} as {target.__name__}")
        if target is not np.bool_:
            limits = np.iinfo(cast(Any, target))
            if int(array.min()) < limits.min or int(array.max()) > limits.max:
                raise OverflowError(f"{name}: a value does not fit {target.__name__}")
    return np.ascontiguousarray(array, dtype=target)


@dataclass(frozen=True, slots=True, eq=False)
class EventBatch:
    """Columns of equal length, one row per event.

    ``action`` and ``side`` hold the character codes of the letters used by
    :class:`~mbobook.event.MboEvent`. ``price`` is meaningless where
    ``has_price`` is false. A value that does not fit its column's type raises
    an error; nothing is wrapped or rounded.
    """

    action: NDArray[np.uint8]
    side: NDArray[np.uint8]
    order_id: NDArray[np.uint64]
    price: NDArray[np.int64]
    has_price: NDArray[np.bool_]
    size: NDArray[np.uint32]
    instrument_id: NDArray[np.uint32]
    publisher_id: NDArray[np.uint32]
    is_tob: NDArray[np.bool_]
    is_last: NDArray[np.bool_]
    is_snapshot: NDArray[np.bool_]

    def __post_init__(self) -> None:
        for f in fields(self):
            column = _column(f.name, getattr(self, f.name))
            object.__setattr__(self, f.name, column)
        lengths = {len(getattr(self, f.name)) for f in fields(self)}
        if len(lengths) != 1:
            raise ValueError(f"columns differ in length: {sorted(lengths)}")

    def __len__(self) -> int:
        return len(self.action)

    @classmethod
    def from_events(cls, events: Iterable[MboEvent]) -> EventBatch:
        """Build a batch from individual events."""
        rows = list(events)

        def column(name: str, values: list[Any]) -> NDArray[Any]:
            # An explicit type for empty batches, and for integers that numpy
            # would otherwise turn into floating point.
            try:
                return np.array(values, dtype=_DTYPES[name])
            except OverflowError as exc:
                raise OverflowError(f"{name}: {exc}") from None

        return cls(
            action=column("action", [ord(e.action) for e in rows]),
            side=column("side", [ord(e.side) for e in rows]),
            order_id=column("order_id", [e.order_id for e in rows]),
            price=column("price", [0 if e.price is None else e.price for e in rows]),
            has_price=column("has_price", [e.price is not None for e in rows]),
            size=column("size", [e.size for e in rows]),
            instrument_id=column("instrument_id", [e.instrument_id for e in rows]),
            publisher_id=column("publisher_id", [e.publisher_id for e in rows]),
            is_tob=column("is_tob", [e.is_tob for e in rows]),
            is_last=column("is_last", [e.is_last for e in rows]),
            is_snapshot=column("is_snapshot", [e.is_snapshot for e in rows]),
        )

    def event(self, row: int) -> MboEvent:
        """One row as an individual event."""
        return MboEvent(
            action=cast(Action, chr(self.action[row])),
            side=cast(Side, chr(self.side[row])),
            order_id=int(self.order_id[row]),
            price=int(self.price[row]) if self.has_price[row] else None,
            size=int(self.size[row]),
            instrument_id=int(self.instrument_id[row]),
            publisher_id=int(self.publisher_id[row]),
            is_tob=bool(self.is_tob[row]),
            is_last=bool(self.is_last[row]),
            is_snapshot=bool(self.is_snapshot[row]),
        )
