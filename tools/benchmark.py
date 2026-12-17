"""Time both engines on a Databento MBO file, from the file to the result.

    python tools/benchmark.py session.mbo.dbn.zst [--rounds 3]

Each row includes reading and decoding the file. The time is the best of the
rounds, on one thread. Run it on an otherwise idle machine.
"""

from __future__ import annotations

import argparse
import gc
import platform
import time
from collections import deque
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import databento as db

import mbobook
from mbobook import rust
from mbobook.databento import iter_events
from mbobook.databento.batch import iter_batches, iter_mbp_records
from mbobook.databento.mbp import iter_mbp


def drain(items: Iterable[Any]) -> None:
    deque(items, maxlen=0)


def python_book(store: Any) -> None:
    market = mbobook.Market()
    for event in iter_events(store):
        market.apply(event)


def rust_book(store: Any) -> None:
    market = rust.Market()
    for batch in iter_batches(store):
        market.apply(batch)


TASKS: list[tuple[str, Callable[[Any], None], Callable[[Any], None]]] = [
    ("Book", python_book, rust_book),
    (
        "MBP-1",
        lambda store: drain(iter_mbp(store, 1)),
        lambda store: drain(iter_mbp_records(store, 1)),
    ),
    (
        "MBP-10",
        lambda store: drain(iter_mbp(store, 10)),
        lambda store: drain(iter_mbp_records(store, 10)),
    ),
]


def best(task: Callable[[Any], None], path: Path, rounds: int) -> float:
    """Seconds for the fastest of ``rounds`` runs."""
    times = []
    for _ in range(rounds):
        gc.collect()
        start = time.perf_counter()
        task(db.DBNStore.from_file(path))
        times.append(time.perf_counter() - start)
    return min(times)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file", type=Path, help="Databento MBO file")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    store = db.DBNStore.from_file(args.file)
    count = sum(len(part) for part in store.to_ndarray(count=1_000_000))
    meta = store.metadata
    print(f"{meta.dataset} {', '.join(meta.symbols)} {store.start:%Y-%m-%d}")
    print(f"{count:,} messages; best of {args.rounds}")
    print(f"Python {platform.python_version()}, {platform.system()}\n")
    print("| Task | Python | Rust | Speedup |\n|---|---:|---:|---:|")
    for name, python, native in TASKS:
        slow, fast = (best(task, args.file, args.rounds) for task in (python, native))
        print(
            f"| {name} | {slow / count * 1e9:,.0f} ns ({slow:,.1f}s) "
            f"| {fast / count * 1e9:,.0f} ns ({fast:,.1f}s) | {slow / fast:,.0f}x |",
            flush=True,
        )


if __name__ == "__main__":
    main()
