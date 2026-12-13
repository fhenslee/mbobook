"""
Pure-Python L3 order book data structures for Databento MBO data.

These classes reconstruct the full limit order book from individual
``MBOMsg`` records, following the logic documented at:
https://databento.com/docs/examples/order-book/limit-order-book

Key design decisions
--------------------
- ``LevelOrders`` maintains incremental ``agg_size`` / ``agg_count`` to
  avoid O(n) summation on every BBO query.
- ``Book.bbo_px()`` is a zero-allocation fast path for hot loops.
- ``Market`` indexes books by ``(instrument_id, publisher_id)`` to support
  both per-venue and aggregated BBO queries.
- F_TOB (top-of-book) records are handled separately per Databento docs;
  they do not carry real order IDs and are used only during the initial
  book-building phase.

Usage
-----
::

    import databento as db
    from fgh_lob.book import Market

    market = Market()
    for msg in dbn_store:
        market.apply(msg)
        if msg.flags & db.RecordFlags.F_LAST:
            bid, ask = market.aggregated_bbo(msg.instrument_id)
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import takewhile

import databento as db
from sortedcontainers import SortedDict


# Module-level factories so that Market instances are picklable across
# multiprocessing boundaries (lambdas are not picklable).
def _make_book_dict() -> defaultdict[int, Book]:
    return defaultdict(Book)


def _make_books_dict() -> defaultdict[int, defaultdict[int, Book]]:
    return defaultdict(_make_book_dict)


# ---------------------------------------------------------------------------
# Price level / order aggregation
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class PriceLevel:
    """Aggregated view of a single price level (read-only snapshot)."""

    price: int
    size: int = 0
    count: int = 0

    def __str__(self) -> str:
        price = self.price / db.FIXED_PRICE_SCALE
        return f"{self.size:4} @ {price:6.2f} | {self.count:2} order(s)"


@dataclass(slots=True)
class LevelOrders:
    """
    All resting orders at a single price level.

    Maintains running ``agg_size`` and ``agg_count`` to avoid linear scans
    when querying the BBO.

    ``agg_count`` excludes F_TOB synthetic orders (they are placeholders
    used only during the initial snapshot phase).
    """

    price: int
    orders: list[db.MBOMsg] = field(default_factory=list, compare=False)
    agg_size: int = 0
    agg_count: int = 0

    def __bool__(self) -> bool:
        return bool(self.orders)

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

    Order actions follow the Databento MBO specification:
        A = Add, C = Cancel, M = Modify, T = Trade, F = Fill,
        R = Clear (book reset), N = No-op.
    """

    orders_by_id: dict[int, db.MBOMsg] = field(default_factory=dict)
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

    def get_order(self, id: int) -> db.MBOMsg | None:
        return self.orders_by_id.get(id)

    def get_queue_pos(self, id: int) -> int | None:
        """Return cumulative size ahead of *id* at its price level."""
        order = self.get_order(id)
        if not order:
            return None
        level = self._get_level(order.price, order.side)
        ahead: int = sum(
            o.size for o in takewhile(lambda o: o.order_id != id, level.orders)
        )
        return ahead

    def get_snapshot(self, level_count: int = 1) -> list[db.BidAskPair]:
        """Return ``level_count`` levels of the book as ``BidAskPair`` objects."""
        snapshots: list[db.BidAskPair] = []
        for level in range(level_count):
            ba_pair = db.BidAskPair()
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

    def apply(self, mbo: db.MBOMsg) -> None:
        """Apply a single MBO message to the book."""
        # Trade, Fill, or None: no change to resting orders
        if mbo.action in ("T", "F", "N"):
            return
        # Clear book: remove all resting orders
        if mbo.action == "R":
            self._clear()
            return
        # side=N is only valid with Trade, Fill, and Clear actions
        assert mbo.side in (
            "A",
            "B",
        ), f"Unexpected side={mbo.side!r} for action={mbo.action!r}"
        # UNDEF_PRICE + F_TOB indicates the book level should be removed
        if mbo.price == db.UNDEF_PRICE and mbo.flags & db.RecordFlags.F_TOB:
            self._side_levels(mbo.side).clear()
            return
        if mbo.action == "A":
            self._add(mbo)
        elif mbo.action == "C":
            self._cancel(mbo)
        elif mbo.action == "M":
            self._modify(mbo)
        else:
            raise ValueError(f"Unknown action={mbo.action!r}")

    # ---- private helpers -------------------------------------------------

    def _clear(self) -> None:
        self.orders_by_id.clear()
        self.offers.clear()
        self.bids.clear()

    def _add(self, mbo: db.MBOMsg) -> None:
        if mbo.flags & db.RecordFlags.F_TOB:
            # Top-of-book synthetic: replace entire side with single level
            levels = self._side_levels(mbo.side)
            levels.clear()
            levels[mbo.price] = LevelOrders(
                price=mbo.price,
                orders=[mbo],
                agg_size=mbo.size,
                agg_count=0,  # F_TOB orders don't count as real orders
            )
        else:
            level = self._get_or_insert_level(mbo.price, mbo.side)
            assert (
                mbo.order_id not in self.orders_by_id
            ), f"Duplicate order_id={mbo.order_id} on Add"
            self.orders_by_id[mbo.order_id] = mbo
            level.orders.append(mbo)
            level.agg_size += mbo.size
            level.agg_count += 1

    def _cancel(self, mbo: db.MBOMsg) -> None:
        order = self.orders_by_id[mbo.order_id]
        assert (
            order.order_id == mbo.order_id
        ), f"Stored order_id {order.order_id} != cancel order_id {mbo.order_id}"
        assert (
            order.price == mbo.price
        ), f"Stored price {order.price} != cancel price {mbo.price}"

        level = self._get_level(mbo.price, mbo.side)
        assert (
            order.size >= mbo.size
        ), f"Cancel size {mbo.size} > order size {order.size}"
        order.size -= mbo.size
        level.agg_size -= mbo.size
        if order.size == 0:
            self.orders_by_id.pop(mbo.order_id)
            level.orders.remove(order)
            if not (order.flags & db.RecordFlags.F_TOB):
                level.agg_count -= 1
            if not level:
                self._remove_level(mbo.price, mbo.side)

    def _modify(self, mbo: db.MBOMsg) -> None:
        order = self.orders_by_id.get(mbo.order_id)
        if order is None:
            # Unknown order ID — treat as an add (occurs during initial snapshot)
            self._add(mbo)
            return
        assert order.side == mbo.side, f"Order {mbo.order_id} changed side"
        old_size = order.size
        level = self._get_level(order.price, order.side)
        if order.price != mbo.price:
            # Price change → loses queue priority
            level.orders.remove(order)
            level.agg_size -= old_size
            if not (order.flags & db.RecordFlags.F_TOB):
                level.agg_count -= 1
            if not level:
                self._remove_level(order.price, mbo.side)
            level = self._get_or_insert_level(mbo.price, mbo.side)
            level.orders.append(mbo)
            level.agg_size += mbo.size
            if not (mbo.flags & db.RecordFlags.F_TOB):
                level.agg_count += 1
        elif order.size < mbo.size:
            # Size increase → loses queue priority
            level.orders.remove(order)
            level.orders.append(mbo)
            level.agg_size += mbo.size - old_size
        else:
            # Size decrease or no change → keeps priority
            level.orders[level.orders.index(order)] = mbo
            level.agg_size += mbo.size - old_size
        self.orders_by_id[mbo.order_id] = mbo

    def _side_levels(self, side: str) -> SortedDict:
        if side == "A":
            return self.offers
        if side == "B":
            return self.bids
        raise ValueError(f"Invalid {side=}")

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

    Databento's CME Globex (GLBX.MDP3) feed provides data from multiple
    publishers (market-data channels). Each publisher maintains its own
    order ID space, so books must be tracked per-publisher and then
    *aggregated* across publishers for the composite BBO.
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
        order lists are dropped so the result contains no ``db.MBOMsg``
        objects and can be safely sent across a ``multiprocessing.Queue``.

        The returned ``Market`` supports all accessors used by
        ``BookFeatures.extract``: ``aggregated_bbo``, ``get_book``,
        ``get_books_by_pub``, and per-book ``get_bid_level`` /
        ``get_ask_level``.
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

    def apply(self, mbo: db.MBOMsg) -> None:
        """Route an MBO message to the correct per-publisher book."""
        book = self.books[mbo.instrument_id][mbo.publisher_id]
        book.apply(mbo)
