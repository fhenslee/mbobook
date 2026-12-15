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
   differ from those at the previous end of event. The update's side is the
   side whose levels changed, or ``N`` if both did. Its action, price and size
   are those of the ``is_last`` event.
5. **End-of-event markers** (``N`` with ``is_last``) close an event whose order
   events did not carry ``is_last``. They publish under rule 4, with the
   action, price and size of the event's last book change. Other ``N`` events
   never publish.

The reference state ("previous end of event") is updated at every
``is_last`` event, whatever its action.

Depth 1 is verified; depth > 1 uses the same rules and is unverified until
checked against an MBP-10 reference. That includes the reported ``depth``
field, which is the shallowest changed level.
"""

from __future__ import annotations

from typing import NamedTuple

from mbobook.book import Book, LevelPair, Market
from mbobook.event import Action, MboEvent, Side

Levels = tuple[LevelPair, ...]


class MbpUpdate(NamedTuple):
    """One MBP-N record: the last book change's fields plus the top levels."""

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


def _first_change(prev: Levels, now: Levels, bid: bool, ask: bool) -> int:
    for i, (p, n) in enumerate(zip(prev, now, strict=True)):
        if (bid and _bid(p) != _bid(n)) or (ask and _ask(p) != _ask(n)):
            return i
    return 0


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
        self._last: dict[tuple[int, int], Levels] = {}
        # Last book change of the event in progress, for rule 5.
        self._change: dict[tuple[int, int], MboEvent] = {}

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
            update = self._update(event, event.side, 0, self.levels(book))
            if event.is_last:
                self._last[key] = update.levels
                self._change.pop(key, None)
            return update

        if not event.is_last:
            if action in ("A", "C", "M", "R"):
                self._change[key] = event
            return None
        change = self._change.pop(key, None)
        now = self.levels(book)
        prev = self._last.get(key)
        self._last[key] = now
        if action == "F" or now == prev:
            return None
        if action == "N":
            if change is None:
                return None
            event = change
        if prev is None:
            return self._update(event, event.side, 0, now)
        bid = any(_bid(p) != _bid(n) for p, n in zip(prev, now, strict=True))
        ask = any(_ask(p) != _ask(n) for p, n in zip(prev, now, strict=True))
        side: Side = "N" if (bid and ask) else ("B" if bid else "A")
        return self._update(event, side, _first_change(prev, now, bid, ask), now)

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
