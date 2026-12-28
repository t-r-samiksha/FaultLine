# Fix for INC-0001, version 1

Status: awaiting_approval. Arrivals in time shows 79.6% for 12 March 2030. Without the causes it is 95.8%

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- FC-237 (hours\_ahead of H5 updated)

One change broke the number. Without it, the number is right.

## Confidence

High. Replay broke the number with the cause and repaired it without the cause.

## Impact

- 39 crossings wrongly marked late
- 10 crossings genuinely late in both runs

## Recommended change

FIX-A: Put back 2, the value from before FC-237

## Evidence

- Arrivals in time was 79.6% on 12 March 2030; normal is 96.05%. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It first shows at trips: average minutes from the plan to the arrival, local time: 13.7, normally -5.2 (EV-0009, EV-0010)
- 40 of the 40 crossings with harbour H5 are late (EV-0012)
- SUS-05: hours\_ahead of H5 updated (EV-0015)
- The number breaks with this change, and undoing it fixes the number (EV-0019, EV-0020, EV-0021)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back 2, the value from before FC-237 | Fixed rules | 2 | 95.8 | RECOMMENDED | none | EV-0037 |
| FIX-B Override H5 hours\_ahead to 2 | AI | 11 | 95.8 | pass | none | EV-0042 |
| FIX-C Explicitly filter out incorrect H5 setting | AI | 12 | 95.8 | pass | none | EV-0044 |

## Patch of FIX-A

SHA-256: `f5ade288f20490d41f7f49d8c362e1a5c2b0ab556680da33511c4c7011fb4f66`

````diff
--- a/settings/fleet_ops.settings/value/H5/hours_ahead
+++ b/settings/fleet_ops.settings/value/H5/hours_ahead
@@ -1,2 +1,2 @@
-4
+2
 valid from 2030-03-12T05:00:00+00:00
````

## Risks

- What FC-237 (hours\_ahead of H5 updated) was meant to improve is lost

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

- Give settings.H5.hours\_ahead its present value again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 12 March 2030. The fix corrects only the days that are built again

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
