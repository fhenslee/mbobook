# mbobook

Limit order book reconstruction from market-by-order (MBO) events, in Python
and Rust.

- **Rebuilds the full order book** (every order, in queue priority) from MBO
  events, for any number of instruments and venues.
- **Checks the whole book against the exchange's own restatement.** At 27
  held-out midnights, after a session of live messages, both engines hold
  exactly the 53,051 orders in Databento's daily snapshot.
- **Generates market-by-price data** (MBP-1 and MBP-10) from the book, in
  Databento's record format.
- **Checks its output against Databento's own MBP files**, field by field. On
  80.8 million records from four futures products, everything matches except
  one kind of record that Databento has confirmed its files get wrong (see
  [Validation](#validation)).
- **A Rust engine** gives the same results as the Python one, byte for byte,
  16 to 27 times faster.

The core is vendor-neutral: it consumes a small event type of its own, and all
Databento conversion lives in `mbobook.databento`.

> **Status:** early development (version 0.1.0). The API may change before 1.0.

## Install

```bash
pip install "mbobook[databento,rust]"
```

That installs everything: the order book, the Databento adapter and the Rust
engine. Prebuilt packages cover Linux, Windows and macOS (Intel and Apple
silicon), for Python 3.12 and later. Plain `pip install mbobook` gives the
Python order book alone, which needs only `sortedcontainers`.

### From source

Building from source needs a [Rust toolchain](https://rustup.rs) (1.85 or
later).

```bash
git clone https://github.com/fhenslee/mbobook && cd mbobook
python -m venv .venv
source .venv/bin/activate          # on Windows: .venv\Scripts\activate
pip install "maturin>=1.16,<2"
maturin develop --release --extras dev
pytest
```

Use `maturin develop`, not `pip install -e .`: `databento` depends on
`pip-system-certs`, which can break pip's isolated build step. Run
`maturin develop` again after changing Rust code.

## Usage

### Rebuild the book

```python
import databento as db

from mbobook import Market
from mbobook.databento import iter_events

market = Market()
for event in iter_events(db.DBNStore.from_file("session.mbo.dbn.zst")):
    market.apply(event)
    if event.is_last:  # the book is consistent at the end of an exchange event
        best_bid, best_ask = market.aggregated_bbo(event.instrument_id)
```

### Generate market-by-price data

`MbpBuilder` publishes an MBP-N update whenever Databento's MBP-N would. Its
rules, and where each comes from, are documented in
[`mbobook/mbp.py`](https://github.com/fhenslee/mbobook/blob/main/python/mbobook/mbp.py).

```python
from mbobook import MbpBuilder

builder = MbpBuilder(depth=1)
for event in iter_events(db.DBNStore.from_file("session.mbo.dbn.zst")):
    update = builder.apply(event)  # MbpUpdate, or None if nothing is published
```

From the command line, write a DBN file, or compare with one of Databento's:

```bash
python -m mbobook.databento.mbp session.mbo.dbn.zst session.mbp-1.dbn --depth 1
python -m mbobook.databento.validate --engine rust session.mbo.dbn.zst databento.mbp-1.dbn.zst
```

The validator exits with 1 unless every record matches, channel flush records
included; its report also shows the result without them (see [Validation](#validation)).

### Use the Rust engine

`mbobook.rust` processes events in batches. It follows the same rules as
`mbobook.Market` and `mbobook.MbpBuilder`, which remain the default and the
reference; using it is always an explicit choice.

```python
from mbobook.databento.batch import iter_batches, iter_mbp_records
from mbobook.rust import Market

store = db.DBNStore.from_file("session.mbo.dbn.zst")

market = Market()
for batch in iter_batches(store):
    levels = market.apply_levels(batch, depth=10)  # one record per exchange event

for records in iter_mbp_records(store, depth=1):  # numpy, in Databento's layout
    ...
```

Time per message, from the file on disk to the result, on one thread of an
Intel Core i7-8650U laptop (CME E-mini S&P 500, one day, 14.4 million messages):

| Task | Python | Rust | Speedup |
|------|-------:|-----:|--------:|
| Book | 4,286 ns | 271 ns | 16x |
| MBP-1 | 13,476 ns | 521 ns | 26x |
| MBP-10 | 41,174 ns | 1,551 ns | 27x |

`python tools/benchmark.py session.mbo.dbn.zst` measures your own.

## How the book works

The book follows Databento's published
[limit order book example](https://databento.com/docs/examples/order-book/limit-order-book),
which the Python version started from (see [Credits](#credits)):

- Books are kept per instrument and publisher. Each side is a price-sorted map
  of levels, and each level keeps its orders in priority order.
- `A`, `C` and `M` change orders, `R` clears the book, and `T`, `F` and `N`
  change nothing.
- A price change or a size increase loses queue priority; a size decrease keeps
  it. A modify of an unknown order is treated as an add.
- A top-of-book update replaces its whole side, and with no price empties it.
  It is not counted as an order.
- The combined best bid and ask across publishers sums size and order count
  only at the best price.
- An event that does not fit the book raises `BookError` and changes nothing:
  a duplicate add, a cancel of an unknown order, an oversized cancel, the wrong
  side or price, a missing price, or a top-of-book cancel or modify.

## Validation

Every check is recorded in [docs/validation_log.md](https://github.com/fhenslee/mbobook/blob/main/docs/validation_log.md), an
append-only log in which each pass rule was committed before the run it judges,
failures included.

### The full book, against Databento's daily snapshots

Databento's CME MBO data starts each UTC day with a snapshot: one record for
every resting order, restated from the exchange rather than replayed. Replaying
a file through the previous day and comparing with that snapshot checks every
order at every depth, independently of mbobook.

| Files | Boundaries | Orders compared | Differences |
|-------|-----------:|----------------:|------------:|
| CL futures, 2022 to 2024, never used before (held-out) | 27 | 53,051 | 0, on both engines |

Queue order within each price level also agreed, at all 19,659 levels. That is
reported but not counted as a test, because Databento does not document that
snapshots list orders in priority order.

Limits of this result: CL futures on GLBX.MDP3 only, one instrument per file,
and the book only at 00:00 UTC. Five of the boundaries follow only a Sunday
evening session. `python tools/snapshot_check.py FILE.mbo.dbn.zst` runs the
check on your own files that span a UTC midnight.

### Market-by-price data, against Databento

The MBP records `mbobook` generates are compared with Databento's own files by
position, in every field. On 13 file pairs:

| Files | All records | Without channel flush records |
|-------|-------------|-------------------------------|
| ES, NQ: four MBP-1 pairs and one MBP-10 pair | Match | Match |
| CL, ZN, SR3: four MBP-1 pairs and four MBP-10 pairs | **Do not match** | Match |
| Total | | 80,796,297 records, 0 differences |

A *channel flush* record marks the end of an event that published a trade but
did not change the book. Databento has confirmed that its historical files fill
these in wrongly and leave some out
([public issue](https://issues.databento.com/roadmap/glbxmdp3-mbp-channel-flush-events-with-no-change-to-the-book-carry-incorrect-actionpricesize-in-historical-data)).
`mbobook` generates what Databento says it intends, so the validator reports
both comparisons.

Limits of this result:

- **It has not been confirmed on unseen data.** Flush records were set aside
  after looking at these files, and an earlier version of the rules failed all
  six held-out tests because of them.
- It covers CME data (GLBX.MDP3) only, one instrument per file, and no Sunday
  sessions.

**Compare files downloaded together.** Databento reprocesses its history. In
August 2026, for example, the end of an event
[moved](https://databento.com/blog/cme-normalization-changes-2026-07) to a
separate `N` record, so an MBO file from before that will not reproduce an MBP
file from after it. Download both files of a day together, note the
`last_modified_date` that `metadata.get_dataset_condition` reports for it, and
keep the SHA-256 values the validator prints. Known vendor problems, and how
mbobook handles each, are listed in
[docs/known_vendor_issues.md](https://github.com/fhenslee/mbobook/blob/main/docs/known_vendor_issues.md).

### Between the two engines

The Rust engine gives the same results as the Python engine: the same levels,
resting orders and best prices on 26.6 million real messages, and the same
bytes for 38.5 million MBP records. Both engines are also compared on 10,000
random streams that include invalid events, and both are checked against a
deliberately simple reference book on every book of up to three orders at two
prices. None of this says anything about agreement with Databento.

### Tests

`pytest` runs about 280 tests in about 30 seconds. `pytest -m "not data"` adds
the largest exhaustive search and runs everything CI does, in about 90
seconds. `cargo test --workspace` runs the Rust tests. CI runs on Linux and
Windows with Python 3.12 and 3.13.

## Roadmap

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Vendor-neutral core and Databento adapter | done |
| 2 | MBP-1 and MBP-10 generation, checked against Databento | done: matches except for channel flush records; no held-out confirmation |
| 3 | Rust engine, identical to the Python one | done |
| 4 | Descriptive microstructure analytics | planned |

## Contributing

[AGENTS.md](https://github.com/fhenslee/mbobook/blob/main/AGENTS.md) covers
building, testing, the rules both engines must keep, and how checks are
registered in the validation log. It is written for AI coding agents and people
alike.

## Data

This repository contains **no market data**. Replaying real sessions requires
your own Databento account and data.

## Credits

The Python order book (`mbobook/book.py`) started from Databento's
[limit order book example](https://databento.com/docs/examples/order-book/limit-order-book).
It keeps the example's overall structure, many of its names and some of its
code. The Rust book was written separately, with the same overall design.

This project is not affiliated with or endorsed by Databento.

## License

MIT; see [LICENSE](https://github.com/fhenslee/mbobook/blob/main/LICENSE). This covers the original work in this repository.
Parts of `mbobook/book.py` come from Databento's published example (see
[Credits](#credits)), and this license grants no rights to those parts beyond
what Databento allows.
