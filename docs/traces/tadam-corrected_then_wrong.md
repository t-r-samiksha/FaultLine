# Reasoning trace: tadam-corrected_then_wrong

Status: `verdict_ready`

| Step | Kind | Name | Detail | Evidence | Time (ms) |
| --- | --- | --- | --- | --- | --- |
| 1 | state | detecting |  |  |  |
| 2 | tool_call | metric\_history | arguments: \["on\_time\_pct", 57\]; rows: 57 | EV-0001 | 16 |
| 3 | tool_call | job\_runs | arguments: \["2026-12-27T00:00:00+00:00", "2027-03-05T00:00:00+00:00"\]; rows: 10 |  | 6 |
| 4 | tool_call | published\_history | arguments: \["on\_time\_pct", 57\]; rows: 57 | EV-0002 | 6 |
| 5 | rule | compare\_past\_days | metric: on\_time\_pct; limit: 0.1; days: 56; result: 56 of 56 past days have another number than when they were first published |  |  |
| 6 | tool_call | metric\_history | arguments: \["on\_time\_pct", 183\]; rows: 57 | EV-0003 | 15 |
| 7 | rule | compare\_with\_past | metric: on\_time\_pct; day: 2027-01-04; actual: 92.5; expected: 96.7; change: -4.2; score: 8.4; limits: {"score": 4, "change": 2.0}; result: incident; past: as first published; warning: This has lasted since 14 December 2026. The weeks after that are not used as normal |  |  |
| 8 | tool_call | metric\_history | arguments: \["counted\_pct", 57\]; rows: 57 | EV-0004 | 84 |
| 9 | tool_call | published\_history | arguments: \["counted\_pct", 57\]; rows: 0 | EV-0005 | 0 |
| 10 | rule | compare\_past\_days | metric: counted\_pct; limit: 0.1; days: 0; result: Not possible: the platform keeps no record of the numbers it published earlier |  |  |
| 11 | rule | compare\_with\_past | metric: counted\_pct; day: 2027-01-04; actual: 100.0; expected: 100.0; change: 0.0; score: 0.0; limits: {"score": 4, "change": 2.0}; result: normal; past: as it is now |  |  |
| 12 | state | investigating | step: jobs |  |  |
| 13 | tool_call | job\_runs | arguments: \["2027-01-03T00:00:00+00:00", "2027-01-06T00:00:00+00:00"\]; rows: 10 | EV-0006 | 5 |
| 14 | state | investigating | step: locate |  |  |
| 15 | tool_call | lineage | arguments: \[\]; rows: 9 | EV-0007 | 7 |
| 16 | tool_call | step\_checks | arguments: \["clean\_scans", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 17 | rule | check\_step | step: clean\_scans; ok: null; finding: null |  |  |
| 18 | tool_call | step\_checks | arguments: \["parcel\_journeys", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 19 | rule | check\_step | step: parcel\_journeys; ok: null; finding: null |  |  |
| 20 | tool_call | step\_checks | arguments: \["parcel\_promises", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\]; rows: 6 | EV-0008 | 37 |
| 21 | rule | check\_step | step: parcel\_promises; ok: true; finding: null |  |  |
| 22 | tool_call | step\_checks | arguments: \["delivery\_results", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 23 | rule | check\_step | step: delivery\_results; ok: null; finding: null |  |  |
| 24 | tool_call | step\_checks | arguments: \["daily\_on\_time", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 25 | rule | check\_step | step: daily\_on\_time; ok: null; finding: null |  |  |
| 26 | tool_call | affected\_groups | arguments: \["on\_time\_pct", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\]; rows: 90 | EV-0009 | 36 |
| 27 | rule | find\_shared\_value | result: \[\] |  |  |
| 28 | rule | severity | affected\_pct: 4.2; priority\_bad: 10; priority\_limit: 100; result: S3 |  |  |
| 29 | state | investigating | step: suspects |  |  |
| 30 | tool_call | lineage | arguments: \[true\]; rows: 9 | EV-0010 | 7 |
| 31 | tool_call | components | arguments: \[\]; rows: 4 | EV-0011 | 0 |
| 32 | tool_call | changes | arguments: \["2026-12-07T00:00:00+00:00", "2027-01-06T00:00:00+00:00"\]; rows: 10 | EV-0012 | 8 |
| 33 | tool_call | changes | arguments: \["2027-01-06T00:00:00+00:00", "2037-01-03T00:00:00+00:00"\]; rows: 0 |  | 6 |
| 34 | tool_call | first\_bad\_at | arguments: \["on\_time\_pct", "2026-12-14", null, null\]; rows: 1 | EV-0013 | 13 |
| 35 | rule | could\_alter\_data | suspect\_id: SUS-01; result: false; reason: prices cannot alter the source data |  |  |
| 36 | rule | drop\_suspect | suspect\_id: SUS-01; result: false; reason: null |  |  |
| 37 | tool_call | undo | arguments: \["CH-00009", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 38 | rule | could\_alter\_data | suspect\_id: SUS-02; result: false; reason: opening hours cannot alter the source data |  |  |
| 39 | rule | drop\_suspect | suspect\_id: SUS-02; result: false; reason: null |  |  |
| 40 | tool_call | undo | arguments: \["CH-00010", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 41 | rule | could\_alter\_data | suspect\_id: SUS-03; result: false; reason: help texts cannot alter the source data |  |  |
| 42 | rule | drop\_suspect | suspect\_id: SUS-03; result: false; reason: null |  |  |
| 43 | tool_call | undo | arguments: \["CH-00011", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 44 | rule | could\_alter\_data | suspect\_id: SUS-04; result: false; reason: opening hours cannot alter the source data |  |  |
| 45 | rule | drop\_suspect | suspect\_id: SUS-04; result: false; reason: null |  |  |
| 46 | tool_call | undo | arguments: \["CH-00012", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 47 | rule | could\_alter\_data | suspect\_id: SUS-05; result: false; reason: prices cannot alter the source data |  |  |
| 48 | rule | drop\_suspect | suspect\_id: SUS-05; result: false; reason: null |  |  |
| 49 | tool_call | undo | arguments: \["CH-00013", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 50 | rule | could\_alter\_data | suspect\_id: SUS-06; result: false; reason: opening hours cannot alter the source data |  |  |
| 51 | rule | drop\_suspect | suspect\_id: SUS-06; result: false; reason: null |  |  |
| 52 | tool_call | undo | arguments: \["CH-00014", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 53 | rule | could\_alter\_data | suspect\_id: SUS-07; result: true; reason: clean\_scans feeds the number |  |  |
| 54 | rule | drop\_suspect | suspect\_id: SUS-07; result: false; reason: null |  |  |
| 55 | tool_call | undo | arguments: \["CH-00015", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 2 |
| 56 | rule | could\_alter\_data | suspect\_id: SUS-08; result: true; reason: delivery\_promises feeds the number |  |  |
| 57 | rule | drop\_suspect | suspect\_id: SUS-08; result: false; reason: null |  |  |
| 58 | tool_call | undo | arguments: \["CH-00034", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 59 | rule | could\_alter\_data | suspect\_id: SUS-09; result: true; reason: delivery\_promises feeds the number |  |  |
| 60 | rule | drop\_suspect | suspect\_id: SUS-09; result: false; reason: null |  |  |
| 61 | tool_call | undo | arguments: \["CH-00035", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 62 | rule | could\_alter\_data | suspect\_id: SUS-10; result: true; reason: delivery\_promises feeds the number |  |  |
| 63 | rule | drop\_suspect | suspect\_id: SUS-10; result: false; reason: null |  |  |
| 64 | tool_call | undo | arguments: \["CH-00036", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 0 |
| 65 | tool_call | changes | arguments: \["2026-11-14T00:00:00+00:00", "2026-12-07T00:00:00+00:00"\]; rows: 5 | EV-0014 | 5 |
| 66 | rule | older\_changes | found: 5; touch\_the\_same\_steps: \["CH-00008"\] |  |  |
| 67 | tool_call | undo | arguments: \["CH-00008", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 2 |
| 68 | rule | drop\_suspect | suspect\_id: SUS-11; result: false; reason: null |  |  |
| 69 | rule | same\_thing | replaced: {"SUS-08": "SUS-09"} |  |  |
| 70 | tool_call | code\_that\_ran | arguments: \[\] |  | 2 |
| 71 | state | investigating | step: replay |  |  |
| 72 | rule | first\_suspicion\_asked | changes: 11 |  |  |
| 73 | tool_call | copy\_table | arguments: \["delivery\_promises", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 5 |
| 74 | tool_call | copy\_table | arguments: \["parcels", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 5 |
| 75 | tool_call | copy\_table | arguments: \["scans", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 7 |
| 76 | tool_call | copy\_table | arguments: \["station\_code\_map", \["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07", "2027-01-04"\]\] |  | 6 |
| 77 | tool_call | sandbox\_load | tables: \[{"table": "delivery\_promises", "rows": 36}, {"table": "parcels", "rows": 7115}, {"table": "scans", "rows": 43074}, {"table": "station\_code\_map", "rows": 0}\] | EV-0015 | 7422 |
| 78 | tool_call | replay\_run | run\_id: RUN-01; purpose: All replayable changes on; changes\_on: \["SUS-07", "SUS-08", "SUS-09", "SUS-10"\]; value: 92.5; is\_bad: true; error: null | EV-0016 | 345 |
| 79 | rule | sandbox\_matches\_live | run\_id: RUN-01; sandbox: 92.5; live: 92.5; max\_gap: 0.5; result: true |  |  |
| 80 | tool_call | replay\_run | run\_id: RUN-02; purpose: All replayable changes undone; changes\_on: \[\]; value: 96.3; is\_bad: false; error: null | EV-0017 | 356 |
| 81 | tool_call | replay\_run | run\_id: RUN-03; purpose: Search for a smaller set; changes\_on: \["SUS-07"\]; value: 96.3; is\_bad: false; error: null | EV-0018 | 350 |
| 82 | tool_call | replay\_run | run\_id: RUN-04; purpose: Search for a smaller set; changes\_on: \["SUS-08", "SUS-09"\]; value: 96.3; is\_bad: false; error: null | EV-0019 | 341 |
| 83 | tool_call | replay\_run | run\_id: RUN-05; purpose: Search for a smaller set; changes\_on: \["SUS-10"\]; value: 92.5; is\_bad: true; error: null | EV-0020 | 428 |
| 84 | tool_call | replay\_run | run\_id: RUN-06; purpose: Search for a smaller set; changes\_on: \["SUS-07", "SUS-08", "SUS-09"\]; value: 96.3; is\_bad: false; error: null | EV-0021 | 338 |
| 85 | rule | confirm\_causes | cause\_ids: \["SUS-10"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 86 | llm_call | first\_suspicion | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: null; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: 2c9419661ea8ade4e0225568daa82d133d3aac97cf0073aba1b3d202f2f9e3a6; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: null; request\_id: null; stop\_reason: null; outcome: the provider's limit was reached; tokens: not reported |  | 277 |
| 87 | rule | first\_suspicion | answered: false; why: the provider's limit was reached, and waiting for it would take too long |  |  |
| 88 | tool_call | replay\_run | run\_id: RUN-07; purpose: Only the cause on, with older changes undone too; changes\_on: \["SUS-10"\]; value: 92.5; is\_bad: true; error: null | EV-0022 | 338 |
| 89 | rule | confirm\_causes | cause\_ids: \["SUS-10"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 90 | tool_call | copy\_table | arguments: \["delivery\_promises", \["2027-01-04"\]\] |  | 8 |
| 91 | tool_call | copy\_table | arguments: \["parcels", \["2027-01-04"\]\] |  | 7 |
| 92 | tool_call | copy\_table | arguments: \["scans", \["2027-01-04"\]\] |  | 5 |
| 93 | tool_call | copy\_table | arguments: \["station\_code\_map", \["2027-01-04"\]\] |  | 6 |
| 94 | state | investigating | step: verdict |  |  |
| 95 | rule | decide\_verdict | result: PROVEN; finding: null; cause\_ids: \["SUS-10"\]; ran: true; reproduced\_live: true; still\_bad\_with\_all\_undone: false; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\]; undone\_matches\_live: true; no\_live\_number: false |  | 1 |
| 96 | state | investigating | step: impact |  |  |
| 97 | tool_call | records\_due | arguments: \["2027-01-04"\]; rows: 3 | EV-0023 | 8 |
| 98 | rule | measure\_impact | available: true; compared\_runs: \["RUN-01", "RUN-06"\]; reasons: \[\]; summary: null; groups: {"wrongly\_bad": 44, "wrongly\_good": 0, "missing": 0, "truly\_bad": 43, "correct": 1068, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}; results: {}; not\_compared: \[\]; past\_days: On time: 56 of 56 past days have another number than when they were first published. They moved by -4.8 to -2.3 points. The sandbox re-ran 5 of them with every cause undone, and 5 show the first published number again | EV-0024, EV-0025 | 33 |
| 99 | rule | failure\_domain | result: \["infrastructure or configuration"\] |  |  |
| 100 | state | investigating | step: notes |  |  |
| 101 | state | investigating | step: report |  |  |
| 102 | llm_call | write\_report | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: null; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: 000883394d0b06d9ea86cb260146fdcefa902c82a000041dcac285631b47810c; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: null; request\_id: null; stop\_reason: null; outcome: the provider's limit was reached; tokens: not reported |  | 185 |
| 103 | state | verdict\_ready |  |  |  |

Totals: 49 tool calls, 7 of them replay runs, 2 LLM calls.
