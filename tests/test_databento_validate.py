"""MBP-1 validator on hand-built MBO and MBP-1 records."""

from __future__ import annotations

from typing import Any

import pytest

db = pytest.importorskip("databento")
dbn = pytest.importorskip("databento_dbn")

from mbobook.databento.validate import validate_records  # noqa: E402

F_LAST = int(db.RecordFlags.F_LAST)
UNDEF = int(db.UNDEF_PRICE)
INST = 42
PX = 6_000_250_000_000
TICK = 250_000_000


def mbo(
    action: Any,
    side: Any,
    price: int,
    size: int,
    order_id: int,
    ts: int,
    seq: int,
    last: bool = True,
) -> Any:
    return db.MBOMsg(
        publisher_id=1,
        instrument_id=INST,
        ts_event=ts,
        order_id=order_id,
        price=price,
        size=size,
        action=action,
        side=side,
        ts_recv=ts,
        flags=F_LAST if last else 0,
        channel_id=0,
        ts_in_delta=0,
        sequence=seq,
    )


def mbp1(
    ts: int,
    seq: int,
    bid: tuple[int, int, int] | None,
    ask: tuple[int, int, int] | None,
    last: bool = True,
) -> Any:
    b = bid or (UNDEF, 0, 0)
    a = ask or (UNDEF, 0, 0)
    return db.MBP1Msg(
        publisher_id=1,
        instrument_id=INST,
        ts_event=ts,
        price=PX,
        size=1,
        action=dbn.Action.ADD,
        side=dbn.Side.BID,
        depth=0,
        ts_recv=ts,
        flags=F_LAST if last else 0,
        sequence=seq,
        levels=dbn.BidAskPair(
            bid_px=b[0],
            ask_px=a[0],
            bid_sz=b[1],
            ask_sz=a[1],
            bid_ct=b[2],
            ask_ct=a[2],
        ),
    )


ADD, CXL, BID, ASK = dbn.Action.ADD, dbn.Action.CANCEL, dbn.Side.BID, dbn.Side.ASK


def base_mbo() -> list[Any]:
    """Bid 5 @ PX, then ask 3 @ PX+tick, then a second bid 2 @ PX."""
    return [
        mbo(ADD, BID, PX, 5, 1, ts=10, seq=1),
        mbo(ADD, ASK, PX + TICK, 3, 2, ts=20, seq=2),
        mbo(ADD, BID, PX, 2, 3, ts=30, seq=3),
    ]


def base_mbp1() -> list[Any]:
    return [
        mbp1(10, 1, (PX, 5, 1), None),
        mbp1(20, 2, (PX, 5, 1), (PX + TICK, 3, 1)),
        mbp1(30, 3, (PX, 7, 2), (PX + TICK, 3, 1)),
    ]


def test_agreement_passes() -> None:
    r = validate_records(base_mbo(), base_mbp1())
    assert (r.f_last, r.matched, r.matched_ok, r.matched_mismatch) == (3, 3, 3, 0)
    assert r.mbp1_unmatched == 0 and r.carry_forward == 0
    assert r.passed


@pytest.mark.parametrize(
    "bad",
    [
        (PX - TICK, 7, 2),  # price
        (PX, 8, 2),  # size
        (PX, 7, 1),  # count
    ],
)
def test_each_field_mismatch_detected(bad: tuple[int, int, int]) -> None:
    ref = base_mbp1()
    ref[2] = mbp1(30, 3, bad, (PX + TICK, 3, 1))
    r = validate_records(base_mbo(), ref)
    assert r.matched_mismatch == 1 and not r.passed
    (m,) = r.examples
    assert m.check == "matched" and m.sequence == 3
    assert m.engine == (PX, 7, 2, PX + TICK, 3, 1)


def test_event_without_mbp1_row_is_carried_forward() -> None:
    # An away-level add that leaves top of book unchanged has no MBP-1 row.
    events = [*base_mbo(), mbo(ADD, BID, PX - TICK, 4, 9, ts=40, seq=4)]
    r = validate_records(events, base_mbp1())
    assert (r.carry_forward, r.carry_forward_ok, r.carry_forward_mismatch) == (1, 1, 0)
    assert r.passed


def test_carry_forward_detects_unreported_top_change() -> None:
    # Top-of-book cancel with no MBP-1 row: carry-forward catches the drift
    # but it is not part of the pass rule.
    events = [*base_mbo(), mbo(CXL, ASK, PX + TICK, 3, 2, ts=40, seq=4)]
    r = validate_records(events, base_mbp1())
    assert r.carry_forward_mismatch == 1
    assert r.examples[0].check == "carry_forward"
    assert r.passed


def test_carry_forward_before_any_reference_is_counted_not_compared() -> None:
    r = validate_records(base_mbo(), base_mbp1()[1:])
    assert r.carry_forward_no_reference == 1 and r.carry_forward_mismatch == 0


def test_unmatched_mbp1_row_fails() -> None:
    r = validate_records(base_mbo(), [*base_mbp1(), mbp1(99, 9, None, None)])
    assert r.mbp1_unmatched == 1 and not r.passed


def test_same_nanosecond_sub_events_join_on_sequence() -> None:
    # Two F_LAST sub-events at ts=40; only the second changes top of book.
    events = [
        *base_mbo(),
        mbo(ADD, BID, PX - TICK, 4, 9, ts=40, seq=4),
        mbo(ADD, ASK, PX + TICK, 1, 10, ts=40, seq=5),
    ]
    ref = [*base_mbp1(), mbp1(40, 5, (PX, 7, 2), (PX + TICK, 4, 2))]
    r = validate_records(events, ref)
    assert (r.matched, r.matched_mismatch) == (4, 0)
    assert (r.carry_forward, r.carry_forward_mismatch) == (1, 0)
    assert r.passed


def test_non_last_records_are_not_checked_and_empty_sides_agree() -> None:
    events = [
        mbo(ADD, BID, PX, 5, 1, ts=10, seq=1, last=False),
        mbo(CXL, BID, PX, 5, 1, ts=10, seq=1),
    ]
    r = validate_records(events, [mbp1(10, 1, None, None)])
    assert (r.mbo_records, r.f_last, r.matched_ok) == (2, 1, 1)
    assert r.passed


def test_mbp1_rows_without_f_last_are_ignored() -> None:
    ref = [*base_mbp1(), mbp1(99, 9, None, None, last=False)]
    r = validate_records(base_mbo(), ref)
    assert r.mbp1_rows == 3 and r.passed


def test_duplicate_mbp1_key_keeps_last_and_counts_collision() -> None:
    ref = base_mbp1()
    ref.insert(2, mbp1(30, 3, (PX, 1, 1), None))
    r = validate_records(base_mbo(), ref)
    assert r.mbp1_key_collisions == 1 and r.passed
