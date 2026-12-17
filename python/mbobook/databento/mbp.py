"""Generate Databento MBP-1 / MBP-10 records from Databento MBO.

The rules live in the vendor-neutral :class:`mbobook.mbp.MbpBuilder`. This
module copies the fields the core does not carry (timestamps, sequence,
flags) from the triggering MBO record, and builds ``MBP1Msg`` / ``MBP10Msg``.

Usage::

    python -m mbobook.databento.mbp MBO.dbn.zst OUT.dbn [--depth 1|10]
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, BinaryIO

import databento as db
import databento_dbn as dbn
import numpy as np

from mbobook.book import LevelPair
from mbobook.databento import to_event
from mbobook.mbp import MbpBuilder, MbpUpdate

_UNDEF_PRICE: int = int(db.UNDEF_PRICE)
_SCHEMAS = {1: dbn.Schema("mbp-1"), 10: dbn.Schema("mbp-10")}


def mbp_dtype(depth: int) -> np.dtype[Any]:
    """The layout of a Databento ``MBP1Msg`` or ``MBP10Msg``."""
    if depth not in (1, 10):
        raise ValueError(f"Databento MBP records have depth 1 or 10, not {depth}")
    fields = [
        ("length", "u1"),
        ("rtype", "u1"),
        ("publisher_id", "<u2"),
        ("instrument_id", "<u4"),
        ("ts_event", "<u8"),
        ("price", "<i8"),
        ("size", "<u4"),
        ("action", "S1"),
        ("side", "S1"),
        ("flags", "u1"),
        ("depth", "u1"),
        ("ts_recv", "<u8"),
        ("ts_in_delta", "<i4"),
        ("sequence", "<u4"),
    ]
    for i in range(depth):
        fields += [(f"{side}_px_{i:02d}", "<i8") for side in ("bid", "ask")]
        fields += [(f"{side}_sz_{i:02d}", "<u4") for side in ("bid", "ask")]
        fields += [(f"{side}_ct_{i:02d}", "<u4") for side in ("bid", "ask")]
    return np.dtype(fields)


def _pair(level: LevelPair) -> Any:
    return dbn.BidAskPair(
        bid_px=_UNDEF_PRICE if level.bid_px is None else level.bid_px,
        ask_px=_UNDEF_PRICE if level.ask_px is None else level.ask_px,
        bid_sz=level.bid_sz,
        ask_sz=level.ask_sz,
        bid_ct=level.bid_ct,
        ask_ct=level.ask_ct,
    )


def to_mbp_msg(msg: Any, update: MbpUpdate) -> Any:
    """Build the ``MBP1Msg`` (depth 1) or ``MBP10Msg`` (depth 10) for ``update``.

    ``msg`` is the MBO record that triggered it; its timestamps, sequence and
    flags are copied unchanged. When ``msg`` only marks the end of an event, the
    action, price and size in ``update`` come from an earlier record.
    """
    depth = len(update.levels)
    cls = {1: dbn.MBP1Msg, 10: dbn.MBP10Msg}.get(depth)
    if cls is None:
        raise ValueError(f"Databento MBP records have depth 1 or 10, not {depth}")
    pairs = [_pair(level) for level in update.levels]
    return cls(
        publisher_id=update.publisher_id,
        instrument_id=update.instrument_id,
        ts_event=int(msg.ts_event),
        price=_UNDEF_PRICE if update.price is None else update.price,
        size=update.size,
        action=dbn.Action(update.action),
        side=dbn.Side(update.side),
        depth=update.depth,
        ts_recv=int(msg.ts_recv),
        flags=int(msg.flags),
        ts_in_delta=int(msg.ts_in_delta),
        sequence=int(msg.sequence),
        levels=pairs[0] if depth == 1 else pairs,
    )


def iter_mbp(mbo_records: Iterable[Any], depth: int = 1) -> Iterator[Any]:
    """Yield the MBP-``depth`` records generated from ``mbo_records``."""
    builder = MbpBuilder(depth)
    for msg in mbo_records:
        update = builder.apply(to_event(msg))
        if update is not None:
            yield to_mbp_msg(msg, update)


def _mappings(mappings: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[Any]:
    """Re-shape decoded symbol mappings into what ``Metadata`` encodes."""
    return [
        SimpleNamespace(
            raw_symbol=raw,
            intervals=[SimpleNamespace(**iv) for iv in intervals],
        )
        for raw, intervals in mappings.items()
    ]


def write_mbp(
    mbo_path: str | Path,
    out_path: str | Path | BinaryIO,
    depth: int = 1,
) -> int:
    """Write an uncompressed DBN file of MBP-``depth`` generated from an MBO file.

    Metadata is copied from the MBO file with the schema replaced. Returns the
    number of records written.
    """
    if depth not in _SCHEMAS:
        raise ValueError(f"Databento MBP schemas have depth 1 or 10, not {depth}")
    store = db.DBNStore.from_file(mbo_path)
    src = store.metadata
    meta = dbn.Metadata(
        dataset=src.dataset,
        start=src.start,
        stype_in=src.stype_in,
        stype_out=src.stype_out,
        schema=_SCHEMAS[depth],
        symbols=list(src.symbols),
        partial=list(src.partial),
        not_found=list(src.not_found),
        mappings=_mappings(src.mappings),
        end=src.end,
        limit=src.limit,
        ts_out=src.ts_out,
        version=src.version,
    )
    count = 0
    sink: Any = (
        contextlib.nullcontext(out_path)
        if hasattr(out_path, "write")
        else open(out_path, "wb")  # noqa: SIM115
    )
    with sink as fh:
        fh.write(bytes(meta.encode()))
        for rec in iter_mbp(store, depth):
            fh.write(bytes(rec))
            count += 1
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate Databento MBP-1/MBP-10 DBN from an MBO DBN file."
    )
    parser.add_argument("mbo", type=Path, help="MBO .dbn or .dbn.zst file")
    parser.add_argument("out", type=Path, help="output .dbn file (uncompressed)")
    parser.add_argument("--depth", type=int, choices=(1, 10), default=1)
    args = parser.parse_args(argv)
    n = write_mbp(args.mbo, args.out, args.depth)
    print(f"wrote {n:,} MBP-{args.depth} records to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
