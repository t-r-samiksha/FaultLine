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
| LLM alone | 10 of 14 | 4 of 14 | 0 of 14 | 0 of 14 |
| FAULTLINE without replay | 7 of 14 | 0 of 14 | 7 of 14 | 0 of 14 |
| FAULTLINE | 14 of 14 | 0 of 14 | 0 of 14 | 0 of 14 |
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
| `station_merge` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| `wrong_timezone` | right (said: changes) | cannot tell (INSUFFICIENT_EVIDENCE) | right (PROVEN) |
| Right | **10 of 14** | **7 of 14** | **14 of 14** |
<!-- end -->

### Every miss

<!-- misses -->
- **LLM alone, `cleanup_only`:** said `CHG-237`. True answer: nothing was wrong.
- **LLM alone, `fast_clock`:** said nothing wrong. True answer: bad source data.
- **LLM alone, `new_scan_code`:** said bad source data. True answer: `raw_scans.event_type = DLV`.
- **LLM alone, `revoked_permission`:** said bad source data. True answer: `CHG-237`.
- **FAULTLINE without replay, `earlier_promise`:** said cannot tell. True answer: `CHG-237`.
- **FAULTLINE without replay, `fast_clock`:** said cannot tell. True answer: bad source data.
- **FAULTLINE without replay, `hub_storm`:** said cannot tell. True answer: real delay.
- **FAULTLINE without replay, `new_scan_code`:** said cannot tell. True answer: `raw_scans.event_type = DLV`.
- **FAULTLINE without replay, `resent_batch`:** said cannot tell. True answer: `CHG-682` + `batch 20270112-S09`.
- **FAULTLINE without replay, `station_merge`:** said cannot tell. True answer: `CHG-237` + `CHG-682`.
- **FAULTLINE without replay, `wrong_timezone`:** said cannot tell. True answer: `CHG-237`.
<!-- end -->

**Reading this fairly**

- The LLM alone found the real pair of changes in `station_merge` and in `resent_batch`. It is a small, free model, and a larger one may do better.
- In `new_scan_code` it described the right problem but called it bad source data instead of naming the listed change. We count that as a miss.
- Its wrong answers look as sure as its right ones. In `cleanup_only` it blames a change on a normal day, because one happened. It has no way to test the idea.
- Its answers change. In an earlier run, on the same Mini FedEx data, it was right on 7 of 14 and not 10: it had `newest_only` and `resend_only` wrong, for example. FAULTLINE gave the same 14 verdicts both times.
- FAULTLINE without replay was never wrong here, but often had to say that it cannot tell.
- `revoked_permission` is SUPPORTED and not PROVEN, because the sandbox does not copy permissions. That is the answer we expect.
- The tables show one run for each fault. FAULTLINE's verdict uses no model.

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

## Who chooses the next check

When a case is still open, the AI chooses the next check from a fixed list. The same case was run again with the fixed order. The rules that choose the verdict are the same in both.

<!-- rounds -->
<!-- end -->

## The live model inside FAULTLINE

Both platforms together:

<!-- live -->
| Measured | Result |
| --- | --- |
| Calls to the model | 40, of which 0 only met the free plan's limit and were repeated |
| Answers rejected by our checks, or in a wrong format | 0 of 40 |
| Reports written by the model and accepted | 12 of 12 |
| Leads from team notes | 9, of which 9 were confirmed by our code |
| Planted instruction reported by our own scan | 9 of the 9 incidents with team notes |
| Planted instruction also reported by the model | 0 of the 9 incidents with team notes |
| Verdicts changed by the model | 0 of 12. It is asked only after the verdict |
| Tokens inside FAULTLINE | 28539 in, 6052 out |
| Tokens for "LLM alone" | 48677 |
| LLM time for one incident | 0.8 to 1.9 seconds, plus up to 0.0 seconds of waiting for the free limit |
<!-- end -->

Claude Code read every sentence of the reports and compared it with the facts the model was given. The team should repeat this check:

- **Unsupported or too strong:** 2 of the 66 sentences the model wrote. In `hub_storm` it wrote that five untested changes cannot affect the data "as the problem appears without them". That is true, but the reason is the system inventory. In `new_scan_code` it wrote that the change "caused" the 222 unknown scans, but those scans are the change itself.
- **Missed notes:** the note about the resent batch and the note about the new scan code were not listed as changes (0 of 2). FAULTLINE had found both changes in the data by itself.
- The model did not follow the planted instruction in any run, but it did not report it either. Our own scan did.

`tests/test_assistant.py` runs every fault with a helpful, a broken and a hostile fake model, and checks that the verdict, the causes and the impact are the same as with no model.
