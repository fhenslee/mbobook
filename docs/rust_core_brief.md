# Phase 3 brief: Rust core

**Status: complete, 2026-12-16.** The Rust engine matches the Python engine on real data and generates MBP-1 27 times faster. The pass rules below get registered in `validation_log.md` before any real-data run.

## Goal

Make full-day replay and MBP generation fast, with results identical to the Python engine. This is a port, not a new algorithm: no behaviour changes, no new features.

## Where the time goes today

CL 2026-11-12 (4,485,882 messages), Python 3.12, best of two runs:

| Step | ns per message |
|---|---:|
| Decode the file to numpy | 113 |
| Decode the file to Python objects | 299 |
| `to_event` only | 2,240 |
| `Market.apply` only | 1,339 |
| `MbpBuilder(1).apply` only (includes the book) | 6,117 |
| `MbpBuilder(10).apply` only (includes the book) | 23,623 |
| **MBP-1 generation, end to end** | **12,255** |
| **MBP-10 generation, end to end** | **35,611** |

The book itself is 11% of MBP-1 generation. A Rust `Book` called once per message from Python could therefore save 11% at most. **The whole loop has to run in Rust**, with data crossing between Python and Rust in batches.

## Design

```
DBN file ─► numpy chunk ─► adapter maps columns ─► Rust: book + MBP loop ─► numpy columns
            (databento)    (mbobook.databento)      (no Databento types)
```

- **Batch input.** A batch is a set of equal-length columns matching `MboEvent`: action, side, order ID, price, size, instrument ID, publisher ID and three flags. A missing price is a separate mask column, so the core never sees `UNDEF_PRICE`.
- **Batch output.** `MbpBuilder` returns columns, plus the input row that triggered each record. The adapter uses that row to copy timestamps, sequence and flags, which the core still does not carry.
- **State carries across batches.** Splitting a day into chunks of any size gives the same result.
- **Vendor boundary.** Only `mbobook.databento` knows Databento. The Rust code does not use the `dbn` crate.

**Two crates in one workspace:**

| Crate | Contents |
|---|---|
| `mbobook-core` | Book, market and MBP builder. Plain Rust, no Python dependency, tested with `cargo test` |
| `mbobook-py` | Thin PyO3 bindings, compiled to `mbobook._rust` |

**Data structures:**
- Each side is a `BTreeMap` of price to level, as in Databento's Rust example.
- Orders live in one slab, with a `HashMap` from order ID to slot.
- Each level is a linked list through the slab. Databento's example scans a `VecDeque` to find an order. The Python engine already avoids that scan, and the port should not bring it back.

**Packaging.** `maturin` replaces `hatchling`, building one `abi3` wheel per platform for Python 3.12 and later. CI adds `cargo fmt`, `clippy` and `cargo test`. Building from source will need a Rust toolchain. Wheels built on a personal machine contain local file paths, including the user name, so only wheels built in CI should ever be published.

## Behaviour to preserve

Everything in the README's Semantics section, plus these details of the current code:

- A modify to size 0 leaves a zero-size order in the book.
- A top-of-book update replaces the side's levels but leaves older order IDs in the index.
- Level counts exclude top-of-book updates.
- The closing-record rule is ported as it stands at `9c91abb`. (Replaced in both engines on 2026-12-17 by the flush rule; see `validation_log.md`.) It is isolated in one function in each engine, because Databento's answer may change it.

**Integer widths.** Python integers are unbounded. Rust uses `i64` prices, `u64` order IDs, `u32` order sizes and `u64` level totals. Values outside those ranges raise an error; nothing wraps.

## Fixed in Python first (step 0, done 2026-12-16)

Drafting this brief exposed cases where an inconsistent event could corrupt the Python book without an error. They are now fixed; see `validation_log.md`. The rules both engines now follow:

- An event is fully checked before anything changes. A rejected event raises `BookError` and leaves the book untouched.
- An order whose level was replaced by a top-of-book update is no longer in the book. Queries return `None` for it; a cancel, modify or repeated add of its ID is rejected.
- Only adds can be marked top-of-book. A cancel or modify marked top-of-book is rejected.
- In a batch, an error reports the row number, and earlier rows stay applied.

The exhaustive small-book search in `tests/test_book_search.py` must also pass against the Rust book.

## Steps

One at a time, each committed with its tests:

0. Fix the two gaps in Python, then rerun one MBP check to confirm nothing changed on real data.
1. Workspace, `maturin` build and CI, with a trivial function callable from Python. **Done 2026-12-16.**
2. `Book` and `Market` in Rust, with `cargo test` versions of the Python book tests. **Done 2026-12-16.** The exhaustive search also runs in Rust: both engines reach the same 7,300 distinct books with two orders, and the Rust book passes on all 91,016 with three.
3. Batch binding, the adapter's column mapping, and the book equivalence run. **Done 2026-12-16**; R1 (book only) and R2 pass.
4. `MbpBuilder` in Rust, and the MBP equivalence run. **Done 2026-12-16**; R1, R3 and R4 pass.
5. Benchmarks, README and validation log. **Done 2026-12-16**; the stop rule is met: 439 ns per message against a limit of 1,225.

## Pass rules

The reference is the Python engine after step 0. All files are already owned, so the cost is $0. **0 differences are allowed in every check.**

| # | Check | Data |
|---|---|---|
| R1 | Random synthetic streams, including invalid events and random batch sizes: same state, same output and same error row | 10,000 seeded streams, also a small set in CI |
| R2 | Book, at every `is_last`: aggregated BBO and top ten levels per publisher. Full order queues every 100,000 events and at the end | ES 2025-12-01, the Phase 1 XNAS day, CL and ZN 2026-11-12 |
| R3 | MBP-1 and MBP-10 output, every field of every record | CL 2026-03-11; CL, ZN and SR3 2026-11-12 |
| R4 | MBP-1 output, every field of every record | NQ 2026-10-14, the largest day |

R3 compares Rust with **Python**, not with Databento. It includes days where the Python rules are known to fail against Databento, and Rust must produce the same wrong records. Phase 3 is not evidence about the MBP rules.

**Stop rule.** If MBP-1 generation, end to end on CL 2026-11-12, is not at least **10 times faster** than 12,255 ns per message, Rust does not ship until the reason is understood. Below that, a second engine is not worth maintaining.

## Out of scope

- Reading DBN files directly in Rust
- Multithreading, live data, a matching engine, or a second vendor
- Analytics and the atlas migration, which have their own phases
- Publishing to PyPI or crates.io, or pushing to GitHub
- Pickling the Rust engine

## Decisions (2026-12-16)

1. **Python stays the default and the reference.** Rust is an explicit choice, imported from `mbobook.rust`, with no silent fallback between the two engines.
2. **numpy is an optional extra**, needed only for `mbobook.rust`.
3. **Phase 2 is merged into local `main` before this phase starts.** Its only open item is Databento's answer on closing records; a later rule change gets its own branch.
