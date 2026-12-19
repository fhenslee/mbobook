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

## 2026-12-14: Result — exact MBP-1 replication (ES, 2025-12-01, development day)

**Result: PASS on the development day.**

Command: `python -m mbobook.databento.validate <MBO> <MBP-1>`. Every field of every record was compared by position:

| | Count |
|---|---:|
| Generated MBP-1 records | 9,336,159 |
| Databento MBP-1 records | 9,336,159 |
| Differing records | 0 |

The run took 409 s and cost $0, since both files were cached.

**How the emission rules were found.** They were inferred on this day using an exploratory positional diff, which was not committed. Each fix came from inspecting the first remaining divergence:

1. Book changes publish only at F_LAST, carrying the state after the whole event. Trades publish immediately, mid-event, with their own flags (0x00).
2. The start-of-session snapshot (F_SNAPSHOT) publishes a single record, at its F_LAST, with side `N`.
3. A record's side is the side whose top level changed since the previous F_LAST, or `N` if both changed. It is not the side of the F_LAST event. This accounted for every `CA`→`CN` / `CA`→`CB` relabeling.

These rules are now `mbobook.mbp.MbpBuilder`, with one synthetic test per rule in `tests/test_mbp.py`.

**Scope of the claim.** The rules were fitted to this day, so this result shows they *can* reproduce Databento's MBP-1 for one full ES session. It does not show that they generalize. That needs the held-out confirmation registered above, run on a day that played no part in development.

**Not yet verified:**
- depth > 1 (MBP-10), including the `depth` field;
- multi-publisher datasets;
- venues other than GLBX.MDP3.

## 2026-12-14: Registration — held-out MBP-1 and MBP-10 confirmation

**Frozen code.** The rules are frozen at commit `7f9ea46` (`mbobook.mbp.MbpBuilder`). None of these files were used to develop them. Each test below runs once; the first run's result is the result.

**Tests.** Each test generates MBP from the cached MBO for the same symbol and day, then compares it with the reference file record by record, by position, on every field:

| # | Reference | Kind | MBO input (cached) | Quoted cost |
|---|---|---|---|---:|
| H1 | GLBX.MDP3 ES.n.0 MBP-1, 2026-02-06 | Held-out day, same product | ES.n.0 MBO 2026-02-06 | $1.38 |
| H2 | GLBX.MDP3 NQ.n.0 MBP-1, 2026-01-09 | Held-out day, other product | NQ.n.0 MBO 2026-01-09 | $1.26 |
| D10 | GLBX.MDP3 ES.n.0 MBP-10, 2025-12-01 | MBP-10, development day | ES.n.0 MBO 2025-12-01 | $1.96 |
| H10 | GLBX.MDP3 ES.n.0 MBP-10, 2026-02-06 | MBP-10, held-out day | ES.n.0 MBO 2026-02-06 | $2.28 |

**Pass rule for each test.** Equal record counts and 0 differing records.

**Spending cap.** $7.00 in total. Before each download, the price is re-quoted. Nothing is downloaded if:
- a file's new quote is more than $0.05 above its quote above, or
- buying it would take the running total above $7.00.

**If a test fails.** It is logged as FAIL with its first differences, and the cause is diagnosed. Changing a rule in response starts a new development iteration on the failing day. Claiming the changed rules generalize would then need another unused held-out day, registered separately.

**Scope of the D10 / H10 claims.** The MBP-10 rules are the MBP-1 rules applied to the top 10 levels. The `depth` field is set to the shallowest changed level. Both are predictions, not fits. D10 tests the predictions on the day the MBP-1 rules came from; H10 tests them on a held-out day.

## 2026-12-14: Results — held-out MBP-1 (H1, H2)

Code was frozen at `7f9ea46`; each test was run once. Total spent: $6.89 of the $7.00 cap.

| Test | Generated | Reference | Differing | Fields that differ | Result |
|---|---:|---:|---:|---|---|
| H1 ES MBP-1 2026-02-06 | 10,307,626 | 10,307,626 | 778 | `sequence`, `ts_recv`, `ts_in_delta` | **FAIL** |
| H2 NQ MBP-1 2026-01-09 | 9,417,340 | 9,417,340 | 77,869 | `sequence`, `ts_recv`, (77,830) `ts_in_delta` | **FAIL** |

**What matched on both days.**
- Record counts are equal.
- No record differs in `action`, `side`, `price`, `size`, `flags`, `depth` or any level field.
- So the emission rules and the reconstructed book held. The only differences are in the packet header fields copied from MBO.

**Example.** In the first difference on each day, the reference row has the same `ts_event` and a sequence one higher than the MBO record we copied from, and a later `ts_recv`. Databento seems to take these header fields from a different MBO record (probably a later packet) than the F_LAST record.

The cause is undiagnosed. Under the registration this is a FAIL. Fixing it would be a new development iteration and would need a new held-out day.

D10 and H10 (MBP-10) were still running when the session paused, so they have no results yet.

## 2026-12-15: Diagnosis — H1 / H2 header differences, and a prediction for D10

**MBP-10 runs restarted.** The first D10 and H10 runs were killed when the session ended and wrote no output. They were started again with the same frozen code (`7f9ea46`). No MBP-10 result had been seen when this entry was written.

**What the differing records look like.** A reference header was looked up in the MBO file by `(ts_event, sequence)`. It was missing for:

| | Development (ES 2025-12-01) | H1 (ES 2026-02-06) | H2 (NQ 2026-01-09) |
|---|---:|---:|---:|
| Reference rows whose header is not in MBO | 0 | 778 | 77,867 |
| ...with sequence one higher than MBO's for that event | – | 777 | 77,865 |
| ...whose packet sequence appears nowhere in the MBO file | – | 385 | 54,233 |

The H2 count is 2 below the 77,869 differing records because the lookup only tests whether the pair exists somewhere in MBO. For the last row of the table, no rule applied to these MBO files could produce the reference header.

**File vintage.** Databento's dataset-condition metadata gives a last-modified date for each day:

| Day | Databento last modified | MBO downloaded | MBP-1 downloaded |
|---|---|---|---|
| ES 2025-12-01 | 2026-08-28 | 2025-12-03 | 2026-03-19 |
| NQ 2026-01-09 | 2026-08-27 | 2026-07-07 | 2026-12-14 |
| ES 2026-02-06 | 2026-08-27 | 2026-07-03 | 2026-12-14 |

The development pair was downloaded entirely before the modification. H1 and H2 each compare an MBO file from before it with an MBP-1 file from after it.

**Hypothesis (not yet confirmed).** The August modification changed which packet supplies `sequence`, `ts_recv` and `ts_in_delta` for some events. H1 and H2 then differ because the files are from different vintages, not because a rule is wrong.

**Prediction, made before D10 finished.** D10 pairs the December 2025 MBO file with an MBP-10 file downloaded on 2026-12-14. If the hypothesis is right, D10 will show the same header-only differences on the development day. If D10 shows none, the hypothesis is in trouble.

H1 and H2 remain FAIL as registered.

## 2026-12-15: Registration — H1 / H2 rerun with same-vintage MBO (V1, V2)

**Purpose.** Test the file-vintage hypothesis above. The only change from H1 and H2 is the MBO input, which is downloaded again so that it postdates Databento's August 2026 modification, as the references do.

| # | MBO input (new download) | Reference (already owned) | Quoted cost |
|---|---|---|---:|
| V1 | GLBX.MDP3 ES.n.0 MBO, 2026-02-06 | H1's MBP-1 file | $1.58 |
| V2 | GLBX.MDP3 NQ.n.0 MBO, 2026-01-09 | H2's MBP-1 file | $1.56 |

**Frozen code.** `7f9ea46`, as for H1 and H2. No rule has changed, so neither day has been used to fit a rule. The differences on both days have been inspected, however, so this is a rerun of a held-out test rather than a first look.

**Pass rule for each test.** Equal record counts and 0 differing records. Each runs once.

**Reading the result.**
- Both pass: the vintage explanation is confirmed, and the rules hold on two days not used to develop them.
- Either fails: it is logged as FAIL, and the vintage explanation is at best incomplete.

**Spending cap.** $3.25 in total, with each file re-quoted before download and refused if it is more than $0.05 above its quote. The new files are stored apart from the older ones, which are kept.

## 2026-12-15: Results — same-vintage rerun (V1, V2), and the cause

Code frozen at `7f9ea46`; each test was run once. Spent: $3.14 of the $3.25 cap.

| Test | Generated | Reference | Differing positions | Result |
|---|---:|---:|---:|---|
| V1 ES MBP-1 2026-02-06 | 10,306,848 | 10,307,626 | 10,302,390 | **FAIL** |
| V2 NQ MBP-1 2026-01-09 | 9,339,471 | 9,417,340 | 9,417,320 | **FAIL** |

The comparison is by position, so the first missing record shifts every later one. The informative number is the shortfall: 778 records in V1 and 77,869 in V2. Those are exactly the counts that differed in H1 and H2.

**Cause.** The old and new MBO files for each day were compared record by record:

| | ES 2026-02-06 | NQ 2026-01-09 |
|---|---:|---:|
| Records, old file | 16,841,464 | 16,514,965 |
| Records, new file | 16,842,319 | 16,631,649 |
| Added records, all `N` with flags 0x80 | 855 | 116,684 |
| Existing records whose flags changed, all 0x80 → 0x00 | 855 | 116,684 |

Nothing else changed, apart from `channel_id` on every NQ record. For these events the new files carry the end-of-event flag on a separate `N` record, with no price, size or order id. It has the same `ts_event` as the event's last order record and, in all but two cases, the next packet sequence.

**What this says about the hypothesis.** The files did change between vintages, and that change produced the H1 and H2 header differences. But V1 and V2 were registered to pass if vintage were the whole story, and they failed. The explanation was incomplete: the rules also lack a case.

**The missing case.** Rule 3 says `N` events never publish. The development day, in its old vintage, had no `N` record ending an event, so the rule was never tested there. The references suggest that such an `N` record does publish if the top levels changed: `ts_recv`, `ts_in_delta` and `sequence` come from the `N` record, and `action`, `price` and `size` from the event's last order record.

**Status.** No rule has been changed. ES 2026-02-06 and NQ 2026-01-09 are now development days for any new rule, so a claim that it generalizes needs another unused day, registered separately.

## 2026-12-15: Registration — end-of-event `N` rule, on three development days

**Rule change (a new development iteration).** Rule 3 is amended, and the rest are unchanged:

- A fill (`F`) never publishes.
- An `N` event that ends an exchange event (`is_last`) publishes if the top levels changed since the previous end of event. `action`, `price` and `size` come from the event's last order record (`A` / `C` / `M` / `R`). `side`, `depth` and the levels follow rule 4. `ts_event`, `ts_recv`, `ts_in_delta`, `sequence` and `flags` come from the `N` record.
- An `N` event that ends an exchange event with no order record in it publishes nothing.

This rule was written after seeing the V1 and V2 failures.

**Tests.** All files are already owned, so the cost is $0:

| # | MBO | Reference MBP-1 | Purpose |
|---|---|---|---|
| E1 | ES 2025-12-01, old vintage | old vintage | No regression on the original development day |
| E2 | ES 2026-02-06, fresh | H1's file | New rule, 855 `N` records |
| E3 | NQ 2026-01-09, fresh | H2's file | New rule, 116,684 `N` records |

**Pass rule for each test.** Equal record counts and 0 differing records.

**Scope.** All three are development days. Passing shows that one set of rules reproduces all three; it is not held-out evidence. If all three pass, the code is frozen and a held-out day is registered with its cost before any purchase.

## 2026-12-15: Results — end-of-event `N` rule (E1, E2, E3)

Run once each, on commit `d7d2965`. Cost: $0.

| Test | Generated | Reference | Differing | Result |
|---|---:|---:|---:|---|
| E1 ES 2025-12-01, old vintage | 9,336,159 | 9,336,159 | 0 | **PASS** |
| E2 ES 2026-02-06, fresh MBO | 10,307,626 | 10,307,626 | 0 | **PASS** |
| E3 NQ 2026-01-09, fresh MBO | 9,417,340 | 9,417,340 | 0 | **PASS** |

One set of rules now reproduces Databento's MBP-1 on all three development days, 29,061,125 records in total, in both file vintages.

**Scope.** This is still development evidence: the `N` rule was written after inspecting two of these days. H1, H2, V1 and V2 remain FAIL. The rules are now frozen at `d7d2965` for held-out testing.

## 2026-12-15: Results — MBP-10 (D10, H10)

Run once each, on the rules frozen at `7f9ea46` (before the `N` rule). Both used the MBO files from before Databento's August 2026 modification.

| Test | Generated | Reference | Differing | `side` | Header fields | Result |
|---|---:|---:|---:|---:|---:|---|
| D10 ES 2025-12-01 | 11,459,437 | 11,459,437 | 2,639 | 1,912 | 738 | **FAIL** |
| H10 ES 2026-02-06 | 13,310,146 | 13,310,146 | 4,327 | 3,478 | 855 | **FAIL** |

Header fields are `sequence`, `ts_recv` and `ts_in_delta`. Some records differ in both `side` and the header. Record counts, `action`, `price`, `size`, `flags`, `depth` and all ten levels match everywhere.

**Header differences: the D10 prediction was partly right.** They do appear on the development day, as predicted, which supports the file-vintage explanation. The prediction said *only* header fields would differ, and `side` differs too. H10's 855 is the number of `N` records Databento added to that day's MBO.

**`side` differences: a wrong rule at depth > 1.** The rule sets `side` to `N` if both sides changed anywhere in the top 10 levels. A check on the two reference files alone, comparing each book-change record with the previous one, gives:

| Rule for `side` | Wrong, 2025-12-01 | Wrong, 2026-02-06 |
|---|---:|---:|
| Any of the ten levels (current) | 1,912 | 3,478 |
| Shallowest changed level only | 0 | 0 |

The two rules are identical at depth 1, so no MBP-1 result is affected. The rule has not been changed yet. Both days are now development days for MBP-10.

## 2026-12-15: Registration — shallowest-level `side` rule, and the MBP-10 development check (F10)

**Rule change (a new development iteration).** In rule 4, `side` is taken from the shallowest changed level only: the side that changed at that level, or `N` if both changed there. `depth` is the index of that level, as before. At depth 1 this is the same rule, so MBP-1 output cannot change.

**Test.** F10 generates MBP-10 from the fresh ES.n.0 2026-02-06 MBO file and compares it with H10's reference. Both files are already owned, so the cost is $0.

**Pass rule.** Equal record counts and 0 differing records.

**Scope.** This is a development day: the rule was found on this reference file. If F10 passes, the code is frozen and held-out MBP-1 and MBP-10 tests are registered before any purchase. If it fails, nothing is bought.

## 2026-12-15: Result — MBP-10 development check (F10)

Run once, on commit `542d58d`. Cost: $0.

| Test | Generated | Reference | Differing | Result |
|---|---:|---:|---:|---|
| F10 ES MBP-10 2026-02-06, fresh MBO | 13,310,146 | 13,310,146 | 0 | **PASS** |

## 2026-12-15: Registration — held-out MBP-1 and MBP-10 (T1, T2, T3)

**Frozen code.** `542d58d`. Neither day has been downloaded or inspected, and no rule was developed on CL data.

| # | Generated from | Reference | Why this day |
|---|---|---|---|
| T1 | NQ.n.0 MBO, 2026-10-14 | NQ.n.0 MBP-1 | Recent day, published after the August 2026 modification |
| T2 | CL.v.0 MBO, 2026-03-11 | CL.v.0 MBP-1 | Product not used before; a day modified in August 2026 |
| T3 | CL.v.0 MBO, 2026-03-11 | CL.v.0 MBP-10 | The same, at depth 10 |

All are GLBX.MDP3, and all files for a day are downloaded together so their versions match.

**Pass rule for each test.** Equal record counts and 0 differing records. Each runs once, and its first result is the result.

**Reading the result.**
- T1 and T2 both pass: the MBP-1 rules hold on two unseen days, one of them a new product.
- T3 passes: the MBP-10 rules hold on one unseen day of one new product.
- Any failure is logged as FAIL and diagnosed. A rule change would need another unused day.
- No result here says anything about venues other than GLBX.MDP3 or about datasets with several publishers.

**Spending.** Five files, quoted at $6.65 and capped at $6.80 in total: NQ MBO $2.81 and MBP-1 $2.10; CL MBO $0.69, MBP-1 $0.37 and MBP-10 $0.68. Every file is re-quoted before the first download. Nothing is bought if any is more than $0.05 above its quote or the total exceeds the cap.

## 2026-12-15: Results — held-out tests (T1, T2, T3)

Run once each, on frozen code `542d58d`. Spent: $6.66 of the $6.80 cap.

| Test | Generated | Reference | Differing positions | Missing | Result |
|---|---:|---:|---:|---:|---|
| T1 NQ MBP-1 2026-10-14 | 15,651,499 | 15,651,499 | 0 | 0 | **PASS** |
| T2 CL MBP-1 2026-03-11 | 2,777,747 | 2,791,398 | 2,791,286 | 13,651 | **FAIL** |
| T3 CL MBP-10 2026-03-11 | 3,970,059 | 3,983,710 | 3,983,573 | 13,651 | **FAIL** |

In T2 and T3 the first missing record shifts every later one, so the number missing is the informative one.

**What this supports.** The MBP-1 rules held on an unseen NQ day. They did not hold on CL, a product they had not been developed on, so they do not generalize across GLBX products as they stand. MBP-10 has no held-out pass.

**Diagnosis (T2, exploratory, using a scratch prototype that is not in the package).** CL has many trades that change nothing in the visible book. Most have no resting order attached; these are probably implied trades from spread markets, which has not been confirmed. Two behaviours were missing:

1. **Closing records.** When an event contains a trade, ends on an `N` record, and leaves the top *ten* levels unchanged, Databento still publishes a record at the `N`. Its `action`, `side`, `price` and `size` come from the latest order or fill record that did not carry F_LAST, which can belong to an earlier event. The header fields come from the `N` record and the levels are the current ones. The test uses ten levels even for MBP-1, and T2 and T3 miss the same number of records, which suggests that MBP-1 is derived from a ten-level book. This accounts for all 13,651 missing records in T2.
2. **Trades reset the reference state.** "Changed since" is measured from the last end of event *or the last trade record*, whichever is later. This affects the `side` of one record, at the session reopening.

With both changes the prototype reproduces all 2,791,398 T2 reference records with 0 differences. It has not been run on T3 or on the ES and NQ days.

**Status.** No rule in the package has changed. CL 2026-03-11 is now a development day. T1 was a genuine held-out pass for the rules at `542d58d`, but a changed rule set needs its own held-out test.

## 2026-12-15: Registration — trade reference and closing records, on owned files

**Rule changes (a new development iteration).**

- **Trades reset the reference.** The state that later changes are compared with is the book at the last end of event or the last trade record, whichever is later. Before, it was only the last end of event.
- **Held record.** The builder remembers the latest `A` / `C` / `M` / `R` / `F` event that was not marked `is_last`, across events. An `N` that ends an event takes `action`, `price` and `size` from it. Before, fills were not counted.
- **Closing records.** An `N` that ends an event containing a trade publishes even though nothing changed, if the top ten levels are the same as at the event's last trade. `action`, `side`, `price` and `size` come from the held record, and `depth` is 0. The test uses ten levels at every output depth.

**Evidence so far, all from development data.** The T2 prototype matches with 0 differences. In the T3 reference file, 13,651 non-trade records leave all ten levels unchanged; each directly follows a trade record and has depth 0. The H10 reference (ES 2026-02-06) has none.

**Tests.** All files are owned, so the cost is $0. Each needs equal record counts and 0 differing records:

| # | Data | Purpose |
|---|---|---|
| G1 | CL MBP-1 2026-03-11 | Was T2 |
| G2 | CL MBP-10 2026-03-11 | Was T3; never run with these rules |
| G3 | ES MBP-1 2025-12-01, old vintage | Regression |
| G4 | ES MBP-1 2026-02-06, fresh MBO | Regression |
| G5 | NQ MBP-1 2026-01-09, fresh MBO | Regression |
| G6 | NQ MBP-1 2026-10-14 | Regression; was T1 |
| G7 | ES MBP-10 2026-02-06, fresh MBO | Regression |

**Scope.** These are all development days for this rule set. If all seven pass, the code is frozen and new held-out days are registered with their cost before any purchase.

## 2026-12-15: Results — trade reference and closing records, on owned files (G1-G7)

Run once each, on commit `9c91abb`. Cost: $0.

| Test | Generated | Reference | Differing | Result |
|---|---:|---:|---:|---|
| G1 CL MBP-1 2026-03-11 | 2,791,398 | 2,791,398 | 0 | **PASS** |
| G2 CL MBP-10 2026-03-11 | 3,983,710 | 3,983,710 | 0 | **PASS** |
| G3 ES MBP-1 2025-12-01, old vintage | 9,336,159 | 9,336,159 | 0 | **PASS** |
| G4 ES MBP-1 2026-02-06, fresh MBO | 10,307,626 | 10,307,626 | 0 | **PASS** |
| G5 NQ MBP-1 2026-01-09, fresh MBO | 9,417,340 | 9,417,340 | 0 | **PASS** |
| G6 NQ MBP-1 2026-10-14 | 15,651,499 | 15,651,499 | 0 | **PASS** |
| G7 ES MBP-10 2026-02-06, fresh MBO | 13,310,146 | 13,310,146 | 0 | **PASS** |

**What this supports.** One rule set reproduces every same-vintage file pair on hand: three products, five days, at depth 1 and depth 10. These are development days, so this is not held-out evidence. MBP-10 and CL still have no held-out pass. The code is frozen at `9c91abb` for the next held-out tests.

## 2026-12-15: Registration — held-out MBP-1 and MBP-10 on three products (U1-U6)

**Frozen code.** `9c91abb`. None of these files has been downloaded or inspected; only prices, record counts and the day's availability have been queried. No rule was developed on ZN or SR3 data.

All files are GLBX.MDP3 for 2026-11-12 (last modified 2026-11-14, after the August 2026 reprocessing). All files for a product are downloaded together so their versions match.

| # | Generated from | Reference | Why this product |
|---|---|---|---|
| U1 | CL.v.0 MBO | CL.v.0 MBP-1 | The product that failed T2, on an unseen day |
| U2 | CL.v.0 MBO | CL.v.0 MBP-10 | The same, at depth 10; failed T3 |
| U3 | ZN.v.0 MBO | ZN.v.0 MBP-1 | Product not used before; deep queues |
| U4 | ZN.v.0 MBO | ZN.v.0 MBP-10 | The same, at depth 10 |
| U5 | SR3.v.0 MBO | SR3.v.0 MBP-1 | Product not used before; heavy spread trading |
| U6 | SR3.v.0 MBO | SR3.v.0 MBP-10 | The same, at depth 10 |

**Pass rule for each test.** Equal record counts and 0 differing records. Each runs once, and its first result is the result.

**Reading the result.**
- All six pass: the rules hold at depths 1 and 10 on one unseen day of three products, two of them never used before.
- Any failure is logged as FAIL and diagnosed. A rule change would need another unused day for the affected depth and product.
- No result here says anything about venues other than GLBX.MDP3 or about datasets with several publishers.

**Spending.** Nine files, quoted at $3.66 and capped at $3.80 in total: CL $0.42 / $0.31 / $0.52, ZN $0.66 / $0.54 / $0.91, SR3 $0.09 / $0.09 / $0.13 (MBO / MBP-1 / MBP-10). Every file is re-quoted before the first download. Nothing is bought if any is more than $0.05 above its quote or the total exceeds the cap.

## 2026-12-15: Results — held-out tests (U1-U6)

Run once each, on frozen code `9c91abb`. Spent: $3.66 of the $3.80 cap.

| Test | Generated | Reference | Differing positions | Extra | Result |
|---|---:|---:|---:|---:|---|
| U1 CL MBP-1 | 2,316,485 | 2,316,247 | 2,264,519 | 238 | **FAIL** |
| U2 CL MBP-10 | 3,033,375 | 3,033,137 | 2,966,285 | 238 | **FAIL** |
| U3 ZN MBP-1 | 4,031,858 | 4,031,836 | 3,576,381 | 22 | **FAIL** |
| U4 ZN MBP-10 | 5,282,673 | 5,282,651 | 4,622,393 | 22 | **FAIL** |
| U5 SR3 MBP-1 | 633,822 | 633,822 | 46 | 0 | **FAIL** |
| U6 SR3 MBP-10 | 733,544 | 733,544 | 46 | 0 | **FAIL** |

An extra record shifts every later one, so for U1-U4 the number of extra records is the informative one.

**What this supports.** The rule set at `9c91abb` does not generalize. Neither CL nor MBP-10 has a held-out pass. The only held-out pass so far is T1 (NQ MBP-1 2026-10-14), for the earlier rules at `542d58d`.

**Where the differences are (exploratory; U1, U5 and U6 traced by matching records on their header fields).** Every difference is at an `N` end-of-event marker after a trade: the closing records added in the last iteration. On matched records only `action`, `side`, `price` and `size` differ; book levels, `depth` and header fields agree. U2, U3 and U4 have not been traced.

**Files differ by convention.** In CL 2026-03-11 (modified August 2026) closing records carry the held record's own side. In the traced 2026-11-12 files their side is always `N`. The MBP-1 and MBP-10 files for 2026-11-12 also differ from each other: MBP-1 uses the held record once and then publishes a blank `N` record, while MBP-10 repeats it. The cause of the extra records in U1 is not known yet.

**Status.** No rule in the package has changed. 2026-11-12 is now a development day for CL, ZN and SR3.

## 2026-12-15: Record — exact files behind the MBP results

Databento reprocesses history, so a result applies to files, not only to days. These are the files used by every MBP test above. All are GLBX.MDP3. From now on the validator prints each file's SHA-256 with its result.

"Modified" is the date Databento reported for that day when the file was bought; it was not recorded for the earliest files. Download dates are UTC; those marked "file time" are taken from the file system.

| Symbol | Day | Schema | Bytes | Modified | Downloaded | SHA-256 |
|---|---|---|---:|---|---|---|
| ES.n.0 | 2025-12-01 | mbo | 219,904,430 | not recorded | 2025-12-03 (file time) | `58770b39d0388ad75171f1d8d742bf88f513fba875c523f7111f83b0859b4216` |
| ES.n.0 | 2025-12-01 | mbp-1 | 171,071,974 | not recorded | 2026-03-19 (file time) | `7b418282b3bb3060140874afeccc4d87c5dc589ed309fdde0169ba06d5d33a05` |
| ES.n.0 | 2025-12-01 | mbp-10 | 280,031,132 | not recorded | 2026-12-15 (file time) | `dab6ffc7c3daa9f68423e345a2dcf6af806098bf2f741c3b79d711380f2a162d` |
| NQ.n.0 | 2026-01-09 | mbo | 320,633,010 | not recorded | 2026-07-07 (file time) | `d96d5b6c67498447bc37eae0cb6738375bb390ef169ea33278a14a93e2770128` |
| NQ.n.0 | 2026-01-09 | mbo (second copy) | 323,555,902 | 2026-08-27 | 2026-12-15 | `466e8cb974e776b3d76ef61fe36295a3f4b695f49fe74fd4e9026ae54d461e78` |
| NQ.n.0 | 2026-01-09 | mbp-1 | 201,640,235 | not recorded | 2026-12-15 (file time) | `63d04bbbcd2fb779d0a84abcca503573854f93464d545a2359a41e63d15017e0` |
| ES.n.0 | 2026-02-06 | mbo | 295,339,844 | not recorded | 2026-07-04 (file time) | `0c3aa1b53715367cb04fef7c1a106ef2a4cecbbb439e42a4184459afbad76935` |
| ES.n.0 | 2026-02-06 | mbo (second copy) | 295,360,851 | 2026-08-27 | 2026-12-15 | `b156d8fa17ae127c0928ba30a768d71043bd6a039b390f100b94e532ad5a0a57` |
| ES.n.0 | 2026-02-06 | mbp-1 | 210,157,390 | not recorded | 2026-12-15 (file time) | `6549914f55e0ba0557ca43e8c1ffe4839f0f7bbdb0c57e7f7f60c80a23b62154` |
| ES.n.0 | 2026-02-06 | mbp-10 | 341,485,545 | not recorded | 2026-12-15 (file time) | `45ddf533618bff793efa845896779262dc6232edc835c8ba98b152c7ceac808f` |
| CL.v.0 | 2026-03-11 | mbo | 137,919,723 | 2026-08-27 | 2026-12-15 | `6740ed24bc11e0467144e4f93d1d7d9969b529631390059a2a43153527998006` |
| CL.v.0 | 2026-03-11 | mbp-1 | 63,827,743 | 2026-08-27 | 2026-12-15 | `be4b2f2d286d8a1a77b5aea16bd14e465455a33a2a9b4fababe69d95f8c09336` |
| CL.v.0 | 2026-03-11 | mbp-10 | 120,347,176 | 2026-08-27 | 2026-12-15 | `e468ea2d1567e65debe126ad4dcbb055cfef8f4f67d0f3055428f238a4bd9cec` |
| NQ.n.0 | 2026-10-14 | mbo | 602,391,872 | 2026-10-15 | 2026-12-15 | `245f141bfffae402d2f293b25dd92bebccb710714afe5dcb3c4a3c1f3d909f8b` |
| NQ.n.0 | 2026-10-14 | mbp-1 | 347,032,635 | 2026-10-15 | 2026-12-15 | `1df1dfe61f87f774097d677f580121395692d773dc05e0a8b1641709c28f4c50` |
| CL.v.0 | 2026-11-12 | mbo | 85,862,149 | 2026-11-14 | 2026-12-16 | `ce036c47ad90b4305871bb5c1ba735b17fecaf81e20ae859377773429107e98e` |
| CL.v.0 | 2026-11-12 | mbp-1 | 51,633,769 | 2026-11-14 | 2026-12-16 | `240ff65330f6eef1e1e7c619017913ad5648bc2099d586fa8f438e1532b800f6` |
| CL.v.0 | 2026-11-12 | mbp-10 | 82,779,616 | 2026-11-14 | 2026-12-16 | `9854351d5825696287dc3c2b5328ab17964ff9f868788026e396f7e6a715db2b` |
| SR3.v.0 | 2026-11-12 | mbo | 19,619,626 | 2026-11-14 | 2026-12-16 | `9d7555e486435f40ad15e6619d9b4868d729d2dfc56d324622b946f5e2bfd070` |
| SR3.v.0 | 2026-11-12 | mbp-1 | 14,757,423 | 2026-11-14 | 2026-12-16 | `9c24e0da239f02589115901d2713106c1f3c5dbef055771eada1976dbd1e1b19` |
| SR3.v.0 | 2026-11-12 | mbp-10 | 19,268,387 | 2026-11-14 | 2026-12-16 | `6766e7174dc7da8815291735c105d7f5bbdbbb357a5a8e4a9b0a44580d89195b` |
| ZN.v.0 | 2026-11-12 | mbo | 114,311,660 | 2026-11-14 | 2026-12-16 | `344acafb9d1ea42b126871aba383edf2b96d2659905f4d2f4612ed181bc6ac27` |
| ZN.v.0 | 2026-11-12 | mbp-1 | 80,833,789 | 2026-11-14 | 2026-12-16 | `bccbdc8a1b2eda708b1a6bb5e958b5a66674be2406adbc040168b9a03617bc49` |
| ZN.v.0 | 2026-11-12 | mbp-10 | 120,381,811 | 2026-11-14 | 2026-12-16 | `4d1588639f0848194d7763f64e5838f42b062e1a920eda622c5d23d2a3b19769` |

Where an MBO file has a second copy, H1, H2 and H10 used the first copy, and V1, V2, E2, E3, F10, G4, G5 and G7 used the second.

## 2026-12-16: Diagnosis — when closing records appear (exploratory), and inquiry to Databento

This explains the extra records in U1-U4, whose cause was listed as unknown for U1 on 2026-12-15. No rule in the package has changed.

**Method.** Raw Databento records only, with no book built. A closing record is a non-trade MBP record whose levels are identical to those of the record before it. An MBO event is "trade-only" if it has a `T` record and no `A`, `C`, `M` or `R` record. Closing records are matched to MBO events that contain a trade and end on an `N` record, by `(ts_event, sequence)`.

| Files | Trade-only events ending on `N` | Closing records | In trade-only events | In events with order records |
|---|---:|---:|---:|---:|
| CL 2026-03-11 | 13,409 | 13,651 | 13,409 | 242 |
| CL 2026-11-12 | 2,477 | 2,477 | 2,477 | 0 |
| ZN 2026-11-12 | 235 | 235 | 235 | 0 |
| SR3 2026-11-12 | 46 | 46 | 46 | 0 |
| ES 2026-02-06, NQ 2026-01-09, NQ 2026-10-14 | 0 | 0 | 0 | 0 |

On the CL, ZN and SR3 days, MBP-1 and MBP-10 have closing records at the same events.

**When they appear.**

- **2026-11-12:** exactly when a trade-only event ends on an `N` record.
- **CL 2026-03-11:** in those events, and also in 242 events whose order records leave the top ten levels unchanged.

The rule at `9c91abb` follows the March behaviour. On 2026-11-12, 238 CL events and 22 ZN events have order records with no net change and get no closing record. These are the 238 and 22 extra records in U1-U4.

**What they contain.**

| | CL 2026-03-11 | 2026-11-12 (CL, ZN, SR3) |
|---|---|---|
| `side` | `A`, `B` or `N` | Always `N` |
| MBP-1 other fields | An earlier order or fill record's | Blank in 2,643 of 2,758; otherwise an earlier order record's |
| MBP-10 other fields | An earlier order or fill record's | Never blank; an earlier order record's |

When MBP-1 is blank and when it is not has not been fully worked out: the best scratch rule still gets some November CL records wrong.

**Effect on earlier results.** The ES and NQ days contain no trade-only events ending on `N`, so their passes, including the held-out pass T1, never tested closing records.

**Inquiry.** Sent to Databento on 2026-12-16 with five short raw-record examples. It asks whether these records are intentional, when they should appear, what they should contain, whether the logic changed between the two files, and how such changes can be detected. The closing-record rule stays as it is until there is an answer.

## 2026-12-16: Registration — book error handling, regression on owned files (S1, S2)

**Change.** A cancel with an unknown order ID, or on the wrong side, now raises `BookError`. So does a cancel or modify of an order whose level was replaced by a top-of-book update. A rejected event leaves the book unchanged. Before, some of these raised `KeyError`, and some partial cancels reduced the wrong level without an error. No valid event should behave differently.

**Tests.** All files are owned, so the cost is $0.

| # | Check | Data | Pass rule |
|---|---|---|---|
| S1 | Replay every MBO record through the book at `d9891f6` and the changed book | ES 2025-12-01; NQ 2026-01-09 and ES 2026-02-06 (second copies); CL 2026-03-11; NQ 2026-10-14; CL, ZN and SR3 2026-11-12; the Phase 1 XNAS day | No error from either book; the same best bid and ask (price, size, count) after every record; identical full order queues and order index every 1,000,000 records and at the end |
| S2 | Rerun G1 | CL MBP-1 2026-03-11 | Equal record counts and 0 differing records |

## 2026-12-16: Results — book error handling, regression on owned files (S1, S2)

Run once each, on commit `0a8642c`. Cost: $0.

| Test | Data | Records | Result |
|---|---|---:|---|
| S1 | ES 2025-12-01 | 14,358,739 | **PASS** |
| S1 | ES 2026-02-06 | 16,842,319 | **PASS** |
| S1 | NQ 2026-01-09 | 16,631,649 | **PASS** |
| S1 | NQ 2026-10-14 | 29,947,443 | **PASS** |
| S1 | CL 2026-03-11 | 7,342,441 | **PASS** |
| S1 | CL 2026-11-12 | 4,485,882 | **PASS** |
| S1 | ZN 2026-11-12 | 7,035,925 | **PASS** |
| S1 | SR3 2026-11-12 | 1,010,898 | **PASS** |
| S1 | XNAS.ITCH CAR 2026-04-22 | 740,617 | **PASS** |
| S2 | CL MBP-1 2026-03-11 | 2,791,398 | **PASS**, 0 differing |

Neither book raised an error on any day. None of these 98,395,913 messages hit the cases that changed, so earlier results are unaffected.

## 2026-12-16: Exhaustive search of small books

A new test applies every event in a small alphabet (two order IDs, two prices, sizes 0 to 2) to every book reachable from empty. After each event it checks the book's invariants and compares every query with a simple second implementation that shares no code with it.

It found two more gaps, both in queries only; neither changes the stored book:

- `get_order` and `get_queue_pos` did not treat an order whose level was replaced by a top-of-book update as gone. They now return `None`, as Databento's published Rust example does.
- `get_queue_pos` gave a wrong answer when a top-of-book update at the same price carried the same order ID.

It also found an undecided case: the book accepts cancels and modifies marked top-of-book, which Databento's documentation does not describe. They are left out of the search until their meaning is decided.

S1 and S2 were not rerun after these two fixes, because MBP generation uses neither query.

## 2026-12-16: Registration — top-of-book cancels and modifies are rejected (S3)

**Change.** A cancel or modify marked top-of-book now raises `BookError`. Databento documents top-of-book updates only as adds. The exhaustive search now includes these events, so nothing is left out as undecided. Order counts no longer check for top-of-book orders in cancels and modifies, because those orders are never indexed by ID.

**Scope.** None of the nine MBO files used in S1 contains a record flagged top-of-book, so this path is covered only by synthetic tests.

**Test S3.** Repeat S1 on CL and SR3 2026-11-12 and on the XNAS day, comparing with the book at `d9891f6`. The pass rule is the same. Cost: $0.

## 2026-12-16: Result — top-of-book cancels and modifies are rejected (S3)

Run once, on commit `919b3e8`. Cost: $0.

| Data | Records | Result |
|---|---:|---|
| CL 2026-11-12 | 4,485,882 | **PASS** |
| SR3 2026-11-12 | 1,010,898 | **PASS** |
| XNAS.ITCH CAR 2026-04-22 | 740,617 | **PASS** |

## 2026-12-16: Registration — Rust book against the Python book (R1, R2)

These are checks R1 and R2 of `rust_core_brief.md`, for the order book only. R1 is repeated with MBP generation in step 4. The reference is the Python book, not Databento, so a pass says the two engines agree and nothing more.

**Method.** `tests/engine_compare.py` replays the same events through both. The Python book gets events mapped one message at a time, and the Rust book gets them in batches, so the batch mapping is tested as well. All files are owned, so the cost is $0.

At every `is_last` event these must be equal:
- the top ten levels (price, size, count) of the book the event belongs to
- the best bid and ask across publishers

At the end of every batch, every resting order must be equal: side, price, order ID, size, top-of-book mark and priority order.

| # | Data | Batches |
|---|---|---|
| R1 | 10,000 seeded random streams of 400 events, two instruments and three publishers, including invalid events | Random sizes from 0 to 400 |
| R2 | ES 2025-12-01, XNAS.ITCH CAR 2026-04-22, CL and ZN 2026-11-12 | 100,000 messages |

**Pass rule.** 0 differences. In R1, both engines must also reject the same events at the same row. In R2, neither may reject anything. Each runs once, on the commit that adds this entry.

## 2026-12-16: Results — Rust book against the Python book (R1, R2)

Run once each, on commit `f647630`. Cost: $0.

| Check | Data | Events | Records compared | Differences | Result |
|---|---|---:|---:|---:|---|
| R1 | 10,000 random streams | 4,000,000 | 713,438 | 0 | **PASS** |
| R2 | ES 2025-12-01 | 14,358,739 | 12,130,755 | 0 | **PASS** |
| R2 | CL 2026-11-12 | 4,485,882 | 3,160,642 | 0 | **PASS** |
| R2 | ZN 2026-11-12 | 7,035,925 | 5,310,914 | 0 | **PASS** |
| R2 | XNAS.ITCH CAR 2026-04-22 | 740,617 | 534,506 | 0 | **PASS** |

In R1, both engines rejected the same 49,277 events at the same rows. In R2, neither rejected anything. Every resting order also matched at the end of every batch.

**What this supports.** The Rust book behaves as the Python book does on these streams. Each real file has one instrument and one publisher and no top-of-book updates, so those cases are covered only by the random streams and the exhaustive search. MBP generation is not in Rust yet.

## 2026-12-16: Registration — Rust MBP generation against Python (R1 repeated, R3, R4)

These are the remaining checks of `rust_core_brief.md`. The reference is the Python `MbpBuilder`, not Databento. The Rust builder ports the closing-record rule as it stands at `9c91abb`, which is known to fail against Databento on the 2026-11-12 files; on those days Rust must produce the same wrong records. A pass is not evidence about the emission rules.

**Method.** `tests/engine_compare.py`, batches of 100,000 messages for files. All files are owned, so the cost is $0.

| # | Data | Compared |
|---|---|---|
| R1 | 10,000 random streams of 400 events, as before but with more trades and end-of-event markers | Everything in the earlier R1, plus every field of every MBP update at depths 1, 3 and 10 |
| R3 | CL 2026-03-11; CL, ZN and SR3 2026-11-12; each at MBP-1 and MBP-10 | Every byte of every generated Databento record |
| R4 | NQ 2026-10-14 at MBP-1 | The same |

**Pass rule.** 0 differences and equal record counts. Each runs once, on the commit that adds this entry.

## 2026-12-16: Results — Rust MBP generation against Python (R1 repeated, R3, R4)

Run once each, on commit `3bd55ed`. Cost: $0.

| Check | Data | Records compared | Differences | Result |
|---|---|---:|---:|---|
| R1 | 10,000 random streams, books | 750,332 | 0 | **PASS** |
| R1 | The same streams, MBP at depths 1, 3 and 10 | 2,027,723 | 0 | **PASS** |
| R3 | CL 2026-03-11 MBP-1 | 2,791,398 | 0 | **PASS** |
| R3 | CL 2026-03-11 MBP-10 | 3,983,710 | 0 | **PASS** |
| R3 | CL 2026-11-12 MBP-1 | 2,316,485 | 0 | **PASS** |
| R3 | CL 2026-11-12 MBP-10 | 3,033,375 | 0 | **PASS** |
| R3 | ZN 2026-11-12 MBP-1 | 4,031,858 | 0 | **PASS** |
| R3 | ZN 2026-11-12 MBP-10 | 5,282,673 | 0 | **PASS** |
| R3 | SR3 2026-11-12 MBP-1 | 633,822 | 0 | **PASS** |
| R3 | SR3 2026-11-12 MBP-10 | 733,544 | 0 | **PASS** |
| R4 | NQ 2026-10-14 MBP-1 | 15,651,499 | 0 | **PASS** |

In R1, both engines rejected the same 41,458 events at the same rows. The 2026-11-12 record counts equal those of U1-U6, so Rust also reproduces the output that fails against Databento.

**What this supports.** Rust generates the same 38,458,364 records as Python on these files, to the byte. It says nothing new about whether those records match Databento's.

## 2026-12-16: Registration — benchmark (B1)

This is the stop rule of `rust_core_brief.md`.

**Method.** `tools/benchmark.py`, best of three rounds, one thread, on an otherwise idle machine. Each time runs from the file on disk to the finished result, including decoding. The release build is used.

**Gate.** MBP-1 generation in Rust on CL 2026-11-12 takes at most 1,225 ns per message, a tenth of the 12,255 ns measured for Python before any Rust was written. If it does not, Rust does not ship until the reason is understood.

**Also reported, not gated.** The book and MBP-10 on the same file, the Python times measured again, and the same table for ES 2025-12-01.

## 2026-12-16: Result — benchmark (B1)

Run once, on commit `342e068`. Intel Core i7-8650U, Windows 11, Python 3.12.10. Best of three rounds, one thread, from the file on disk to the finished result.

**Gate: PASS.** Rust generates MBP-1 for CL 2026-11-12 in 439 ns per message. The limit was 1,225 ns.

| Data | Task | Python | Rust | Speedup |
|---|---|---:|---:|---:|
| CL 2026-11-12, 4,485,882 messages | Book | 4,083 ns (18.3s) | 239 ns (1.1s) | 17x |
| | MBP-1 | 11,786 ns (52.9s) | 439 ns (2.0s) | 27x |
| | MBP-10 | 34,581 ns (155.1s) | 1,341 ns (6.0s) | 26x |
| ES 2025-12-01, 14,358,739 messages | Book | 4,286 ns (61.5s) | 271 ns (3.9s) | 16x |
| | MBP-1 | 13,476 ns (193.5s) | 521 ns (7.5s) | 26x |
| | MBP-10 | 41,174 ns (591.2s) | 1,551 ns (22.3s) | 27x |

Times are per message. These are single-machine figures on a laptop processor; other machines will differ.

## 2026-12-16: Registration — validator on the Rust engine (W1)

**Change.** `python -m mbobook.databento.validate --engine rust` generates the records in Rust and compares them as arrays. The default is still the Python engine. No emission rule has changed.

**Test.** Run it once on each of the 13 file pairs of G1-G7 and U1-U6, and compare with the output saved from those runs, which used the Python validator.

**Pass rule.** For every pair the record counts, the number of differing records, the count for each field, and the first ten examples in full are equal to the saved output. The U tests must therefore fail in exactly the same way. Cost: $0.

## 2026-12-16: Result — validator on the Rust engine (W1)

Run once, on commit `e146250`. Cost: $0. **PASS:** all 13 reports equal the saved ones, including every field count and example.

| Pairs | Outcome against Databento, as before | Report |
|---|---|---|
| G1-G7 | Pass, 0 differing records | Same |
| U1-U6 | Fail | Same counts, fields and examples |

Comparing all 13 pairs took 146 seconds in total, with the slowest (G7, ES MBP-10) at 34 seconds. The saved runs took between 48 and 4,141 seconds each. They ran up to four at a time, so the two sets of times are not a fair benchmark; B1 is.

This reruns known results with a faster tool. It adds no evidence about the emission rules.

## 2026-12-17: Databento's answer on closing records

Databento calls these **channel flush** records. In summary:

- They are intentional. One is published at the end of an event when nothing else in the event carried `F_LAST`.
- Their `action` should be `N`. Repeating the action, price and size of an earlier order is a bug, at both depths.
- An event whose order changes leave the book unchanged should get one too. Their absence on 2026-11-12 is another bug, which is being worked on.
- The MBP-1 bug is tracked in [public issue 164](https://issues.databento.com/roadmap/glbxmdp3-mbp-channel-flush-events-with-no-change-to-the-book-carry-incorrect-actionpricesize-in-historical-data), which says that live data is not affected. A comment there dated 8 September says a fix is deployed for data from 2026-09-05, and that earlier data will be regenerated later.

**What this means here.** The closing-record rule at `9c91abb` reproduced a vendor bug. The fix is also partial: our 2026-11-12 files are dated after it, yet no MBP-10 flush record and not every MBP-1 flush record is right.

| Files | Flush records | Right in MBP-1 | Right in MBP-10 | Missing from both |
|---|---:|---:|---:|---:|
| CL 2026-03-11 | 13,651 | 0 | 0 | 0 |
| CL 2026-11-12 | 2,477 | 2,365 | 0 | 238 |
| ZN 2026-11-12 | 235 | 233 | 0 | 22 |
| SR3 2026-11-12 | 46 | 45 | 0 | 0 |

"Right" means action and side `N`, no price, size 0 and depth 0.

## 2026-12-17: Registration — intended flush rule, and flush records set aside (X1, X2)

**Rule change, in both engines.** The generator now follows what Databento says it intends, not what today's files contain. An end-of-event marker that closes an event containing a trade, and that leaves the output levels unchanged, publishes a record with the marker's own fields: action and side `N`, no price, size 0, depth 0. This replaces the closing-record rule, including its ten-level test. Fills are no longer held for later use.

**Our reading, not confirmed.** When only levels below the output depth changed, today's files have no flush record. That is 92 events in MBP-1 over the four days above. Databento's description implies there should be one, so one is generated.

**Validator change.** The strict comparison of all records stays and still decides the exit code. A second comparison sets flush records aside in both streams. In either stream, a flush record is one that is not a trade, is not part of a snapshot, and has the same levels as the previous record for that instrument and publisher. Every other record must still match in every field. Flush records are counted: generated, in the reference, in both (same instrument, publisher, timestamps and sequence), and identical in every field.

**X1: the 13 file pairs of G1-G7 and U1-U6.** Pass rule: with flush records set aside, equal counts and 0 differing records on every pair. U2, U3 and U4 were never traced, so this is a real test of the claim that only flush records are wrong there. Expected flush counts, derived from the raw files before the code was written:

| Pair | Generated | Reference | In both | Identical |
|---|---:|---:|---:|---:|
| G1 CL MBP-1 March | 13,729 | 13,651 | 13,651 | 0 |
| G2 CL MBP-10 March | 13,651 | 13,651 | 13,651 | 0 |
| U1 CL MBP-1 November | 2,727 | 2,477 | 2,477 | 2,365 |
| U2 CL MBP-10 November | 2,715 | 2,477 | 2,477 | 0 |
| U3 ZN MBP-1 November | 259 | 235 | 235 | 233 |
| U4 ZN MBP-10 November | 257 | 235 | 235 | 0 |
| U5 SR3 MBP-1 November | 46 | 46 | 46 | 45 |
| U6 SR3 MBP-10 November | 46 | 46 | 46 | 0 |
| G3-G7 | 0 | 0 | 0 | 0 |

A count that differs from this table is reported as a wrong prediction, separately from the pass rule. The strict comparison should pass on G3-G7 and fail on the rest.

**X2: engine equivalence.** R1, R3 and R4 are repeated with the same data and pass rule, because both engines changed.

**Scope.** All of these are development files. Cost: $0.

## 2026-12-17: Review of Databento's public notices

Read from public pages: the first page of each status on the [issue tracker](https://issues.databento.com/roadmap) (39 of 175 issues) and what a search found. The rest of the list was not read.

**The `N` end-of-event marker is documented.** A [post of 7 July 2026](https://databento.com/blog/cme-normalization-changes-2026-07) announced it: from August 2026 the end of an event is a separate record with `action = N` and `F_LAST`, applied to the full history. This log inferred it from the data on 2026-12-15 (rule 5). It is the likely cause of the August modification dates.

**Issues that could affect this project, none of which touches a file used so far:**

| Issue | Effect |
|---|---|
| #155, open: no `F_SNAPSHOT` on the CME restatement on Sundays since 2025-12-07 | Order priority within a level is wrong until the snapshot on Monday at 00:00 UTC, and the snapshot rule would not apply. Do not use Sunday sessions for tests. |
| #113, open: on some US equities feeds, all of the `T`, `F` and `C` records of one execution carry `F_LAST` | The book is marked consistent before the cancel is applied. The XNAS file used here may be affected. The checks on it compare two engines with each other, so their results stand. |
| #179, closed: gap on 2026-10-05, affecting the rest of that week | Avoid for tests. 2026-10-14 is the following week. |
| #168, closed: degraded data on 2026-07-30 | Avoid for tests. |

## 2026-12-17: Result — intended flush rule, and flush records set aside (X1)

Run once, on commit `d1959fe`, with the Rust engine. Cost: $0. **PASS on all 13 pairs.**

| Pair | Records without flush records | Differing | All records |
|---|---:|---:|---|
| G1 CL MBP-1 2026-03-11 | 2,777,747 | 0 | Fail |
| G2 CL MBP-10 2026-03-11 | 3,970,059 | 0 | Fail |
| G3 ES MBP-1 2025-12-01 | 9,336,159 | 0 | Pass |
| G4 ES MBP-1 2026-02-06 | 10,307,626 | 0 | Pass |
| G5 NQ MBP-1 2026-01-09 | 9,417,340 | 0 | Pass |
| G6 NQ MBP-1 2026-10-14 | 15,651,499 | 0 | Pass |
| G7 ES MBP-10 2026-02-06 | 13,310,146 | 0 | Pass |
| U1 CL MBP-1 2026-11-12 | 2,313,770 | 0 | Fail |
| U2 CL MBP-10 2026-11-12 | 3,030,660 | 0 | Fail |
| U3 ZN MBP-1 2026-11-12 | 4,031,601 | 0 | Fail |
| U4 ZN MBP-10 2026-11-12 | 5,282,416 | 0 | Fail |
| U5 SR3 MBP-1 2026-11-12 | 633,776 | 0 | Fail |
| U6 SR3 MBP-10 2026-11-12 | 733,498 | 0 | Fail |

All 52 flush counts equal the predictions in the registration.

**What this supports.** On these files, flush records are the only ones that differ from Databento's: 80,796,297 other records match in every field. That includes U2, U3 and U4, which had never been traced. The six failures of U1-U6 are therefore fully explained by flush records, which Databento has confirmed it fills in wrongly.

**What it does not.** These are development files. "Without flush records" was defined after seeing them, so the claim needs its own held-out day. No result here covers venues other than GLBX.MDP3, files with several instruments, or Sunday sessions.

## 2026-12-17: Result — engine equivalence after the flush rule (X2)

Run once, on the code of commit `d1959fe`. Cost: $0. **PASS:** 0 differences.

| Check | Data | Records compared |
|---|---|---:|
| R1 | 10,000 random streams: books / MBP at depths 1, 3 and 10 | 750,332 / 2,031,310 |
| R3 | CL 2026-03-11 MBP-1 / MBP-10 | 2,791,476 / 3,983,710 |
| R3 | CL 2026-11-12 MBP-1 / MBP-10 | 2,316,497 / 3,033,375 |
| R3 | ZN 2026-11-12 MBP-1 / MBP-10 | 4,031,860 / 5,282,673 |
| R3 | SR3 2026-11-12 MBP-1 / MBP-10 | 633,822 / 733,544 |
| R4 | NQ 2026-10-14 MBP-1 | 15,651,499 |

Rust and Python generate the same 38,458,456 records, to the byte. The MBP-1 counts are higher than before the rule change by 78 (CL March), 12 (CL November) and 2 (ZN), the events where only levels below the best price changed.

**Decision, 2026-12-17.** No more data will be bought for this project. The claim that only flush records differ therefore rests on development files and has no held-out confirmation.

## 2026-12-17: Commit IDs changed

Before first publication, every commit was rewritten to change the author's email address. The contents, dates and messages are unchanged, but every commit ID changed. The IDs cited in the entries above are the old ones; [commit_ids.md](commit_ids.md) maps each to its new ID.

## 2026-12-17: Registration — the full book against Databento's daily snapshots (K1, K2, K3)

**Claim under test.** After replaying a day of MBO, the book holds exactly the resting orders that Databento says are resting. Until now every check of the book went through MBP-1 or MBP-10, which see at most ten levels and only their totals and counts. This one compares every order at every depth.

**Reference.** GLBX.MDP3 MBO starts each UTC day with a snapshot: a Clear record (`action = R`), then one Add per resting order, all with `F_SNAPSHOT`. When a file spans a midnight, the next day's snapshot appears partway through it, after a full session of live records. The book before that Clear can therefore be compared with the snapshot's Adds. The snapshot comes from the venue's own restatement of the book, not from replaying records, so it shares nothing with mbobook.

**What has been seen so far.** Only where the snapshot runs are, in one file (CLH2, 2022-02-15 to 2022-02-16): a Clear and 1,976 Adds at 2022-02-15 00:00, and a Clear and 2,001 Adds at 2022-02-16 00:00, at row 5,452,737. No book has been built or compared on any of these files.

**Definitions.**

- The *snapshot* at a boundary is the first Clear with `F_SNAPSHOT` whose `ts_recv` is at or after that UTC midnight, together with the unbroken run of `F_SNAPSHOT` records that follows it. Its Adds give the *reference*: `order_id`, side, price and size of each order.
- The *book under test* is the book after the last record before that Clear. The whole file is replayed from its first record, using the normal `apply`. The reference is built directly from the raw Add records, not with `mbobook.book`.
- A boundary is *untestable* if the file has no such snapshot.

**K1: the order set (pass rule, Python engine).** At every boundary, the book under test and the reference hold the same set of `order_id`s, and each order has the same side, price and size in both. The pass rule is 0 orders missing, 0 extra and 0 different, and no `BookError` anywhere in any file. Equal orders imply equal levels at every depth, so level totals and counts are not checked separately.

**K2: the Rust engine (pass rule).** The same comparison with the Rust engine (`mbobook.rust.Market.get_orders`) also passes K1. At every boundary its orders equal the Python book's in content and in order: side, price, then queue position.

**K3: queue order (reported, not gated).** For each price level, the order of the reference's Adds is compared with the book's queue order. The count of levels where they differ is reported. This is not a pass rule, because Databento's documentation does not say that snapshot Adds come in priority order. K3 can show agreement but cannot show a fault.

**Also reported for each boundary:**
- the records replayed since the previous Clear, which is the stretch the comparison covers
- whether the last record before the Clear carries `F_LAST`
- the number of Modify records for an order ID the book does not hold, outside snapshot runs
- the number of other Clear records in the file

The book turns an unknown-ID Modify into an Add, as Databento's own example does. That is not gated. A Modify carries the order's full side, price and size, so it cannot hide a missing order from K1. It can only affect queue order, which K3 covers.

**Verdict.** Each boundary is PASS, FAIL or UNTESTABLE. K1 and K2 pass only if all 27 boundaries pass. If some are untestable and none fails, the verdict is INCOMPLETE, with the count tested.

**Data: the 27 boundaries.** Every owned MBO file that spans a UTC midnight. All are single CL futures contracts, requested by instrument ID, and no mbobook test has used them before. Each file starts at 00:00 UTC on its first day and ends at 21:00 or 22:00 UTC the next day. The boundary is the midnight between them. Cost: $0.

| # | Boundary (00:00 UTC) | Day | Contract | Instrument ID | Modified | SHA-256 |
|---:|---|---|---|---:|---|---|
| 1 | 2022-01-20 | Thu | CLH2 | 237359 | 2026-09-04 | `1c8405e42c1ecb62ea983396d7aa23f0b28eb0566bceffb76dfc84060c4b30be` |
| 2 | 2022-02-16 | Wed | CLH2 | 237359 | 2026-09-04 | `24a507eca42e91c2803e267ff6c84458606ec2623d411f14e586f2cca8fd4b3c` |
| 3 | 2022-02-17 | Thu | CLH2 | 237359 | 2026-08-31 | `7806667df725e1fe5894e9de9fbc98f7cad834652f2d993fe19f0e255613452a` |
| 4 | 2022-05-02 | Mon | CLM2 | 351646 | 2026-08-31 | `0fdd48c43de5f6745cde3474da3526fc840731388604ad8316df9b4602b64f47` |
| 5 | 2022-06-28 | Tue | CLQ2 | 267259 | 2026-08-31 | `a1ff0e429ec0a24089df9cc84cb202c5f60fbfaba8cd27dd14166ab132d9f9cb` |
| 6 | 2022-08-10 | Wed | CLU2 | 660803 | 2026-08-31 | `2af88558c27d693a86e324a6f1125fd0513efa053200e242b8a5366fba648d51` |
| 7 | 2022-09-27 | Tue | CLX2 | 248412 | 2026-08-31 | `a2a5d40fb73468e00f0370fd6e9d25c03381c48cf917d8157cc058774102899b` |
| 8 | 2022-11-23 | Wed | CLF3 | 93419 | 2026-08-31 | `bfd64ce83393f95a2b4f687a342bb855ba432a7a63ba6ec4d70ce4010dbf2891` |
| 9 | 2022-12-08 | Thu | CLF3 | 93419 | 2026-09-01 | `3f30b111b473a3b209793fababd42710801822a46beb64593db833f54cf70e10` |
| 10 | 2023-01-04 | Wed | CLG3 | 255319 | 2026-08-31 | `19b9065b0fde886e10960b4242fec07f755e71e91258f2954be665333fa47b62` |
| 11 | 2023-01-17 | Tue | CLG3 | 255319 | 2026-08-30 | `a4d528ed23ea5afca967a70d3cda7e0c3997987fecf5e24962fd054f16c27be1` |
| 12 | 2023-01-24 | Tue | CLH3 | 701062 | 2026-08-30 | `6d9112b8e96c94b4e8b768e99125962a8c1811e140bcdf595947d5336ce2222c` |
| 13 | 2023-03-13 | Mon | CLJ3 | 478168 | 2026-08-31 | `d9367286d01e598f63f8534896209104af150763327588acb72d60f58c0f360d` |
| 14 | 2023-05-23 | Tue | CLN3 | 679928 | 2026-08-31 | `4a4f508dea3af1e76f3ecdfe6b74075b55727ceaf24a39b5b1251f9e6f93fad7` |
| 15 | 2023-07-07 | Fri | CLQ3 | 487604 | 2026-08-31 | `af499e6a760f24b619afae124a66e02a545deac8ac8d973a66ab96195a703f46` |
| 16 | 2023-08-21 | Mon | CLV3 | 72299 | 2026-08-30 | `18b001e4bce5187d00cd53c066f98af083372a740772fdae4f5c449279b1f19c` |
| 17 | 2023-11-02 | Thu | CLZ3 | 215236 | 2026-08-31 | `1780a67ef828db5afdd0f856e49295f866d115e98175be6c5cec26b2820b7bd5` |
| 18 | 2023-11-06 | Mon | CLZ3 | 215236 | 2026-08-31 | `5741e5a39b466a1a11edf6487d07cb63178006791d4de8a7f1a3cab6af6ad82b` |
| 19 | 2023-12-28 | Thu | CLG4 | 686071 | 2026-08-31 | `ebc86f4f1f89cd5f41b267d2eced1722646c8dbea1743cc119d3812cbd427815` |
| 20 | 2024-01-09 | Tue | CLG4 | 686071 | 2026-08-29 | `6016dc31c1b419821d0c4b971a54f2196273f9a5f9485d674b07341f21d94a69` |
| 21 | 2024-01-25 | Thu | CLH4 | 463194 | 2026-08-29 | `43ab447fbf0216221a483c547509c7e2b5be3b18492c0683e88eb2d1b0779650` |
| 22 | 2024-02-14 | Wed | CLH4 | 463194 | 2026-08-29 | `8e68991e6f95ff3d81fa40f7d53b793a6e4017bd37036fab6ea6d48a93b61643` |
| 23 | 2024-02-28 | Wed | CLJ4 | 270851 | 2026-08-28 | `21ae02ed1514156e9041d61e34c0369e3b7b7ece82025a01c177694eae490178` |
| 24 | 2024-03-22 | Fri | CLK4 | 109044 | 2026-08-29 | `9604baf3c6f69aa548bc59d3e5b1f361a71a90753c3a48741e792b5f864232a0` |
| 25 | 2024-04-29 | Mon | CLM4 | 320510 | 2026-08-29 | `7efd5281e708b25bff7f93e385507c6bb91e8eab37777bca504e2bcd8c97741a` |
| 26 | 2024-05-10 | Fri | CLM4 | 320510 | 2026-08-29 | `eb028980e49a4c131d274b5b153897a0af27312db55269ed15f2909967615f31` |
| 27 | 2024-06-05 | Wed | CLN4 | 200430 | 2026-08-29 | `f89cfe777e6df21743ad5454ad817625b82eeb0b7b569dd4ecf4dd47d444c4d5` |

"Modified" is the latest date Databento reports for the file's days, from the audit run on 2026-12-17. All 27 files were downloaded on 2026-10-23, after that date.

**Vintages.**

- **The files are all current.** The 2026-12-17 audit marks all 27 `current`. Each was downloaded after Databento's August 2026 reprocess, so each has the separate `N` end-of-event record. The book ignores `N` records, and the comparison does not depend on `F_LAST`, so this affects only the `F_LAST` count reported above.
- **Vintage is checked again before the run.** The audit is rerun first. Any file then marked `stale` or `uncertain` is still run, but it is reported separately and left out of the K1 and K2 verdicts. The validator prints each file's SHA-256, and a result applies only to the file with that hash.
- **The channel-flush fix does not apply.** It concerns MBP records, which this test does not use. Its cutover (2026-09-05) is also later than every day here.

**Known issues.** No day here is on the degraded list (2025-09-17, 2025-09-24, 2025-11-28) or covered by issues #168, #179 or #155. Issue #155 concerns Sunday restatements, but only since 2025-12-07. Five boundaries (4, 13, 16, 18, 25) are on a Monday, with a book built from the Sunday open; they are also reported as a group. The earlier review read only 39 of the tracker's 175 issues, so an issue covering 2022-2024 CL MBO could exist unseen.

**If K1 fails.** No more data will be bought, so any fix would be checked on these same files. A result after a fix will be labeled a development result, not a held-out one.

**Code.** A new script, `tools/snapshot_check.py`, is written after this commit. It runs once, on the commit that adds it, and that commit ID is recorded with the result.

## 2026-12-18: Result — the full book against Databento's daily snapshots (K1, K2, K3)

Run once, on commit `a64d5ea`, with `tools/snapshot_check.py --jobs 4`. Cost: $0. Before the run, the audit was repeated and all 27 files were still `current`, so none was set aside. Every file's SHA-256 matched the registered table.

**K1: PASS. K2: PASS.** All 27 boundaries pass; none was untestable.

| | Count |
|---|---:|
| MBO records replayed | 204,722,340 |
| Records between the previous Clear and a boundary (the stretch compared) | 91,941,772 |
| Orders compared (snapshot Adds) | 53,051 |
| Orders missing, extra or different, Python / Rust | 0 / 0 |
| Books where Rust differs from Python | 0 |
| `BookError`, Python / Rust | 0 / 0 |
| Price levels compared for queue order (K3) | 19,659 |
| Levels whose queue order differs (K3) | 0 |

Per boundary, the snapshot held between 1,368 and 2,764 orders.

**Also reported.**
- At every boundary the snapshot Clear has `ts_recv` exactly 00:00:00 UTC. The snapshot runs contain only Adds after the Clear.
- The record before each Clear carries `F_LAST`.
- No file has a Modify for an unknown order ID outside snapshot runs, or a Clear other than the file's first record and its boundary.
- The 22 boundaries on Tuesday to Friday each compare a session of 1,904,950 to 6,019,200 records.
- The five Monday boundaries (4, 13, 16, 18, 25) compare much less: 31,192 to 120,545 records. Each file starts with Sunday's 00:00 snapshot, so only the Sunday evening session lies between it and Monday's.

**What this supports.** On these 27 days, both engines rebuild Databento's GLBX book exactly at every depth after a session of live records: every order, with its side, price and size. The comparison is against the venue's restatement, not against anything derived from mbobook. These files had never been used by mbobook, and no rule was changed for them, so this is a held-out result.

**K3.** Queue order agreed at every level. That is consistent with snapshot Adds being listed in priority order, and with the book keeping priority correctly. But Databento does not document the snapshot's order, so it stays a reported observation, not a passed test.

**What it does not cover.**
- Venues other than GLBX.MDP3, and products other than CL futures.
- Days after 2024-06-05, including the period of issue #155 (Sunday restatements since 2025-12-07).
- Files holding several instruments.
- The book at any time other than 00:00 UTC.
- The order-level state of anything outside the book, such as fills and trades.
