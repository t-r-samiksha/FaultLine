# Fix for INC-0001, version 1

Status: awaiting_approval. on\_time\_pct shows 86.3 for 2027-01-12. Without the causes it is 96.4

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- CHG-237 (Tidied the on-time comparison)

## Evidence

- on\_time\_pct was 86.3 on 2027-01-12; normal is 96.8. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- 56 of 56 past days have another number than when they were first published (on\_time\_pct). They moved by -12.4 to -9.2 points (EV-0002)
- It goes wrong at fct\_on\_time. on-time %: 86.2, normally 96.8 (EV-0014, EV-0015, EV-0016, EV-0017)
- SUS-05: Tidied the on-time comparison (EV-0023)
- The number breaks with this change, and undoing it fixes the number (EV-0027, EV-0028, EV-0029)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back the SQL of fct\_on\_time from before CHG-237 | Fixed rules | 2 | 96.4 | RECOMMENDED | none | EV-0047 |
| FIX-B Use 12:00:00 instead of TIME '10:30' when promised\_time is not found | Fixed rules | 4 | 87.9 | reject | recovered: The number is 87.9 and is still wrong; repaired: 172 parcels still have a wrong result; honest: 3 parcels that really were late are hidden; contained: 3 other parcels changed, and the number of 8 past days | EV-0049 |

## Patch of FIX-A

SHA-256: `8a22f5dc55bd48355e679ddb4f78efea9e4d5a989a9293f2675acf48c98d5af1`

````diff
--- a/models/fct_on_time.sql
+++ b/models/fct_on_time.sql
@@ -2,7 +2,7 @@
 SELECT j.tracking_no, j.station_code, j.service, j.priority, j.promise_date,
        j.delivered_local,
        COALESCE(p.promised_time, TIME '10:30') AS promised_time,
-       j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') - interval '30 minutes' AS on_time
+       j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') AS on_time
 FROM int_journey j
 LEFT JOIN station_alias a    ON a.new_code = j.station_code
 LEFT JOIN LATERAL (
````

## Risks

- What CHG-237 (Tidied the on-time comparison) was meant to improve is lost

## How to take it back

- Take the patch back: git apply -R, or deploy the SQL of fct\_on\_time that runs now again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 2026-11-17. The fix corrects only the days that are built again

## No patch for

- Revert to original on-time logic: the same as another draft
- Keep 30‑minute buffer in on-time check: it changes nothing
- Restore original on-time logic (second try): the same as another draft
- Add 30‑minute buffer to on-time check (second try): it changes nothing

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
