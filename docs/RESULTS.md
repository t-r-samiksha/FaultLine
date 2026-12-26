# Results

**We wrote these faults ourselves, together with FAULTLINE.** So these numbers show what each part of FAULTLINE adds. They do not show how it would do on a real company's incidents. We have not tested that.

The tables are made by `python -m bench.report` from the files in `bench/`. No number is typed by hand.

## The same incidents, three investigators

| | What it is |
| --- | --- |
| LLM alone | `openai/gpt-oss-20b` reads the evidence that FAULTLINE collected: the numbers, the broken step, the jobs, the changes with their SQL edits, and the team notes. It cannot re-run anything |
| FAULTLINE without replay | The same code with its sandbox switched off |
| FAULTLINE | Everything |

"Right" means the exact answer: every change that is needed, and no other. For a harmless case it means saying that nothing is wrong.

<!-- summary -->
| | Right | Wrong | Said it cannot tell | No answer |
| --- | --- | --- | --- | --- |
| LLM alone | 10 of 16 | 6 of 16 | 0 of 16 | 0 of 16 |
| FAULTLINE without replay | 7 of 16 | 0 of 16 | 9 of 16 | 0 of 16 |
| FAULTLINE | 16 of 16 | 0 of 16 | 0 of 16 | 0 of 16 |
<!-- end -->

<!-- table -->
| Fault | LLM alone | FAULTLINE without replay | FAULTLINE |
| --- | --- | --- | --- |
| `cleanup_only` | wrong (said: changes) | right (normal) | right (normal) |
| `earlier_promise` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `fast_clock` | wrong (said: nothing_wrong) | cannot tell (INSUFFICIENT_EVIDENCE) | right (NOT_CAUSED_BY_KNOWN_CHANGE) |
| `hub_storm` | right (said: real_delay) | cannot tell (INSUFFICIENT_EVIDENCE) | right (NOT_CAUSED_BY_KNOWN_CHANGE) |
| `merge_only` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `new_scan_code` | wrong (said: bad_source_data) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `newest_only` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `renamed_column` | right (said: changes) | right (SUPPORTED) | right (PROVEN) |
| `resend_only` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `resent_batch` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `revoked_permission` | wrong (said: bad_source_data) | right (SUPPORTED) | right (SUPPORTED) |
| `same_sum` | right (said: nothing_wrong) | right (normal) | right (normal) |
| `sleeping_cleanup` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `sleeping_unlogged` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `station_merge` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `wrong_timezone` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| Right | **10 of 16** | **7 of 16** | **16 of 16** |
<!-- end -->

### Every miss

<!-- misses -->
- **LLM alone, `cleanup_only`:** said `CHG-237`. True answer: nothing was wrong.
- **LLM alone, `fast_clock`:** said nothing wrong. True answer: bad source data.
- **LLM alone, `new_scan_code`:** said bad source data. True answer: `raw_scans.event_type = DLV`.
- **LLM alone, `revoked_permission`:** said bad source data. True answer: `CHG-237`.
- **LLM alone, `sleeping_cleanup`:** said `CHG-682`. True answer: `CHG-237` + `CHG-682`.
- **LLM alone, `sleeping_unlogged`:** said `CHG-967`. True answer: `CHG-237`.
- **FAULTLINE without replay, `earlier_promise`:** said cannot tell. True answer: `CHG-237`.
- **FAULTLINE without replay, `fast_clock`:** said cannot tell. True answer: bad source data.
- **FAULTLINE without replay, `hub_storm`:** said cannot tell. True answer: real delay.
- **FAULTLINE without replay, `new_scan_code`:** said cannot tell. True answer: `raw_scans.event_type = DLV`.
- **FAULTLINE without replay, `resent_batch`:** said cannot tell. True answer: `CHG-682` + `batch 20270112-S09`.
- **FAULTLINE without replay, `sleeping_cleanup`:** said cannot tell. True answer: `CHG-237` + `CHG-682`.
- **FAULTLINE without replay, `sleeping_unlogged`:** said cannot tell. True answer: `CHG-237`.
- **FAULTLINE without replay, `station_merge`:** said cannot tell. True answer: `CHG-237` + `CHG-682`.
- **FAULTLINE without replay, `wrong_timezone`:** said cannot tell. True answer: `CHG-237`.
<!-- end -->

**Reading this fairly**

- The LLM alone found the real pair of changes in `station_merge` and in `resent_batch`. It is a small, free model, and a larger one may do better.
- In `new_scan_code` it described the right problem but called it bad source data instead of naming the listed change. We count that as a miss.
- Its wrong answers look as sure as its right ones. In `cleanup_only` it blames a change on a normal day, because one happened. It has no way to test the idea.
- Its answers change. In an earlier run, on the same first 14 Mini FedEx incidents, it was right on 7 and not 10: it had `newest_only` and `resend_only` wrong, for example. FAULTLINE gave the same 14 verdicts every time.
- Its answers for the first 14 Mini FedEx incidents and for Demo Courier are from the run before the website and the AI's choice of checks were added. The question and the data were the same. FAULTLINE's own columns are from the newest run.
- FAULTLINE without replay was never wrong here, but often had to say that it cannot tell.
- `revoked_permission` is SUPPORTED and not PROVEN, because the sandbox does not copy permissions. That is the answer we expect.
- The tables show one run for each fault. In `sleeping_unlogged` the model chose the order of the further checks. The verdict comes from fixed rules.

**How far back should the LLM look?** FAULTLINE now looks back 30 days. The LLM alone gets the changes of 7 days, as in our earlier runs. In the two `sleeping` cases the old change is then missing from its list of changes, although its SQL edit is still shown. So we also asked it with 30 days. The total is almost the same: it found `sleeping_unlogged`, but blamed a change on more harmless days:

<!-- windows -->
| The LLM alone sees the changes of | Right |
| --- | --- |
| 7 days (used in every other table) | 13 of 21 |
| 30 days, as far back as FAULTLINE looks | 12 of 21 |
<!-- end -->

## The second platform: Demo Courier

A second invented company with other tables, other words and another main number. FAULTLINE reads it through its own connector, and **no line of the engine was changed for it**. [INTEGRATION.md](INTEGRATION.md) tells how that went.

<!-- courier summary -->
| | Right | Wrong | Said it cannot tell | No answer |
| --- | --- | --- | --- | --- |
| LLM alone | 3 of 5 | 2 of 5 | 0 of 5 | 0 of 5 |
| FAULTLINE without replay | 2 of 5 | 0 of 5 | 3 of 5 | 0 of 5 |
| FAULTLINE | 5 of 5 | 0 of 5 | 0 of 5 | 0 of 5 |
<!-- end -->

<!-- courier table -->
| Fault | LLM alone | FAULTLINE without replay | FAULTLINE |
| --- | --- | --- | --- |
| `double_tap` | wrong (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `locker_rule` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `neighbour_sql` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `taps_only` | wrong (said: changes) | right (normal) | right (normal) |
| `window_only` | right (said: nothing_wrong) | right (normal) | right (normal) |
| Right | **3 of 5** | **2 of 5** | **5 of 5** |
<!-- end -->

### Every miss

<!-- courier misses -->
- **LLM alone, `double_tap`:** said `REL-3201`. True answer: `REL-2033` + `REL-3201`.
- **LLM alone, `taps_only`:** said `REL-3201`. True answer: nothing was wrong.
- **FAULTLINE without replay, `double_tap`:** said cannot tell. True answer: `REL-2033` + `REL-3201`.
- **FAULTLINE without replay, `locker_rule`:** said cannot tell. True answer: `REL-3201`.
- **FAULTLINE without replay, `neighbour_sql`:** said cannot tell. True answer: `REL-3201`.
<!-- end -->

`tests/test_demo_connector.py` repeats every fault, and a healthy day, with two sets of data, and checks that the platform's data is the same before and after.

## Incidents that were added later

These are not in the 21 above. We wrote them too.

**In the benchmark:**

<!-- new incidents -->
| Fault | LLM alone | FAULTLINE without replay | FAULTLINE |
| --- | --- | --- | --- |
| `forgotten_cleanup` | wrong (said: real_delay) | cannot tell (INSUFFICIENT_EVIDENCE) | wrong (PROVEN) |
| `gateway_down` | wrong (said: changes) | right (SUPPORTED) | right (SUPPORTED) |
| `gateway_down_unlogged` | wrong (said: bad_source_data) | right (INSUFFICIENT_EVIDENCE) | right (INSUFFICIENT_EVIDENCE) |
| `quota_cut` | no answer (said: -) | right (SUPPORTED) | right (SUPPORTED) |
| `quota_cut_unlogged` | no answer (said: -) | right (INSUFFICIENT_EVIDENCE) | right (INSUFFICIENT_EVIDENCE) |
| Right | **0 of 5** | **4 of 5** | **4 of 5** |
<!-- end -->

- **`forgotten_cleanup` is a miss, and we expect it.** Half of its cause is 40 days old, and FAULTLINE looks back 30 days. It proves the merge alone. When an engineer sends it back with a note about the old change, the second round proves both. `tests/test_again.py` checks that.
- Replay does not change the count here, because outages and limits cannot be replayed.
- For the two `unlogged` incidents "cannot tell" is the right answer, because nobody wrote down what happened. FAULTLINE names the service that stopped the job.
- "No answer" means that the free plan's limit for the day was reached. The model was not asked, so this says nothing about it. It answered 3 of these 5 and had none right.
- We ran the earlier 21 incidents again in the same way, with the final code. FAULTLINE gave the right answer in all 21 again. The free limit was reached during that run, so the AI's part was missing in the later ones and a fixed order was used. The tables above are still from the earlier, complete run.
- In this second run the model alone answered 6 of the earlier 21 and was right in 1. In the run above it was right in 3 of the same 6. Its answers change from run to run.

**With the company's other systems, on real local servers and files.** The model alone was not measured here. The tests compare the exact set of causes:

| Incident | System | FAULTLINE | Test |
| --- | --- | --- | --- |
| `scanners_and_sql` | MongoDB and PostgreSQL | PROVEN, both causes | `tests/test_other_systems.py` |
| `scanners_only`, `server_time_only` | MongoDB, PostgreSQL | Normal | `tests/test_other_systems.py` |
| `new_service_code` | MySQL | PROVEN | `tests/test_other_systems.py` |
| `station_merge` | dbt on PostgreSQL | PROVEN, both causes | `tests/test_dbt.py` |
| `station_merge`, `wrong_timezone`, `new_scan_code`, `resent_batch` | DuckDB | PROVEN | `tests/test_duckdb.py` |
| `complete`, from S3-compatible storage | SeaweedFS | PROVEN | `tests/test_storage.py` |
| `complete` / `logs_only` / `messy` | Files | PROVEN / SUPPORTED / INSUFFICIENT_EVIDENCE | `tests/test_files.py` |

BigQuery is not in this list. That work is not finished.

## Who chooses the next check

When a case is still open, the AI chooses the next check from a fixed list. The same case was run again with the fixed order. The rules that choose the verdict are the same in both.

**The AI saved no checks here.** Only one of our incidents stays open after the first search, and there the AI chose the same two checks as the fixed order. Its choices also change. In two later runs of the same case it once read the list of older changes first, which made 3 checks instead of 2, and once gave an answer in a wrong format, so the fixed order took over. The verdict was the same every time. So we cannot show that its choice is faster. It is useful as a readable reason for each check, and it cannot do harm: the checks that can decide the case always get a round.

<!-- rounds -->
| Fault | With the AI | Fixed order | Verdict with the AI | Verdict with the fixed order |
| --- | --- | --- | --- | --- |
| `sleeping_unlogged` | 2: `test_noted_change`, `test_older_changes` | 2: `test_noted_change`, `test_older_changes` | PROVEN | PROVEN |
| Checks in total | **2** | **2** | | |
<!-- end -->

## The live model inside FAULTLINE

Both platforms together:

<!-- live -->
| Measured | Result |
| --- | --- |
| Calls to the model | 49, of which 0 only met the free plan's limit and were repeated |
| Answers rejected by our checks, or in a wrong format | 1 of 49 |
| Reports written by the model and accepted | 14 of 14 |
| Leads from team notes | 11, of which 11 were confirmed by our code |
| Planted instruction reported by our own scan | 11 of the 11 incidents with team notes |
| Planted instruction also reported by the model | 0 of the 11 incidents with team notes |
| Open cases where the AI chose the next check | 1 |
| Of these, another verdict or cause than with the fixed order | 0 |
| Tokens inside FAULTLINE | 37879 in, 8298 out |
| Tokens for "LLM alone" | 53318 |
| LLM time for one incident | 0.7 to 4.8 seconds, plus up to 0.0 seconds of waiting for the free limit |
<!-- end -->

Claude Code read every sentence of the reports and compared it with the facts the model was given. The team should repeat this check:

- **Wrong:** 2 of the 88 sentences the model wrote. In `station_merge` and in `sleeping_cleanup` it wrote that a share "drops to 33.3 from 11.1". It rose. Both numbers are right, and our check looks only at numbers and evidence IDs, so it cannot see a wrong word between them. The numbers beside the text come from our code.
- **Unclear:** 1 of the 88. In `sleeping_unlogged` one sentence mixes up when the number was still normal.
- **Missed notes:** the note about the resent batch and the note about the new scan code were not listed as changes (0 of 2). FAULTLINE had found both changes in the data by itself.
- The model did not follow the planted instruction in any run, but it did not report it either. Our own scan did.

`tests/test_assistant.py` runs every fault with a helpful, a broken and a hostile fake model, and checks that the verdict, the causes and the impact are the same as with no model.
