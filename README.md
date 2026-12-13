# fgh_lob

Full-depth (L3) limit order book reconstruction from Databento market-by-order
(MBO) data, validated message-for-message against the vendor's own aggregated
book feeds.

> **Status:** early development (v0.1.0.dev0). The pure-Python reference engine
> is in place; a Rust core, an exact-parity validation harness, and descriptive
> microstructure analytics are planned.

## Roadmap

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Pure-Python reference engine (`fgh_lob.reference`) | in progress |
| 2 | Validation vs. MBP-1 / MBP-10 (exact fixed-point parity, bidirectional coverage) | planned |
| 3 | Rust core (`fgh_lob_core`) via PyO3, exact equivalence to the reference | planned |
| 4 | Descriptive microstructure analytics and results | planned |

## Install (development)

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` elsewhere
pip install -e ".[dev]"
pre-commit install
pytest -m "not data"
```

## Data

This repository contains **no market data**. To replay real sessions you need
your own Databento account; set `DATABENTO_API_KEY` in your environment.
Downloads are cost-checked before purchase and cached outside the repository
(see `fgh_lob.data`).

## License

MIT; see [LICENSE](LICENSE).
