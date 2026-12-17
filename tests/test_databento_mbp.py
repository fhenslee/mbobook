"""Databento MBP generation and the record-by-record validator."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

db = pytest.importorskip("databento")
dbn = pytest.importorskip("databento_dbn")
np = pytest.importorskip("numpy")

from mbobook.databento import to_event  # noqa: E402
from mbobook.databento.batch import iter_mbp_records, mbp_dtype  # noqa: E402
from mbobook.databento.mbp import iter_mbp, to_mbp_msg, write_mbp  # noqa: E402
from mbobook.databento.validate import (  # noqa: E402
    compare_arrays,
    compare_records,
    record_fields,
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
    assert report.passed and report.generated == report.reference == 4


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


def test_field_difference_is_named() -> None:
    gen = list(iter_mbp(session()))
    ref = list(iter_mbp(session()))
    fields = record_fields(ref[3])
    ref[3] = dbn.MBP1Msg(
        publisher_id=1,
        instrument_id=42,
        ts_event=fields["ts_event"],
        price=fields["price"],
        size=fields["size"],
        action=dbn.Action.CANCEL,
        side=dbn.Side.NONE,  # the only change
        depth=0,
        ts_recv=fields["ts_recv"],
        flags=fields["flags"],
        ts_in_delta=fields["ts_in_delta"],
        sequence=fields["sequence"],
        levels=ref[3].levels[0],
    )
    report = compare_records(gen, ref)
    assert not report.passed and report.differing == 1
    assert report.examples[0].position == 3 and report.examples[0].fields == ["side"]


def test_missing_record_fails() -> None:
    gen = list(iter_mbp(session()))
    report = compare_records(gen, gen[:-1])
    assert not report.passed
    assert (report.generated, report.reference, report.differing) == (4, 3, 1)
    assert report.examples[0].fields == ["<missing record>"]


def test_identical_streams_pass() -> None:
    report = compare_records(iter_mbp(session()), iter_mbp(session()))
    assert report.passed and report.differing == 0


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


def as_arrays(records: list[Any], size: int) -> list[Any]:
    data = np.frombuffer(b"".join(bytes(r) for r in records), dtype=mbp_dtype(1))
    return [data[i : i + size] for i in range(0, len(data), size)]


def changed(record: Any, **fields: Any) -> Any:
    """A copy of an MBP-1 record with some header fields replaced."""
    row = np.frombuffer(bytes(record), dtype=mbp_dtype(1)).copy()
    for name, value in fields.items():
        row[name] = value
    values = {n: row[n][0].item() for n in row.dtype.names[2:14]}
    values["action"] = dbn.Action(values["action"].decode())
    values["side"] = dbn.Side(values["side"].decode())
    return dbn.MBP1Msg(levels=record.levels[0], **values)


@pytest.mark.parametrize("max_examples", [0, 1, 2, 20])
@pytest.mark.parametrize("case", ["same", "fields", "short", "long", "empty", "shift"])
def test_array_comparison_gives_the_same_report(case: str, max_examples: int) -> None:
    gen = list(iter_mbp(session()))
    ref = {
        "same": gen,
        "fields": [
            changed(gen[0], side=b"N", size=99),
            gen[1],
            changed(gen[2], sequence=7),
            changed(gen[3], flags=1, depth=1, action=b"N"),
        ],
        "short": gen[:2],
        "long": [*gen, gen[0], gen[1]],
        "empty": [],
        "shift": gen[1:],
    }[case]
    expected = compare_records(gen, ref, max_examples=max_examples)
    for sizes in ((1, 1), (1, 3), (3, 2), (100, 100)):
        report = compare_arrays(
            as_arrays(gen, sizes[0]),
            as_arrays(ref, sizes[1]),
            max_examples=max_examples,
        )
        report.seconds, report.engine = expected.seconds, expected.engine
        assert report == expected
        assert report.passed == (case == "same")


def test_both_engines_validate_files_alike(tmp_path: Path) -> None:
    src, out = tmp_path / "mbo.dbn", tmp_path / "mbp1.dbn"
    write_mbo(src, session())
    write_mbp(src, out)
    reports = [validate_mbp(src, out, engine=e) for e in ("python", "rust")]
    assert [r.engine for r in reports] == ["python", "rust"]
    assert all(r.passed and r.generated == 4 for r in reports)
    assert reports[0].mbo_file == reports[1].mbo_file
    with pytest.raises(ValueError, match="engine"):
        validate_mbp(src, out, engine="other")  # type: ignore[arg-type]
