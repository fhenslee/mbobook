"""Databento MBP generation and the record-by-record validator."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterable
from itertools import zip_longest
from pathlib import Path
from typing import Any

import pytest

db = pytest.importorskip("databento")
dbn = pytest.importorskip("databento_dbn")
np = pytest.importorskip("numpy")

from mbobook.databento import to_event  # noqa: E402
from mbobook.databento.batch import iter_mbp_records  # noqa: E402
from mbobook.databento.mbp import (  # noqa: E402
    iter_mbp,
    mbp_dtype,
    to_mbp_msg,
    write_mbp,
)
from mbobook.databento.validate import (  # noqa: E402
    Comparison,
    Difference,
    FlushCounts,
    ValidationReport,
    compare,
    row_fields,
    validate_mbp,
)
from mbobook.mbp import MbpBuilder  # noqa: E402

F_LAST = int(db.RecordFlags.F_LAST)
F_SNAPSHOT = int(db.RecordFlags.F_SNAPSHOT)
UNDEF = int(db.UNDEF_PRICE)
PX = 6_000_250_000_000
TICK = 250_000_000
A, C, T, F = dbn.Action.ADD, dbn.Action.CANCEL, dbn.Action.TRADE, dbn.Action.FILL
BID, ASK, NONE = dbn.Side.BID, dbn.Side.ASK, dbn.Side.NONE


def mbo(
    action: Any,
    side: Any,
    price: int,
    size: int,
    oid: int,
    seq: int,
    flags: int = F_LAST,
) -> Any:
    return db.MBOMsg(
        publisher_id=1,
        instrument_id=42,
        ts_event=1000 + seq,
        order_id=oid,
        price=price,
        size=size,
        action=action,
        side=side,
        ts_recv=2000 + seq,
        flags=flags,
        channel_id=0,
        ts_in_delta=7,
        sequence=seq,
    )


def session() -> list[Any]:
    return [
        mbo(A, BID, PX, 5, 1, 1, F_SNAPSHOT),
        mbo(A, ASK, PX + TICK, 3, 2, 2, F_SNAPSHOT | F_LAST),
        mbo(A, BID, PX, 2, 3, 3),  # top bid grows: record
        mbo(A, BID, PX - TICK, 1, 4, 4),  # deep: no record
        mbo(T, BID, PX + TICK, 1, 9, 5, 0),  # trade: record, flags 0
        mbo(F, ASK, PX + TICK, 1, 2, 5, 0),  # fill: none
        mbo(C, ASK, PX + TICK, 1, 2, 6),  # top ask shrinks: record
    ]


def write_mbo(path: Path, records: list[Any]) -> None:
    meta = dbn.Metadata(
        dataset="GLBX.MDP3",
        start=0,
        stype_in=dbn.SType.RAW_SYMBOL,
        stype_out=dbn.SType.INSTRUMENT_ID,
        schema=dbn.Schema.MBO,
        symbols=["TEST"],
        partial=[],
        not_found=[],
        mappings=[],
        end=10_000,
    )
    with open(path, "wb") as fh:
        fh.write(bytes(meta.encode()))
        for r in records:
            fh.write(bytes(r))


def test_generated_records_follow_rules_and_copy_header_fields() -> None:
    recs = list(iter_mbp(session()))
    assert [(r.action, r.side, r.sequence) for r in recs] == [
        ("A", "N", 2),
        ("A", "B", 3),
        ("T", "B", 5),
        ("C", "A", 6),
    ]
    first = recs[1]
    assert (first.ts_event, first.ts_recv, first.ts_in_delta) == (1003, 2003, 7)
    assert (first.flags, first.price, first.size, first.depth) == (F_LAST, PX, 2, 0)
    level = first.levels[0]
    assert (level.bid_px, level.bid_sz, level.bid_ct) == (PX, 7, 2)
    assert (level.ask_px, level.ask_sz, level.ask_ct) == (PX + TICK, 3, 1)
    assert int(recs[2].flags) == 0


def test_empty_side_and_missing_price_use_undef_price() -> None:
    msg = mbo(A, BID, PX, 5, 1, 1)
    update = MbpBuilder().apply(to_event(msg))
    assert update is not None
    rec = to_mbp_msg(msg, update._replace(price=None))
    assert int(rec.price) == UNDEF and int(rec.levels[0].ask_px) == UNDEF


def test_depth_10_builds_mbp10_records() -> None:
    (rec,) = list(iter_mbp([mbo(A, BID, PX, 5, 1, 1)], depth=10))
    assert isinstance(rec, dbn.MBP10Msg) and len(rec.levels) == 10
    assert int(rec.levels[1].bid_px) == UNDEF


def test_unsupported_depth_is_rejected() -> None:
    with pytest.raises(ValueError):
        list(iter_mbp([mbo(A, BID, PX, 5, 1, 1)], depth=3))


def test_write_then_validate_round_trip(tmp_path: Path) -> None:
    src, out = tmp_path / "mbo.dbn", tmp_path / "mbp1.dbn"
    write_mbo(src, session())
    assert write_mbp(src, out) == 4
    store = db.DBNStore.from_file(out)
    assert getattr(store.schema, "value", str(store.schema)) == "mbp-1"
    report = validate_mbp(src, out)
    assert report.passed and report.all.generated == report.all.reference == 4


def test_report_identifies_both_files_by_content(tmp_path: Path) -> None:
    src, out = tmp_path / "mbo.dbn", tmp_path / "mbp1.dbn"
    write_mbo(src, session())
    write_mbp(src, out)
    report = validate_mbp(src, out)
    for file, path in ((report.mbo_file, src), (report.mbp_file, out)):
        data = path.read_bytes()
        assert file is not None
        assert (file.name, file.bytes) == (path.name, len(data))
        assert file.sha256 == hashlib.sha256(data).hexdigest()
        assert file.sha256 in report.summary()


def test_end_marker_supplies_header_fields_and_change_supplies_the_rest() -> None:
    recs = list(
        iter_mbp(
            [
                mbo(A, BID, PX, 5, 1, 1),
                mbo(C, BID, PX, 2, 1, 2, 0),
                mbo(dbn.Action.NONE, NONE, UNDEF, 0, 0, 3),
            ]
        )
    )
    assert len(recs) == 2
    rec = recs[1]
    assert (rec.action, rec.side, rec.price, rec.size) == ("C", "B", PX, 2)
    assert (rec.ts_event, rec.ts_recv, rec.sequence) == (1003, 2003, 3)
    assert int(rec.flags) == F_LAST
    assert rec.levels[0].bid_sz == 3


# ---- the Rust engine's batch path -------------------------------------------


@pytest.mark.parametrize("depth", [1, 10])
def test_batch_records_are_the_same_bytes(tmp_path: Path, depth: int) -> None:
    path = tmp_path / "mbo.dbn"
    write_mbo(path, session())
    expected = b"".join(bytes(r) for r in iter_mbp(session(), depth))
    for count in (1, 3, 100):
        store = db.DBNStore.from_file(path)
        parts = list(iter_mbp_records(store, depth, count))
        assert b"".join(p.tobytes() for p in parts) == expected


@pytest.mark.parametrize(("depth", "cls"), [(1, "MBP1Msg"), (10, "MBP10Msg")])
def test_batch_layout_matches_databento(depth: int, cls: str) -> None:
    assert mbp_dtype(depth) == np.dtype(getattr(dbn, cls)._dtypes)


def test_batch_rejects_other_depths_and_sizes_that_do_not_fit(tmp_path: Path) -> None:
    path = tmp_path / "mbo.dbn"
    largest = 2**32 - 1
    write_mbo(path, [mbo(A, BID, PX, largest, oid, oid) for oid in (1, 2)])
    with pytest.raises(ValueError, match="depth"):
        next(iter_mbp_records(db.DBNStore.from_file(path), 3))
    with pytest.raises(OverflowError, match="bid size"):
        next(iter_mbp_records(db.DBNStore.from_file(path), 1))


# ---- the comparison ---------------------------------------------------------


def array(records: Iterable[Any], depth: int = 1) -> Any:
    data = b"".join(bytes(r) for r in records)
    return np.frombuffer(data, dtype=mbp_dtype(depth)).copy()


def split(records: Any, size: int) -> list[Any]:
    return [records[i : i + size] for i in range(0, len(records), size)]


def simple_compare(gen: Any, ref: Any, max_examples: int) -> Comparison:
    """A deliberately simple comparison, one record at a time."""
    result = Comparison()
    for at, (g, r) in enumerate(zip_longest(gen, ref)):
        pair = [None if x is None else row_fields(x) for x in (g, r)]
        result.generated += g is not None
        result.reference += r is not None
        if pair[0] != pair[1]:
            diff = Difference(at, *pair)
            result.differing += 1
            result.field_counts.update(diff.fields)
            if len(result.examples) < max_examples:
                result.examples.append(diff)
    return result


def simple_flush(records: Any) -> list[bool]:
    """Which records are flush records, one at a time."""
    last: dict[Any, Any] = {}
    out = []
    for r in records:
        book = (r["instrument_id"].item(), r["publisher_id"].item())
        levels = {k: v for k, v in row_fields(r).items() if k[:4] in ("bid_", "ask_")}
        snapshot = int(r["flags"]) & F_SNAPSHOT
        repeat = last.get(book) == levels
        out.append(bool(repeat and r["action"] != b"T" and not snapshot))
        last[book] = levels
    return out


def check_against_simple(gen: Any, ref: Any, max_examples: int = 5) -> ValidationReport:
    keep = [np.array([not f for f in simple_flush(x)], bool) for x in (gen, ref)]
    flush = [x[~k] for x, k in zip((gen, ref), keep, strict=True)]
    for sizes in ((1, 1), (1, 3), (3, 2), (100, 100)):
        report = compare(
            split(gen, sizes[0]), split(ref, sizes[1]), max_examples=max_examples
        )
        assert report.all == simple_compare(gen, ref, max_examples)
        assert report.others == simple_compare(gen[keep[0]], ref[keep[1]], max_examples)
        assert report.flush.generated == len(flush[0])
        assert report.flush.reference == len(flush[1])
    return report


def flush_session() -> list[Any]:
    """:func:`session`, then a trade whose event ends on a bare marker."""
    return [
        *session(),
        mbo(T, NONE, PX, 1, 0, 20, 0),
        mbo(dbn.Action.NONE, NONE, UNDEF, 0, 0, 21),
        mbo(A, BID, PX, 9, 50, 22),
    ]


@pytest.mark.parametrize("max_examples", [0, 1, 2, 20])
@pytest.mark.parametrize("case", ["same", "fields", "short", "long", "empty", "shift"])
def test_comparison_matches_a_simple_one(case: str, max_examples: int) -> None:
    gen = array(iter_mbp(flush_session()))
    ref = gen.copy()
    if case == "fields":
        ref["side"][0], ref["size"][0] = b"N", 99
        ref["sequence"][2] = 7
        ref["bid_sz_00"][3] += 1
    ref = {
        "short": ref[:2],
        "long": np.concatenate([ref, ref[:2]]),
        "empty": ref[:0],
        "shift": ref[1:],
    }.get(case, ref)
    report = check_against_simple(gen, ref, max_examples)
    assert report.passed == report.others.passed == (case == "same")


def test_flush_records_are_set_aside() -> None:
    gen = array(iter_mbp(flush_session()))
    assert simple_flush(gen) == [False] * 5 + [True, False]
    wrong = gen.copy()  # as in Databento's files: an earlier order's fields
    wrong["action"][5], wrong["price"][5], wrong["size"][5] = b"C", PX, 2
    missing = np.delete(gen, 5)
    for ref, counts in (
        (gen, FlushCounts(1, 1, 1, 1)),
        (wrong, FlushCounts(1, 1, 1, 0)),
        (missing, FlushCounts(1, 0, 0, 0)),
    ):
        report = check_against_simple(gen, ref)
        assert report.flush == counts
        assert report.others.passed
        assert report.passed == (ref is gen)


def test_setting_flush_records_aside_hides_nothing_else() -> None:
    gen = array(iter_mbp(flush_session()))
    for at in (0, 1, 2, 3, 4, 6):
        for name, value in (("action", b"M"), ("price", 1), ("ts_recv", 1)):
            ref = gen.copy()
            ref[name][at] = value
            assert not check_against_simple(gen, ref).others.passed, (at, name)
        assert not check_against_simple(gen, np.delete(gen, at)).others.passed


def test_flush_records_are_found_per_book() -> None:
    rng = np.random.default_rng(0)
    records = np.zeros(400, dtype=mbp_dtype(1))
    records["instrument_id"] = rng.integers(1, 4, 400)
    records["publisher_id"] = rng.integers(1, 3, 400)
    records["bid_px_00"] = rng.integers(0, 2, 400)
    records["ask_ct_00"] = rng.integers(0, 2, 400)
    records["action"] = rng.choice([b"T", b"N", b"C"], 400)
    records["flags"] = rng.choice([0, F_LAST, F_LAST | F_SNAPSHOT], 400)
    records["sequence"] = np.arange(400)
    report = check_against_simple(records, records)
    assert report.passed and report.flush.identical > 20


def test_both_engines_validate_files_alike(tmp_path: Path) -> None:
    src, out = tmp_path / "mbo.dbn", tmp_path / "mbp1.dbn"
    write_mbo(src, flush_session())
    write_mbp(src, out)
    reports = [validate_mbp(src, out, engine=e) for e in ("python", "rust")]
    for report in reports:
        report.seconds = 0
        assert "Without flush records" in report.summary()
    assert dataclasses.replace(reports[0], engine="rust") == reports[1]
    assert [r.engine for r in reports] == ["python", "rust"]
    assert all(r.passed and r.all.generated == 7 for r in reports)
    assert reports[0].flush == FlushCounts(1, 1, 1, 1)
    assert reports[0].mbo_file == reports[1].mbo_file
    with pytest.raises(ValueError, match="engine"):
        validate_mbp(src, out, engine="other")  # type: ignore[arg-type]
