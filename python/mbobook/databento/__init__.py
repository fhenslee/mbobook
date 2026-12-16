"""Databento MBO adapter: map ``databento.MBOMsg`` to :class:`MboEvent`.

This package is the only place in mbobook that imports ``databento``. Install
it with the ``databento`` extra.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any, cast

import databento as db

from mbobook.event import Action, MboEvent, Side

_F_LAST: int = int(db.RecordFlags.F_LAST)
_F_TOB: int = int(db.RecordFlags.F_TOB)
_F_SNAPSHOT: int = int(db.RecordFlags.F_SNAPSHOT)
_UNDEF_PRICE: int = int(db.UNDEF_PRICE)


def to_event(msg: Any) -> MboEvent:
    """Map one ``databento.MBOMsg`` to an :class:`MboEvent`.

    - ``UNDEF_PRICE`` becomes ``price=None``.
    - ``F_TOB`` / ``F_LAST`` / ``F_SNAPSHOT`` flags become ``is_tob`` /
      ``is_last`` / ``is_snapshot``.
    - Action and side enums become their single-letter codes.
    """
    flags = int(msg.flags)
    price = int(msg.price)
    return MboEvent(
        action=cast(Action, msg.action.value),
        side=cast(Side, msg.side.value),
        order_id=int(msg.order_id),
        price=None if price == _UNDEF_PRICE else price,
        size=int(msg.size),
        instrument_id=int(msg.instrument_id),
        publisher_id=int(msg.publisher_id),
        is_tob=bool(flags & _F_TOB),
        is_last=bool(flags & _F_LAST),
        is_snapshot=bool(flags & _F_SNAPSHOT),
    )


def iter_events(records: Iterable[Any]) -> Iterator[MboEvent]:
    """Yield an :class:`MboEvent` for every ``MBOMsg`` in ``records``.

    ``records`` is typically a ``databento.DBNStore`` of the ``mbo`` schema.
    """
    for msg in records:
        yield to_event(msg)
