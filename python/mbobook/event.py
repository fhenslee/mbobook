"""Canonical market-by-order event consumed by the book.

The book never sees vendor records. Adapters (e.g. ``mbobook.databento``)
map one vendor message to one :class:`MboEvent`; venue quirks stay in the
adapter.
"""

from __future__ import annotations

from typing import Literal, NamedTuple

Action = Literal["A", "C", "M", "R", "T", "F", "N"]
"""Add, Cancel, Modify, cleaR book, Trade, Fill, None (no-op)."""

Side = Literal["A", "B", "N"]
"""Ask, Bid, None (only valid with Trade, Fill, None, and Clear)."""

PRICE_SCALE: int = 1_000_000_000
"""Prices are fixed-point integers: ``price / PRICE_SCALE`` is the native price."""


class MboEvent(NamedTuple):
    """One order-level book event.

    ``price`` is a fixed-point integer (see :data:`PRICE_SCALE`), or ``None``
    when the venue sent no price. A top-of-book event (``is_tob``) with
    ``price=None`` means that side of the book is empty.

    ``is_tob`` marks a top-of-book update from a venue that does not publish
    individual orders: it replaces the whole side and is not counted as an
    order. ``is_last`` marks the final event of an exchange event, i.e. the
    point at which the book is consistent and safe to read. ``is_snapshot``
    marks events that replay the book's state (e.g. a start-of-session
    snapshot) rather than report a new change.
    """

    action: Action
    side: Side
    order_id: int
    price: int | None
    size: int
    instrument_id: int
    publisher_id: int
    is_tob: bool = False
    is_last: bool = False
    is_snapshot: bool = False
