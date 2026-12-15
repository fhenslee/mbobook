# Validation log

This log is append-only. Each entry gives its date. A correction is added as a new entry; earlier entries are never edited. Pass rules are committed before the run they judge.

## 2026-12-14: BBO check against Databento MBP-1 (ES, 2025-12-01)

**Registered** in commit `55e7c49`, before the run.

At every MBO F_LAST, compare the aggregated BBO (price, size, count) with the MBP-1 row that has the same `(instrument_id, ts_event, sequence)` key. If several rows share a key, the last one is kept.

Pass rule: 0 matched mismatches and 0 MBP-1 keys left unmatched.

**Data:** GLBX.MDP3 ES.n.0 on 2025-12-01. MBO and MBP-1 were both already cached, so this cost $0.

**Result: FAIL.**

| | Count |
|---|---:|
| MBO records | 14,358,739 |
| F_LAST events | 12,130,755 |
| Matched to an MBP-1 row | 8,872,893 |
| Matched OK | 8,872,880 |
| **Matched mismatch** | **13** |
| Carry-forward (no row at key) | 3,257,862 |
| Carry-forward mismatch | 0 |
| MBP-1 F_LAST rows / distinct keys | 8,872,886 / 8,872,876 |
| MBP-1 keys left unmatched | 0 |

**Cause.** Every one of the 13 mismatches is an F_LAST sub-event that shares its `(ts_event, sequence)` key with later sub-events. Databento publishes one MBP-1 row per sub-event, but the "last row wins" join compares all of them with the final row. In each case the reconstructed state equals an earlier MBP-1 row at the same key, or the row just before it. The mismatches come from the join design; none is a reconstruction error.

**Cross-check.** atlas `validate_book`, the code path this replaces, run on the same cache reports the same 13 mismatches at identical MBO indices. Its other counts differ by exactly one. That is the session-snapshot MBP-1 row with `flags = 0xa8`, which atlas drops because it filters on `flags == F_LAST`; this validator keeps it because it tests the F_LAST bit.

**Disposition.** The BBO-check design is retired rather than amended. It is replaced by the exact-replication test registered below, which compares records by position and so needs no join.

## 2026-12-14: Registration — exact MBP-1 replication from MBO (ES, 2025-12-01)

**Claim under test.** mbobook can generate Databento's MBP-1 from MBO.

**Method.** Generate an MBP-1 record stream from the cached MBO file. Compare it with Databento's MBP-1 file record by record, by position. Every field of every record is compared:

- `rtype`, `publisher_id`, `instrument_id`, `ts_event`, `ts_recv`, `ts_in_delta`, `sequence`
- `action`, `side`, `price`, `size`, `flags`, `depth`
- `bid_px`, `ask_px`, `bid_sz`, `ask_sz`, `bid_ct`, `ask_ct`

**Pass rule.** Equal record counts and 0 differing records.

**Development day.** The emission rules (when a record is emitted, and which values it carries) are not fully documented. They will be inferred on this same day. A pass on ES 2025-12-01 therefore shows the rules can reproduce that day; it is not evidence that they hold on other days. Every inferred rule is listed in the docs, labeled "observed", and covered by a synthetic test.

**Held-out confirmation.** This is a separate later step. It needs an MBP-1 day that played no part in development. Any download for it gets a `get_cost` check first, with the dollar amount registered here beforehand. Until it passes, the claim is limited to the development day.

**MBP-10.** The same test at depth 10 is registered later, together with the cost of MBP-10 data for the same day, before any purchase.
