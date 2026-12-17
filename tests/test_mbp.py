"""MbpBuilder emission rules, one test per observed rule.

Every test runs against both engines.
"""

from __future__ import annotations

import pytest

from mbobook.book import LevelPair
from mbobook.event import Action, MboEvent, Side
from mbobook.mbp import MbpBuilder, MbpUpdate

PX = 100_000_000_000
TICK = 250_000_000


@pytest.fixture(autouse=True, params=["python", "rust"])
def engine(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``MbpBuilder`` in this module mean each engine in turn."""
    if request.param == "rust":
        pytest.importorskip("numpy")
        from engine_compare import RustBuilderByEvent

        monkeypatch.setitem(globals(), "MbpBuilder", RustBuilderByEvent)


def ev(
    action: Action,
    side: Side,
    price: int | None,
    size: int = 1,
    oid: int = 1,
    last: bool = True,
    snapshot: bool = False,
    publisher_id: int = 1,
) -> MboEvent:
    return MboEvent(
        action=action,
        side=side,
        order_id=oid,
        price=price,
        size=size,
        instrument_id=7,
        publisher_id=publisher_id,
        is_last=last,
        is_snapshot=snapshot,
    )


def seeded() -> MbpBuilder:
    """Bid 5 @ PX (oid 1), ask 3 @ PX+tick (oid 2); both published."""
    b = MbpBuilder()
    assert b.apply(ev("A", "B", PX, 5, oid=1)) is not None
    assert b.apply(ev("A", "A", PX + TICK, 3, oid=2)) is not None
    return b


def test_first_end_of_event_uses_event_side() -> None:
    u = MbpBuilder().apply(ev("A", "B", PX, 5))
    assert u is not None
    assert (u.action, u.side, u.price, u.size, u.depth) == ("A", "B", PX, 5, 0)
    assert u.levels == (LevelPair(bid_px=PX, bid_sz=5, bid_ct=1),)


def test_snapshot_publishes_once_at_its_last_event_with_side_n() -> None:
    b = MbpBuilder()
    assert b.apply(ev("R", "N", None, 0, oid=0, last=False, snapshot=True)) is None
    assert b.apply(ev("A", "B", PX, 5, oid=1, last=False, snapshot=True)) is None
    u = b.apply(ev("A", "A", PX + TICK, 3, oid=2, snapshot=True))
    assert u is not None and (u.action, u.side) == ("A", "N")
    assert u.levels == (LevelPair(PX, 5, 1, PX + TICK, 3, 1),)
    # The snapshot state is the reference: an unchanged top publishes nothing.
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3)) is None


def test_trade_always_publishes_with_current_levels_mid_event() -> None:
    b = seeded()
    u = b.apply(ev("T", "A", PX, 2, oid=9, last=False))
    assert u is not None and (u.action, u.side, u.price, u.size) == ("T", "A", PX, 2)
    assert u.levels == (LevelPair(PX, 5, 1, PX + TICK, 3, 1),)


def test_fill_and_bare_none_never_publish() -> None:
    b = seeded()
    assert b.apply(ev("F", "B", PX, 2, oid=1, last=False)) is None
    assert b.apply(ev("N", "N", None, 0, oid=0)) is None


def test_book_change_publishes_only_at_end_of_event() -> None:
    b = seeded()
    assert b.apply(ev("A", "B", PX, 2, oid=3, last=False)) is None
    u = b.apply(ev("A", "B", PX, 1, oid=4))
    assert u is not None and u.levels == (LevelPair(PX, 8, 3, PX + TICK, 3, 1),)


def test_unchanged_top_publishes_nothing() -> None:
    assert seeded().apply(ev("A", "B", PX - TICK, 4, oid=3)) is None


def test_side_is_the_side_whose_top_changed_not_the_events_side() -> None:
    b = seeded()
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    # The event ends on a deep ask cancel, but only the bid top changed.
    assert b.apply(ev("A", "A", PX + 4 * TICK, 1, oid=5, last=False)) is None
    u = b.apply(ev("C", "A", PX + 4 * TICK, 1, oid=5))
    assert u is not None and (u.action, u.side, u.price) == ("C", "B", PX + 4 * TICK)


def test_both_sides_changed_gives_side_n() -> None:
    b = seeded()
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    u = b.apply(ev("C", "A", PX + TICK, 1, oid=2))
    assert u is not None and u.side == "N"
    assert u.levels == (LevelPair(PX, 4, 1, PX + TICK, 2, 1),)


def test_reference_advances_at_every_end_of_event_even_without_a_record() -> None:
    # A change ending on a fill-flagged end of event publishes nothing, and
    # the next end of event compares against that later state.
    b = seeded()
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    assert b.apply(ev("F", "B", PX, 1, oid=1)) is None
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3)) is None


def test_trade_at_end_of_event_advances_reference() -> None:
    b = seeded()
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    assert b.apply(ev("T", "A", PX, 1, oid=9)) is not None
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3)) is None


def test_publishers_are_tracked_separately() -> None:
    b = seeded()
    u = b.apply(ev("A", "B", PX, 1, oid=1, publisher_id=2))
    assert u is not None and u.publisher_id == 2
    assert u.levels == (LevelPair(bid_px=PX, bid_sz=1, bid_ct=1),)


def test_depth_reports_shallowest_changed_level() -> None:
    b = MbpBuilder(depth=2)
    assert b.apply(ev("A", "B", PX, 5, oid=1)) is not None
    u = b.apply(ev("A", "B", PX - TICK, 2, oid=2))
    assert u is not None and (u.side, u.depth) == ("B", 1)
    assert len(u.levels) == 2 and u.levels[1] == LevelPair(
        bid_px=PX - TICK, bid_sz=2, bid_ct=1
    )
    # At depth 2 a third-level change is invisible.
    assert b.apply(ev("A", "B", PX - 2 * TICK, 1, oid=3)) is None


def test_depth_must_be_positive() -> None:
    with pytest.raises(ValueError):
        MbpBuilder(depth=0)


def test_end_marker_publishes_with_the_last_book_changes_fields() -> None:
    b = seeded()
    assert b.apply(ev("C", "B", PX, 2, oid=1, last=False)) is None
    assert b.apply(ev("M", "A", PX + TICK, 1, oid=2, last=False)) is None
    u = b.apply(ev("N", "N", None, 0, oid=0))
    assert u is not None
    assert (u.action, u.side, u.price, u.size) == ("M", "N", PX + TICK, 1)
    assert u.levels == (LevelPair(PX, 3, 1, PX + TICK, 1, 1),)


def test_end_marker_side_is_the_side_that_changed() -> None:
    b = seeded()
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    assert b.apply(ev("A", "A", PX + 4 * TICK, 1, oid=5, last=False)) is None
    u = b.apply(ev("N", "N", None, 0, oid=0))
    assert u is not None and (u.action, u.side, u.price) == ("A", "B", PX + 4 * TICK)


def test_end_marker_with_unchanged_top_publishes_nothing() -> None:
    b = seeded()
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3, last=False)) is None
    assert b.apply(ev("N", "N", None, 0, oid=0)) is None


def test_end_marker_does_not_reuse_an_earlier_events_change() -> None:
    b = seeded()
    assert b.apply(ev("A", "B", PX, 1, oid=3, last=False)) is None
    assert b.apply(ev("N", "N", None, 0, oid=0)) is not None
    assert b.apply(ev("N", "N", None, 0, oid=0)) is None
    # The marker's state is the reference for the next event.
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=4)) is None


def test_trade_resets_the_reference_state() -> None:
    b = seeded()
    # The bid change is already visible in the trade record, so only the ask
    # change counts at the end of the event.
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    assert b.apply(ev("T", "A", PX, 1, oid=9, last=False)) is not None
    u = b.apply(ev("C", "A", PX + TICK, 1, oid=2))
    assert u is not None and u.side == "A"


def is_flush(u: object) -> bool:
    return isinstance(u, MbpUpdate) and (
        (u.action, u.side, u.price, u.size, u.depth) == ("N", "N", None, 0, 0)
    )


MARKER = ev("N", "N", None, 0, oid=0)


def test_flush_record_carries_the_markers_fields_not_an_earlier_orders() -> None:
    b = seeded()
    assert b.apply(ev("C", "B", PX, 2, oid=1, last=False)) is None
    assert b.apply(MARKER) is not None
    assert b.apply(ev("T", "N", PX, 1, oid=0, last=False)) is not None
    u = b.apply(MARKER)
    assert is_flush(u) and u is not None
    assert u.levels == (LevelPair(PX, 3, 1, PX + TICK, 3, 1),)


def test_flush_record_before_anything_is_held() -> None:
    b = seeded()
    assert b.apply(ev("T", "N", PX, 1, oid=0, last=False)) is not None
    assert is_flush(b.apply(MARKER))


@pytest.mark.parametrize("depth", [1, 2])
def test_flush_record_when_order_changes_leave_the_levels_unchanged(depth: int) -> None:
    b = MbpBuilder(depth)
    b.apply(ev("A", "B", PX, 5, oid=1))
    b.apply(ev("A", "B", PX - TICK, 5, oid=2))
    # The trade fills an order that is then refreshed to the same size.
    assert b.apply(ev("T", "N", PX, 5, oid=0, last=False)) is not None
    assert b.apply(ev("F", "B", PX, 5, oid=1, last=False)) is None
    assert b.apply(ev("M", "B", PX, 5, oid=1, last=False)) is None
    assert is_flush(b.apply(MARKER))


def test_flush_record_when_only_levels_below_the_output_depth_changed() -> None:
    b = seeded()
    assert b.apply(ev("T", "N", PX, 1, oid=0, last=False)) is not None
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3, last=False)) is None
    assert is_flush(b.apply(MARKER))


def test_no_flush_record_when_the_levels_changed() -> None:
    b = seeded()
    assert b.apply(ev("T", "A", PX, 1, oid=9, last=False)) is not None
    assert b.apply(ev("F", "B", PX, 1, oid=1, last=False)) is None
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    u = b.apply(MARKER)
    assert u is not None and (u.action, u.side, u.price) == ("C", "B", PX)


def test_no_flush_record_without_a_marker_or_a_trade() -> None:
    b = seeded()
    assert b.apply(ev("T", "N", PX, 1, oid=0, last=False)) is not None
    assert b.apply(ev("M", "B", PX, 5, oid=1)) is None  # ends its own event
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3, last=False)) is None
    assert b.apply(MARKER) is None  # no trade in this event


def test_one_flush_record_per_event_and_publisher() -> None:
    b = seeded()
    assert b.apply(ev("T", "N", PX, 1, oid=0, last=False)) is not None
    other = ev("N", "N", None, 0, oid=0, publisher_id=2)
    assert b.apply(other) is None
    assert is_flush(b.apply(MARKER))
    assert b.apply(MARKER) is None


def test_side_comes_from_the_shallowest_changed_level_only() -> None:
    b = MbpBuilder(depth=2)
    b.apply(ev("A", "B", PX, 5, oid=1))
    b.apply(ev("A", "A", PX + TICK, 3, oid=2))
    b.apply(ev("A", "A", PX + 2 * TICK, 3, oid=3))
    # Bid changes at level 0 and ask at level 1: the deeper change is ignored.
    assert b.apply(ev("C", "B", PX, 1, oid=1, last=False)) is None
    u = b.apply(ev("C", "A", PX + 2 * TICK, 1, oid=3))
    assert u is not None and (u.side, u.depth) == ("B", 0)
    assert u.levels[1].ask_sz == 2


def test_side_is_n_when_both_sides_change_at_a_deeper_shallowest_level() -> None:
    b = MbpBuilder(depth=2)
    b.apply(ev("A", "B", PX, 5, oid=1))
    b.apply(ev("A", "A", PX + TICK, 3, oid=2))
    assert b.apply(ev("A", "B", PX - TICK, 1, oid=3, last=False)) is None
    u = b.apply(ev("A", "A", PX + 2 * TICK, 1, oid=4))
    assert u is not None and (u.side, u.depth) == ("N", 1)
