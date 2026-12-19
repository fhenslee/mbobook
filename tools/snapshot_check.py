"""Compare the replayed book with Databento's daily MBO snapshots (K1, K2, K3).

    python tools/snapshot_check.py FILE.mbo.dbn.zst [...] [--jobs 4] [--json out.jsonl]

The rules are registered in ``docs/validation_log.md`` (2026-12-17, "the full
book against Databento's daily snapshots"). In short:

- Each UTC midnight strictly inside a file's time range is a *boundary*. Its
  snapshot is the first Clear with ``F_SNAPSHOT`` at or after that midnight,
  with the unbroken run of ``F_SNAPSHOT`` records that follows it.
- The book under test is the book after the last record before that Clear,
  replayed from the first record of the file. The reference is built from the
  snapshot's raw Add records, without ``mbobook.book``.
- K1: the same orders (ID, side, price, size), on the Python engine and, as
  part of K2, on the Rust engine. K2 also needs the Rust orders to equal the
  Python orders in content and order. K3, queue order within each level, is
  reported only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import databento as db
import numpy as np
import pandas as pd
from numpy.typing import NDArray

import mbobook
from mbobook import rust
from mbobook.databento import _F_LAST, _F_SNAPSHOT, iter_events
from mbobook.databento.batch import to_batch

NS_PER_DAY = 86_400 * 1_000_000_000

Key = tuple[int, int]  # (instrument_id, publisher_id)
Row = tuple[str, int, int, int]  # (side, price, order_id, size)
Orders = dict[Key, list[Row]]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---- the reference -----------------------------------------------------------


def boundaries(
    records: NDArray[Any], start_ns: int, end_ns: int
) -> list[tuple[int, int | None]]:
    """``(midnight, row of its snapshot Clear or None)`` for each boundary."""
    snapshot = (records["flags"] & _F_SNAPSHOT) != 0
    clears = np.flatnonzero((records["action"] == b"R") & snapshot)
    ts = records["ts_recv"][clears]
    out: list[tuple[int, int | None]] = []
    midnight = (start_ns // NS_PER_DAY + 1) * NS_PER_DAY
    while midnight < end_ns:
        after = clears[ts >= midnight]
        out.append((midnight, int(after[0]) if after.size else None))
        midnight += NS_PER_DAY
    return out


def snapshot_end(records: NDArray[Any], clear: int) -> int:
    """One past the last row of the ``F_SNAPSHOT`` run that starts at ``clear``."""
    outside = np.flatnonzero((records["flags"][clear:] & _F_SNAPSHOT) == 0)
    return clear + int(outside[0]) if outside.size else len(records)


def reference(records: NDArray[Any], clear: int) -> tuple[Orders, dict[str, int]]:
    """Orders of the snapshot's Adds, in row order, and its other actions."""
    run = records[clear + 1 : snapshot_end(records, clear)]
    others = Counter(a.decode() for a in run["action"][run["action"] != b"A"])
    adds = run[run["action"] == b"A"]
    orders: Orders = defaultdict(list)
    for r in adds:
        key = (int(r["instrument_id"]), int(r["publisher_id"]))
        orders[key].append(
            (r["side"].decode(), int(r["price"]), int(r["order_id"]), int(r["size"]))
        )
    return dict(orders), dict(others)


# ---- the books ---------------------------------------------------------------


def python_orders(market: mbobook.Market) -> Orders:
    """Every resting order: bids then asks, best price first, priority order."""
    out: Orders = {}
    for instrument_id, books in market.books.items():
        for publisher_id, book in books.items():
            rows: list[Row] = []
            for price in reversed(book.bids):
                for o in book.bids[price].queue.values():
                    rows.append(("B", price, o.order_id, o.size))
            for price in book.offers:
                for o in book.offers[price].queue.values():
                    rows.append(("A", price, o.order_id, o.size))
            out[(instrument_id, publisher_id)] = rows
    return out


def rust_orders(market: rust.Market, keys: set[Key]) -> Orders:
    out: Orders = {}
    for instrument_id, publisher_id in keys:
        orders = market.get_orders(instrument_id, publisher_id)
        if orders is None:
            continue
        out[(instrument_id, publisher_id)] = [
            (chr(s), int(p), int(i), int(z))
            for s, p, i, z in zip(
                orders.side, orders.price, orders.order_id, orders.size, strict=True
            )
        ]
    return out


# ---- comparisons ---------------------------------------------------------------


def k1(book: Orders, ref: Orders) -> dict[str, int]:
    """Orders missing from the book, extra in it, and different in it."""
    counts = Counter(missing=0, extra=0, different=0, duplicate_in_reference=0)
    for key in set(book) | set(ref):
        have = {i: (s, p, z) for s, p, i, z in book.get(key, [])}
        want: dict[int, tuple[str, int, int]] = {}
        for s, p, i, z in ref.get(key, []):
            if i in want:
                counts["duplicate_in_reference"] += 1
            want[i] = (s, p, z)
        counts["missing"] += len(want.keys() - have.keys())
        counts["extra"] += len(have.keys() - want.keys())
        counts["different"] += sum(
            have[i] != want[i] for i in want.keys() & have.keys()
        )
    return dict(counts)


def k1_clean(counts: dict[str, int]) -> bool:
    return all(v == 0 for v in counts.values())


def k3(book: Orders, ref: Orders) -> dict[str, int]:
    """Levels whose queue order differs from the snapshot's order of Adds."""

    def levels(orders: Orders) -> dict[tuple[Key, str, int], list[int]]:
        out: dict[tuple[Key, str, int], list[int]] = defaultdict(list)
        for key, rows in orders.items():
            for s, p, i, _ in rows:
                out[(key, s, p)].append(i)
        return out

    have, want = levels(book), levels(ref)
    every = set(have) | set(want)
    return {
        "levels": len(every),
        "differing": sum(have.get(k) != want.get(k) for k in every),
    }


def k2_differences(python: Orders, rust_: Orders) -> int:
    """Books whose Rust orders differ from Python's, in content or order."""
    keys = {k for k, v in python.items() if v} | {k for k, v in rust_.items() if v}
    return sum(python.get(k, []) != rust_.get(k, []) for k in keys)


# ---- one file ------------------------------------------------------------------


def check_file(path: Path) -> dict[str, Any]:
    store = db.DBNStore.from_file(path)
    records = store.to_ndarray()
    start_ns = pd.Timestamp(store.start).value
    end_ns = (
        pd.Timestamp(store.end).value
        if store.end is not None
        else int(records["ts_recv"][-1]) + 1
    )
    found = boundaries(records, start_ns, end_ns)
    clear_rows = {row for _, row in found if row is not None}
    is_clear = records["action"] == b"R"

    result: dict[str, Any] = {
        "file": path.name,
        "sha256": sha256(path),
        "records": int(len(records)),
        "start": str(dt.datetime.fromtimestamp(start_ns / 1e9, dt.UTC)),
        "end": str(dt.datetime.fromtimestamp(end_ns / 1e9, dt.UTC)),
        "other_clears": int(
            np.count_nonzero(is_clear)
            - len(clear_rows)
            - int(bool(len(records)) and bool(is_clear[0]))
        ),
    }

    # Python engine: the reference implementation, through the public adapter.
    market = mbobook.Market()
    python_at: dict[int, Orders] = {}
    python_errors: list[str] = []
    unknown_modifies = 0
    for row, event in enumerate(iter_events(store)):
        if row in clear_rows:
            python_at[row] = python_orders(market)
        if event.action == "M" and not event.is_snapshot:
            book = market.get_book(event.instrument_id, event.publisher_id)
            unknown_modifies += event.order_id not in book.orders_by_id
        try:
            market.apply(event)
        except mbobook.BookError as exc:
            python_errors.append(f"row {row}: {exc}")
    result["unknown_modifies"] = unknown_modifies
    result["python_errors"] = len(python_errors)
    result["python_error_examples"] = python_errors[:5]

    # Rust engine: applied up to each Clear, resuming after any bad row.
    rmarket = rust.Market()
    rust_at: dict[int, Orders] = {}
    rust_errors: list[str] = []
    keys: set[Key] = set()

    def rust_apply(lo: int, hi: int) -> None:
        while lo < hi:
            try:
                rmarket.apply(to_batch(records[lo:hi]))
                return
            except mbobook.BookError as exc:
                bad = lo + int(exc.row)  # type: ignore[attr-defined]
                rust_errors.append(f"row {bad}: {exc}")
                lo = bad + 1

    done = 0
    for row in sorted(clear_rows):
        rust_apply(done, row)
        seen = records[done:row]
        keys |= set(
            zip(
                seen["instrument_id"].tolist(),
                seen["publisher_id"].tolist(),
                strict=True,
            )
        )
        rust_at[row] = rust_orders(rmarket, keys)
        done = row
    rust_apply(done, len(records))
    result["rust_errors"] = len(rust_errors)
    result["rust_error_examples"] = rust_errors[:5]

    all_clears = np.flatnonzero(is_clear)
    out: list[dict[str, Any]] = []
    for midnight, row in found:
        day = dt.datetime.fromtimestamp(midnight / 1e9, dt.UTC).date()
        b: dict[str, Any] = {"boundary": str(day), "weekday": day.strftime("%a")}
        if row is None:
            b["verdict"] = "UNTESTABLE"
            out.append(b)
            continue
        ref, others = reference(records, row)
        py, rs = python_at[row], rust_at[row]
        earlier = all_clears[all_clears < row]
        b.update(
            clear_row=row,
            clear_ts_recv=str(
                dt.datetime.fromtimestamp(int(records["ts_recv"][row]) / 1e9, dt.UTC)
            ),
            snapshot_rows=snapshot_end(records, row) - row,
            other_snapshot_actions=others,
            records_since_previous_clear=(
                row - int(earlier[-1]) if earlier.size else row
            ),
            last_before_has_f_last=bool(records["flags"][row - 1] & _F_LAST),
            reference_orders=sum(len(v) for v in ref.values()),
            book_orders=sum(len(v) for v in py.values()),
            k1_python=k1(py, ref),
            k1_rust=k1(rs, ref),
            k2_books_differing=k2_differences(py, rs),
            k3=k3(py, ref),
        )
        b["k1_pass"] = k1_clean(b["k1_python"]) and not python_errors
        b["k2_pass"] = (
            k1_clean(b["k1_rust"]) and b["k2_books_differing"] == 0 and not rust_errors
        )
        b["verdict"] = "PASS" if b["k1_pass"] and b["k2_pass"] else "FAIL"
        out.append(b)
    result["boundaries"] = out
    return result


# ---- report --------------------------------------------------------------------


def verdict(results: list[dict[str, Any]], key: str) -> str:
    bs = [b for r in results for b in r["boundaries"]]
    if not bs:
        return "NOTHING TESTED (no boundaries)"
    if any(b["verdict"] != "UNTESTABLE" and not b[key] for b in bs):
        return "FAIL"
    untestable = sum(b["verdict"] == "UNTESTABLE" for b in bs)
    if untestable:
        return f"INCOMPLETE ({len(bs) - untestable} of {len(bs)} tested)"
    return "PASS"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--json", type=Path, help="write one JSON line per file")
    args = parser.parse_args(argv)

    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(check_file, args.files))

    if args.json:
        with open(args.json, "w") as f:
            for r in results:
                f.write(json.dumps(r) + "\n")

    for r in results:
        print(
            f"{r['file'][:12]}  {r['sha256'][:12]}  records={r['records']:,}  "
            f"unknown_modifies={r['unknown_modifies']}  "
            f"other_clears={r['other_clears']}  "
            f"errors py/rs={r['python_errors']}/{r['rust_errors']}"
        )
        for b in r["boundaries"]:
            if b["verdict"] == "UNTESTABLE":
                print(f"  {b['boundary']} {b['weekday']}  UNTESTABLE")
                continue
            print(
                f"  {b['boundary']} {b['weekday']}  {b['verdict']}  "
                f"orders ref/book={b['reference_orders']}/{b['book_orders']}  "
                f"K1 py={b['k1_python']} rs={b['k1_rust']}  "
                f"K2 differing={b['k2_books_differing']}  K3={b['k3']}  "
                f"since_clear={b['records_since_previous_clear']:,}  "
                f"F_LAST_before={b['last_before_has_f_last']}"
            )
    k1v, k2v = verdict(results, "k1_pass"), verdict(results, "k2_pass")
    print(f"\nK1: {k1v}\nK2: {k2v}")
    return 0 if k1v == k2v == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
