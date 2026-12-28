# Fix for INC-0001, version 1

Status: awaiting_approval. Arrivals in time shows 56.7% for 12 March 2030. Without the causes it is 95.8%

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- FC-237 (Tidied the comparison)

One change broke the number. Without it, the number is right.

## Confidence

High. Replay broke the number with the cause and repaired it without the cause.

## Impact

- 94 crossings wrongly marked late
- 10 crossings genuinely late in both runs
- Arrivals in time: 56 of 56 past days have another number than when they were first published. They moved by -45.0 to -35.0 points. The sandbox re-ran 8 of them with every cause undone, and 8 show the first published number again

## Recommended change

FIX-A: Put back the SQL of arrivals from before FC-237

## Evidence

- Arrivals in time was 56.7% on 12 March 2030; normal is 96.05%. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- 56 of 56 past days have another number than when they were first published (Arrivals in time). They moved by -45.0 to -35.0 points (EV-0002)
- SUS-05: Tidied the comparison (EV-0015)
- The number breaks with this change, and undoing it fixes the number (EV-0019, EV-0020, EV-0021)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of arrivals from before FC-237 | Fixed rules | 2 | 95.8 | RECOMMENDED | none | EV-0039 |
| FIX-B Use 45 instead of 10 when allowed is not found | Fixed rules | 6 | 63.8 | reject | recovered: The number is 63.8% and is still wrong; repaired: 78 crossings still have a wrong result; honest: 1 crossings that really were late are hidden; contained: 1 other crossings changed, and the number of 8 past days | EV-0041 |
| FIX-C Use 20 instead of 10 when allowed is not found | Fixed rules | 6 | 61.3 | reject | recovered: The number is 61.3% and is still wrong; repaired: 83 crossings still have a wrong result; contained: 0 other crossings changed, and the number of 8 past days | EV-0043 |
| FIX-D Revert to original comparison | AI | 5 | 95.8 | pass | none | EV-0049 |
| FIX-E Keep 30‑minute buffer but correct logic | AI | 3 | 56.7 | reject | recovered: The number is 56.7% and is still wrong; repaired: 94 crossings still have a wrong result; contained: 0 other crossings changed, and the number of 8 past days | EV-0051 |

## Patch of FIX-A

SHA-256: `18cb01050982ea2450fa7368e53089acd8b5e64fb489c1c346341a889fc7d25c`

````diff
--- a/models/arrivals.sql
+++ b/models/arrivals.sql
@@ -1,6 +1,6 @@
 -- a harbour with a new name has the limit of its old one. Without a limit, 10 minutes are allowed
 SELECT t.crossing, t.harbour, t.due_on, coalesce(v.minutes, 10) AS allowed,
-       t.arrived_local <= c.planned_local + coalesce(v.minutes, 10) * interval '1 minute' - interval '30 minutes' AS in_time
+       t.arrived_local <= c.planned_local + coalesce(v.minutes, 10) * interval '1 minute' AS in_time
 FROM fleet_dwh.trips t JOIN fleet_ops.crossings c USING (crossing)
 LEFT JOIN fleet_ops.new_names n ON n.new_name = t.harbour
 LEFT JOIN LATERAL (SELECT value::int AS minutes FROM fleet_ops.settings s WHERE s.name = 'allowed' AND s.harbour = coalesce(n.old_name, t.harbour)
````

## Risks

- What FC-237 (Tidied the comparison) was meant to improve is lost

## How it was validated

- The whole pipeline ran again on a copy of the company's data with FIX-A. The real system was not touched
- Every one of the crossings was compared with the same data without the causes
- The number is 95.8% and is normal again
- 0 crossings still have a wrong result
- 0 crossings that really were late are hidden
- 0 other crossings changed
- Without it the number is 56.7% again

## How to validate it after applying

- Run the pipeline. Arrivals in time for 12 March 2030 should then be 95.8%
- FAULTLINE sees the new run by itself, compares the crossings again and shows Recovered or Not recovered
- If it says Not recovered, take the fix back

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of arrivals that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 15 January 2030. The fix corrects only the days that are built again

## No patch for

- Revert in\_time calculation to original (second try): the same as another draft

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
