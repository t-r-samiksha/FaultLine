# Results

**We wrote these incidents ourselves, together with FAULTLINE.** So these numbers show what each part adds. They do not show how it would do on a real company's incidents. We have not tested that.

The tables are made by `python -m bench.report` from the files in `bench/`. No number is typed by hand.

| | What it is |
| --- | --- |
| LLM alone | `openai/gpt-oss-20b` reads the evidence that FAULTLINE collected: the numbers, the broken step, the jobs, the changes with their SQL edits, and the team notes. It cannot run anything |
| FAULTLINE without replay | The same code with its sandbox switched off |
| FAULTLINE | Everything |

"Right" means the exact answer: every change that is needed, and no other. For a harmless case it means saying that nothing is wrong. When nobody wrote down what happened, "cannot tell" is the right answer.

## Example Ferries, the company of our tests

It is invented, with two schemas and its own small pipeline. [`tests/fleet_faults.py`](../tests/fleet_faults.py) holds the incidents. One of them needs a change that is 40 days old, and FAULTLINE looks back 30 days, so we expect that one to be a miss. When an engineer sends it back with a note, the second round proves both causes (`tests/test_again.py`).

<!-- ferry summary -->
<!-- end -->

<!-- ferry table -->
<!-- end -->

### Every miss

<!-- ferry misses -->
<!-- end -->

`tests/test_faults.py` repeats every incident with two sets of data, and compares the exact causes.

## Tadam, a company that another team wrote

[Tadam](https://github.com/trsanjith07-ops/tadam) has its own website, pipeline and connector. The changes were made with Tadam's own code, in a database of its own. `vans_late` is a real delay, but Tadam's connector has no check that could show one. So the honest answer is that FAULTLINE cannot tell, and we count that as not right.

<!-- tadam summary -->
<!-- end -->

<!-- tadam table -->
<!-- end -->

### Every miss

<!-- tadam misses -->
<!-- end -->

## How far back should the LLM look?

FAULTLINE looks back 30 days. The LLM alone gets the changes of 7 days, so that it has less to read. We also asked it with 30 days:

<!-- windows -->
<!-- end -->

## Who chooses the next check

When a case is still open, the AI chooses the next check from a fixed list. The same case was run again with the fixed order. The rules that choose the verdict are the same in both. A poor choice costs a round and never the answer, because the checks that can decide the case always get a round.

<!-- rounds -->
<!-- end -->

## The live model inside FAULTLINE

Both companies together:

<!-- live -->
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
