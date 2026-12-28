# Fix for INC-0001, version 1

Status: awaiting_approval. Arrivals in time shows 65.0% for 12 March 2030. Without the causes it is 95.8%

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- FC-237 (Harbours H3 and H4 are one harbour now, H9)
- FC-682 (Simplified the SQL of the arrivals)

Two changes broke the number together. Take back any one of them, and the number is normal. Neither did any harm alone.

## Confidence

High. Replay broke the number with the cause and repaired it without the cause.

## Impact

- 74 crossings wrongly marked late
- 10 crossings genuinely late in both runs

## Recommended change

FIX-A: Put back the SQL of arrivals from before FC-682

## Evidence

- Arrivals in time was 65.0% on 12 March 2030; normal is 96.05%. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It first shows at arrivals: % of trips in time: 65.0, normally 96.0 (EV-0011)
- 80 of the 80 crossings with harbour H9 are late (EV-0012)
- SUS-04: Harbours H3 and H4 are one harbour now, H9 (EV-0015)
- SUS-05: Simplified the SQL of the arrivals (EV-0015)
- The number breaks with these changes together, and undoing any one of them fixes it (EV-0019, EV-0020, EV-0021, EV-0022, EV-0023)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of arrivals from before FC-682 | Fixed rules | 3 | 95.8 | RECOMMENDED | none | EV-0040 |
| FIX-B Use 45 instead of 10 when allowed is not found | Fixed rules | 6 | 96.7 | reject | honest: 2 crossings that really were late are hidden; contained: 2 other crossings changed, and the number of 8 past days | EV-0042 |
| FIX-C Use 20 instead of 10 when allowed is not found | Fixed rules | 6 | 80.4 | reject | recovered: The number is 80.4% and is still wrong; repaired: 38 crossings still have a wrong result; honest: 1 crossings that really were late are hidden; contained: 1 other crossings changed, and the number of 3 past days | EV-0044 |
| FIX-D Re‑add new\_names join to restore old harbour mapping | AI | 6 | 95.8 | pass | none | EV-0050 |
| FIX-E Use old\_name fallback without new\_names join | AI | 5 | 95.8 | pass | none | EV-0052 |

## Patch of FIX-A

SHA-256: `77fc5c6012cd87e915c2e9d5dcf44aed53bbf191f086a749485df869497c1be2`

````diff
--- a/models/arrivals.sql
+++ b/models/arrivals.sql
@@ -2,5 +2,6 @@
 SELECT t.crossing, t.harbour, t.due_on, coalesce(v.minutes, 10) AS allowed,
        t.arrived_local <= c.planned_local + coalesce(v.minutes, 10) * interval '1 minute' AS in_time
 FROM fleet_dwh.trips t JOIN fleet_ops.crossings c USING (crossing)
-LEFT JOIN LATERAL (SELECT value::int AS minutes FROM fleet_ops.settings s WHERE s.name = 'allowed' AND s.harbour = t.harbour
+LEFT JOIN fleet_ops.new_names n ON n.new_name = t.harbour
+LEFT JOIN LATERAL (SELECT value::int AS minutes FROM fleet_ops.settings s WHERE s.name = 'allowed' AND s.harbour = coalesce(n.old_name, t.harbour)
   AND s.valid_from <= t.arrived_at ORDER BY s.valid_from DESC LIMIT 1) v ON true
\ No newline at end of file
````

## Risks

- What FC-682 (Simplified the SQL of the arrivals) was meant to improve is lost

## How it was validated

- The whole pipeline ran again on a copy of the company's data with FIX-A. The real system was not touched
- Every one of the crossings was compared with the same data without the causes
- The number is 95.8% and is normal again
- 0 crossings still have a wrong result
- 0 crossings that really were late are hidden
- 0 other crossings changed
- Without it the number is 65.0% again

## How to validate it after applying

- Run the pipeline. Arrivals in time for 12 March 2030 should then be 95.8%
- FAULTLINE sees the new run by itself, compares the crossings again and shows Recovered or Not recovered
- If it says Not recovered, take the fix back

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of arrivals that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 12 March 2030. The fix corrects only the days that are built again

## No patch for

- FC-237 (Harbours H3 and H4 are one harbour now, H9): not a change of SQL or of a setting. Whether to take it back is the company's decision

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
