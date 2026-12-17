"""
Pure-Python L3 limit order book reconstructed from market-by-order events.

This module started from Databento's published limit-order-book example, and
keeps its overall structure, many of its names and some of its code:
https://databento.com/docs/examples/order-book/limit-order-book

The main changes since are a vendor-neutral event type, running level totals,
constant-time cancels and modifies, and rejecting events that do not fit the
book without changing it. The book consumes
:class:`~mbobook.event.MboEvent` records and follows the example's semantics.

Key design decisions
--------------------
- The book stores its own :class:`Order` records, never vendor messages.
- ``LevelOrders`` maintains incremental ``agg_size`` / ``agg_count`` to
  avoid O(n) summation on every BBO query.
- ``Book.bbo_px()`` is a zero-allocation fast path for hot loops.
- ``Market`` indexes books by ``(instrument_id, publisher_id)`` to support
  both per-venue and aggregated BBO queries.
- Top-of-book (``is_tob``) events replace a whole side and do not count as
  individual orders.

Usage
-----
::

    import databento as db
    from mbobook.book import Market
    from mbobook.databento import iter_events

    market = Market()
    for event in iter_events(db.DBNStore.from_file("session.mbo.dbn.zst")):
        market.apply(event)
        if event.is_last:
            bid, ask = market.aggregated_bbo(event.instrument_id)
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import takewhile

from sortedcontainers import SortedDict

from mbobook.event import PRICE_SCALE, MboEvent


class BookError(ValueError):
    """An event is inconsistent with the current state of the book."""


TOB_KEY: int = -1
"""Queue key of a top-of-book placeholder; real order IDs are non-negative."""


# Module-level factories so that Market instances are picklable across
# multiprocessing boundaries (lambdas are not picklable).
def _make_book_dict() -> defaultdict[int, Book]:
    return defaultdict(Book)


def _make_books_dict() -> defaultdict[int, defaultdict[int, Book]]:
    return defaultdict(_make_book_dict)


# ---------------------------------------------------------------------------
# Orders, price levels
# ---------------------------------------------------------------------------


@dataclass(slots=True, eq=False)
class Order:
    """A resting order owned by the book (identity-compared)."""

    order_id: int
    side: str
    price: int
    size: int
    is_tob: bool = False

    @classmethod
    def from_event(cls, event: MboEvent, price: int) -> Order:
        return cls(
            order_id=event.order_id,
            side=event.side,
            price=price,
            size=event.size,
            is_tob=event.is_tob,
        )


@dataclass(slots=True)
class PriceLevel:
    """Aggregated view of a single price level (read-only snapshot)."""

    price: int
    size: int = 0
    count: int = 0

    def __str__(self) -> str:
        price = self.price / PRICE_SCALE
        return f"{self.size:4} @ {price:6.2f} | {self.count:2} order(s)"


@dataclass(slots=True)
class LevelPair:
    """One depth level of both sides; prices are ``None`` when a side is empty."""

    bid_px: int | None = None
    bid_sz: int = 0
    bid_ct: int = 0
    ask_px: int | None = None
    ask_sz: int = 0
    ask_ct: int = 0


@dataclass(slots=True)
class LevelOrders:
    """
    All resting orders at a single price level, in priority order.

    ``queue`` is an insertion-ordered ``dict`` keyed by order ID, so
    insertion order *is* priority order: assigning to an existing key keeps
    its place, and pop + re-insert moves an order to the back. Cancels and
    modifies are therefore O(1) instead of a scan of the level. A top-of-book
    placeholder (which carries no real order ID) is keyed by ``TOB_KEY``.

    Maintains running ``agg_size`` and ``agg_count`` to avoid linear scans
    when querying the BBO. ``agg_count`` excludes top-of-book placeholder
    orders, which do not correspond to individual orders.
    """

    price: int
    queue: dict[int, Order] = field(default_factory=dict, compare=False)
    agg_size: int = 0
    agg_count: int = 0

    def __bool__(self) -> bool:
        return bool(self.queue)

    @property
    def orders(self) -> list[Order]:
        """Resting orders in priority order (a copy)."""
        return list(self.queue.values())

    @property
    def level(self) -> PriceLevel:
        return PriceLevel(price=self.price, count=self.agg_count, size=self.agg_size)


# ---------------------------------------------------------------------------
# Single-publisher order book
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Book:
    """
    L3 order book for a single (instrument, publisher) pair.

    Bids are stored ascending by price in a ``SortedDict``; the best bid
    is therefore the *last* entry (``peekitem(-1)``). Offers (asks) are
    stored ascending; the best offer is the *first* entry (``peekitem(0)``).

    Actions: A = Add, C = Cancel, M = Modify, T = Trade, F = Fill,
    R = Clear (book reset), N = No-op.
    """

    orders_by_id: dict[int, Order] = field(default_factory=dict)
    offers: SortedDict[int, LevelOrders] = field(default_factory=SortedDict)
    bids: SortedDict[int, LevelOrders] = field(default_factory=SortedDict)

    # ---- public query API ------------------------------------------------

    def bbo(self) -> tuple[PriceLevel | None, PriceLevel | None]:
        """Return ``(best_bid, best_ask)`` as ``PriceLevel`` objects."""
        return self.get_bid_level(), self.get_ask_level()

    def bbo_px(self) -> tuple[int | None, int | None]:
        """Fast-path: ``(best_bid_price, best_ask_price)`` with no allocations."""
        bid_px: int | None = None
        ask_px: int | None = None
        if self.bids:
            bid_px = self.bids.peekitem(-1)[0]
        if self.offers:
            ask_px = self.offers.peekitem(0)[0]
        return bid_px, ask_px

    def get_bid_level(self, idx: int = 0) -> PriceLevel | None:
        if self.bids and len(self.bids) > idx:
            lo: LevelOrders = self.bids.peekitem(-(idx + 1))[1]
            return lo.level
        return None

    def get_ask_level(self, idx: int = 0) -> PriceLevel | None:
        if self.offers and len(self.offers) > idx:
            lo: LevelOrders = self.offers.peekitem(idx)[1]
            return lo.level
        return None

    def get_bid_level_by_px(self, px: int) -> PriceLevel | None:
        try:
            return self._get_level(px, "B").level
        except KeyError:
            return None

    def get_ask_level_by_px(self, px: int) -> PriceLevel | None:
        try:
            return self._get_level(px, "A").level
        except KeyError:
            return None

    def get_order(self, id: int) -> Order | None:
        """Return the resting order *id*, or ``None`` if it is not in the book."""
        order = self.orders_by_id.get(id)
        if order is None or self._find_level(order) is None:
            return None
        return order

    def get_queue_pos(self, id: int) -> int | None:
        """Return cumulative size ahead of *id* at its price level.

        Returns ``None`` if the order is not in the book.
        """
        order = self.orders_by_id.get(id)
        level = None if order is None else self._find_level(order)
        if level is None:
            return None
        # Compare queue keys: a top-of-book update can carry any order ID.
        ahead = takewhile(lambda item: item[0] != id, level.queue.items())
        return sum(o.size for _, o in ahead)

    def get_snapshot(self, level_count: int = 1) -> list[LevelPair]:
        """Return ``level_count`` levels of the book, best first."""
        snapshots: list[LevelPair] = []
        for level in range(level_count):
            ba_pair = LevelPair()
            bid = self.get_bid_level(level)
            if bid:
                ba_pair.bid_px = bid.price
                ba_pair.bid_sz = bid.size
                ba_pair.bid_ct = bid.count
            ask = self.get_ask_level(level)
            if ask:
                ba_pair.ask_px = ask.price
                ba_pair.ask_sz = ask.size
                ba_pair.ask_ct = ask.count
            snapshots.append(ba_pair)
        return snapshots

    # ---- mutation API ----------------------------------------------------

    def apply(self, event: MboEvent) -> None:
        """Apply a single event to the book.

        Raises :class:`BookError` if the event is inconsistent with the book,
        which is then left unchanged.
        """
        action = event.action
        # Trade, Fill, or None: no change to resting orders
        if action in ("T", "F", "N"):
            return
        # Clear book: remove all resting orders
        if action == "R":
            self._clear()
            return
        # side=N is only valid with Trade, Fill, None, and Clear actions
        if event.side not in ("A", "B"):
            raise BookError(f"Unexpected side={event.side!r} for {action=!r}")
        if event.is_tob and action != "A":
            raise BookError(f"Top-of-book events must be adds, not {action=!r}")
        price = event.price
        if price is None:
            # An undefined top-of-book price means that side is now empty
            if event.is_tob:
                self._side_levels(event.side).clear()
                return
            raise BookError(f"Missing price on non-top-of-book {action=!r}")
        if action == "A":
            self._add(event, price)
        elif action == "C":
            self._cancel(event, price)
        elif action == "M":
            self._modify(event, price)
        else:
            raise ValueError(f"Unknown {action=!r}")

    # ---- private helpers -------------------------------------------------

    def _clear(self) -> None:
        self.orders_by_id.clear()
        self.offers.clear()
        self.bids.clear()

    def _add(self, event: MboEvent, price: int) -> None:
        order = Order.from_event(event, price)
        if event.is_tob:
            # Top-of-book: replace entire side with a single level
            levels = self._side_levels(event.side)
            levels.clear()
            levels[price] = LevelOrders(
                price=price,
                queue={TOB_KEY: order},
                agg_size=order.size,
                agg_count=0,  # top-of-book orders are not individual orders
            )
            return
        if event.order_id in self.orders_by_id:
            raise BookError(f"Duplicate order_id={event.order_id} on Add")
        level = self._get_or_insert_level(price, event.side)
        self.orders_by_id[event.order_id] = order
        level.queue[event.order_id] = order
        level.agg_size += order.size
        level.agg_count += 1

    def _cancel(self, event: MboEvent, price: int) -> None:
        order = self.orders_by_id.get(event.order_id)
        if order is None:
            raise BookError(f"Cancel for unknown order_id={event.order_id}")
        if order.side != event.side:
            raise BookError(f"Order {event.order_id} changed side on Cancel")
        if order.price != price:
            raise BookError(
                f"Cancel price {price} != stored price {order.price} "
                f"for order_id={event.order_id}"
            )
        if event.size > order.size:
            raise BookError(
                f"Cancel size {event.size} > order size {order.size} "
                f"for order_id={event.order_id}"
            )
        level = self._level_of(order)
        order.size -= event.size
        level.agg_size -= event.size
        if order.size == 0:
            self.orders_by_id.pop(event.order_id)
            del level.queue[event.order_id]
            level.agg_count -= 1
            if not level:
                self._remove_level(price, event.side)

    def _modify(self, event: MboEvent, price: int) -> None:
        order = self.orders_by_id.get(event.order_id)
        if order is None:
            # Unknown order ID: treat as an add (occurs during initial snapshot)
            self._add(event, price)
            return
        if order.side != event.side:
            raise BookError(f"Order {event.order_id} changed side on Modify")
        order_id = event.order_id
        new = Order.from_event(event, price)
        old_size = order.size
        level = self._level_of(order)
        if order.price != price:
            # Price change: loses queue priority
            del level.queue[order_id]
            level.agg_size -= old_size
            level.agg_count -= 1
            if not level:
                self._remove_level(order.price, event.side)
            level = self._get_or_insert_level(price, event.side)
            level.queue[order_id] = new
            level.agg_size += new.size
            level.agg_count += 1
        elif old_size < new.size:
            # Size increase: loses queue priority
            del level.queue[order_id]
            level.queue[order_id] = new
            level.agg_size += new.size - old_size
        else:
            # Size decrease or no change: keeps priority (dict slot reused)
            level.queue[order_id] = new
            level.agg_size += new.size - old_size
        self.orders_by_id[order_id] = new

    def _side_levels(self, side: str) -> SortedDict:
        if side == "A":
            return self.offers
        if side == "B":
            return self.bids
        raise ValueError(f"Invalid {side=}")

    def _find_level(self, order: Order) -> LevelOrders | None:
        """The level whose queue holds ``order``, if it is still in the book.

        A top-of-book update replaces a side's levels but leaves older order IDs
        indexed, so an indexed order is not always still in the book.
        """
        level: LevelOrders | None = self._side_levels(order.side).get(order.price)
        if level is None or order.order_id not in level.queue:
            return None
        return level

    def _level_of(self, order: Order) -> LevelOrders:
        level = self._find_level(order)
        if level is None:
            raise BookError(f"Order {order.order_id} is no longer in the book")
        return level

    def _get_level(self, price: int, side: str) -> LevelOrders:
        levels = self._side_levels(side)
        if price not in levels:
            raise KeyError(f"No price level found for {price=} and {side=}")
        found: LevelOrders = levels[price]
        return found

    def _get_or_insert_level(self, price: int, side: str) -> LevelOrders:
        levels = self._side_levels(side)
        if price in levels:
            existing: LevelOrders = levels[price]
            return existing
        level = LevelOrders(price=price)
        levels[price] = level
        return level

    def _remove_level(self, price: int, side: str) -> None:
        self._side_levels(side).pop(price)


# ---------------------------------------------------------------------------
# Multi-publisher market (aggregation layer)
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Market:
    """
    Container for all order books across instruments and publishers.

    Each publisher maintains its own order ID space, so books are tracked
    per ``(instrument_id, publisher_id)`` and *aggregated* across publishers
    for the composite BBO.
    """

    books: defaultdict[int, defaultdict[int, Book]] = field(
        default_factory=_make_books_dict,
    )

    def get_books_by_pub(self, instrument_id: int) -> defaultdict[int, Book]:
        return self.books[instrument_id]

    def get_book(self, instrument_id: int, publisher_id: int) -> Book:
        return self.books[instrument_id][publisher_id]

    def bbo(
        self,
        instrument_id: int,
        publisher_id: int,
    ) -> tuple[PriceLevel | None, PriceLevel | None]:
        return self.books[instrument_id][publisher_id].bbo()

    def aggregated_bbo(
        self,
        instrument_id: int,
    ) -> tuple[PriceLevel | None, PriceLevel | None]:
        """
        Return composite best bid/ask across all publishers for an instrument.

        At the same best price, sizes and counts are summed across publishers.
        """
        best_bid_px: int | None = None
        best_bid_sz = 0
        best_bid_ct = 0
        best_ask_px: int | None = None
        best_ask_sz = 0
        best_ask_ct = 0

        for book in self.books[instrument_id].values():
            bid, ask = book.bbo()

            if bid is not None:
                if best_bid_px is None or bid.price > best_bid_px:
                    best_bid_px = bid.price
                    best_bid_sz = bid.size
                    best_bid_ct = bid.count
                elif bid.price == best_bid_px:
                    best_bid_sz += bid.size
                    best_bid_ct += bid.count

            if ask is not None:
                if best_ask_px is None or ask.price < best_ask_px:
                    best_ask_px = ask.price
                    best_ask_sz = ask.size
                    best_ask_ct = ask.count
                elif ask.price == best_ask_px:
                    best_ask_sz += ask.size
                    best_ask_ct += ask.count

        best_bid = (
            PriceLevel(price=best_bid_px, size=best_bid_sz, count=best_bid_ct)
            if best_bid_px is not None
            else None
        )
        best_ask = (
            PriceLevel(price=best_ask_px, size=best_ask_sz, count=best_ask_ct)
            if best_ask_px is not None
            else None
        )
        return (best_bid, best_ask)

    def aggregated_bbo_px(self, instrument_id: int) -> tuple[int | None, int | None]:
        """
        Fast-path: ``(best_bid_price, best_ask_price)`` across publishers.

        Avoids ``PriceLevel`` allocation; suitable for tight loops computing
        mid-price or spread.
        """
        best_bid_px: int | None = None
        best_ask_px: int | None = None

        for book in self.books[instrument_id].values():
            bid_px, ask_px = book.bbo_px()
            if bid_px is not None and (best_bid_px is None or bid_px > best_bid_px):
                best_bid_px = bid_px
            if ask_px is not None and (best_ask_px is None or ask_px < best_ask_px):
                best_ask_px = ask_px

        return best_bid_px, best_ask_px

    def snapshot(self, instrument_id: int, depth: int = 10) -> Market:
        """
        Return a lightweight, picklable copy of the top-``depth`` price
        levels for ``instrument_id`` across all publishers.

        Only ``agg_size`` / ``agg_count`` are preserved per level; individual
        order lists are dropped so the copy is cheap to send across a
        ``multiprocessing.Queue``.
        """
        snap = Market()
        for pub_id, book in self.books[instrument_id].items():
            snap_book = Book()
            n_bids = len(book.bids)
            for i in range(min(depth, n_bids)):
                px, lo = book.bids.peekitem(-(i + 1))
                snap_book.bids[px] = LevelOrders(
                    price=lo.price,
                    agg_size=lo.agg_size,
                    agg_count=lo.agg_count,
                )
            n_asks = len(book.offers)
            for i in range(min(depth, n_asks)):
                px, lo = book.offers.peekitem(i)
                snap_book.offers[px] = LevelOrders(
                    price=lo.price,
                    agg_size=lo.agg_size,
                    agg_count=lo.agg_count,
                )
            snap.books[instrument_id][pub_id] = snap_book
        return snap

    def apply(self, event: MboEvent) -> None:
        """Route an event to the correct per-publisher book."""
        self.books[event.instrument_id][event.publisher_id].apply(event)
