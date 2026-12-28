# Fix for INC-0001, version 1

Status: awaiting_approval. On time shows 86.9% for 5 January 2027. Without the causes it is 97.0%

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- CH-00034 (Merged Guindy (GDY) and Velachery (VLC) into Guindy Velachery (GVY))
- CH-00037 (Simplify the promise lookup (version 2))

Two changes broke the number together. Take back any one of them, and the number is normal. Neither did any harm alone.

## Confidence

High. Replay broke the number with the cause and repaired it without the cause.

## Impact

- 119 parcels wrongly marked late
- 35 parcels genuinely late in both runs

## Recommended change

FIX-A: Put back the SQL of parcel\_promises from before CH-00037

## Evidence

- On time was 86.9% on 5 January 2027; normal is 97.1%. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It first shows at parcel\_promises: parcels promised by 10:30, per 100: 38.1, normally 24.6 (EV-0007)
- 129 of the 199 parcels with station GVY are late (EV-0008)
- SUS-03: Merged Guindy (GDY) and Velachery (VLC) into Guindy Velachery (GVY) (EV-0011)
- SUS-05: Simplify the promise lookup (version 2) (EV-0011)
- The number breaks with these changes together, and undoing any one of them fixes it (EV-0014, EV-0015, EV-0016, EV-0017, EV-0018, EV-0019, EV-0020, EV-0021)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of parcel\_promises from before CH-00037 | Fixed rules | 3 | 97.0 | RECOMMENDED | none | EV-0036 |
| FIX-B Use 14:00:00 instead of TIME '10:30' when promised\_time is not found | Fixed rules | 2 | 93.9 | reject | recovered: The number is 93.9% and is still wrong; repaired: 42 parcels still have a wrong result; honest: 6 parcels that really were late are hidden; contained: 6 other parcels changed | EV-0038 |
| FIX-C Use 20:00:00 instead of TIME '10:30' when promised\_time is not found | Fixed rules | 2 | 97.6 | reject | honest: 7 parcels that really were late are hidden; contained: 7 other parcels changed | EV-0040 |

## Patch of FIX-A

SHA-256: `96aa050fe4ac2dded2a17490596d71853ab8cbf17f643065847c90263b974e7b`

````diff
--- a/models/parcel_promises.sql
+++ b/models/parcel_promises.sql
@@ -1,6 +1,7 @@
 SELECT j.tracking_no,
        COALESCE(d.promised_time, TIME '10:30') AS promised_time
 FROM pipeline.parcel_journeys j
-LEFT JOIN ops.delivery_promises d ON d.station_code = j.delivery_station
+LEFT JOIN ops.station_code_map m  ON m.new_code = j.delivery_station
+LEFT JOIN ops.delivery_promises d ON d.station_code = COALESCE(m.old_code, j.delivery_station)
                                  AND d.service_code = j.service_code
 WHERE j.delivered_at IS NOT NULL
\ No newline at end of file
````

## Risks

- What CH-00037 (Simplify the promise lookup (version 2)) was meant to improve is lost

## How it was validated

- The whole pipeline ran again on a copy of the company's data with FIX-A. The real system was not touched
- Every one of the parcels was compared with the same data without the causes
- The number is 97.0% and is normal again
- 0 parcels still have a wrong result
- 0 parcels that really were late are hidden
- 0 other parcels changed
- Without it the number is 86.9% again

## How to validate it after applying

- Run the pipeline. On time for 5 January 2027 should then be 97.0%
- FAULTLINE sees the new run by itself, compares the parcels again and shows Recovered or Not recovered
- If it says Not recovered, take the fix back

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of parcel\_promises that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 5 January 2027. The fix corrects only the days that are built again

## No patch for

- CH-00034 (Merged Guindy (GDY) and Velachery (VLC) into Guindy Velachery (GVY)): not a change of SQL or of a setting. Whether to take it back is the company's decision

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
