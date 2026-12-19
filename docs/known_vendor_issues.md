# Known vendor issues

Databento problems and changes that affect rebuilding books or generating MBP
data, and how mbobook handles each. **Check this file, and the file's vintage,
before concluding that mbobook or Databento is wrong.** Then check Databento's
[issue tracker](https://issues.databento.com/roadmap) and
[blog](https://databento.com/blog), which may have newer entries.

Last reviewed 2026-12-18. That review read the first page of each status on the
tracker (39 of 175 issues) and what a search found; the rest was not read.
Add new entries at the top of the table they belong in, with the date you
checked them.

## Changes to the data

| Change | Affects | What to do |
|---|---|---|
| **August 2026 reprocess.** Databento regenerated GLBX.MDP3 history. Among other things, the end of an exchange event became a separate `N` record with `F_LAST` ([post of 7 July 2026](https://databento.com/blog/cme-normalization-changes-2026-07)). | Every file downloaded before the reprocess. An MBO file from before it will not reproduce an MBP file from after it. | Compare only files downloaded together. Record each file's SHA-256 (the validator prints it) and the `last_modified_date` from `metadata.get_dataset_condition`. The book ignores `N`; `MbpBuilder` handles it as rule 5 in `mbobook/mbp.py`. |

## Bugs

| Issue | Status | Affects | Symptom in mbobook | Handling |
|---|---|---|---|---|
| [#164](https://issues.databento.com/roadmap/glbxmdp3-mbp-channel-flush-events-with-no-change-to-the-book-carry-incorrect-actionpricesize-in-historical-data): channel flush records in MBP carry an earlier order's action, price and size | Open. A fix is deployed for data from 2026-09-05; earlier data is to be regenerated later. Files dated after the fix are still partly wrong (`validation_log.md`, 2026-12-17). | GLBX.MDP3 MBP-1 and MBP-10, historical only | `validate` fails the strict comparison; the differences are flush records only. Events whose order changes leave the book unchanged are missing their flush record. | `MbpBuilder` generates what Databento says it intends: action and side `N`, no price, size 0. The validator reports a second comparison with flush records set aside. |
| #155: no `F_SNAPSHOT` on the CME restatement on Sundays | Open | GLBX.MDP3, Sunday sessions since 2025-12-07 | Order priority within a level can be wrong until Monday's 00:00 UTC snapshot. `MbpBuilder`'s snapshot rule does not apply. | None. Do not use Sunday sessions for tests. |
| #113: on some US equities feeds, all `T`, `F` and `C` records of one execution carry `F_LAST` | Open | Some US equities datasets | A book read at `is_last` can be read before the execution's cancel is applied. | None. Do not read the book at each `is_last` on these feeds without checking. |
| #179: gap on 2026-10-05, affecting the rest of that week | Closed | GLBX.MDP3 | Unknown | Avoid that week for tests. |
| #168: degraded data on 2026-07-30 | Closed | GLBX.MDP3 | Unknown | Avoid that day for tests. |

## How these were found

The flush-record bug cost a support inquiry that the public issue would have
answered: see `docs/validation_log.md`, 2026-12-16 and 2026-12-17. The
diagnosis order in [AGENTS.md](../AGENTS.md#when-output-disagrees-with-databento)
exists so that does not happen again.
