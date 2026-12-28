# Reasoning trace: ferry-two_changes

Status: `verdict_ready`

| Step | Kind | Name | Detail | Evidence | Time (ms) |
| --- | --- | --- | --- | --- | --- |
| 1 | state | detecting |  |  |  |
| 2 | tool_call | metric\_history | arguments: \["in\_time\_pct", 57\]; rows: 57 | EV-0001 | 23 |
| 3 | tool_call | job\_runs | arguments: \["2030-03-04T00:00:00+00:00", "2030-05-11T00:00:00+00:00"\]; rows: 8 |  | 7 |
| 4 | tool_call | published\_history | arguments: \["in\_time\_pct", 57\]; rows: 57 | EV-0002 | 7 |
| 5 | rule | compare\_past\_days | metric: in\_time\_pct; limit: 0.1; days: 56; result: 0 of 56 past days have another number than when they were first published |  |  |
| 6 | rule | compare\_with\_past | metric: in\_time\_pct; day: 2030-03-12; actual: 65.0; expected: 96.05; change: -31.05; score: 24.64; limits: {"score": 4, "change": 2.0}; result: incident; past: as first published |  |  |
| 7 | tool_call | metric\_history | arguments: \["counted\_pct", 57\]; rows: 57 | EV-0003 | 29 |
| 8 | tool_call | published\_history | arguments: \["counted\_pct", 57\]; rows: 0 | EV-0004 | 0 |
| 9 | rule | compare\_past\_days | metric: counted\_pct; limit: 0.1; days: 0; result: Not possible: the platform keeps no record of the numbers it published earlier |  |  |
| 10 | rule | compare\_with\_past | metric: counted\_pct; day: 2030-03-12; actual: 100.0; expected: 100.0; change: 0.0; score: 0.0; limits: {"score": 4, "change": 2.0}; result: normal; past: as it is now |  |  |
| 11 | state | investigating | step: jobs |  |  |
| 12 | tool_call | job\_runs | arguments: \["2030-03-11T00:00:00+00:00", "2030-03-14T00:00:00+00:00"\]; rows: 8 | EV-0005 | 5 |
| 13 | state | investigating | step: locate |  |  |
| 14 | tool_call | lineage | arguments: \[\]; rows: 8 | EV-0006 | 8 |
| 15 | tool_call | step\_checks | arguments: \["clean\_calls", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\]; rows: 18 | EV-0007, EV-0008 | 35 |
| 16 | rule | check\_step | step: clean\_calls; ok: true; finding: null |  |  |
| 17 | tool_call | step\_checks | arguments: \["trips", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\]; rows: 18 | EV-0009, EV-0010 | 25 |
| 18 | rule | check\_step | step: trips; ok: true; finding: null |  |  |
| 19 | tool_call | step\_checks | arguments: \["arrivals", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\]; rows: 9 | EV-0011 | 8 |
| 20 | rule | check\_step | step: arrivals; ok: false; finding: % of trips in time: 65.0, normally 96.0 |  |  |
| 21 | tool_call | step\_checks | arguments: \["daily", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 22 | rule | check\_step | step: daily; ok: null; finding: null |  |  |
| 23 | tool_call | affected\_groups | arguments: \["in\_time\_pct", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\]; rows: 71 | EV-0012 | 18 |
| 24 | rule | find\_shared\_value | result: \["harbour = H9"\] |  |  |
| 25 | rule | severity | affected\_pct: 31.05; priority\_bad: 2; priority\_limit: 10; result: S1 |  |  |
| 26 | state | investigating | step: suspects |  |  |
| 27 | tool_call | lineage | arguments: \[true\]; rows: 9 | EV-0013 | 9 |
| 28 | tool_call | components | arguments: \[\]; rows: 4 | EV-0014 | 0 |
| 29 | tool_call | changes | arguments: \["2030-03-05T00:00:00+00:00", "2030-03-14T00:00:00+00:00"\]; rows: 6 | EV-0015 | 1517 |
| 30 | tool_call | changes | arguments: \["2030-03-14T00:00:00+00:00", "2040-03-11T00:00:00+00:00"\]; rows: 0 |  | 1553 |
| 31 | tool_call | first\_bad\_at | arguments: \["in\_time\_pct", "2030-03-12", "harbour", "H9"\]; rows: 1 | EV-0016 | 10 |
| 32 | rule | could\_alter\_data | suspect\_id: SUS-01; result: false; reason: crew app cannot alter the source data |  |  |
| 33 | rule | drop\_suspect | suspect\_id: SUS-01; result: false; reason: null |  |  |
| 34 | tool_call | undo | arguments: \["FC-921", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 35 | rule | could\_alter\_data | suspect\_id: SUS-02; result: false; reason: backup job cannot alter the source data |  |  |
| 36 | rule | drop\_suspect | suspect\_id: SUS-02; result: false; reason: null |  |  |
| 37 | tool_call | undo | arguments: \["FC-967", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 38 | rule | could\_alter\_data | suspect\_id: SUS-03; result: false; reason: timetable screen cannot alter the source data |  |  |
| 39 | rule | drop\_suspect | suspect\_id: SUS-03; result: false; reason: null |  |  |
| 40 | tool_call | undo | arguments: \["FC-882", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 41 | rule | could\_alter\_data | suspect\_id: SUS-04; result: true; reason: calls feeds the number |  |  |
| 42 | rule | drop\_suspect | suspect\_id: SUS-04; result: false; reason: null |  |  |
| 43 | tool_call | undo | arguments: \["FC-237", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 44 | rule | could\_alter\_data | suspect\_id: SUS-05; result: true; reason: arrivals feeds the number |  |  |
| 45 | rule | drop\_suspect | suspect\_id: SUS-05; result: false; reason: null |  |  |
| 46 | tool_call | undo | arguments: \["FC-682", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 3 |
| 47 | rule | could\_alter\_data | suspect\_id: SUS-06; result: false; reason: ticket office cannot alter the source data |  |  |
| 48 | rule | drop\_suspect | suspect\_id: SUS-06; result: false; reason: null |  |  |
| 49 | tool_call | undo | arguments: \["FC-164", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 50 | tool_call | changes | arguments: \["2030-02-10T00:00:00+00:00", "2030-03-05T00:00:00+00:00"\]; rows: 1 | EV-0017 | 1539 |
| 51 | rule | older\_changes | found: 1; touch\_the\_same\_steps: \["unlogged settings.H6.allowed"\] |  |  |
| 52 | tool_call | undo | arguments: \["unlogged settings.H6.allowed", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 0 |
| 53 | rule | drop\_suspect | suspect\_id: SUS-07; result: false; reason: null |  |  |
| 54 | rule | same\_thing | replaced: {} |  |  |
| 55 | tool_call | code\_that\_ran | arguments: \[\] |  | 2 |
| 56 | state | investigating | step: replay |  |  |
| 57 | rule | first\_suspicion\_asked | changes: 7 |  |  |
| 58 | tool_call | copy\_table | arguments: \["calls", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 15 |
| 59 | tool_call | copy\_table | arguments: \["crossings", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 13 |
| 60 | tool_call | copy\_table | arguments: \["new\_names", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 13 |
| 61 | tool_call | copy\_table | arguments: \["settings", \["2030-01-15", "2030-01-22", "2030-01-29", "2030-02-05", "2030-02-12", "2030-02-19", "2030-02-26", "2030-03-05", "2030-03-12"\]\] |  | 11 |
| 62 | tool_call | sandbox\_load | tables: \[{"table": "calls", "rows": 6480}, {"table": "crossings", "rows": 2160}, {"table": "new\_names", "rows": 1}, {"table": "settings", "rows": 13}\] | EV-0018 | 1118 |
| 63 | tool_call | replay\_run | run\_id: RUN-01; purpose: All replayable changes on; changes\_on: \["SUS-04", "SUS-05"\]; value: 65.0; is\_bad: true; error: null | EV-0019 | 126 |
| 64 | rule | sandbox\_matches\_live | run\_id: RUN-01; sandbox: 65.0; live: 65.0; max\_gap: 0.5; result: true |  |  |
| 65 | tool_call | replay\_run | run\_id: RUN-02; purpose: All replayable changes undone; changes\_on: \[\]; value: 95.8; is\_bad: false; error: null | EV-0020 | 130 |
| 66 | tool_call | replay\_run | run\_id: RUN-03; purpose: Search for a smaller set; changes\_on: \["SUS-04"\]; value: 95.8; is\_bad: false; error: null | EV-0021 | 114 |
| 67 | tool_call | replay\_run | run\_id: RUN-04; purpose: Search for a smaller set; changes\_on: \["SUS-05"\]; value: 95.8; is\_bad: false; error: null | EV-0022 | 143 |
| 68 | rule | confirm\_causes | cause\_ids: \["SUS-04", "SUS-05"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 69 | llm_call | first\_suspicion | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: openai/gpt-oss-20b; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: c7b78d9dcaf80d30764bfc08590a50451a1e1afc1adcace5b1b3f332898ac942; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: 0.000288; request\_id: chatcmpl-06df8abf-bab8-4db6-a603-e22b810984b6; stop\_reason: end\_turn; outcome: ok |  | 688 |
| 70 | rule | first\_suspicion | answered: true; suspect\_id: SUS-04; reason: The network change at 00:00 UTC on 2020‑03‑12 merged harbours H3 and H4 into one harbour, yet the wrong records still show harbour H9. The timing and the shared harbour value suggest a mis‑configuration that could explain the low in‑time percentage.; asked\_at: 2026-12-28T22:20:03.048353+00:00 |  |  |
| 71 | tool_call | replay\_run | run\_id: RUN-05; purpose: Only the cause on, with older changes undone too; changes\_on: \["SUS-04", "SUS-05"\]; value: 65.0; is\_bad: true; error: null | EV-0023 | 123 |
| 72 | rule | confirm\_causes | cause\_ids: \["SUS-04", "SUS-05"\]; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\] |  |  |
| 73 | tool_call | copy\_table | arguments: \["calls", \["2030-03-12"\]\] |  | 9 |
| 74 | tool_call | copy\_table | arguments: \["crossings", \["2030-03-12"\]\] |  | 14 |
| 75 | tool_call | copy\_table | arguments: \["new\_names", \["2030-03-12"\]\] |  | 9 |
| 76 | tool_call | copy\_table | arguments: \["settings", \["2030-03-12"\]\] |  | 10 |
| 77 | state | investigating | step: verdict |  |  |
| 78 | rule | decide\_verdict | result: PROVEN; finding: null; cause\_ids: \["SUS-04", "SUS-05"\]; ran: true; reproduced\_live: true; still\_bad\_with\_all\_undone: false; confirmed\_both\_ways: true; confirmed\_separately: false; could\_not\_undo: \[\]; not\_ruled\_out: \[\]; undone\_matches\_live: true; no\_live\_number: false |  | 0 |
| 79 | state | investigating | step: impact |  |  |
| 80 | tool_call | records\_due | arguments: \["2030-03-12"\]; rows: 2 | EV-0024 | 8 |
| 81 | rule | measure\_impact | available: true; compared\_runs: \["RUN-01", "RUN-02", "RUN-04", "RUN-03"\]; reasons: \[\]; summary: The count is the same whichever change is undone; groups: {"wrongly\_bad": 74, "wrongly\_good": 0, "missing": 0, "truly\_bad": 10, "correct": 156, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}; results: {"undoing every cause": {"wrongly\_bad": 74, "wrongly\_good": 0, "missing": 0, "truly\_bad": 10, "correct": 156, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}, "undoing only FC-237 (Harbours H3 and H4 are one harbour now, H9)": {"wrongly\_bad": 74, "wrongly\_good": 0, "missing": 0, "truly\_bad": 10, "correct": 156, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}, "undoing only FC-682 (Simplified the SQL of the arrivals)": {"wrongly\_bad": 74, "wrongly\_good": 0, "missing": 0, "truly\_bad": 10, "correct": 156, "missing\_in\_both": 0, "only\_in\_bad\_run": 0}}; not\_compared: \[\]; past\_days: 0 of 56 past days have another number than when they were first published | EV-0025 | 20 |
| 82 | rule | failure\_domain | result: \["data quality", "SQL or transformation"\] |  |  |
| 83 | state | investigating | step: notes |  |  |
| 84 | tool_call | notes | arguments: \["2030-02-10T00:00:00+00:00", "2030-03-14T00:00:00+00:00"\]; rows: 5 | EV-0026 | 6 |
| 85 | llm_call | extract\_changes | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: openai/gpt-oss-20b; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: 79c7ae85e0c16f1d68551c043fdbfa47b278870732062dd1e12bbbb68115c77c; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: 0.000349; request\_id: chatcmpl-3f40c526-8462-472a-a545-5d7ec0c751d6; stop\_reason: end\_turn; outcome: ok |  | 853 |
| 86 | rule | confirm\_lead | target: H6; result: confirmed; suspect\_id: SUS-07; reason: Our own search had already found this change |  |  |
| 87 | tool_call | changes | arguments: \["2030-02-10T00:00:00+00:00", "2030-03-05T00:00:00+00:00"\]; rows: 1 | EV-0027 | 1595 |
| 88 | rule | confirm\_lead | target: wall screen login; result: unconfirmed; suspect\_id: null; reason: Nothing in the platform's own records matches it |  |  |
| 89 | state | investigating | step: report |  |  |
| 90 | llm_call | write\_report | attempt: 1; provider: groq; model: openai/gpt-oss-20b; model\_answered: openai/gpt-oss-20b; library: urllib of Python 3.14.5; prompt\_version: p4; prompt\_sha256: af7ba817402db990d7a0e8c59e93a73ae410f468b88a851044a56aa40b230f94; settings: {"effort": "low", "max\_output\_tokens": 2000, "timeout\_seconds": 30.0, "temperature": 0, "seed": 1}; list\_price\_usd: 0.000323; request\_id: chatcmpl-2b9d5a64-fedc-407d-9474-ff52fdf10f7a; stop\_reason: end\_turn; outcome: ok |  | 1216 |
| 91 | state | verdict\_ready |  |  |  |

Totals: 43 tool calls, 5 of them replay runs, 3 LLM calls.
