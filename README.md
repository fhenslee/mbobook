# mbobook

Limit order book reconstruction from market-by-order events. Includes a
Databento MBO adapter.

The core (`Book`, `Market`, `MboEvent`) is vendor-neutral: it consumes a small
event type owned by this package and stores its own order records. Vendor
conversion lives in adapters; `mbobook.databento` is the only one today.

> **Status:** early development (v0.1.0.dev0).

## Usage

```python
import databento as db

from mbobook import Market
from mbobook.databento import iter_events

market = Market()
for event in iter_events(db.DBNStore.from_file("session.mbo.dbn.zst")):
    market.apply(event)
    if event.is_last:  # book is consistent at the end of an exchange event
        best_bid, best_ask = market.aggregated_bbo(event.instrument_id)
```

### Market-by-price from market-by-order

`MbpBuilder` turns MBO events into MBP-N updates (the top N levels, published when they change). It follows emission rules inferred from Databento's MBP files and its notices (see [Validation](#validation) for how well they match); see [`mbobook/mbp.py`](python/mbobook/mbp.py).

```python
from mbobook import MbpBuilder

builder = MbpBuilder(depth=1)
for event in iter_events(db.DBNStore.from_file("session.mbo.dbn.zst")):
    update = builder.apply(event)  # MbpUpdate, or None if nothing is published
```

The Databento adapter writes ready-to-use DBN files and checks them against a reference:

```bash
python -m mbobook.databento.mbp session.mbo.dbn.zst session.mbp-1.dbn --depth 1
python -m mbobook.databento.validate session.mbo.dbn.zst databento.mbp-1.dbn.zst
```

Add `--engine rust` to the second command to get the same report much faster.

### Rust engine

`mbobook.rust` replays events in batches, many times faster. It follows the same rules as `mbobook.Market` and `mbobook.MbpBuilder`, which stay the default and the reference, and using it is always an explicit choice. It needs numpy (`mbobook[rust]`).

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

Time per message, from the file on disk to the finished result, on one thread of an Intel Core i7-8650U laptop (ES, 2025-12-01, 14.4 million messages):

| Task | Python | Rust | Speedup |
|------|-------:|-----:|--------:|
| Book | 4,286 ns | 271 ns | 16x |
| MBP-1 | 13,476 ns | 521 ns | 26x |
| MBP-10 | 41,174 ns | 1,551 ns | 27x |

Run `python tools/benchmark.py session.mbo.dbn.zst` to measure your own.

## Semantics

The book follows Databento's published
[limit order book example](https://databento.com/docs/examples/order-book/limit-order-book),
which the Python version started from (see [Credits](#credits)):

- Books are keyed by `(instrument_id, publisher_id)`; each side is a
  price-sorted map of levels, and each level keeps orders in priority order.
- `T`, `F`, `N` leave the book unchanged; `R` clears it; `A`, `C`, `M` update it.
- Price changes and size increases lose queue priority; size decreases keep it.
  A modify for an unknown order is treated as an add.
- A top-of-book event replaces its whole side; with no price it empties that
  side. Top-of-book updates are not counted as orders.
- The aggregated BBO is the max bid / min ask across publishers, with size and
  order count summed only at that best price.
- Events inconsistent with the book (duplicate add, cancel of an unknown order,
  oversized cancel, wrong side or price, missing price, top-of-book cancel or
  modify) raise `BookError` and leave the book unchanged.

## Validation

Results are recorded in [docs/validation_log.md](docs/validation_log.md), an append-only log. Each pass rule is committed before the run it judges.

**MBP replication.** Generated MBP records are compared with Databento's own files by position, in every field. On 13 file pairs, every record matches except one rare kind:

| Files | All records | Without channel flush records |
|-------|-------------|-------------------------------|
| ES, NQ: four MBP-1 pairs and one MBP-10 pair | Match | Match |
| CL, ZN, SR3: four MBP-1 pairs and four MBP-10 pairs | **Do not match** | Match |
| Total | | 80,796,297 records, 0 differences |

A *channel flush* record marks the end of an event that published a trade but did not change the book. Databento has confirmed that its historical files fill these in wrongly and leave some out ([public issue](https://issues.databento.com/roadmap/glbxmdp3-mbp-channel-flush-events-with-no-change-to-the-book-carry-incorrect-actionpricesize-in-historical-data)). `mbobook` generates what Databento says it intends, so it does not match those files exactly. The validator reports both comparisons.

Limits of this result:

- **It has not been confirmed on unseen data.** Setting flush records aside was decided after looking at these files. An earlier version of the rules failed all six held-out tests, on CL, ZN and SR3 on 2026-11-12, because of these records. Those files are now development files.
- It covers GLBX.MDP3 only, one instrument per file, and no Sunday sessions.

**Compare files downloaded together.** Databento reprocesses history. In August 2026, for example, the end-of-event flag on some GLBX events [moved](https://databento.com/blog/cme-normalization-changes-2026-07) from the last order record to a separate `N` record. An MBO file from before such a change will not reproduce an MBP file from after it, even though neither is wrong. So:

- Download the MBO and MBP files for a day at the same time.
- Note the `last_modified_date` that Databento's `metadata.get_dataset_condition` reports for the day. This project has not found that date inside the files themselves.
- Keep the SHA-256 values that the validator prints. They identify exactly which files a result covers.

**Equivalence of the two engines.** The Rust engine gives the same results as the Python engine: the same levels, resting orders and best prices on 26.6 million messages, and the same bytes for 38.5 million MBP records. Both are also checked on random streams, and on every possible small book. This says nothing about agreement with Databento, which is covered above.

**Equivalence with the original engine.** Replaying full sessions through `mbobook` and through the engine it was extracted from gives identical results at every end-of-event boundary: the same aggregated BBO and the same per-publisher top-10 depth. Periodic deep checks also found identical full order queues.

| Session | Messages | End-of-event checks | Differences |
|---------|---------:|--------------------:|------------:|
| GLBX.MDP3 ES (front month), one full day | 14,358,739 | 12,130,755 | 0 |
| XNAS.ITCH single stock, one full day | 740,617 | 534,506 | 0 |

## Roadmap

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Vendor-neutral core + Databento adapter | done |
| 2 | MBP-1 / MBP-10 generation from MBO, checked against Databento | done: matches except for channel flush records; no held-out confirmation |
| 3 | Rust core via PyO3, exact equivalence to the Python engine | done |
| 4 | Descriptive microstructure analytics | planned |

## Install (development)

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` elsewhere
pip install "maturin>=1.16,<2"
maturin develop --release --extras dev   # builds the Rust extension in place
pre-commit install
pytest
```

Building from source needs a [Rust toolchain](https://rustup.rs) (1.85 or
later). Run `maturin develop` again after changing Rust code.

Use `maturin develop` rather than `pip install -e .`. `databento` depends on
`pip-system-certs`, which can print a message during pip's build step that
makes the build fail.

`pytest` skips the largest exhaustive search; `pytest -m "not data"` runs
everything CI does, in about 90 seconds.

The core depends only on `sortedcontainers`; install `mbobook[databento]` for
the adapter.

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

MIT; see [LICENSE](LICENSE). This covers the original work in this repository.
Parts of `mbobook/book.py` come from Databento's published example (see
[Credits](#credits)), and this license grants no rights to those parts beyond
what Databento allows.
