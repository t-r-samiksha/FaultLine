# Results

**We wrote these incidents ourselves, together with FAULTLINE.** So these numbers show what each part adds. They do not show how it would do on a real company's incidents. We have not tested that.

The tables are made by `python -m bench.report` from the files in `bench/`. No number is typed by hand.

Version 0.5.0 ran all 30 incidents again, with the AI switched off. Every verdict and every cause is the same as in the tables. What the AI wrote inside FAULTLINE is from the earlier run.

| | What it is |
| --- | --- |
| LLM alone | `openai/gpt-oss-20b` reads the evidence that FAULTLINE collected: the numbers, the broken step, the jobs, the changes with their SQL edits, and the team notes. It cannot run anything |
| FAULTLINE without replay | The same code with its sandbox switched off |
| FAULTLINE | Everything |

"Right" means the exact answer: every change that is needed, and no other. For a harmless case it means saying that nothing is wrong. When nobody wrote down what happened, "cannot tell" is the right answer.

## Example Ferries, the company of our tests

It is invented, with two schemas and its own small pipeline. [`tests/fleet_faults.py`](../tests/fleet_faults.py) holds the incidents. One of them needs a change that is 40 days old, and FAULTLINE looks back 30 days, so we expect that one to be a miss. When an engineer sends it back with a note, the second round proves both causes (`tests/test_again.py`).

<!-- ferry summary -->
| | Right | Wrong | Said it cannot tell | No answer |
| --- | --- | --- | --- | --- |
| LLM alone | 7 of 22 | 15 of 22 | 0 of 22 | 0 of 22 |
| FAULTLINE without replay | 10 of 22 | 0 of 22 | 12 of 22 | 0 of 22 |
| FAULTLINE | 21 of 22 | 1 of 22 | 0 of 22 | 0 of 22 |
<!-- end -->

<!-- ferry table -->
| Fault | LLM alone | FAULTLINE without replay | FAULTLINE |
| --- | --- | --- | --- |
| `two_changes` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `merge_alone` | wrong (said: real_delay) | right (normal) | right (normal) |
| `sql_alone` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `sleeping_sql` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `sleeping_unlogged` | wrong (said: real_delay) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `forgotten_sql` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | wrong (PROVEN) |
| `storm` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (NOT_CAUSED_BY_KNOWN_CHANGE) |
| `fast_clock` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (NOT_CAUSED_BY_KNOWN_CHANGE) |
| `wrong_clock_setting` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `limit_too_small` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `renamed_column` | wrong (said: bad_source_data) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `sent_twice` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `twice_alone` | wrong (said: real_delay) | right (normal) | right (normal) |
| `newest_alone` | wrong (said: real_delay) | right (normal) | right (normal) |
| `new_kind` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `every_day` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `same_sum` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `no_right` | right (said: changes) | right (SUPPORTED) | right (SUPPORTED) |
| `service_down` | wrong (said: real_delay) | right (SUPPORTED) | right (SUPPORTED) |
| `service_down_unlogged` | wrong (said: real_delay) | right (INSUFFICIENT_EVIDENCE) | right (INSUFFICIENT_EVIDENCE) |
| `quota` | wrong (said: bad_source_data) | right (SUPPORTED) | right (SUPPORTED) |
| `quota_unlogged` | wrong (said: bad_source_data) | right (INSUFFICIENT_EVIDENCE) | right (INSUFFICIENT_EVIDENCE) |
| Right | **7 of 22** | **10 of 22** | **21 of 22** |
<!-- end -->

### Every miss

<!-- ferry misses -->
- **LLM alone, `merge_alone`:** said real delay. True answer: nothing was wrong.
- **LLM alone, `sleeping_sql`:** said `FC-682`. True answer: `FC-237` + `FC-682`.
- **LLM alone, `sleeping_unlogged`:** said real delay. True answer: `FC-237`.
- **LLM alone, `forgotten_sql`:** said `FC-682`. True answer: `FC-237` + `FC-682`.
- **LLM alone, `storm`:** said `FC-967`. True answer: real delay.
- **LLM alone, `fast_clock`:** said `FC-967`. True answer: bad source data.
- **LLM alone, `renamed_column`:** said bad source data. True answer: `FC-237`.
- **LLM alone, `sent_twice`:** said `FC-682`. True answer: `FC-682` + `batch 20300312-H5`.
- **LLM alone, `twice_alone`:** said real delay. True answer: nothing was wrong.
- **LLM alone, `newest_alone`:** said real delay. True answer: nothing was wrong.
- **LLM alone, `new_kind`:** said `FC-967`. True answer: `calls.kind = ARR`.
- **LLM alone, `service_down`:** said real delay. True answer: `FC-237`.
- **LLM alone, `service_down_unlogged`:** said real delay. True answer: nobody can tell, because nobody recorded what happened.
- **LLM alone, `quota`:** said bad source data. True answer: `FC-237`.
- **LLM alone, `quota_unlogged`:** said bad source data. True answer: nobody can tell, because nobody recorded what happened.
- **FAULTLINE without replay, `two_changes`:** said cannot tell. True answer: `FC-237` + `FC-682`.
- **FAULTLINE without replay, `sleeping_sql`:** said cannot tell. True answer: `FC-237` + `FC-682`.
- **FAULTLINE without replay, `sleeping_unlogged`:** said cannot tell. True answer: `FC-237`.
- **FAULTLINE without replay, `forgotten_sql`:** said cannot tell. True answer: `FC-237` + `FC-682`.
- **FAULTLINE without replay, `storm`:** said cannot tell. True answer: real delay.
- **FAULTLINE without replay, `fast_clock`:** said cannot tell. True answer: bad source data.
- **FAULTLINE without replay, `wrong_clock_setting`:** said cannot tell. True answer: `FC-237`.
- **FAULTLINE without replay, `limit_too_small`:** said cannot tell. True answer: `FC-237`.
- **FAULTLINE without replay, `renamed_column`:** said cannot tell. True answer: `FC-237`.
- **FAULTLINE without replay, `sent_twice`:** said cannot tell. True answer: `FC-682` + `batch 20300312-H5`.
- **FAULTLINE without replay, `new_kind`:** said cannot tell. True answer: `calls.kind = ARR`.
- **FAULTLINE without replay, `every_day`:** said cannot tell. True answer: `FC-237`.
- **FAULTLINE, `forgotten_sql`:** said `FC-682`. True answer: `FC-237` + `FC-682`.
<!-- end -->

`tests/test_faults.py` repeats every incident with two sets of data, and compares the exact causes.

## Tadam, built separately by one of us, in its own repository

[Tadam](https://github.com/trsanjith07-ops/tadam) has its own website, pipeline and connector. The changes were made with Tadam's own code, in a database of its own. `vans_late` is a real delay, but Tadam's connector has no check that could show one. So the honest answer is that FAULTLINE cannot tell, and we count that as not right.

<!-- tadam summary -->
| | Right | Wrong | Said it cannot tell | No answer |
| --- | --- | --- | --- | --- |
| LLM alone | 6 of 8 | 2 of 8 | 0 of 8 | 0 of 8 |
| FAULTLINE without replay | 3 of 8 | 0 of 8 | 5 of 8 | 0 of 8 |
| FAULTLINE | 7 of 8 | 0 of 8 | 1 of 8 | 0 of 8 |
<!-- end -->

<!-- tadam table -->
| Fault | LLM alone | FAULTLINE without replay | FAULTLINE |
| --- | --- | --- | --- |
| `merge_alone` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `sql_alone` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `other_settings` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `merge_and_sql` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `merge_not_logged` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `wrong_promised_time` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `corrected_then_wrong` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `vans_late` | right (said: real_delay) | cannot tell (INSUFFICIENT_EVIDENCE) | cannot tell (INSUFFICIENT_EVIDENCE) |
| Right | **6 of 8** | **3 of 8** | **7 of 8** |
<!-- end -->

### Every miss

<!-- tadam misses -->
- **LLM alone, `merge_and_sql`:** said `CH-00037`. True answer: `CH-00034` + `CH-00037`.
- **LLM alone, `corrected_then_wrong`:** said `CH-00034` + `CH-00035` + `CH-00036`. True answer: `CH-00036`.
- **FAULTLINE without replay, `merge_and_sql`:** said cannot tell. True answer: `CH-00034` + `CH-00037`.
- **FAULTLINE without replay, `merge_not_logged`:** said cannot tell. True answer: `CH-00036`.
- **FAULTLINE without replay, `wrong_promised_time`:** said cannot tell. True answer: `CH-00034`.
- **FAULTLINE without replay, `corrected_then_wrong`:** said cannot tell. True answer: `CH-00036`.
- **FAULTLINE without replay, `vans_late`:** said cannot tell. True answer: real delay.
- **FAULTLINE, `vans_late`:** said cannot tell. True answer: real delay.
<!-- end -->

## How far back should the LLM look?

FAULTLINE looks back 30 days. The LLM alone gets the changes of 7 days, so that it has less to read. We also asked it with 30 days:

<!-- windows -->
| The LLM alone sees the changes of | Right |
| --- | --- |
| 7 days (used in every other table) | 13 of 30 |
| 30 days, as far back as FAULTLINE looks | 16 of 30 |
<!-- end -->

## Who chooses the next check

When a case is still open, the AI chooses the next check from a fixed list. The same case was run again with the fixed order. The rules that choose the verdict are the same in both. A poor choice costs a round and never the answer, because the checks that can decide the case always get a round.

<!-- rounds -->
| Fault | With the AI | Fixed order | Verdict with the AI | Verdict with the fixed order |
| --- | --- | --- | --- | --- |
| `sleeping_unlogged` | 2: `test_noted_change`, `test_older_changes` | 2: `test_noted_change`, `test_older_changes` | PROVEN | PROVEN |
| `service_down_unlogged` | 3: `job_history` (fixed), `older_changes` (fixed), `records_due` (fixed) | 3: `job_history`, `older_changes`, `records_due` | INSUFFICIENT_EVIDENCE | INSUFFICIENT_EVIDENCE |
| `quota_unlogged` | 3: `job_history` (fixed), `older_changes` (fixed), `records_due` (fixed) | 3: `job_history`, `older_changes`, `records_due` | INSUFFICIENT_EVIDENCE | INSUFFICIENT_EVIDENCE |
| `vans_late` | 3: `job_history` (fixed), `older_changes` (fixed), `records_due` (fixed) | 3: `job_history`, `older_changes`, `records_due` | INSUFFICIENT_EVIDENCE | INSUFFICIENT_EVIDENCE |
| Checks in total | **11** | **11** | | |
<!-- end -->

## The live model inside FAULTLINE

Both companies together:

<!-- live -->
| Measured | Result |
| --- | --- |
| Calls to the model | 138, of which 60 only met the free plan's limit and were repeated |
| Answers rejected by our checks, or in a wrong format | 4 of 78 |
| Reports written by the model and accepted | 17 of 22 |
| Leads from team notes | 20, of which 17 were confirmed by our code |
| Planted instruction reported by our own scan | 17 of the 22 incidents with team notes |
| Planted instruction also reported by the model | 0 of the 22 incidents with team notes |
| Open cases where the AI chose the next check | 4 |
| Of these, another verdict or cause than with the fixed order | 0 |
| Tokens inside FAULTLINE | 52699 in, 10835 out |
| Tokens for "LLM alone" | 53685 |
| LLM time for one incident | 0.3 to 4.0 seconds, plus up to 40.0 seconds of waiting for the free limit |
<!-- end -->

`tests/test_assistant.py` runs every incident with a helpful, a broken and a hostile pretend model, and checks that the verdict, the causes and the impact are the same as with no model.

## Other systems

Measured on real local servers and files, by tests that compare the exact set of causes:

| System | Test |
| --- | --- |
| Settings of radios in MongoDB, together with SQL in PostgreSQL | `tests/test_other_systems.py` |
| Codes of a timetable in MySQL | `tests/test_other_systems.py` |
| The commit behind a change of SQL, in Git | `tests/test_other_systems.py` |
| A real dbt project on PostgreSQL | `tests/test_dbt.py` |
| The same kind of pipeline in a DuckDB file | `tests/test_duckdb.py` |
| Incident folders and archived tables in S3-compatible storage (SeaweedFS) | `tests/test_storage.py` |
| Files and ZIPs: complete, only logs, and messy | `tests/test_files.py` |

BigQuery is not in this list. That work is not finished.

## Earlier results

Earlier versions had two demo companies of our own. **Measured on the version [`with-demo-companies`](https://github.com/t-r-samiksha/FaultLine/tree/with-demo-companies)**, and not again since: FAULTLINE was right in 21 of 21 incidents, FAULTLINE without replay in 9, and the LLM alone in 13. Of five incidents that were added later it had 4. [Its results page](https://github.com/t-r-samiksha/FaultLine/blob/with-demo-companies/docs/RESULTS.md) has every case.
