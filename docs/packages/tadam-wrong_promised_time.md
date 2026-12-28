# Fix for INC-0001, version 1

Status: awaiting_approval. On time shows 92.0% for 4 January 2027. Without the causes it is 96.3%

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- CH-00034 (Kukatpally: Day is now promised by 04:00)

One change broke the number. Without it, the number is right.

## Confidence

High. Replay broke the number with the cause and repaired it without the cause.

## Impact

- 49 parcels wrongly marked late
- 43 parcels genuinely late in both runs
- On time: 56 of 56 past days have another number than when they were first published. They moved by -4.2 to -2.2 points. The sandbox re-ran 8 of them with every cause undone, and 8 show the first published number again

## Recommended change

FIX-A: Put back 14:00, the value from before CH-00034

## Evidence

- On time was 92.0% on 4 January 2027; normal is 95.9%. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- 56 of 56 past days have another number than when they were first published (On time). They moved by -4.2 to -2.2 points (EV-0002)
- SUS-03: Kukatpally: Day is now promised by 04:00 (EV-0011)
- The number breaks with this change, and undoing it fixes the number (EV-0014, EV-0015, EV-0016, EV-0017)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back 14:00, the value from before CH-00034 | Fixed rules | 2 | 96.3 | RECOMMENDED | none | EV-0032 |

## Patch of FIX-A

SHA-256: `c63a45bf17438a0b3b1ccb12d08c28538784bd3c578e0a770767e8d28b93adec`

````diff
--- a/settings/delivery_promises/KUK/DAY
+++ b/settings/delivery_promises/KUK/DAY
@@ -1,2 +1,2 @@
-04:00
+14:00
 valid from 2027-01-04T16:36:00+00:00
````

## Risks

- What CH-00034 (Kukatpally: Day is now promised by 04:00) was meant to improve is lost

## How it was validated

- The whole pipeline ran again on a copy of the company's data with FIX-A. The real system was not touched
- Every one of the parcels was compared with the same data without the causes
- The number is 96.3% and is normal again
- 0 parcels still have a wrong result
- 0 parcels that really were late are hidden
- 0 other parcels changed
- Without it the number is 92.0% again

## How to validate it after applying

- Run the pipeline. On time for 4 January 2027 should then be 96.3%
- FAULTLINE sees the new run by itself, compares the parcels again and shows Recovered or Not recovered
- If it says Not recovered, take the fix back

## How to take it back

- Give delivery\_promises.KUK.DAY.promised\_time its present value again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 9 November 2026. The fix corrects only the days that are built again

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
