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

## Semantics

The book follows Databento's published
[limit order book example](https://databento.com/docs/examples/order-book/limit-order-book):

- Books are keyed by `(instrument_id, publisher_id)`; each side is a
  price-sorted map of levels, and each level keeps orders in priority order.
- `T`, `F`, `N` leave the book unchanged; `R` clears it; `A`, `C`, `M` update it.
- Price changes and size increases lose queue priority; size decreases keep it.
  A modify for an unknown order is treated as an add.
- A top-of-book event replaces its whole side; with no price it empties that
  side. Top-of-book updates are not counted as orders.
- The aggregated BBO is the max bid / min ask across publishers, with size and
  order count summed only at that best price.
- Events inconsistent with the book (duplicate add, oversized cancel, side
  change on modify, missing price) raise `BookError`.

## Validation

Replaying full sessions through `mbobook` and through the engine it was
extracted from yields identical aggregated BBO and per-publisher top-10 depth
at every end-of-event boundary, and identical full order queues at periodic
deep checks:

| Session | Messages | End-of-event checks | Differences |
|---------|---------:|--------------------:|------------:|
| GLBX.MDP3 ES (front month), one full day | 14,358,739 | 12,130,755 | 0 |
| XNAS.ITCH single stock, one full day | 740,617 | 534,506 | 0 |

## Roadmap

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Vendor-neutral core + Databento adapter | done |
| 2 | Validation vs. Databento MBP-1 / MBP-10 (exact fixed-point parity) | planned |
| 3 | Rust core via PyO3, exact equivalence to the Python engine | planned |
| 4 | Descriptive microstructure analytics | planned |

## Install (development)

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` elsewhere
pip install -e ".[dev]"       # core + Databento adapter + tooling
pre-commit install
pytest
```

The core depends only on `sortedcontainers`; install `mbobook[databento]` for
the adapter.

## Data

This repository contains **no market data**. Replaying real sessions requires
your own Databento account and data.

## License

MIT; see [LICENSE](LICENSE).
