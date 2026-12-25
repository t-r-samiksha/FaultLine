# Fix for INC-0001, version 1

Status: awaiting_approval. on\_time\_pct shows 87.7 for 2027-01-12. Without the causes it is 96.4

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- CHG-237 (Stations S07 and S08 merged; scans now use S70)
- CHG-682 (Simplified the on-time model)

## Evidence

- on\_time\_pct was 87.7 on 2027-01-12; normal is 96.8. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It goes wrong at fct\_on\_time. on-time %: 87.7, normally 96.8; % with promised\_time 10:30:00: 33.3, normally 11.1; % with promised\_time 12:00:00: 66.7, normally 88.9 (EV-0014, EV-0015, EV-0016, EV-0017)
- 186 of 444 records with station\_code = S70 are bad (EV-0020)
- SUS-05: Stations S07 and S08 merged; scans now use S70 (EV-0023)
- SUS-07: Simplified the on-time model (EV-0023)
- The number breaks with these changes together, and undoing any one of them fixes it (EV-0028, EV-0029, EV-0030, EV-0031, EV-0032)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of fct\_on\_time from before CHG-682 | Fixed rules | 3 | 96.4 | RECOMMENDED | none | EV-0050 |
| FIX-B Use 12:00:00 instead of TIME '10:30' when promised\_time is not found | Fixed rules | 4 | 96.7 | reject | honest: 6 parcels that really were late are hidden; contained: 6 other parcels changed, and the number of 8 past days | EV-0052 |
| FIX-C Use station\_alias to map merged codes | AI | 3 | 96.4 | pass | none | EV-0058 |
| FIX-D Explicitly handle merged S70 as S07 or S08 | AI | 3 | 96.4 | pass | none | EV-0060 |

## Patch of FIX-A

SHA-256: `0fc8027f038ab27d65cfeabbe50c93f4abfac2376e642cadc097391ebe5bc91b`

````diff
--- a/models/fct_on_time.sql
+++ b/models/fct_on_time.sql
@@ -4,6 +4,7 @@
        COALESCE(p.promised_time, TIME '10:30') AS promised_time,
        j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') AS on_time
 FROM int_journey j
+LEFT JOIN station_alias a    ON a.new_code = j.station_code
 LEFT JOIN LATERAL (
     -- the promise that was valid when the parcel was delivered
     SELECT COALESCE((SELECT h.value::time FROM settings_history h
@@ -11,5 +12,5 @@
                        AND h.setting = 'promised_time' AND h.valid_from <= j.delivered_at
                      ORDER BY h.valid_from DESC LIMIT 1), d.promised_time) AS promised_time
     FROM delivery_promise d
-    WHERE d.station_code = j.station_code AND d.service = j.service
+    WHERE d.station_code = COALESCE(a.old_code, j.station_code) AND d.service = j.service
 ) p ON true
````

## Risks

- What CHG-682 (Simplified the on-time model) was meant to improve is lost

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of fct\_on\_time that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 2027-01-12. The fix corrects only the days that are built again

## No patch for

- CHG-237 (Stations S07 and S08 merged; scans now use S70): not a change of SQL or of a setting. Whether to take it back is the company's decision

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
