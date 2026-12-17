# Commit IDs before and after 2026-12-17

On 2026-12-17, before the repository was first published, every commit was rewritten to change the author's email address to a GitHub no-reply address. Nothing else changed: the files, dates and messages of every commit are the same. Each commit's ID changed as a result.

The validation log and commit messages written before that date use the old IDs. This table gives the new ID for each one, oldest first.

| Old ID | New ID | Commit |
|---|---|---|
| `35805aa` | `1658d89` | Scaffold fgh_lob: packaging, MIT license, hooks, CI |
| `c39050a` | `790b16a` | Normalize line endings to LF for a cross-platform repo |
| `a9b3913` | `59c6868` | Port atlas L3 book engine verbatim as the refactor baseline |
| `9d6f85b` | `f38048d` | Book consumes a package-owned MboEvent; Databento mapped in an adapter |
| `3149e43` | `8934de4` | Remove databento from the core; make it an optional adapter extra |
| `664f772` | `c07e11f` | Rename fgh_lob to mbobook (package, metadata, tests, docs) |
| `23ac29b` | `a5950e6` | Level queues become insertion-ordered dicts: O(1) cancel/modify; 0 diffs vs atlas, 1.08x on ES |
| `0581c43` | `443ac83` | Merge refactor/mbobook: vendor-neutral core + Databento adapter, O(1) level queues; 0 diffs vs atlas on ES and XNAS |
| `cb8cc29` | `fdb8dea` | Set copyright holder and package author to Forrest G. Henslee |
| `6e04375` | `fd7cbbd` | Make mbobook.databento a package to host the MBP-1 validator |
| `55e7c49` | `4352702` | Add MBP-1 validator with pre-registered pass rule (before any real-data run) |
| `399fbd9` | `b3db849` | Record BBO-check FAIL (13/8.87M, join artifact) and register exact MBP-1 replication |
| `7f9ea46` | `b407ad6` | MBP-N generation from MBO: MBP-1 record-exact vs Databento on ES dev day (PASS) |
| `5ee481c` | `5b95835` | Register held-out MBP-1 (ES, NQ) and MBP-10 confirmation tests, $7.00 cap |
| `2855ba8` | `0a501dc` | Held-out MBP-1: H1 ES and H2 NQ FAIL on header fields only |
| `2aeae39` | `dfbe9a7` | Diagnose H1/H2 header differences: likely file-vintage mismatch; predict D10 |
| `546552c` | `d69dbfa` | Register H1/H2 rerun with same-vintage MBO (V1 ES, V2 NQ), $3.25 cap |
| `5b361d5` | `d230579` | V1/V2 FAIL: fresh MBO ends some events on a separate N record |
| `b33e4f9` | `9e8ec52` | Register end-of-event N rule and its three development-day tests |
| `d7d2965` | `611fbd6` | Publish on end-of-event N markers (rule registered in b33e4f9, results pending) |
| `b1f5768` | `cb5af48` | E1-E3 PASS: MBP-1 record-exact on all three development days |
| `5bfe160` | `4c565b3` | D10/H10 FAIL: MBP-10 side rule wrong at depth > 1; levels and depth exact |
| `cd953b5` | `a6ad73e` | Register shallowest-level side rule and MBP-10 development check F10 |
| `542d58d` | `286a7e2` | Take MBP side from the shallowest changed level (registered in cd953b5) |
| `4458194` | `110fbe5` | F10 PASS (MBP-10 exact on dev day); register held-out tests T1-T3, $6.80 cap |
| `112efbb` | `0b3d50a` | Held-out: T1 NQ MBP-1 PASS; T2/T3 CL FAIL, 13,651 closing records missing |
| `7376908` | `c7256ad` | Register trade-reference and closing-record rules, tests G1-G7 |
| `9c91abb` | `ef59a31` | Add trade reference state and closing records (registered in 7376908) |
| `b71faa6` | `3daa2cd` | G1-G7 PASS: one rule set reproduces all owned same-vintage MBP files |
| `4f85762` | `e2239a7` | Register held-out tests U1-U6: CL, ZN, SR3 at depths 1 and 10 |
| `6ec1233` | `72032de` | Held-out U1-U6 all FAIL: closing records do not generalize |
| `2d18050` | `078758a` | Validator reports file SHA-256; record files used; README states held-out failures |
| `e2ac02e` | `1f40ea6` | Log when closing records appear; inquiry sent to Databento |
| `8f4ace9` | `b9e8439` | Add Phase 3 brief: Rust core, exact equivalence to the Python engine |
| `d9891f6` | `c2b6622` | Merge phase2/validator: MBP-N generation and record-exact validator |
| `0a8642c` | `bfdecf3` | Reject inconsistent cancels and modifies before touching the book |
| `f402cbb` | `4f3e199` | Exhaustive small-book search; fix queries on replaced orders |
| `919b3e8` | `5319aa6` | Reject top-of-book cancels and modifies; register S3 |
| `4bec148` | `9519ae7` | S3 PASS on CL, SR3 and XNAS: no change for valid events |
| `0aaf10b` | `d79e0d2` | Merge fix/book-error-handling: inconsistent events never change the book |
| `878878b` | `771698c` | Fix two type errors that the mypy hook could not see |
| `ca4afb5` | `bd6928f` | Rust workspace, maturin build, and one set of checks for hooks and CI |
| `b8944e0` | `b2e085a` | Brief: publish only wheels built in CI (local builds embed user paths) |
| `a0c4873` | `7e31a40` | Merge phase3/rust-scaffold: Rust workspace, maturin build, shared checks |
| `e092da3` | `e49988a` | Rust order book and market, tested on every small book |
| `bf80f7d` | `d722a7d` | Merge phase3/rust-book: Rust order book and market |
| `f647630` | `7e9103c` | Batch interface to the Rust book; register R1 and R2 |
| `f61c146` | `8db3b8c` | R1 and R2 PASS: the Rust book matches the Python book |
| `f155e83` | `eb63faf` | Merge phase3/batch-binding: Rust book callable from Python, matches the Python book |
| `3bd55ed` | `a9e049c` | MBP generation in Rust; register R1 (repeated), R3 and R4 |
| `9ce2a6a` | `22d7634` | R1, R3 and R4 PASS: Rust MBP output is identical to Python's |
| `5bb3984` | `4cd8e21` | Merge phase3/rust-mbp: MBP generation in Rust, identical to Python |
| `342e068` | `8ec9fb5` | Benchmark script; register B1 |
| `16a51aa` | `cc9c793` | B1 PASS: Rust generates MBP-1 27x faster; document the Rust engine |
| `7f78e16` | `f4d83ab` | Merge phase3/benchmarks: Rust generates MBP-1 27x faster |
| `e146250` | `7833a8f` | Validator can run on the Rust engine; register W1 |
| `7d550e4` | `df382f7` | W1 PASS: the Rust validator reproduces all 13 saved reports |
| `5a7a7b9` | `eacb323` | Merge validator/rust-engine: run the Databento validator on the Rust engine |
| `4449a3e` | `a9ce8e4` | Log Databento's answer; register the intended flush rule (X1, X2) |
| `d1959fe` | `fb34212` | Generate flush records as Databento intends; report them apart |
| `3101be7` | `44a40bf` | X1 PASS: only flush records differ from Databento's files |
| `6974046` | `f277d31` | X2 PASS: engines agree after the flush rule; README states the limits |
| `c1bf9c3` | `2034c8d` | Merge flush-records: generate flush records as Databento intends |
| `664d12b` | `3b4abc7` | Credit Databento's example as the starting point of the Python book |
| `1d3055a` | `ca020e8` | Merge docs/credit-databento: credit Databento's example |
| `00df3e9` | `5f0c14d` | README: state what the MIT license covers |
| `ab38ade` | `49bab01` | Merge docs/license-scope: state what the MIT license covers |
| `1dea76e` | `ba22e11` | Satisfy a lint added in newer Rust versions |
| `9dd24ae` | `04a938f` | CI: fix the Rust version used for lint checks at 1.100.1 |
| `89cd262` | `514116b` | Merge fix/new-clippy: pass newer Rust lints; fix CI's lint toolchain |
