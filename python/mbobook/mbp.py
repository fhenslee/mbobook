"""Market-by-price (MBP-N) updates generated from market-by-order events.

:class:`MbpBuilder` applies each :class:`MboEvent` to a :class:`Market` and
returns an :class:`MbpUpdate` whenever an MBP-N feed would publish a record.
It returns ``None`` otherwise. The emission rules below were inferred by
comparison with Databento's GLBX.MDP3 MBP-1 (see ``docs/validation_log.md`` for
the days and results). They are **observed** behaviour, not a published
specification:

1. **Snapshot** events (``is_snapshot``) publish nothing, except the one
   marked ``is_last``. It publishes the post-snapshot book with side ``N``.
2. **Trades** (``T``) always publish, with the book as it stands, even in the
   middle of an exchange event.
3. **Fills** (``F``) never publish.
4. **Book changes** (``A`` / ``C`` / ``M`` / ``R``) publish only at the end of
   an exchange event (``is_last``), and only if the top ``depth`` levels
   differ from the reference state. The update's ``depth`` is the shallowest
   level that changed, and its side is the side that changed at that level, or
   ``N`` if both did; changes at deeper levels do not count. Its action, price
   and size are those of the ``is_last`` event.
5. **End-of-event markers** (``N`` with ``is_last``) close an event whose own
   records did not carry ``is_last``. They publish under rule 4, with the
   action, price and size of the *held* record: the latest order or fill event
   not marked ``is_last``. Other ``N`` events never publish.
6. **Closing records.** A marker that ends an event containing a trade also
   publishes when nothing changed, if the top ten levels are the same as at
   the event's last trade. It repeats the held record's action, side, price
   and size, at depth 0. The held record can come from an earlier event. Ten
   levels are compared whatever ``depth`` is.

The reference state is the book at the last end of event or the last trade,
whichever is later.

The same rules apply at every depth. The validation log records which depths,
products and days have been checked.
"""

from __future__ import annotations

from typing import NamedTuple

from mbobook.book import Book, LevelPair, Market
from mbobook.event import Action, MboEvent, Side

Levels = tuple[LevelPair, ...]

_CLOSING_DEPTH = 10  # levels that must be unchanged for a closing record


class MbpUpdate(NamedTuple):
    """One MBP-N record: an order or trade event's fields plus the top levels."""

    action: Action
    side: Side
    price: int | None
    size: int
    depth: int  # index of the shallowest changed level (0 at depth 1)
    levels: Levels
    instrument_id: int
    publisher_id: int


def _bid(level: LevelPair) -> tuple[int | None, int, int]:
    return level.bid_px, level.bid_sz, level.bid_ct


def _ask(level: LevelPair) -> tuple[int | None, int, int]:
    return level.ask_px, level.ask_sz, level.ask_ct


def _first_change(prev: Levels, now: Levels) -> tuple[int, Side]:
    """Index of the shallowest changed level, and the side that changed there."""
    for i, (p, n) in enumerate(zip(prev, now, strict=True)):
        bid = _bid(p) != _bid(n)
        ask = _ask(p) != _ask(n)
        if bid or ask:
            return i, "N" if (bid and ask) else ("B" if bid else "A")
    raise ValueError("levels are identical")


class MbpBuilder:
    """Turn MBO events into MBP-N updates, one book per (instrument, publisher).

    Pass ``market`` to share an existing :class:`Market`; otherwise the
    builder owns one, available as :attr:`market`.
    """

    def __init__(self, depth: int = 1, market: Market | None = None) -> None:
        if depth < 1:
            raise ValueError(f"depth must be >= 1, got {depth}")
        self.depth = depth
        self.market = market if market is not None else Market()
        # Reference state for "changed", per (instrument, publisher).
        self._last: dict[tuple[int, int], Levels] = {}
        # Latest order or fill event not marked is_last; kept across events.
        self._held: dict[tuple[int, int], MboEvent] = {}
        # Top ten levels at the last trade of the event in progress.
        self._at_trade: dict[tuple[int, int], list[LevelPair]] = {}

    def levels(self, book: Book) -> Levels:
        """The top ``depth`` levels of ``book``, best first."""
        return tuple(book.get_snapshot(self.depth))

    def apply(self, event: MboEvent) -> MbpUpdate | None:
        """Apply ``event`` and return the MBP update it publishes, if any."""
        self.market.apply(event)
        key = (event.instrument_id, event.publisher_id)
        book = self.market.books[event.instrument_id][event.publisher_id]
        action = event.action

        if event.is_snapshot:
            if not event.is_last:
                return None
            now = self.levels(book)
            self._last[key] = now
            return self._update(event, "N", 0, now)

        if action == "T":
            now = self.levels(book)
            self._last[key] = now
            if event.is_last:
                self._at_trade.pop(key, None)
            else:
                self._at_trade[key] = book.get_snapshot(_CLOSING_DEPTH)
            return self._update(event, event.side, 0, now)

        if not event.is_last:
            if action != "N":
                self._held[key] = event
            return None

        at_trade = self._at_trade.pop(key, None)
        now = self.levels(book)
        prev = self._last.get(key)
        self._last[key] = now
        if action == "F":
            return None
        if action == "N":
            held = self._held.get(key)
            if held is None:
                return None
            event = held
        if now == prev:
            closes = action == "N" and at_trade is not None
            if closes and at_trade == book.get_snapshot(_CLOSING_DEPTH):
                return self._update(event, event.side, 0, now)
            return None
        if prev is None:
            return self._update(event, event.side, 0, now)
        depth, side = _first_change(prev, now)
        return self._update(event, side, depth, now)

    @staticmethod
    def _update(event: MboEvent, side: Side, depth: int, levels: Levels) -> MbpUpdate:
        return MbpUpdate(
            action=event.action,
            side=side,
            price=event.price,
            size=event.size,
            depth=depth,
            levels=levels,
            instrument_id=event.instrument_id,
            publisher_id=event.publisher_id,
        )
