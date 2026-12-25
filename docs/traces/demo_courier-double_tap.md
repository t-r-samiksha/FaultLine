# Reasoning trace: demo_courier-double_tap

Status: `verdict_ready`

| Step | Kind | Name | Detail | Evidence | Time (ms) |
| --- | --- | --- | --- | --- | --- |
| 1 | state | detecting |  |  |  |
| 2 | tool_call | metric\_history | arguments: \["first\_visit\_pct", 57\]; rows: 57 | EV-0001 | 35 |
| 3 | tool_call | published\_history | arguments: \["first\_visit\_pct", 57\]; rows: 57 | EV-0002 | 9 |
| 4 | rule | compare\_past\_days | metric: first\_visit\_pct; limit: 0.1; days: 56; result: 0 of 56 past days have another number than when they were first published |  |  |
| 5 | rule | compare\_with\_past | metric: first\_visit\_pct; day: 2027-03-18; actual: 85.0; expected: 91.95; change: -6.95; score: 4.69; limits: {"score": 4, "change": 2.0}; result: incident; past: as first published |  |  |
| 6 | tool_call | metric\_history | arguments: \["parcels\_counted\_pct", 57\]; rows: 57 | EV-0003 | 44 |
| 7 | tool_call | published\_history | arguments: \["parcels\_counted\_pct", 57\]; rows: 57 | EV-0004 | 49 |
| 8 | rule | compare\_past\_days | metric: parcels\_counted\_pct; limit: 0.1; days: 56; result: 0 of 56 past days have another number than when they were first published |  |  |
| 9 | rule | compare\_with\_past | metric: parcels\_counted\_pct; day: 2027-03-18; actual: 100.0; expected: 100.0; change: 0.0; score: 0.0; limits: {"score": 4, "change": 2.0}; result: normal; past: as first published |  |  |
| 10 | state | investigating | step: jobs |  |  |
| 11 | tool_call | job\_runs | arguments: \["2027-03-17T00:00:00+00:00", "2027-03-20T00:00:00+00:00"\]; rows: 8 | EV-0005 | 8 |
| 12 | state | investigating | step: locate |  |  |
| 13 | tool_call | lineage | arguments: \[\]; rows: 7 | EV-0006 | 16 |
| 14 | tool_call | step\_checks | arguments: \["clean\_taps", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\]; rows: 45 | EV-0007, EV-0008 | 176 |
| 15 | rule | check\_step | step: clean\_taps; ok: true; finding: null |  |  |
| 16 | tool_call | step\_checks | arguments: \["first\_visits", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\]; rows: 45 | EV-0009, EV-0010 | 134 |
| 17 | rule | check\_step | step: first\_visits; ok: false; finding: % with result DOOR: 65.1, normally 70.9; % with result NOBODY\_HOME: 15.0, normally 8.1 |  |  |
| 18 | tool_call | step\_checks | arguments: \["visit\_results", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\]; rows: 54 | EV-0011, EV-0012, EV-0013 | 154 |
| 19 | rule | check\_step | step: visit\_results; ok: false; finding: % with result DOOR: 65.1, normally 70.9; % with result NOBODY\_HOME: 15.0, normally 8.1; % delivered on the first visit: 85.0, normally 91.9 |  |  |
| 20 | tool_call | step\_checks | arguments: \["first\_visit\_daily", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\]; rows: 9 | EV-0014 | 10 |
| 21 | rule | check\_step | step: first\_visit\_daily; ok: false; finding: % delivered on the first visit: 85.0, normally 91.9 |  |  |
| 22 | tool_call | affected\_groups | arguments: \["first\_visit\_pct", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\]; rows: 549 | EV-0015 | 146 |
| 23 | rule | find\_shared\_value | result: \[\] |  |  |
| 24 | rule | severity | affected\_pct: 6.95; priority\_bad: 10; priority\_limit: 10; result: S1 |  |  |
| 25 | state | investigating | step: suspects |  |  |
| 26 | tool_call | lineage | arguments: \[true\]; rows: 7 | EV-0016 | 5 |
| 27 | tool_call | components | arguments: \[\]; rows: 7 | EV-0017 | 5 |
| 28 | tool_call | changes | arguments: \["2027-03-11T00:00:00+00:00", "2027-03-20T00:00:00+00:00"\]; rows: 6 | EV-0018 | 17 |
| 29 | tool_call | first\_bad\_at | arguments: \["first\_visit\_pct", "2027-03-18", null, null\]; rows: 1 | EV-0019 | 63 |
| 30 | rule | could\_alter\_data | suspect\_id: SUS-01; result: true; reason: clean\_taps feeds the number |  |  |
| 31 | rule | drop\_suspect | suspect\_id: SUS-01; result: false; reason: null |  |  |
| 32 | tool_call | undo | arguments: \["REL-2033", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 2 |
| 33 | rule | could\_alter\_data | suspect\_id: SUS-02; result: false; reason: staff logins cannot alter the source data |  |  |
| 34 | rule | drop\_suspect | suspect\_id: SUS-02; result: false; reason: null |  |  |
| 35 | tool_call | undo | arguments: \["REL-9117", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 0 |
| 36 | rule | could\_alter\_data | suspect\_id: SUS-03; result: true; reason: rule\_history feeds the number |  |  |
| 37 | rule | drop\_suspect | suspect\_id: SUS-03; result: false; reason: null |  |  |
| 38 | tool_call | undo | arguments: \["REL-3201", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 0 |
| 39 | rule | could\_alter\_data | suspect\_id: SUS-04; result: false; reason: nightly pipeline cannot alter the source data |  |  |
| 40 | rule | drop\_suspect | suspect\_id: SUS-04; result: false; reason: null |  |  |
| 41 | tool_call | undo | arguments: \["REL-5179", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 0 |
| 42 | rule | could\_alter\_data | suspect\_id: SUS-05; result: false; reason: archive cannot alter the source data |  |  |
| 43 | rule | drop\_suspect | suspect\_id: SUS-05; result: false; reason: null |  |  |
| 44 | tool_call | undo | arguments: \["REL-2931", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 0 |
| 45 | rule | could\_alter\_data | suspect\_id: SUS-06; result: false; reason: pager cannot alter the source data |  |  |
| 46 | rule | drop\_suspect | suspect\_id: SUS-06; result: false; reason: null |  |  |
| 47 | tool_call | undo | arguments: \["REL-8364", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 0 |
| 48 | tool_call | changes | arguments: \["2027-02-16T00:00:00+00:00", "2027-03-11T00:00:00+00:00"\]; rows: 0 |  | 13 |
| 49 | rule | older\_changes | found: 0; touch\_the\_same\_steps: \[\] |  |  |
| 50 | tool_call | code\_that\_ran | arguments: \[\] |  | 2 |
| 51 | state | investigating | step: replay |  |  |
| 52 | tool_call | copy\_table | arguments: \["bookings", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 5 |
| 53 | tool_call | copy\_table | arguments: \["rule\_history", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 2 |
| 54 | tool_call | copy\_table | arguments: \["van\_taps", \["2027-01-21", "2027-01-28", "2027-02-04", "2027-02-11", "2027-02-18", "2027-02-25", "2027-03-04", "2027-03-11", "2027-03-18"\]\] |  | 2 |
| 55 | tool_call | sandbox\_load | tables: \[{"table": "bookings", "rows": 18000}, {"table": "rule\_history", "rows": 6}, {"table": "van\_taps", "rows": 20821}\] | EV-0020 | 472 |
| 56 | tool_call | replay\_run | run\_id: RUN-01; purpose: All replayable changes on; changes\_on: \["SUS-01", "SUS-03"\]; value: 85.0; is\_bad: true; error: null | EV-0021 | 435 |
| 57 | rule | sandbox\_matches\_live | run\_id: RUN-01; sandbox: 85.0; live: 85.0; max\_gap: 0.5; result: true |  |  |
| 58 | tool_call | replay\_run | run\_id: RUN-02; purpose: All replayable changes undone; changes\_on: \[\]; value: 93.7; is\_bad: false; error: null | EV-0022 | 225 |
| 59 | tool_call | replay\_run | run\_id: RUN-03; purpose: Search for a smaller set; changes\_on: \["SUS-01"\]; value: 93.7; is\_bad: false; error: null | EV-0023 | 240 |
| 60 | tool_call | replay\_run | run\_id: RUN-04; purpose: Search for a smaller set; changes\_on: \["SUS-03"\]; value: 93.7; is\_bad: false; error: null | EV-0024 | 275 |
| 61 | rule | confirm\_causes | cause\_ids: \["SUS-01", "SUS-03"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 62 | state | investigating | step: verdict |  |  |
| 63 | rule | decide\_verdict | result: PROVEN; finding: null; cause\_ids: \["SUS-01", "SUS-03"\]; ran: true; reproduced\_live: true; still\_bad\_with\_all\_undone: false; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\]; undone\_matches\_live: true; no\_live\_number: false |  | 0 |
| 64 | state | investigating | step: impact |  |  |
| 65 | tool_call | records\_due | arguments: \["2027-03-18"\]; rows: 3 | EV-0025 | 21 |
| 66 | rule | measure\_impact | available: true; compared\_runs: \["RUN-01", "RUN-02", "RUN-04", "RUN-03"\]; reasons: \[\]; summary: The count is the same whichever change is undone; groups: {"wrongly\_bad": 173, "wrongly\_good": 0, "missing": 0, "truly\_bad": 127, "correct": 1700, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}; results: {"undoing every cause": {"wrongly\_bad": 173, "wrongly\_good": 0, "missing": 0, "truly\_bad": 127, "correct": 1700, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}, "undoing only REL-2033 (Simplified the tap clean-up)": {"wrongly\_bad": 173, "wrongly\_good": 0, "missing": 0, "truly\_bad": 127, "correct": 1700, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}, "undoing only REL-3201 (Visit window tuned)": {"wrongly\_bad": 173, "wrongly\_good": 0, "missing": 0, "truly\_bad": 127, "correct": 1700, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}}; not\_compared: \[\]; past\_days: 0 of 56 past days have another number than when they were first published | EV-0026 | 43 |
| 67 | state | investigating | step: notes |  |  |
| 68 | state | investigating | step: report |  |  |
| 69 | llm_call | write\_report | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: openai/gpt-oss-20b; library: urllib of Python 3.14.5; prompt\_version: p1; prompt\_sha256: 79601bce7991d4e4a0569576d8d08b317dcb0d3d6f0350c459a51401ac756406; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: 0.000319; request\_id: chatcmpl-cb30f0c6-bce6-459b-b245-dc425491301a; stop\_reason: end\_turn; outcome: ok |  | 929 |
| 70 | state | verdict\_ready |  |  |  |

Totals: 32 tool calls, 4 of them replay runs, 1 LLM calls.
