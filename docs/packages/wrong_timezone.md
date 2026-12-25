# Fix for INC-0001, version 1

Status: awaiting_approval. on\_time\_pct shows 92.1 for 2027-01-12. Without the causes it is 96.4

FAULTLINE has changed nothing. A person decides, and a person applies the patch.

## Cause: PROVEN

- CHG-237 (Timezone of station S09 updated)

## Evidence

- on\_time\_pct was 92.1 on 2027-01-12; normal is 96.8. Jobs: no job failed (EV-0001, EV-0002, EV-0005)
- It goes wrong at int\_journey. average local delivery time, minutes after midnight: 611.9, normally 605.2 (EV-0011, EV-0012, EV-0013)
- 92 of 222 records with station\_code = S09 are bad (EV-0020)
- SUS-07: Timezone of station S09 updated (EV-0023)
- The number breaks with this change, and undoing it fixes the number (EV-0027, EV-0028, EV-0029)

## Fixes that were tested

| Fix | Written by | Changed lines | Number | Result | Tests that failed | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| FIX-A Put back America/Chicago, the value from before CHG-237 | Fixed rules | 2 | 96.4 | RECOMMENDED | none | EV-0045 |
| FIX-B Override S09 timezone with CASE | AI | 13 | 92.1 | reject | recovered: The number is 92.1 and is still wrong; repaired: 86 parcels still have a wrong result | EV-0051 |
| FIX-C Override S09 timezone via UNION ALL | AI | 25 | None | reject | recovered: The pipeline failed: ERROR: syntax error at or near "UNION" | EV-0053 |
| FIX-D Use subquery with UNION ALL for S09 override (second try) | AI | 17 | None | reject | recovered: The pipeline failed: ERROR: syntax error at or near "UNION" | EV-0059 |

## Patch of FIX-A

SHA-256: `7bb5a935386941ddbe42d88bf5de7939fafe8c494cbe81205e7ebbd793db4b75`

````diff
--- a/settings/stations/S09/timezone
+++ b/settings/stations/S09/timezone
@@ -1,2 +1,2 @@
-America/New_York
+America/Chicago
 valid from 2027-01-12T05:00:00+00:00
````

## Risks

- What CHG-237 (Timezone of station S09 updated) was meant to improve is lost

## How to take it back

- Give stations.S09.timezone its present value again
- Run the pipeline again

## Past data

- Run the pipeline again for every day since 2027-01-12. The fix corrects only the days that are built again

## No patch for

- Use CASE to override S09 timezone (second try): the same as another draft

## Unknown

- The sandbox used copies of the days that the check needs, not the whole history
- Nobody has checked whether another team depends on what is changed
