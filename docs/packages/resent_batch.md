# Fix for INC-0001, version 1

Status: awaiting_approval. on\_time\_pct shows 89.5 for 2027-01-12. Without the causes it is 96.4

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- CHG-682 (Keep the most recent copy of each scan)
- batch 20270112-S09 (444 scans in batch 20270112-S09 had already arrived earlier)

## Evidence

- on\_time\_pct was 89.5 on 2027-01-12; normal is 96.8. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It goes wrong at stg\_scans. average seconds from scan to server: 1353.4, normally 60.4; average minute of DELIVERED: 975.2, normally 965.2; average minute of OUT\_FOR\_DELIVERY: 885.6, normally 875.4 (EV-0007, EV-0008, EV-0009, EV-0010)
- 144 of 222 records with station\_code = S09 are bad (EV-0020)
- SUS-06: Keep the most recent copy of each scan (EV-0023)
- SUS-08: 444 scans in batch 20270112-S09 had already arrived earlier (EV-0023)
- The number breaks with these changes together, and undoing any one of them fixes it (EV-0027, EV-0028, EV-0029, EV-0030, EV-0031)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of stg\_scans from before CHG-682 | Fixed rules | 2 | 96.4 | RECOMMENDED | none | EV-0047 |
| FIX-B Use DESC to keep most recent scan per type | AI | 1 | 89.5 | reject | recovered: The number is 89.5 and is still wrong; repaired: 138 parcels still have a wrong result | EV-0050 |
| FIX-C Use window function to keep most recent scan per type | AI | 11 | 89.5 | reject | recovered: The number is 89.5 and is still wrong; repaired: 138 parcels still have a wrong result | EV-0052 |

## Patch of FIX-A

SHA-256: `cc04bdb546f96e33c25fb8aa8a50e9ccd789a7b1ef85df837db81db5834bef65`

````diff
--- a/models/stg_scans.sql
+++ b/models/stg_scans.sql
@@ -2,4 +2,4 @@
 SELECT DISTINCT ON (tracking_no, event_type)
        tracking_no, station_code, event_type, event_at, received_at, batch_id
 FROM raw_scans
-ORDER BY tracking_no, event_type, received_at DESC
+ORDER BY tracking_no, event_type, received_at
````

## Risks

- What CHG-682 (Keep the most recent copy of each scan) was meant to improve is lost

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of stg\_scans that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 2027-01-12. The fix corrects only the days that are built again

## No patch for

- batch 20270112-S09 (444 scans in batch 20270112-S09 had already arrived earlier): not a change of SQL or of a setting. Whether to take it back is the company's decision
- Use DISTINCT ON with DESC to keep latest scan (second try): the same as another draft
- Use ROW\_NUMBER to keep latest scan per group (second try): the same as another draft

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
