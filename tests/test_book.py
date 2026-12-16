"""Behavior of the reference book on synthetic MboEvent streams."""

from __future__ import annotations

import pickle

import pytest

from mbobook.book import Book, BookError, LevelPair, Market, PriceLevel
from mbobook.event import Action, MboEvent, Side

INST = 1
PUB = 1


def ev(
    action: Action,
    side: Side = "B",
    order_id: int = 0,
    price: int | None = 100,
    size: int = 0,
    *,
    publisher_id: int = PUB,
    is_tob: bool = False,
) -> MboEvent:
    return MboEvent(
        action=action,
        side=side,
        order_id=order_id,
        price=price,
        size=size,
        instrument_id=INST,
        publisher_id=publisher_id,
        is_tob=is_tob,
    )


def queue(book: Book, side: Side, price: int) -> list[tuple[int, int]]:
    """(order_id, size) in priority order at one level."""
    levels = book.bids if side == "B" else book.offers
    return [(o.order_id, o.size) for o in levels[price].orders]


def book_with(*events: MboEvent) -> Book:
    book = Book()
    for e in events:
        book.apply(e)
    return book


# ---- add / cancel ---------------------------------------------------------


def test_add_creates_level_and_order() -> None:
    book = book_with(ev("A", "B", 1, 100, 5), ev("A", "A", 2, 101, 7))
    assert book.bbo() == (PriceLevel(100, 5, 1), PriceLevel(101, 7, 1))
    assert book.bbo_px() == (100, 101)
    order = book.get_order(1)
    assert order is not None and (order.side, order.price, order.size) == ("B", 100, 5)


def test_add_appends_in_priority_order() -> None:
    book = book_with(ev("A", "B", 1, 100, 5), ev("A", "B", 2, 100, 3))
    assert queue(book, "B", 100) == [(1, 5), (2, 3)]
    assert book.get_bid_level() == PriceLevel(100, 8, 2)
    assert book.get_queue_pos(2) == 5


def test_partial_cancel_reduces_size_keeps_order() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5), ev("A", "B", 2, 100, 3), ev("C", "B", 1, 100, 2)
    )
    assert queue(book, "B", 100) == [(1, 3), (2, 3)]
    assert book.get_bid_level() == PriceLevel(100, 6, 2)


def test_full_cancel_removes_order_and_empty_level() -> None:
    book = book_with(ev("A", "B", 1, 100, 5), ev("C", "B", 1, 100, 5))
    assert book.get_order(1) is None
    assert 100 not in book.bids
    assert book.bbo() == (None, None)


def test_full_cancel_keeps_level_with_other_orders() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5), ev("A", "B", 2, 100, 3), ev("C", "B", 1, 100, 5)
    )
    assert queue(book, "B", 100) == [(2, 3)]
    assert book.get_bid_level() == PriceLevel(100, 3, 1)


def test_get_snapshot_levels_best_first() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5),
        ev("A", "B", 2, 99, 4),
        ev("A", "A", 3, 101, 7),
    )
    assert book.get_snapshot(3) == [
        LevelPair(100, 5, 1, 101, 7, 1),
        LevelPair(99, 4, 1, None, 0, 0),
        LevelPair(),
    ]


def test_price_level_str_uses_core_scale() -> None:
    assert str(PriceLevel(6_000_250_000_000, 8, 2)) == "   8 @ 6000.25 |  2 order(s)"


# ---- modify ---------------------------------------------------------------


def test_modify_price_loses_priority_and_moves_level() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5),
        ev("A", "B", 2, 101, 4),
        ev("M", "B", 1, 101, 5),
    )
    assert 100 not in book.bids
    assert queue(book, "B", 101) == [(2, 4), (1, 5)]
    assert book.get_bid_level() == PriceLevel(101, 9, 2)
    assert book.get_queue_pos(1) == 4


def test_modify_size_up_loses_priority() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5), ev("A", "B", 2, 100, 3), ev("M", "B", 1, 100, 6)
    )
    assert queue(book, "B", 100) == [(2, 3), (1, 6)]
    assert book.get_bid_level() == PriceLevel(100, 9, 2)


def test_modify_size_down_keeps_priority() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5), ev("A", "B", 2, 100, 3), ev("M", "B", 1, 100, 2)
    )
    assert queue(book, "B", 100) == [(1, 2), (2, 3)]
    assert book.get_bid_level() == PriceLevel(100, 5, 2)
    assert book.get_queue_pos(2) == 2


def test_unknown_modify_becomes_add() -> None:
    book = book_with(ev("M", "A", 9, 105, 4))
    assert book.get_ask_level() == PriceLevel(105, 4, 1)
    assert book.get_order(9) is not None


def test_cancel_after_modify_uses_new_record() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5), ev("M", "B", 1, 100, 2), ev("C", "B", 1, 100, 2)
    )
    assert book.bbo() == (None, None)
    assert book.orders_by_id == {}


# ---- clear / no-ops ---------------------------------------------------------


def test_clear_removes_everything() -> None:
    book = book_with(
        ev("A", "B", 1, 100, 5), ev("A", "A", 2, 101, 5), ev("R", "N", price=None)
    )
    assert book.bbo() == (None, None)
    assert book.orders_by_id == {}


@pytest.mark.parametrize("action", ["T", "F", "N"])
def test_trade_fill_none_are_noops(action: Action) -> None:
    book = book_with(ev("A", "B", 1, 100, 5))
    book.apply(ev(action, "B", 1, 100, 5))
    book.apply(ev(action, "N", 0, None, 0))
    assert queue(book, "B", 100) == [(1, 5)]
    assert book.get_bid_level() == PriceLevel(100, 5, 1)


# ---- top-of-book ------------------------------------------------------------


def test_tob_add_replaces_whole_side_and_is_not_counted() -> None:
    book = book_with(
        ev("A", "A", 1, 101, 5),
        ev("A", "A", 2, 102, 5),
        ev("A", "A", 0, 103, 200, is_tob=True),
    )
    assert list(book.offers.keys()) == [103]
    assert book.get_ask_level() == PriceLevel(103, 200, 0)


def test_tob_undefined_price_clears_side() -> None:
    book = book_with(
        ev("A", "B", 0, 100, 200, is_tob=True),
        ev("A", "A", 0, 101, 200, is_tob=True),
        ev("A", "B", 0, None, 0, is_tob=True),
    )
    assert book.bbo() == (None, PriceLevel(101, 200, 0))


def test_tob_placeholder_coexists_with_real_orders_at_level() -> None:
    book = book_with(
        ev("A", "B", 0, 100, 200, is_tob=True),
        ev("A", "B", 1, 100, 5),
        ev("A", "B", 2, 100, 3),
        ev("C", "B", 1, 100, 5),
    )
    assert queue(book, "B", 100) == [(0, 200), (2, 3)]
    assert book.get_bid_level() == PriceLevel(100, 203, 1)
    assert book.get_queue_pos(2) == 200


def test_level_orders_property_is_a_copy() -> None:
    book = book_with(ev("A", "B", 1, 100, 5))
    book.bids[100].orders.clear()
    assert queue(book, "B", 100) == [(1, 5)]


# ---- errors -----------------------------------------------------------------


def test_duplicate_add_raises() -> None:
    book = book_with(ev("A", "B", 1, 100, 5))
    with pytest.raises(BookError):
        book.apply(ev("A", "B", 1, 100, 5))


def test_oversized_cancel_raises() -> None:
    book = book_with(ev("A", "B", 1, 100, 5))
    with pytest.raises(BookError):
        book.apply(ev("C", "B", 1, 100, 6))


def test_missing_price_on_non_tob_raises() -> None:
    with pytest.raises(BookError):
        Book().apply(ev("A", "B", 1, None, 5))


def test_order_replaced_by_top_of_book_update_is_not_reported() -> None:
    # One book where the old level is gone, and one where it has the same price.
    for price in (101, 100):
        book = book_with(
            ev("A", "B", 1, 100, 5), ev("A", "B", 0, price, 9, is_tob=True)
        )
        assert book.get_order(1) is None
        assert book.get_queue_pos(1) is None


def test_queue_position_ignores_the_id_on_a_top_of_book_update() -> None:
    book = book_with(ev("A", "B", 1, 100, 9, is_tob=True), ev("A", "B", 1, 100, 5))
    assert book.get_queue_pos(1) == 9


LOCKED = (ev("A", "B", 1, 100, 5), ev("A", "A", 2, 100, 7))  # both sides at 100
REPLACED = (  # a top-of-book update replaced the level that held order 1
    ev("A", "B", 1, 100, 5),
    ev("A", "B", 0, 100, 9, is_tob=True),
)


def state(book: Book) -> object:
    """Everything observable: indexed orders, level totals and queues."""
    return (
        {i: (o.side, o.price, o.size) for i, o in book.orders_by_id.items()},
        [
            (px, lo.agg_size, lo.agg_count, [(o.order_id, o.size) for o in lo.orders])
            for levels in (book.bids, book.offers)
            for px, lo in levels.items()
        ],
    )


@pytest.mark.parametrize(
    ("before", "bad"),
    [
        pytest.param((), ev("C", "B", 1, 100, 5), id="cancel-unknown-order"),
        pytest.param(LOCKED, ev("C", "A", 1, 100, 2), id="partial-cancel-wrong-side"),
        pytest.param(LOCKED, ev("C", "A", 1, 100, 5), id="full-cancel-wrong-side"),
        pytest.param(LOCKED[:1], ev("C", "A", 1, 100, 5), id="cancel-side-empty"),
        pytest.param(LOCKED, ev("C", "B", 1, 101, 5), id="cancel-wrong-price"),
        pytest.param(LOCKED, ev("C", "B", 1, 100, 6), id="cancel-too-large"),
        pytest.param(LOCKED, ev("M", "A", 1, 100, 5), id="modify-wrong-side"),
        pytest.param(LOCKED, ev("A", "B", 1, 100, 5), id="duplicate-add"),
        pytest.param(REPLACED, ev("C", "B", 1, 100, 2), id="partial-cancel-replaced"),
        pytest.param(REPLACED, ev("C", "B", 1, 100, 5), id="full-cancel-replaced"),
        pytest.param(REPLACED, ev("M", "B", 1, 100, 3), id="modify-size-replaced"),
        pytest.param(REPLACED, ev("M", "B", 1, 101, 5), id="modify-price-replaced"),
    ],
)
def test_rejected_event_raises_and_leaves_the_book_unchanged(
    before: tuple[MboEvent, ...], bad: MboEvent
) -> None:
    book = book_with(*before)
    expected = state(book)
    with pytest.raises(BookError):
        book.apply(bad)
    assert state(book) == expected


# ---- market: two publishers ---------------------------------------------------


def two_publisher_market() -> Market:
    market = Market()
    for e in (
        ev("A", "B", 1, 100, 5, publisher_id=1),
        ev("A", "A", 2, 102, 4, publisher_id=1),
        ev("A", "B", 1, 100, 3, publisher_id=2),  # same id, other publisher
        ev("A", "B", 2, 99, 9, publisher_id=2),
        ev("A", "A", 3, 101, 6, publisher_id=2),
        ev("A", "A", 0, 101, 10, publisher_id=3, is_tob=True),
    ):
        market.apply(e)
    return market


def test_books_are_per_publisher() -> None:
    market = two_publisher_market()
    assert market.bbo(INST, 1) == (PriceLevel(100, 5, 1), PriceLevel(102, 4, 1))
    assert market.bbo(INST, 2) == (PriceLevel(100, 3, 1), PriceLevel(101, 6, 1))
    assert set(market.get_books_by_pub(INST)) == {1, 2, 3}


def test_aggregated_bbo_sums_only_at_best_price() -> None:
    market = two_publisher_market()
    bid, ask = market.aggregated_bbo(INST)
    # Bid 100 on pubs 1 and 2 (pub 2's 99 is not best); ask 101 on pubs 2 and 3,
    # with the top-of-book size counted but not its order.
    assert bid == PriceLevel(100, 8, 2)
    assert ask == PriceLevel(101, 16, 1)
    assert market.aggregated_bbo_px(INST) == (100, 101)


def test_snapshot_is_picklable_and_truncated() -> None:
    market = two_publisher_market()
    snap = market.snapshot(INST, depth=1)
    restored = pickle.loads(pickle.dumps(snap))
    book2 = restored.get_book(INST, 2)
    assert list(book2.bids.keys()) == [100]
    assert restored.aggregated_bbo(INST) == market.aggregated_bbo(INST)
