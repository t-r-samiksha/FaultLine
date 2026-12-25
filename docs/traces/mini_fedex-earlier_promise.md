# Reasoning trace: mini_fedex-earlier_promise

Status: `verdict_ready`

| Step | Kind | Name | Detail | Evidence | Time (ms) |
| --- | --- | --- | --- | --- | --- |
| 1 | state | detecting |  |  |  |
| 2 | tool_call | metric\_history | arguments: \["on\_time\_pct", 57\]; rows: 57 | EV-0001 | 90 |
| 3 | tool_call | published\_history | arguments: \["on\_time\_pct", 57\]; rows: 57 | EV-0002 | 7 |
| 4 | rule | compare\_past\_days | metric: on\_time\_pct; limit: 0.1; days: 56; result: 56 of 56 past days have another number than when they were first published |  |  |
| 5 | rule | compare\_with\_past | metric: on\_time\_pct; day: 2027-01-12; actual: 86.3; expected: 96.8; change: -10.5; score: 21.0; limits: {"score": 4, "change": 2.0}; result: incident; past: as first published |  |  |
| 6 | tool_call | metric\_history | arguments: \["parcels\_counted\_pct", 57\]; rows: 57 | EV-0003 | 88 |
| 7 | tool_call | published\_history | arguments: \["parcels\_counted\_pct", 57\]; rows: 57 | EV-0004 | 50 |
| 8 | rule | compare\_past\_days | metric: parcels\_counted\_pct; limit: 0.1; days: 56; result: 0 of 56 past days have another number than when they were first published |  |  |
| 9 | rule | compare\_with\_past | metric: parcels\_counted\_pct; day: 2027-01-12; actual: 100.0; expected: 100.0; change: 0.0; score: 0.0; limits: {"score": 4, "change": 2.0}; result: normal; past: as first published |  |  |
| 10 | state | investigating | step: jobs |  |  |
| 11 | tool_call | job\_runs | arguments: \["2027-01-11T00:00:00+00:00", "2027-01-14T00:00:00+00:00"\]; rows: 8 | EV-0005 | 6 |
| 12 | state | investigating | step: locate |  |  |
| 13 | tool_call | lineage | arguments: \[\]; rows: 10 | EV-0006 | 9 |
| 14 | tool_call | step\_checks | arguments: \["stg\_scans", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\]; rows: 135 | EV-0007, EV-0008, EV-0009, EV-0010 | 329 |
| 15 | rule | check\_step | step: stg\_scans; ok: true; finding: null |  |  |
| 16 | tool_call | step\_checks | arguments: \["int\_journey", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\]; rows: 194 | EV-0011, EV-0012, EV-0013 | 133 |
| 17 | rule | check\_step | step: int\_journey; ok: true; finding: null |  |  |
| 18 | tool_call | step\_checks | arguments: \["fct\_on\_time", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\]; rows: 220 | EV-0014, EV-0015, EV-0016, EV-0017 | 142 |
| 19 | rule | check\_step | step: fct\_on\_time; ok: false; finding: on-time %: 86.2, normally 96.8 |  |  |
| 20 | tool_call | step\_checks | arguments: \["on\_time\_daily", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\]; rows: 33 | EV-0018, EV-0019 | 35 |
| 21 | rule | check\_step | step: on\_time\_daily; ok: false; finding: on-time %: 86.3, normally 96.8 |  |  |
| 22 | tool_call | affected\_groups | arguments: \["on\_time\_pct", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\]; rows: 126 | EV-0020 | 67 |
| 23 | rule | find\_shared\_value | result: \[\] |  |  |
| 24 | rule | severity | affected\_pct: 10.5; priority\_bad: 10; priority\_limit: 10; result: S1 |  |  |
| 25 | state | investigating | step: suspects |  |  |
| 26 | tool_call | lineage | arguments: \[true\]; rows: 10 | EV-0021 | 6 |
| 27 | tool_call | components | arguments: \[\]; rows: 6 | EV-0022 | 5 |
| 28 | tool_call | changes | arguments: \["2027-01-05T00:00:00+00:00", "2027-01-14T00:00:00+00:00"\]; rows: 7 | EV-0023 | 1514 |
| 29 | tool_call | first\_bad\_at | arguments: \["on\_time\_pct", "2027-01-12", null, null\]; rows: 1 | EV-0024 | 73 |
| 30 | rule | could\_alter\_data | suspect\_id: SUS-01; result: false; reason: pipeline runner cannot alter the source data |  |  |
| 31 | rule | drop\_suspect | suspect\_id: SUS-01; result: false; reason: null |  |  |
| 32 | tool_call | undo | arguments: \["CHG-682", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 0 |
| 33 | rule | could\_alter\_data | suspect\_id: SUS-02; result: false; reason: reporting account cannot alter the source data |  |  |
| 34 | rule | drop\_suspect | suspect\_id: SUS-02; result: false; reason: null |  |  |
| 35 | tool_call | undo | arguments: \["CHG-882", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 0 |
| 36 | rule | could\_alter\_data | suspect\_id: SUS-03; result: false; reason: backup job cannot alter the source data |  |  |
| 37 | rule | drop\_suspect | suspect\_id: SUS-03; result: false; reason: null |  |  |
| 38 | tool_call | undo | arguments: \["CHG-164", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 0 |
| 39 | rule | could\_alter\_data | suspect\_id: SUS-04; result: false; reason: dashboard cannot alter the source data |  |  |
| 40 | rule | drop\_suspect | suspect\_id: SUS-04; result: true; reason: Nothing that feeds the number uses this |  |  |
| 41 | rule | could\_alter\_data | suspect\_id: SUS-05; result: true; reason: fct\_on\_time feeds the number |  |  |
| 42 | rule | drop\_suspect | suspect\_id: SUS-05; result: false; reason: null |  |  |
| 43 | tool_call | undo | arguments: \["CHG-237", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 4 |
| 44 | rule | could\_alter\_data | suspect\_id: SUS-06; result: false; reason: alerting cannot alter the source data |  |  |
| 45 | rule | drop\_suspect | suspect\_id: SUS-06; result: false; reason: null |  |  |
| 46 | tool_call | undo | arguments: \["CHG-361", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 0 |
| 47 | rule | could\_alter\_data | suspect\_id: SUS-07; result: false; reason: pipeline runner cannot alter the source data |  |  |
| 48 | rule | drop\_suspect | suspect\_id: SUS-07; result: false; reason: null |  |  |
| 49 | tool_call | undo | arguments: \["CHG-921", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 0 |
| 50 | tool_call | changes | arguments: \["2026-12-13T00:00:00+00:00", "2027-01-05T00:00:00+00:00"\]; rows: 1 | EV-0025 | 1480 |
| 51 | rule | older\_changes | found: 1; touch\_the\_same\_steps: \["unlogged stations.MEM.timezone"\] |  |  |
| 52 | tool_call | undo | arguments: \["unlogged stations.MEM.timezone", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 0 |
| 53 | rule | drop\_suspect | suspect\_id: SUS-08; result: false; reason: null |  |  |
| 54 | tool_call | code\_that\_ran | arguments: \[\] |  | 2 |
| 55 | state | investigating | step: replay |  |  |
| 56 | tool_call | copy\_table | arguments: \["delivery\_promise", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 3 |
| 57 | tool_call | copy\_table | arguments: \["raw\_scans", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 8 |
| 58 | tool_call | copy\_table | arguments: \["settings\_history", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 2 |
| 59 | tool_call | copy\_table | arguments: \["shipments", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 5 |
| 60 | tool_call | copy\_table | arguments: \["station\_alias", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 2 |
| 61 | tool_call | copy\_table | arguments: \["stations", \["2026-11-17", "2026-11-24", "2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22", "2026-12-29", "2027-01-05", "2027-01-12"\]\] |  | 2 |
| 62 | tool_call | sandbox\_load | tables: \[{"table": "delivery\_promise", "rows": 8}, {"table": "raw\_scans", "rows": 54000}, {"table": "settings\_history", "rows": 20}, {"table": "shipments", "rows": 18000}, {"table": "station\_alias", "rows": 0}, {"table": "stations", "rows": 11}\] | EV-0026 | 953 |
| 63 | tool_call | replay\_run | run\_id: RUN-01; purpose: All replayable changes on; changes\_on: \["SUS-05"\]; value: 86.3; is\_bad: true; error: null | EV-0027 | 1587 |
| 64 | rule | sandbox\_matches\_live | run\_id: RUN-01; sandbox: 86.3; live: 86.3; max\_gap: 0.5; result: true |  |  |
| 65 | tool_call | replay\_run | run\_id: RUN-02; purpose: All replayable changes undone; changes\_on: \[\]; value: 96.4; is\_bad: false; error: null | EV-0028 | 1741 |
| 66 | rule | confirm\_causes | cause\_ids: \["SUS-05"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 67 | tool_call | replay\_run | run\_id: RUN-03; purpose: Only the cause on, with older changes undone too; changes\_on: \["SUS-05"\]; value: 86.3; is\_bad: true; error: null | EV-0029 | 2170 |
| 68 | rule | confirm\_causes | cause\_ids: \["SUS-05"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 69 | state | investigating | step: verdict |  |  |
| 70 | rule | decide\_verdict | result: PROVEN; finding: null; cause\_ids: \["SUS-05"\]; ran: true; reproduced\_live: true; still\_bad\_with\_all\_undone: false; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\]; undone\_matches\_live: true; no\_live\_number: false |  | 1 |
| 71 | state | investigating | step: impact |  |  |
| 72 | tool_call | records\_due | arguments: \["2027-01-12"\]; rows: 2 | EV-0030 | 21 |
| 73 | rule | measure\_impact | available: true; compared\_runs: \["RUN-01", "RUN-02"\]; reasons: \[\]; summary: null; groups: {"wrongly\_bad": 202, "wrongly\_good": 0, "missing": 0, "truly\_bad": 73, "correct": 1725, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}; results: {}; not\_compared: \[\]; past\_days: on\_time\_pct: 56 of 56 past days have another number than when they were first published. They moved by -12.4 to -9.2 points. The sandbox re-ran 8 of them with every cause undone, and 8 show the first published number again | EV-0031, EV-0032 | 40 |
| 74 | state | investigating | step: notes |  |  |
| 75 | tool_call | notes | arguments: \["2026-12-13T00:00:00+00:00", "2027-01-14T00:00:00+00:00"\]; rows: 11 | EV-0033 | 7 |
| 76 | llm_call | extract\_changes | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: openai/gpt-oss-20b; library: urllib of Python 3.14.5; prompt\_version: p1; prompt\_sha256: cb55a07f0bde3c163f38bb849eaf151a0fc5382cd45ebf81ba240385fd903e09; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: 0.000367; request\_id: chatcmpl-55d4a96f-86fd-4a8f-a968-15bc8a2a8ab3; stop\_reason: end\_turn; outcome: ok |  | 732 |
| 77 | rule | confirm\_lead | target: MEM timezone setting; result: confirmed; suspect\_id: SUS-08; reason: Our own search had already found this change |  |  |
| 78 | state | investigating | step: report |  |  |
| 79 | llm_call | write\_report | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: openai/gpt-oss-20b; library: urllib of Python 3.14.5; prompt\_version: p1; prompt\_sha256: 4fdbe699bb2f24f7dc1da189c1b08fff60f261c5bd7b38d53686002d74fb5453; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: 0.000311; request\_id: chatcmpl-00358adb-f765-4320-84a8-eb7672b35f2a; stop\_reason: end\_turn; outcome: ok |  | 732 |
| 80 | state | verdict\_ready |  |  |  |

Totals: 36 tool calls, 3 of them replay runs, 2 LLM calls.
