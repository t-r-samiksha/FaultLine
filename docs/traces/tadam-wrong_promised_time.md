# Reasoning trace: tadam-wrong_promised_time

Status: `verdict_ready`

| Step | Kind | Name | Detail | Evidence | Time (ms) |
| --- | --- | --- | --- | --- | --- |
| 1 | state | detecting |  |  |  |
| 2 | tool_call | metric\_history | arguments: \["on\_time\_pct", 57\]; rows: 57 | EV-0001 | 13 |
| 3 | tool_call | job\_runs | arguments: \["2026-12-27T00:00:00+00:00", "2027-03-05T00:00:00+00:00"\]; rows: 10 |  | 6 |
| 4 | tool_call | published\_history | arguments: \["on\_time\_pct", 57\]; rows: 57 | EV-0002 | 6 |
| 5 | rule | compare\_past\_days | metric: on\_time\_pct; limit: 0.1; days: 56; result: 56 of 56 past days have another number than when they were first published |  |  |
| 6 | rule | compare\_with\_past | metric: on\_time\_pct; day: 2027-01-04; actual: 92.0; expected: 95.9; change: -3.9; score: 4.05; limits: {"score": 4, "change": 2.0}; result: incident; past: as first published |  |  |
| 7 | tool_call | metric\_history | arguments: \["counted\_pct", 57\]; rows: 57 | EV-0003 | 76 |
| 8 | tool_call | published\_history | arguments: \["counted\_pct", 57\]; rows: 0 | EV-0004 | 0 |
| 9 | rule | compare\_past\_days | metric: counted\_pct; limit: 0.1; days: 0; result: Not possible: the platform keeps no record of the numbers it published earlier |  |  |
| 10 | rule | compare\_with\_past | metric: counted\_pct; day: 2027-01-04; actual: 100.0; expected: 100.0; change: 0.0; score: 0.0; limits: {"score": 4, "change": 2.0}; result: normal; past: as it is now |  |  |
| 11 | state | investigating | step: jobs |  |  |
| 12 | tool_call | job\_runs | arguments: \["2027-01-03T00:00:00+00:00", "2027-01-06T00:00:00+00:00"\]; rows: 10 | EV-0005 | 5 |
| 13 | state | investigating | step: locate |  |  |
| 14 | tool_call | lineage | arguments: \[\]; rows: 9 | EV-0006 | 7 |
| 15 | tool_call | step\_checks | arguments: \["clean\_scans", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 0 |
| 16 | rule | check\_step | step: clean\_scans; ok: null; finding: null |  |  |
| 17 | tool_call | step\_checks | arguments: \["parcel\_journeys", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 0 |
| 18 | rule | check\_step | step: parcel\_journeys; ok: null; finding: null |  |  |
| 19 | tool_call | step\_checks | arguments: \["parcel\_promises", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\]; rows: 9 | EV-0007 | 34 |
| 20 | rule | check\_step | step: parcel\_promises; ok: true; finding: null |  |  |
| 21 | tool_call | step\_checks | arguments: \["delivery\_results", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 0 |
| 22 | rule | check\_step | step: delivery\_results; ok: null; finding: null |  |  |
| 23 | tool_call | step\_checks | arguments: \["daily\_on\_time", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 0 |
| 24 | rule | check\_step | step: daily\_on\_time; ok: null; finding: null |  |  |
| 25 | tool_call | affected\_groups | arguments: \["on\_time\_pct", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\]; rows: 135 | EV-0008 | 37 |
| 26 | rule | find\_shared\_value | result: \[\] |  |  |
| 27 | rule | severity | affected\_pct: 3.9; priority\_bad: 10; priority\_limit: 100; result: S3 |  |  |
| 28 | state | investigating | step: suspects |  |  |
| 29 | tool_call | lineage | arguments: \[true\]; rows: 9 | EV-0009 | 6 |
| 30 | tool_call | components | arguments: \[\]; rows: 4 | EV-0010 | 0 |
| 31 | tool_call | changes | arguments: \["2026-12-28T00:00:00+00:00", "2027-01-06T00:00:00+00:00"\]; rows: 3 | EV-0011 | 8 |
| 32 | tool_call | changes | arguments: \["2027-01-06T00:00:00+00:00", "2037-01-03T00:00:00+00:00"\]; rows: 0 |  | 6 |
| 33 | tool_call | first\_bad\_at | arguments: \["on\_time\_pct", "2027-01-04", null, null\]; rows: 1 | EV-0012 | 13 |
| 34 | rule | could\_alter\_data | suspect\_id: SUS-01; result: false; reason: opening hours cannot alter the source data |  |  |
| 35 | rule | drop\_suspect | suspect\_id: SUS-01; result: false; reason: null |  |  |
| 36 | tool_call | undo | arguments: \["CH-00014", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 0 |
| 37 | rule | could\_alter\_data | suspect\_id: SUS-02; result: true; reason: clean\_scans feeds the number |  |  |
| 38 | rule | drop\_suspect | suspect\_id: SUS-02; result: false; reason: null |  |  |
| 39 | tool_call | undo | arguments: \["CH-00015", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 2 |
| 40 | rule | could\_alter\_data | suspect\_id: SUS-03; result: true; reason: delivery\_promises feeds the number |  |  |
| 41 | rule | drop\_suspect | suspect\_id: SUS-03; result: false; reason: null |  |  |
| 42 | tool_call | undo | arguments: \["CH-00034", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 0 |
| 43 | tool_call | changes | arguments: \["2026-12-05T00:00:00+00:00", "2026-12-28T00:00:00+00:00"\]; rows: 5 |  | 6 |
| 44 | rule | older\_changes | found: 5; touch\_the\_same\_steps: \[\] |  |  |
| 45 | rule | same\_thing | replaced: {} |  |  |
| 46 | tool_call | code\_that\_ran | arguments: \[\] |  | 2 |
| 47 | state | investigating | step: replay |  |  |
| 48 | rule | first\_suspicion\_asked | changes: 3 |  |  |
| 49 | tool_call | copy\_table | arguments: \["delivery\_promises", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 6 |
| 50 | tool_call | copy\_table | arguments: \["parcels", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 4 |
| 51 | tool_call | copy\_table | arguments: \["scans", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 6 |
| 52 | tool_call | copy\_table | arguments: \["station\_code\_map", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"\]\] |  | 6 |
| 53 | tool_call | sandbox\_load | tables: \[{"table": "delivery\_promises", "rows": 36}, {"table": "parcels", "rows": 10721}, {"table": "scans", "rows": 64915}, {"table": "station\_code\_map", "rows": 0}\] | EV-0013 | 11026 |
| 54 | tool_call | replay\_run | run\_id: RUN-01; purpose: All replayable changes on; changes\_on: \["SUS-02", "SUS-03"\]; value: 92.0; is\_bad: true; error: null | EV-0014 | 453 |
| 55 | rule | sandbox\_matches\_live | run\_id: RUN-01; sandbox: 92.0; live: 92.0; max\_gap: 0.5; result: true |  |  |
| 56 | tool_call | replay\_run | run\_id: RUN-02; purpose: All replayable changes undone; changes\_on: \[\]; value: 96.3; is\_bad: false; error: null | EV-0015 | 643 |
| 57 | tool_call | replay\_run | run\_id: RUN-03; purpose: Search for a smaller set; changes\_on: \["SUS-02"\]; value: 96.3; is\_bad: false; error: null | EV-0016 | 473 |
| 58 | tool_call | replay\_run | run\_id: RUN-04; purpose: Search for a smaller set; changes\_on: \["SUS-03"\]; value: 92.0; is\_bad: true; error: null | EV-0017 | 462 |
| 59 | rule | confirm\_causes | cause\_ids: \["SUS-03"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 60 | llm_call | first\_suspicion | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: null; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: 30a4f97a48a26d4c7b9726a9b91e884f52900697f9bb5936fef232d6d4759899; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: null; request\_id: null; stop\_reason: null; outcome: the provider's limit was reached; tokens: not reported |  | 168 |
| 61 | rule | first\_suspicion | answered: false; why: the provider's limit was reached, and waiting for it would take too long |  |  |
| 62 | tool_call | copy\_table | arguments: \["delivery\_promises", \["2027-01-04"\]\] |  | 5 |
| 63 | tool_call | copy\_table | arguments: \["parcels", \["2027-01-04"\]\] |  | 6 |
| 64 | tool_call | copy\_table | arguments: \["scans", \["2027-01-04"\]\] |  | 6 |
| 65 | tool_call | copy\_table | arguments: \["station\_code\_map", \["2027-01-04"\]\] |  | 7 |
| 66 | state | investigating | step: verdict |  |  |
| 67 | rule | decide\_verdict | result: PROVEN; finding: null; cause\_ids: \["SUS-03"\]; ran: true; reproduced\_live: true; still\_bad\_with\_all\_undone: false; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\]; undone\_matches\_live: true; no\_live\_number: false |  | 1 |
| 68 | state | investigating | step: impact |  |  |
| 69 | tool_call | records\_due | arguments: \["2027-01-04"\]; rows: 3 | EV-0018 | 5 |
| 70 | rule | measure\_impact | available: true; compared\_runs: \["RUN-01", "RUN-03"\]; reasons: \[\]; summary: null; groups: {"wrongly\_bad": 49, "wrongly\_good": 0, "missing": 0, "truly\_bad": 43, "correct": 1063, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}; results: {}; not\_compared: \[\]; past\_days: On time: 56 of 56 past days have another number than when they were first published. They moved by -4.2 to -2.2 points. The sandbox re-ran 8 of them with every cause undone, and 8 show the first published number again | EV-0019, EV-0020 | 20 |
| 71 | rule | failure\_domain | result: \["infrastructure or configuration"\] |  |  |
| 72 | state | investigating | step: notes |  |  |
| 73 | state | investigating | step: report |  |  |
| 74 | llm_call | write\_report | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: null; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: 34e4d9003668d47328fb58e57b6816bbd66cf586ef85b9ce36fd0ae6c111d586; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: null; request\_id: null; stop\_reason: null; outcome: the provider's limit was reached; tokens: not reported |  | 375 |
| 75 | state | verdict\_ready |  |  |  |

Totals: 37 tool calls, 4 of them replay runs, 2 LLM calls.
