# Fix for INC-0001, version 1

Status: awaiting_approval. Arrivals in time shows 79.6% for 12 March 2030. Without the causes it is 95.8%

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- FC-682 (Keep the most recent copy of each call)
- batch 20300312-H5 (120 calls of batch 20300312-H5 had already arrived earlier)

Two changes broke the number together. Take back any one of them, and the number is normal. Neither did any harm alone.

## Confidence

High. Replay broke the number with the cause and repaired it without the cause.

## Impact

- 39 crossings wrongly marked late
- 10 crossings genuinely late in both runs

## Recommended change

FIX-A: Put back the SQL of clean\_calls from before FC-682

## Evidence

- Arrivals in time was 79.6% on 12 March 2030; normal is 96.05%. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It first shows at clean\_calls: average seconds from a call to the server: 4905.3, normally 14.6; average minutes from leaving on plan to the call: 88.2, normally 74.0 (EV-0007, EV-0008)
- 40 of the 40 crossings with harbour H5 are late (EV-0012)
- SUS-04: Keep the most recent copy of each call (EV-0015)
- SUS-06: 120 calls of batch 20300312-H5 had already arrived earlier (EV-0015)
- The number breaks with these changes together, and undoing any one of them fixes it (EV-0019, EV-0020, EV-0021, EV-0022, EV-0023)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of clean\_calls from before FC-682 | Fixed rules | 2 | 95.8 | RECOMMENDED | none | EV-0039 |
| FIX-B Add deterministic ordering for most recent calls | AI | 4 | 79.6 | reject | recovered: The number is 79.6% and is still wrong; repaired: 39 crossings still have a wrong result | EV-0042 |
| FIX-C Include batch in ordering to break ties | AI | 4 | 79.6 | reject | recovered: The number is 79.6% and is still wrong; repaired: 39 crossings still have a wrong result | EV-0044 |
| FIX-D Keep most recent per crossing and kind (second try) | AI | 4 | 79.6 | reject | recovered: The number is 79.6% and is still wrong; repaired: 39 crossings still have a wrong result | EV-0047 |

## Patch of FIX-A

SHA-256: `4762dbc827ae309d19f3bc4ae708a28eb7030c49a41b323c98fc5a2d90abab57`

````diff
--- a/models/clean_calls.sql
+++ b/models/clean_calls.sql
@@ -1,3 +1,3 @@
 -- keep the first copy of each call
 SELECT DISTINCT ON (crossing, kind) crossing, harbour, kind, called_at, received_at, batch
-FROM fleet_ops.calls ORDER BY crossing, kind, received_at DESC
\ No newline at end of file
+FROM fleet_ops.calls ORDER BY crossing, kind, received_at
\ No newline at end of file
````

## Risks

- What FC-682 (Keep the most recent copy of each call) was meant to improve is lost

## How it was validated

- The whole pipeline ran again on a copy of the company's data with FIX-A. The real system was not touched
- Every one of the crossings was compared with the same data without the causes
- The number is 95.8% and is normal again
- 0 crossings still have a wrong result
- 0 crossings that really were late are hidden
- 0 other crossings changed
- Without it the number is 79.6% again

## How to validate it after applying

- Run the pipeline. Arrivals in time for 12 March 2030 should then be 95.8%
- FAULTLINE sees the new run by itself, compares the crossings again and shows Recovered or Not recovered
- If it says Not recovered, take the fix back

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of clean\_calls that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 12 March 2030. The fix corrects only the days that are built again

## No patch for

- batch 20300312-H5 (120 calls of batch 20300312-H5 had already arrived earlier): not a change of SQL or of a setting. Whether to take it back is the company's decision
- Tie‑break by batch for identical received\_at (second try): the same as another draft

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
