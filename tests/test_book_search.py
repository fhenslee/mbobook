"""Search for gaps in the book instead of guessing them.

Every event in a small alphabet is applied to every book state reachable from
empty. After each one the book must satisfy its invariants and agree with
:class:`simple_book.SimpleBook`.
"""

from __future__ import annotations

import random
from collections.abc import Collection, Iterable, Iterator
from dataclasses import replace
from itertools import product
from typing import Any, get_args

import pytest

from mbobook.book import TOB_KEY, Book, BookError, LevelOrders, Market
from mbobook.event import Action, MboEvent, Side
from simple_book import Rejected, SimpleBook

IDS = (1, 2)
PRICES = (100, 101)


def alphabet(sizes: tuple[int, ...]) -> Iterator[MboEvent]:
    """Every order event the small world allows, valid or not, and the rest."""
    for action, side, oid, px, sz in product("ACM", "AB", IDS, PRICES, sizes):
        yield MboEvent(action, side, oid, px, sz, 1, 1)  # type: ignore[arg-type]
    for action, side in product("ACM", "AB"):
        yield MboEvent(action, side, 1, None, 1, 1, 1)  # type: ignore[arg-type]
    # Top-of-book updates are adds. They use an order ID that also occurs on a
    # normal order, because the two must not be confused. Cancels and modifies
    # marked top-of-book are left out: what they should do is undecided.
    for side, px in product("AB", (*PRICES, None)):
        yield MboEvent("A", side, 1, px, 1, 1, 1, is_tob=True)  # type: ignore[arg-type]
    for action in get_args(Action):
        yield MboEvent(action, "N", 1, 100, 1, 1, 1)


def state(book: Book) -> tuple[Any, ...]:
    """Everything the book stores."""
    return (
        tuple(
            (
                side,
                px,
                lo.price,
                lo.agg_size,
                lo.agg_count,
                *((k, o.order_id, o.size, o.is_tob) for k, o in lo.queue.items()),
            )
            for side, levels in (("B", book.bids), ("A", book.offers))
            for px, lo in levels.items()
        ),
        tuple(
            sorted((k, o.side, o.price, o.size) for k, o in book.orders_by_id.items())
        ),
    )


def clone(book: Book) -> Book:
    """A deep copy. ``copy.deepcopy`` is too slow for this many states."""
    new = Book()
    new.orders_by_id = {k: replace(o) for k, o in book.orders_by_id.items()}
    for mine, theirs in ((new.bids, book.bids), (new.offers, book.offers)):
        for px, lo in theirs.items():
            queue = {
                k: replace(o) if o.is_tob else new.orders_by_id[k]
                for k, o in lo.queue.items()
            }
            mine[px] = LevelOrders(lo.price, queue, lo.agg_size, lo.agg_count)
    return new


def check_invariants(book: Book) -> None:
    for side, levels in (("B", book.bids), ("A", book.offers)):
        for px, level in levels.items():
            orders = level.queue.values()
            assert level.queue, "empty level left in the book"
            assert level.price == px
            assert level.agg_size == sum(o.size for o in orders)
            assert level.agg_count == sum(not o.is_tob for o in orders)
            for key, order in level.queue.items():
                assert (order.side, order.price) == (side, px)
                if order.is_tob:
                    assert key == TOB_KEY
                else:
                    assert key == order.order_id
                    assert book.orders_by_id[key] is order


def check_agreement(
    book: Book, simple: SimpleBook, ids: Iterable[int], prices: Collection[int]
) -> None:
    depth = len(prices) + 1  # one more than there can be, so nothing is missed
    for side, by_rank, by_px in (
        ("B", book.get_bid_level, book.get_bid_level_by_px),
        ("A", book.get_ask_level, book.get_ask_level_by_px),
    ):
        expected = simple.levels(side)
        got = [lv for i in range(depth) if (lv := by_rank(i)) is not None]
        assert [(lv.price, lv.size, lv.count) for lv in got] == expected
        for px in prices:
            lv = by_px(px)
            want = [x for x in expected if x[0] == px]
            assert ([] if lv is None else [(lv.price, lv.size, lv.count)]) == want
    for oid in ids:
        order, want_order = book.get_order(oid), simple.find(oid)
        if want_order is None:
            assert order is None, f"get_order({oid}) returns an order not in the book"
        else:
            assert order is not None
            assert (order.side, order.price, order.size) == (
                want_order.side,
                want_order.price,
                want_order.size,
            )
        assert book.get_queue_pos(oid) == simple.size_ahead(oid)
    best = [simple.levels(s)[0] if simple.levels(s) else None for s in "BA"]
    assert book.bbo_px() == tuple(None if b is None else b[0] for b in best)
    for i, pair in enumerate(book.get_snapshot(depth)):
        bid, ask = (dict(enumerate(simple.levels(s))).get(i) for s in "BA")
        assert (pair.bid_px, pair.bid_sz, pair.bid_ct) == (bid or (None, 0, 0))
        assert (pair.ask_px, pair.ask_sz, pair.ask_ct) == (ask or (None, 0, 0))


def apply_both(book: Book, simple: SimpleBook, event: MboEvent) -> bool:
    """Apply ``event`` to both books; they must accept or reject it together."""
    before = state(book)
    rejected = False
    try:
        simple.apply(event)
    except Rejected:
        rejected = True
    try:
        book.apply(event)
    except BookError:
        assert rejected, "the book rejected an event it should accept"
        assert state(book) == before, "a rejected event changed the book"
    else:
        assert not rejected, "the book accepted an event it should reject"
    return not rejected


@pytest.mark.parametrize(
    "sizes",
    [
        pytest.param((1, 2), id="sizes-1-2"),
        pytest.param((0, 1, 2), id="sizes-0-1-2", marks=pytest.mark.slow),
    ],
)
def test_every_event_on_every_reachable_small_book(sizes: tuple[int, ...]) -> None:
    events = list(alphabet(sizes))
    start = Book()
    seen: set[tuple[Any, ...]] = set()
    todo: list[tuple[Book, SimpleBook, tuple[MboEvent, ...]]] = [
        (start, SimpleBook(), ())
    ]
    failures: dict[str, tuple[MboEvent, ...]] = {}
    for origin, simple, path in todo:  # grows while it runs: breadth first
        for event in events:
            book, other = clone(origin), simple.copy()
            try:
                if not apply_both(book, other, event):
                    continue
                key = (state(book), tuple(other.orders), frozenset(other.replaced))
                if key in seen:
                    continue
                seen.add(key)
                check_invariants(book)
                check_agreement(book, other, IDS, PRICES)
            except Exception as exc:
                # First hit is a shortest path, because the search is breadth first.
                what = f"{event.action}{' tob' if event.is_tob else ''}: "
                what += f"{type(exc).__name__} {str(exc).splitlines()[:1]}"
                failures.setdefault(what, (*path, event))
                continue
            todo.append((book, other, (*path, event)))
    report = "\n\n".join(
        f"{what}\n" + "\n".join(f"    {e}" for e in path)
        for what, path in failures.items()
    )
    assert not failures, f"{len(failures)} kinds of failure\n{report}"
    assert len(seen) > 1000  # the search really did explore


@pytest.mark.parametrize("seed", range(10))
def test_random_streams_with_two_publishers(seed: int) -> None:
    """Longer streams than the search can reach, and the aggregated BBO."""
    rng = random.Random(seed)
    market = Market()
    simple = {1: SimpleBook(), 2: SimpleBook()}
    ids, prices = range(25), range(95, 106)
    for _ in range(500):
        action: Action = rng.choices(get_args(Action), (40, 25, 25, 0.1, 2, 2, 2))[0]
        side: Side = rng.choice(("A", "B"))
        pub = rng.choice((1, 2))
        oid, px, sz = rng.choice(ids), rng.choice(prices), rng.randrange(6)
        known = simple[pub].find(oid)
        if known is not None and rng.random() < 0.8:  # mostly events that fit
            side = "B" if known.side == "B" else "A"
            if action == "C" or rng.random() < 0.5:
                px = known.price
        tob = action == "A" and rng.random() < 0.01
        event = MboEvent(action, side, oid, px, sz, 7, pub, is_tob=tob)
        apply_both(market.get_book(7, pub), simple[pub], event)
        check_invariants(market.get_book(7, pub))
        check_agreement(market.get_book(7, pub), simple[pub], ids, prices)

        got = market.aggregated_bbo(7)
        for side_, level in (("B", got[0]), ("A", got[1])):
            tops = [lv[0] for b in simple.values() if (lv := b.levels(side_))]
            if not tops:
                assert level is None
                continue
            best = (max if side_ == "B" else min)(t[0] for t in tops)
            at_best = [t for t in tops if t[0] == best]
            assert level is not None
            assert (level.price, level.size, level.count) == (
                best,
                sum(t[1] for t in at_best),
                sum(t[2] for t in at_best),
            )
