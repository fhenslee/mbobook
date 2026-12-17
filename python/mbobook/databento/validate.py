"""Check generated MBP records against a Databento MBP-1 / MBP-10 file.

The MBO file is replayed through :func:`mbobook.databento.mbp.iter_mbp`. The
generated records are compared with the reference **by position**, field by
field:

- the header fields (``rtype``, ``publisher_id``, ``instrument_id``,
  ``ts_event``);
- ``ts_recv``, ``ts_in_delta``, ``sequence``;
- ``action``, ``side``, ``price``, ``size``, ``flags``, ``depth``;
- every level's prices, sizes and counts.

There is no join and no resynchronisation: one missing or extra record shifts
everything after it, and the first difference shows where. The run passes
only if both streams have the same length and no record differs.

**Flush records.** Databento marks the end of an event that published a trade
but did not change the book with a "channel flush" record. Its historical files
fill these in wrongly, and leave some out. So the report has a second
comparison, with flush records set aside in both streams, in which every other
record must still match exactly. The first comparison decides the exit code.

Both files should be downloaded together. Databento reprocesses history, and
files from before and after a change can differ without either being wrong. The
report gives each file's SHA-256, so a result names the exact files it covers.

Usage::

    python -m mbobook.databento.validate MBO.dbn.zst MBP.dbn.zst
    python -m mbobook.databento.validate --engine rust MBO.dbn.zst MBP.dbn.zst

Both engines give the same report. ``rust`` is much faster.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
from collections import Counter, deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any, Literal, get_args

import databento as db
import numpy as np
from numpy.typing import NDArray

from mbobook.databento import _F_SNAPSHOT
from mbobook.databento.mbp import iter_mbp, mbp_dtype

Engine = Literal["python", "rust"]

_DEPTH = {"mbp-1": 1, "mbp-10": 10}
_CHUNK = 1_000_000  # records read at a time
# What identifies the same record in two files.
_IDENTITY = ("instrument_id", "publisher_id", "ts_event", "ts_recv", "sequence")


def row_fields(row: Any) -> dict[str, Any]:
    """Every compared field of one MBP record, as plain Python values."""
    names = [name for name in row.dtype.names if name != "length"]
    values = [row[name].item() for name in names]
    return {
        name: value.decode() if isinstance(value, bytes) else value
        for name, value in zip(names, values, strict=True)
    }


@dataclass(frozen=True, slots=True)
class Difference:
    """One record that differs; ``None`` stands for a missing record."""

    position: int
    generated: dict[str, Any] | None
    reference: dict[str, Any] | None

    @property
    def fields(self) -> list[str]:
        if self.generated is None or self.reference is None:
            return ["<missing record>"]
        keys = self.generated.keys() | self.reference.keys()
        return sorted(k for k in keys if self.generated.get(k) != self.reference.get(k))


@dataclass(frozen=True, slots=True)
class FileId:
    """Identifies one input file by content."""

    name: str
    bytes: int
    sha256: str

    @classmethod
    def of(cls, path: str | Path) -> FileId:
        path = Path(path)
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        return cls(path.name, path.stat().st_size, digest)


@dataclass(slots=True)
class Comparison:
    """Two record streams compared position by position."""

    generated: int = 0
    reference: int = 0
    differing: int = 0
    field_counts: Counter[str] = field(default_factory=Counter)
    examples: list[Difference] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.generated == self.reference and self.differing == 0

    def lines(self) -> list[str]:
        return [
            f"Generated records   {self.generated:>14,}",
            f"Reference records   {self.reference:>14,}",
            f"Differing records   {self.differing:>14,}",
            *(f"  {name:<18}{n:>14,}" for name, n in self.field_counts.most_common()),
            "PASS" if self.passed else "FAIL",
        ]


@dataclass(slots=True)
class FlushCounts:
    """Flush records in each stream.

    ``in_both`` counts those with the same instrument, publisher, timestamps
    and sequence. ``identical`` counts those equal in every field.
    """

    generated: int = 0
    reference: int = 0
    in_both: int = 0
    identical: int = 0


@dataclass(slots=True)
class ValidationReport:
    """The comparison of all records, and the one without flush records."""

    all: Comparison = field(default_factory=Comparison)
    others: Comparison = field(default_factory=Comparison)
    flush: FlushCounts = field(default_factory=FlushCounts)
    seconds: float = 0.0
    mbo_file: FileId | None = None
    mbp_file: FileId | None = None
    engine: Engine = "python"

    @property
    def passed(self) -> bool:
        """Whether every record matches, flush records included."""
        return self.all.passed

    def summary(self) -> str:
        lines = []
        for label, file in (("MBO", self.mbo_file), ("MBP", self.mbp_file)):
            if file is not None:
                lines.append(f"{label} file  {file.name} ({file.bytes:,} bytes)")
                lines.append(f"  sha256  {file.sha256}")
        flush = self.flush
        lines += [
            f"Engine              {self.engine:>14}",
            f"Elapsed             {self.seconds:>13,.1f}s",
            "",
            "All records",
            *self.all.lines(),
            "",
            "Without flush records",
            *self.others.lines(),
            "",
            "Flush records",
            f"Generated           {flush.generated:>14,}",
            f"Reference           {flush.reference:>14,}",
            f"In both             {flush.in_both:>14,}",
            f"Identical           {flush.identical:>14,}",
        ]
        return "\n".join(lines)


class _Comparer:
    """Fills in a :class:`Comparison` from arrays that arrive in any order.

    Stream 0 is the generated one and stream 1 the reference.
    """

    def __init__(self, result: Comparison, max_examples: int) -> None:
        self.result = result
        self.max_examples = max_examples
        self.waiting: tuple[deque[NDArray[Any]], ...] = (deque(), deque())
        self.ended = [False, False]

    def feed(self, stream: int, records: NDArray[Any]) -> None:
        if len(records):
            self.waiting[stream].append(records)
            self._advance()

    def end(self, stream: int) -> None:
        self.ended[stream] = True
        self._advance()

    def _advance(self) -> None:
        gen, ref = self.waiting
        while gen and ref:
            a, b = gen.popleft(), ref.popleft()
            n = min(len(a), len(b))
            self._compare(a[:n], b[:n])
            for queue, left in ((gen, a[n:]), (ref, b[n:])):
                if len(left):
                    queue.appendleft(left)
        for stream, queue in enumerate(self.waiting):
            if self.ended[1 - stream] and not self.waiting[1 - stream]:
                while queue:
                    self._unmatched(stream, queue.popleft())

    def _compare(self, a: NDArray[Any], b: NDArray[Any]) -> None:
        result = self.result
        if a.tobytes() != b.tobytes():
            differs = np.zeros(len(a), dtype=bool)
            for name in a.dtype.names or ():
                unequal = a[name] != b[name]
                if count := int(unequal.sum()):
                    result.field_counts[name] += count
                    differs |= unequal
            room = self.max_examples - len(result.examples)
            for at in np.flatnonzero(differs)[:room]:
                result.examples.append(
                    Difference(
                        result.generated + int(at), row_fields(a[at]), row_fields(b[at])
                    )
                )
            result.differing += int(differs.sum())
        result.generated += len(a)
        result.reference += len(b)

    def _unmatched(self, stream: int, records: NDArray[Any]) -> None:
        result = self.result
        start = result.reference if stream else result.generated
        room = self.max_examples - len(result.examples)
        for at, row in enumerate(records[:room], start):
            fields = row_fields(row)
            pair = (None, fields) if stream else (fields, None)
            result.examples.append(Difference(at, *pair))
        result.differing += len(records)
        result.field_counts["<missing record>"] += len(records)
        if stream:
            result.reference += len(records)
        else:
            result.generated += len(records)


class _FlushFinder:
    """Finds the flush records in one stream of MBP records.

    A flush record is not a trade, is not part of a snapshot, and has the same
    levels as the previous record for its instrument and publisher. Only the
    records themselves are used, so both streams are judged alike.
    """

    def __init__(self) -> None:
        self.levels: dict[int, bytes] = {}  # of the last record of each book

    def find(self, records: NDArray[Any]) -> NDArray[np.bool_]:
        if not len(records):
            return np.zeros(0, dtype=bool)
        books = records["instrument_id"].astype(np.uint64) << np.uint64(16)
        books |= records["publisher_id"]
        # Put each book's records next to each other, in their original order.
        order = np.argsort(books, kind="stable")
        books = books[order]
        dtype = records.dtype
        assert dtype.fields is not None
        start = dtype.fields["bid_px_00"][1]
        levels = np.frombuffer(records[order].tobytes(), dtype=np.uint8)
        levels = levels.reshape(len(records), dtype.itemsize)[:, start:]
        same = np.zeros(len(records), dtype=bool)
        same[1:] = (books[1:] == books[:-1]) & (levels[1:] == levels[:-1]).all(axis=1)
        firsts = np.flatnonzero(np.r_[True, books[1:] != books[:-1]])
        lasts = np.r_[firsts[1:] - 1, len(records) - 1]
        for first, last in zip(firsts, lasts, strict=True):
            book = int(books[first])
            same[first] = self.levels.get(book) == levels[first].tobytes()
            self.levels[book] = levels[last].tobytes()
        repeats = np.zeros(len(records), dtype=bool)
        repeats[order] = same
        snapshot = (records["flags"] & _F_SNAPSHOT) != 0
        repeats &= (records["action"] != b"T") & ~snapshot
        return repeats


def compare(
    generated: Iterable[NDArray[Any]],
    reference: Iterable[NDArray[Any]],
    *,
    max_examples: int = 20,
) -> ValidationReport:
    """Compare two streams of MBP records, given as arrays.

    The arrays have the layout of :func:`~mbobook.databento.mbp.mbp_dtype`. The
    two streams may be split into arrays at different places.
    """
    t0 = time.perf_counter()
    report = ValidationReport()
    everything = _Comparer(report.all, max_examples)
    others = _Comparer(report.others, max_examples)
    finders = (_FlushFinder(), _FlushFinder())
    identities: tuple[Counter[Any], Counter[Any]] = (Counter(), Counter())
    contents: tuple[Counter[bytes], Counter[bytes]] = (Counter(), Counter())
    streams = {0: iter(generated), 1: iter(reference)}
    read = [0, 0]
    while streams:
        i = min(streams, key=lambda stream: read[stream])  # keep them in step
        records = next(streams[i], None)
        if records is None:
            del streams[i]
            everything.end(i)
            others.end(i)
            continue
        read[i] += len(records)
        is_flush = finders[i].find(records)
        everything.feed(i, records)
        others.feed(i, records[~is_flush])
        flush = records[is_flush]
        identities[i].update(zip(*(flush[n].tolist() for n in _IDENTITY), strict=True))
        contents[i].update(row.tobytes() for row in flush)
    report.flush = FlushCounts(
        generated=identities[0].total(),
        reference=identities[1].total(),
        in_both=(identities[0] & identities[1]).total(),
        identical=(contents[0] & contents[1]).total(),
    )
    report.seconds = time.perf_counter() - t0
    return report


def as_arrays(records: Iterable[Any], depth: int) -> Iterator[NDArray[Any]]:
    """Databento MBP record objects, as arrays."""
    records = iter(records)
    while part := b"".join(bytes(r) for r in islice(records, 100_000)):
        yield np.frombuffer(part, dtype=mbp_dtype(depth))


def validate_mbp(
    mbo_path: str | Path,
    mbp_path: str | Path,
    *,
    max_examples: int = 20,
    engine: Engine = "python",
) -> ValidationReport:
    """Generate MBP from a local MBO file and compare with a local MBP file.

    The depth (1 or 10) is taken from the reference file's schema. ``engine``
    chooses what generates the records; nothing falls back to the other one.
    """
    if engine not in get_args(Engine):
        raise ValueError(f"unknown engine {engine!r}")
    mbo = db.DBNStore.from_file(mbo_path)
    ref = db.DBNStore.from_file(mbp_path)
    mbo_schema = getattr(mbo.schema, "value", str(mbo.schema))
    ref_schema = getattr(ref.schema, "value", str(ref.schema))
    if mbo_schema != "mbo":
        raise ValueError(f"{mbo_path}: expected schema mbo, got {mbo_schema}")
    if ref_schema not in _DEPTH:
        raise ValueError(f"{mbp_path}: expected mbp-1 or mbp-10, got {ref_schema}")
    mbo_file, mbp_file = FileId.of(mbo_path), FileId.of(mbp_path)
    depth = _DEPTH[ref_schema]
    if engine == "rust":
        from mbobook.databento.batch import iter_mbp_records

        generated = iter_mbp_records(mbo, depth)
    else:
        generated = as_arrays(iter_mbp(mbo, depth), depth)
    report = compare(generated, ref.to_ndarray(count=_CHUNK), max_examples=max_examples)
    report.engine = engine
    report.mbo_file, report.mbp_file = mbo_file, mbp_file
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check MBP generated from MBO against a Databento MBP file."
    )
    parser.add_argument("mbo", type=Path, help="MBO .dbn or .dbn.zst file")
    parser.add_argument("mbp", type=Path, help="MBP-1 or MBP-10 .dbn(.zst) file")
    parser.add_argument("--examples", type=int, default=10)
    parser.add_argument("--engine", choices=get_args(Engine), default="python")
    args = parser.parse_args(argv)
    report = validate_mbp(
        args.mbo, args.mbp, max_examples=args.examples, engine=args.engine
    )
    print(report.summary())
    for title, part in (
        ("all records", report.all),
        ("without flush records", report.others),
    ):
        for d in part.examples:
            print(f"\n{title} @{d.position}: {d.fields}")
            print(f"  generated {d.generated}")
            print(f"  reference {d.reference}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
