"""Validate a reconstructed book against Databento's published MBP-1.

Replays MBO records through :class:`mbobook.Market`. At every MBO record
flagged ``F_LAST`` (end of an exchange event), compares the aggregated best
bid/ask (price, size, order count) with Databento's MBP-1 for the same
instrument.

Join key: ``(instrument_id, ts_event, sequence)``. Several F_LAST sub-events
can share a nanosecond, and only the one that changed top of book has an MBP-1
row, so joining on ``ts_event`` alone would compare intermediate states
against the final one.

Three checks:

1. **matched**: F_LASTs with an MBP-1 row at the same key are compared with
   that row.
2. **carry-forward**: F_LASTs with no MBP-1 row should not have changed top
   of book, so they are compared with the last matched MBP-1 state for the
   instrument.
3. **reverse coverage**: MBP-1 F_LAST rows that no MBO F_LAST matched.

Prices are compared exactly as integers in 1e-9 units, with no tolerance.
Local files only; this module never downloads data.

Usage::

    python -m mbobook.databento.validate MBO.dbn.zst MBP1.dbn.zst
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import databento as db

from mbobook.book import Market, PriceLevel
from mbobook.databento import to_event

_F_LAST: int = int(db.RecordFlags.F_LAST)
_UNDEF_PRICE: int = int(db.UNDEF_PRICE)

# (bid_px, bid_sz, bid_ct, ask_px, ask_sz, ask_ct); an empty side is (None, 0, 0).
Top = tuple[int | None, int, int, int | None, int, int]
Key = tuple[int, int, int]  # (instrument_id, ts_event, sequence)
_EMPTY: Top = (None, 0, 0, None, 0, 0)


@dataclass(frozen=True, slots=True)
class Mismatch:
    """One disagreement between the reconstructed book and MBP-1."""

    check: Literal["matched", "carry_forward"]
    mbo_index: int  # position of the MBO record in the replay
    instrument_id: int
    ts_event: int
    sequence: int
    engine: Top
    reference: Top


@dataclass(slots=True)
class ValidationReport:
    """Counts from one validation run. ``passed`` applies the registered rule."""

    mbo_records: int = 0
    f_last: int = 0
    matched: int = 0
    matched_ok: int = 0
    matched_mismatch: int = 0
    carry_forward: int = 0
    carry_forward_ok: int = 0
    carry_forward_mismatch: int = 0
    carry_forward_no_reference: int = 0  # no MBP-1 state seen yet for instrument
    mbp1_rows: int = 0  # MBP-1 records with F_LAST
    mbp1_keys: int = 0  # distinct join keys among them
    mbp1_key_collisions: int = 0  # rows overwritten by a later row at same key
    mbp1_unmatched: int = 0  # keys never matched by an MBO F_LAST
    seconds: float = 0.0
    examples: list[Mismatch] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Registered pass rule: no matched mismatches, every MBP-1 key matched."""
        return self.matched_mismatch == 0 and self.mbp1_unmatched == 0

    def summary(self) -> str:
        lines = [
            f"MBO records             {self.mbo_records:>14,}",
            f"F_LAST events           {self.f_last:>14,}",
            f"  matched to MBP-1      {self.matched:>14,}",
            f"    ok                  {self.matched_ok:>14,}",
            f"    mismatch            {self.matched_mismatch:>14,}",
            f"  carry-forward         {self.carry_forward:>14,}",
            f"    ok                  {self.carry_forward_ok:>14,}",
            f"    mismatch            {self.carry_forward_mismatch:>14,}",
            f"    no reference yet    {self.carry_forward_no_reference:>14,}",
            f"MBP-1 F_LAST rows       {self.mbp1_rows:>14,}",
            f"  distinct keys         {self.mbp1_keys:>14,}",
            f"  key collisions        {self.mbp1_key_collisions:>14,}",
            f"  unmatched keys        {self.mbp1_unmatched:>14,}",
            f"Elapsed                 {self.seconds:>13,.1f}s",
            "PASS" if self.passed else "FAIL",
        ]
        return "\n".join(lines)


def _mbp1_top(rec: Any) -> Top:
    level = rec.levels[0]
    bid_px = int(level.bid_px)
    ask_px = int(level.ask_px)
    return (
        None if bid_px == _UNDEF_PRICE else bid_px,
        int(level.bid_sz),
        int(level.bid_ct),
        None if ask_px == _UNDEF_PRICE else ask_px,
        int(level.ask_sz),
        int(level.ask_ct),
    )


def _engine_top(bid: PriceLevel | None, ask: PriceLevel | None) -> Top:
    return (
        None if bid is None else bid.price,
        0 if bid is None else bid.size,
        0 if bid is None else bid.count,
        None if ask is None else ask.price,
        0 if ask is None else ask.size,
        0 if ask is None else ask.count,
    )


def index_mbp1(records: Iterable[Any], report: ValidationReport) -> dict[Key, Top]:
    """Index MBP-1 F_LAST rows by join key; the last row at a key wins."""
    index: dict[Key, Top] = {}
    for rec in records:
        if not int(rec.flags) & _F_LAST:
            continue
        report.mbp1_rows += 1
        key = (int(rec.instrument_id), int(rec.ts_event), int(rec.sequence))
        if key in index:
            report.mbp1_key_collisions += 1
        index[key] = _mbp1_top(rec)
    report.mbp1_keys = len(index)
    return index


def validate_records(
    mbo_records: Iterable[Any],
    mbp1_records: Iterable[Any],
    *,
    max_examples: int = 100,
) -> ValidationReport:
    """Validate MBO records against MBP-1 records (both ``databento`` messages)."""
    t0 = time.perf_counter()
    report = ValidationReport()
    index = index_mbp1(mbp1_records, report)
    matched_keys: set[Key] = set()
    last_ref: dict[int, Top] = {}
    market = Market()

    for i, msg in enumerate(mbo_records):
        report.mbo_records += 1
        event = to_event(msg)
        market.apply(event)
        if not event.is_last:
            continue
        report.f_last += 1
        inst = event.instrument_id
        key = (inst, int(msg.ts_event), int(msg.sequence))
        engine = _engine_top(*market.aggregated_bbo(inst))
        ref = index.get(key)
        check: Literal["matched", "carry_forward"]
        if ref is not None:
            check = "matched"
            report.matched += 1
            matched_keys.add(key)
            last_ref[inst] = ref
            ok = engine == ref
            if ok:
                report.matched_ok += 1
            else:
                report.matched_mismatch += 1
        else:
            check = "carry_forward"
            report.carry_forward += 1
            ref = last_ref.get(inst)
            if ref is None:
                report.carry_forward_no_reference += 1
                continue
            ok = engine == ref
            if ok:
                report.carry_forward_ok += 1
            else:
                report.carry_forward_mismatch += 1
        if not ok and len(report.examples) < max_examples:
            report.examples.append(
                Mismatch(check, i, inst, key[1], key[2], engine, ref)
            )

    report.mbp1_unmatched = len(index.keys() - matched_keys)
    report.seconds = time.perf_counter() - t0
    return report


def validate_mbp1(
    mbo_path: str | Path,
    mbp1_path: str | Path,
    *,
    max_examples: int = 100,
) -> ValidationReport:
    """Validate a local MBO DBN file against a local MBP-1 DBN file."""
    mbo = db.DBNStore.from_file(mbo_path)
    mbp1 = db.DBNStore.from_file(mbp1_path)
    for store, schema in ((mbo, "mbo"), (mbp1, "mbp-1")):
        actual = getattr(store.schema, "value", str(store.schema))
        if actual != schema:
            raise ValueError(f"{store}: expected schema {schema}, got {actual}")
    return validate_records(mbo, mbp1, max_examples=max_examples)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a reconstructed book against Databento MBP-1."
    )
    parser.add_argument("mbo", type=Path, help="MBO .dbn or .dbn.zst file")
    parser.add_argument("mbp1", type=Path, help="MBP-1 .dbn or .dbn.zst file")
    parser.add_argument("--examples", type=int, default=10)
    args = parser.parse_args(argv)
    report = validate_mbp1(args.mbo, args.mbp1, max_examples=args.examples)
    print(report.summary())
    for m in report.examples:
        print(m)
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
