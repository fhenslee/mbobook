"""Replay the same events through the Python and Rust books and compare them.

Used by the tests on synthetic streams, and from the command line on real data:

    python tests/engine_compare.py --random 10000
    python tests/engine_compare.py session.mbo.dbn.zst

At every ``is_last`` event both engines must agree on the top levels of the
book the event belongs to, and on the best bid and ask across publishers. At
the end of every batch they must hold the same orders in the same priority
order. If an event is rejected, both must reject it at the same row and end up
in the same state.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from collections.abc import Sequence
from itertools import islice
from pathlib import Path
from typing import Any, get_args

from mbobook.batch import EventBatch
from mbobook.book import Book, BookError
from mbobook.book import Market as PythonMarket
from mbobook.book import PriceLevel
from mbobook.event import Action, MboEvent, Side
from mbobook.rust import Levels
from mbobook.rust import Market as RustMarket

DEPTH = 10


class Mismatch(AssertionError):
    """The engines disagree."""


def _expect(rust: Any, python: Any, what: str) -> None:
    if rust != python:
        raise Mismatch(f"{what}\n  rust   {rust}\n  python {python}")


def _records(levels: Levels) -> list[tuple[int, list[tuple[Any, ...]]]]:
    """Each record as (row, [(has, px, sz, ct) bid + ask, per depth])."""
    sides = zip(*(column.tolist() for column in levels[1:]), strict=True)
    return [
        (row, list(zip(*columns, strict=True)))
        for row, columns in zip(levels.rows.tolist(), sides, strict=True)
    ]


def _side(level: PriceLevel | None) -> tuple[Any, ...]:
    if level is None:
        return (False, 0, 0, 0)
    return (True, level.price, level.size, level.count)


def _top(book: Book) -> list[tuple[Any, ...]]:
    return [
        _side(book.get_bid_level(i)) + _side(book.get_ask_level(i))
        for i in range(DEPTH)
    ]


def _orders(book: Book) -> list[tuple[Any, ...]]:
    return [
        (ord(side), price, order.order_id, order.size, order.is_tob)
        for side, levels, prices in (
            ("B", book.bids, reversed(book.bids)),
            ("A", book.offers, iter(book.offers)),
        )
        for price in prices
        for order in levels[price].orders
    ]


class Engines:
    """Both engines at the same point in a stream."""

    def __init__(self) -> None:
        self.python = PythonMarket()
        # Two Rust markets, because one call records one kind of output.
        self.rust_levels = RustMarket()
        self.rust_bbo = RustMarket()
        self.checked = 0

    def apply(self, events: Sequence[MboEvent], batch: EventBatch) -> int | None:
        """Apply and compare. Returns the row of a rejected event, if any."""
        _expect(len(batch), len(events), "batch length")
        levels, levels_error = self._rust(self.rust_levels.apply_levels, batch, DEPTH)
        bbos, bbo_error = self._rust(self.rust_bbo.apply_bbo, batch)
        rejected: int | None = None
        done = 0
        for row, event in enumerate(events):
            try:
                self.python.apply(event)
            except BookError:
                rejected = row
                break
            if not event.is_last or levels is None or bbos is None:
                continue
            book = self.python.books[event.instrument_id][event.publisher_id]
            bid, ask = self.python.aggregated_bbo(event.instrument_id)
            _expect(levels[done], (row, _top(book)), f"levels at row {row}")
            _expect(bbos[done], (row, [_side(bid) + _side(ask)]), f"bbo at row {row}")
            done += 1
        _expect(levels_error, rejected, "rejected row")
        _expect(bbo_error, rejected, "rejected row (bbo)")
        if rejected is None:
            assert levels is not None and bbos is not None
            _expect((len(levels), len(bbos)), (done, done), "number of records")
        self.checked += done
        self.compare_orders()
        return rejected

    @staticmethod
    def _rust(method: Any, *args: Any) -> tuple[list[Any] | None, int | None]:
        try:
            return _records(method(*args)), None
        except BookError as exc:
            return None, exc.row  # type: ignore[attr-defined]

    def compare_orders(self) -> None:
        for instrument_id, books in self.python.books.items():
            for rust in (self.rust_levels, self.rust_bbo):
                _expect(rust.publishers(instrument_id), list(books), "publishers")
                for publisher_id, book in books.items():
                    orders = rust.get_orders(instrument_id, publisher_id)
                    assert orders is not None
                    got = list(zip(*(c.tolist() for c in orders), strict=True))
                    _expect(got, _orders(book), "resting orders")


def random_events(rng: random.Random, count: int) -> list[MboEvent]:
    """A stream over a few small books. Most events fit the book; some do not."""
    known: dict[tuple[int, int, int], tuple[Side, int, int]] = {}
    replaced: set[tuple[int, int, int]] = set()  # by a top-of-book update
    events = []
    for _ in range(count):
        action: Action = rng.choices(get_args(Action), (45, 22, 25, 0.3, 3, 2, 3))[0]
        side: Side = rng.choice(("A", "B"))
        order_id = rng.choice((rng.randrange(40), 2**64 - 1 - rng.randrange(3)))
        instrument, publisher = rng.choice((7, 2**32 - 1)), rng.choice((1, 2, 3))
        price: int | None = rng.randrange(-6, 7)
        size = rng.choice((rng.randrange(6), rng.randrange(6), 2**32 - 1))
        key = (instrument, publisher, order_id)
        fits = rng.random() < 0.995
        if fits and key in replaced:
            action = "T"
        if fits and action == "A" and key in known:
            action = "M"
        if fits and action == "C" and key not in known:
            action = "A"
        if fits and key in known and action in "CM":
            side, old_price, old_size = known[key]
            if action == "C" or rng.random() < 0.5:
                price = old_price
            if action == "C":
                size = rng.choice((old_size, rng.randint(0, old_size)))
        is_tob = action == "A" and rng.random() < 0.02
        odd = rng.random()
        if odd < 0.001:
            side = "N"
        elif odd < 0.003:
            price = None
        elif odd < 0.004:
            is_tob = True
        event = MboEvent(
            action,
            side,
            order_id,
            price,
            size,
            instrument,
            publisher,
            is_tob=is_tob,
            is_last=rng.random() < 0.4,
            is_snapshot=rng.random() < 0.05,
        )
        events.append(event)
        if is_tob and action == "A":
            gone = {k for k, v in known.items() if k[:2] == key[:2] and v[0] == side}
            replaced |= gone
            for k in gone:
                del known[k]
        if is_tob or price is None or side == "N":
            continue
        if action in "AM":
            known[key] = (side, price, size)
        elif action == "C" and key in known:
            left = known[key][2] - size
            if left > 0:
                known[key] = (side, price, left)
            else:
                del known[key]
    return events


def compare_random(seed: int, count: int = 400) -> tuple[int, int]:
    """One random stream in random batches: (records checked, events rejected)."""
    rng = random.Random(seed)
    events = random_events(rng, count)
    engines = Engines()
    at = rejected = 0
    while at < len(events):
        part = events[at : at + rng.choice((0, 1, 2, 7, 50, 400))]
        bad = engines.apply(part, EventBatch.from_events(part))
        if bad is None:
            at += len(part)
        else:
            at += bad + 1  # carry on after the bad event
            rejected += 1
    return engines.checked, rejected


def compare_file(path: Path, batch_size: int = 100_000) -> tuple[int, int]:
    """A Databento MBO file: (messages, records checked).

    The Python engine gets events mapped one at a time by ``to_event``, so the
    batch mapping is checked too.
    """
    import databento as db

    from mbobook.databento import iter_events
    from mbobook.databento.batch import iter_batches

    engines = Engines()
    events = iter_events(db.DBNStore.from_file(path))
    messages = 0
    for batch in iter_batches(db.DBNStore.from_file(path), batch_size):
        part = list(islice(events, len(batch)))
        bad = engines.apply(part, batch)
        if bad is not None:
            raise Mismatch(f"both engines rejected message {messages + bad}")
        messages += len(batch)
    if next(events, None) is not None:
        raise Mismatch("the batches ended before the file did")
    return messages, engines.checked


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare the two book engines.")
    parser.add_argument("files", nargs="*", type=Path, help="Databento MBO files")
    parser.add_argument("--random", type=int, default=0, metavar="STREAMS")
    args = parser.parse_args()
    start = time.perf_counter()
    if args.random:
        results = [compare_random(seed) for seed in range(args.random)]
        checked, rejected = (sum(column) for column in zip(*results, strict=True))
        print(
            f"PASS {args.random:,} random streams, {checked:,} records checked, "
            f"{rejected:,} events rejected",
            flush=True,
        )
    for path in args.files:
        messages, checked = compare_file(path)
        print(
            f"PASS {path.name} {messages:,} messages, {checked:,} records checked",
            flush=True,
        )
    print(f"{time.perf_counter() - start:,.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
