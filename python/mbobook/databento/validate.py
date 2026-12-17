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

Both files should be downloaded together. Databento reprocesses history, and
files from before and after a change can differ without either being wrong. The
report gives each file's SHA-256, so a result names the exact files it covers.

Usage::

    python -m mbobook.databento.validate MBO.dbn.zst MBP.dbn.zst
    python -m mbobook.databento.validate --engine rust MBO.dbn.zst MBP.dbn.zst

Both engines give the same report. ``rust`` is much faster and needs numpy.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, get_args

import databento as db

from mbobook.databento.mbp import iter_mbp

if TYPE_CHECKING:
    from numpy.typing import NDArray

Engine = Literal["python", "rust"]

_DEPTH = {"mbp-1": 1, "mbp-10": 10}
_SCALARS = (
    "rtype",
    "publisher_id",
    "instrument_id",
    "ts_event",
    "ts_recv",
    "ts_in_delta",
    "sequence",
    "action",
    "side",
    "price",
    "size",
    "flags",
    "depth",
)
_LEVEL = ("bid_px", "ask_px", "bid_sz", "ask_sz", "bid_ct", "ask_ct")


def record_fields(rec: Any) -> dict[str, Any]:
    """All compared fields of an MBP record, as plain Python values."""
    out: dict[str, Any] = {}
    for name in _SCALARS:
        value = getattr(rec, name)
        out[name] = getattr(value, "value", value)
        if not isinstance(out[name], str):
            out[name] = int(out[name])
    levels = rec.levels if isinstance(rec.levels, list) else [rec.levels]
    for i, level in enumerate(levels):
        for name in _LEVEL:
            out[f"{name}_{i:02d}"] = int(getattr(level, name))
    return out


def row_fields(row: Any) -> dict[str, Any]:
    """:func:`record_fields` for one row of a numpy array of MBP records."""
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
class ValidationReport:
    generated: int = 0
    reference: int = 0
    differing: int = 0
    field_counts: Counter[str] = field(default_factory=Counter)
    examples: list[Difference] = field(default_factory=list)
    seconds: float = 0.0
    mbo_file: FileId | None = None
    mbp_file: FileId | None = None
    engine: Engine = "python"

    @property
    def passed(self) -> bool:
        return self.generated == self.reference and self.differing == 0

    def summary(self) -> str:
        lines = []
        for label, file in (("MBO", self.mbo_file), ("MBP", self.mbp_file)):
            if file is not None:
                lines.append(f"{label} file  {file.name} ({file.bytes:,} bytes)")
                lines.append(f"  sha256  {file.sha256}")
        lines.append(f"Engine              {self.engine:>14}")
        lines += [
            f"Generated records   {self.generated:>14,}",
            f"Reference records   {self.reference:>14,}",
            f"Differing records   {self.differing:>14,}",
        ]
        for name, n in self.field_counts.most_common():
            lines.append(f"  {name:<18}{n:>14,}")
        lines.append(f"Elapsed             {self.seconds:>13,.1f}s")
        lines.append("PASS" if self.passed else "FAIL")
        return "\n".join(lines)


def compare_records(
    generated: Iterable[Any],
    reference: Iterable[Any],
    *,
    max_examples: int = 20,
) -> ValidationReport:
    """Compare two MBP record streams position by position."""
    t0 = time.perf_counter()
    report = ValidationReport()
    for pos, (gen, ref) in enumerate(zip_longest(generated, reference)):
        g = None if gen is None else record_fields(gen)
        r = None if ref is None else record_fields(ref)
        report.generated += g is not None
        report.reference += r is not None
        if g == r:
            continue
        diff = Difference(pos, g, r)
        report.differing += 1
        report.field_counts.update(diff.fields)
        if len(report.examples) < max_examples:
            report.examples.append(diff)
    report.seconds = time.perf_counter() - t0
    return report


def compare_arrays(
    generated: Iterable[NDArray[Any]],
    reference: Iterable[NDArray[Any]],
    *,
    max_examples: int = 20,
) -> ValidationReport:
    """:func:`compare_records` for streams of numpy arrays of MBP records.

    The two streams may be split into arrays at different places.
    """
    import numpy as np

    t0 = time.perf_counter()
    report = ValidationReport(engine="rust")
    streams = (iter(generated), iter(reference))
    parts: list[NDArray[Any] | None] = [None, None]
    while True:
        for i, stream in enumerate(streams):
            while (part := parts[i]) is None or not len(part):
                parts[i] = next(stream, None)
                if parts[i] is None:
                    break
        gen, ref = parts
        if gen is None or ref is None:
            break
        n = min(len(gen), len(ref))
        a, b = gen[:n], ref[:n]
        differs = np.zeros(n, dtype=bool)
        if a.tobytes() != b.tobytes():
            for name in a.dtype.names or ():
                if name == "length":
                    continue
                unequal = a[name] != b[name]
                if count := int(unequal.sum()):
                    report.field_counts[name] += count
                    differs |= unequal
        for at in np.flatnonzero(differs)[: max_examples - len(report.examples)]:
            g, r = row_fields(a[at]), row_fields(b[at])
            report.examples.append(Difference(report.generated + int(at), g, r))
        report.differing += int(differs.sum())
        report.generated += n
        report.reference += n
        parts = [gen[n:], ref[n:]]
    # One stream has ended. Whatever is left of the other has no partner.
    for i, stream in enumerate(streams):
        left = parts[i]
        while left is not None:
            start = report.reference if i else report.generated
            room = max_examples - len(report.examples)
            for at, row in enumerate(left[:room], start):
                fields = row_fields(row)
                pair = (None, fields) if i else (fields, None)
                report.examples.append(Difference(at, *pair))
            report.differing += len(left)
            report.field_counts["<missing record>"] += len(left)
            if i:
                report.reference += len(left)
            else:
                report.generated += len(left)
            left = next(stream, None)
    report.seconds = time.perf_counter() - t0
    return report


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

        report = compare_arrays(
            iter_mbp_records(mbo, depth),
            ref.to_ndarray(count=1_000_000),
            max_examples=max_examples,
        )
    else:
        report = compare_records(iter_mbp(mbo, depth), ref, max_examples=max_examples)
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
    for d in report.examples:
        print(f"\n@{d.position}: {d.fields}")
        print(f"  generated {d.generated}")
        print(f"  reference {d.reference}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
