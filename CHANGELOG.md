# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Until version 1.0, a minor version
may change the API.

## [Unreleased]

### Documentation

- The full book is checked against Databento's daily MBO snapshots:
  `tools/snapshot_check.py`, and a held-out result in the README.
- `docs/known_vendor_issues.md` lists Databento problems that affect this
  package and how each is handled.
- `AGENTS.md` gives guidance for using and working on mbobook, for AI coding
  agents and people.

## [0.1.0] - 2026-12-17

The first release.

### Order book

- Rebuilds the full order book, every order in queue priority, from
  market-by-order events, for any number of instruments and publishers.
- A vendor-neutral core: `Book`, `Market` and `MboEvent` depend only on
  `sortedcontainers`. Databento's MBO records are converted in
  `mbobook.databento`.
- An event that does not fit the book raises `BookError` and leaves the book
  unchanged.

### Market-by-price data

- `MbpBuilder` generates MBP-1 and MBP-10 updates whenever Databento's MBP
  schemas would publish one.
- `python -m mbobook.databento.mbp` writes Databento DBN files.
- `python -m mbobook.databento.validate` compares generated records with
  Databento's own files, field by field. It reports the result with and without
  channel flush records, which Databento's historical files get wrong.

### Rust engine

- `mbobook.rust` gives the same results as the Python engine, byte for byte,
  16 to 27 times faster. It processes events in batches and needs numpy.
- Prebuilt packages for Linux, Windows and macOS (Intel and Apple silicon),
  for Python 3.12 and later.

### Known limitations

- Agreement with Databento was measured on development files only: CME futures,
  one instrument per file, no Sunday sessions. See the README.
- Parts of `mbobook/book.py` come from Databento's published example. See
  Credits in the README.

[Unreleased]: https://github.com/fhenslee/mbobook/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/fhenslee/mbobook/releases/tag/v0.1.0
