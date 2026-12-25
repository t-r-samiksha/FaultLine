# FAULTLINE: complete project documentation

**An AI incident investigator that proves the root cause instead of guessing it.**

| | |
| --- | --- |
| Team | CodeX (Samiksha and Sanjith) |
| Event | IITM FedEx SMART Center Hackathon: Self-Healing Platform |
| Status | Level 1 is built. Level 2 (fixes, approval and recovery) is built in a smaller form: section 11.7 lists the differences |
| Last updated | 25 December 2026 |

> The LLM suggests, our code proves, and a human decides.

**What is built:** detect, locate, suspects, replay, evidence checks, verdict, impact, the LLM layer, the API, the live page, and the smaller Level 2 of section 11.7. **What is not:** the database tables of section 13, the roles of section 14.1, fixes drafted by the LLM, and the report page. Our measured results are in `docs/RESULTS.md`. Numbers marked "early test", and the station-merge numbers in section 5, come from small experiments before the build.

---

## Contents

1. [Overview](#1-overview)
2. [The problem](#2-the-problem)
3. [Scope](#3-scope)
4. [Complete workflow](#4-complete-workflow)
5. [Worked example: the station merge](#5-worked-example-the-station-merge)
6. [Architecture](#6-architecture)
7. [Tech stack](#7-tech-stack)
8. [Repository structure](#8-repository-structure)
9. [The Mini FedEx platform](#9-the-mini-fedex-platform)
10. [The FAULTLINE engine](#10-the-faultline-engine)
11. [Fixing, approval and verification](#11-fixing-approval-and-verification)
12. [The LLM layer](#12-the-llm-layer)
13. [Database design](#13-database-design)
14. [API documentation](#14-api-documentation)
15. [Pages](#15-pages)
16. [Security and safety](#16-security-and-safety)
17. [Setup and configuration](#17-setup-and-configuration)
18. [Error handling](#18-error-handling)
19. [Testing and evaluation](#19-testing-and-evaluation)
20. [Coverage and limits](#20-coverage-and-limits)
21. [Hackathon rules and deliverables](#21-hackathon-rules-and-deliverables)
22. [Build plan](#22-build-plan)
23. [Demo script](#23-demo-script)
24. [Open questions](#24-open-questions)
25. [Prior work and sources](#25-prior-work-and-sources)
26. [Glossary](#26-glossary)

---

## 1. Overview

FAULTLINE is a read-only AI agent for data platforms. When a number suddenly looks wrong, it:

1. decides whether the problem is real
2. finds where the data goes wrong
3. lists everything that changed
4. undoes those changes in a sandbox and re-runs the pipeline until it finds the cause
5. drafts and tests a fix (Level 2)
6. hands an engineer a package to approve (Level 2)
7. checks that the applied fix worked (Level 2)

**What makes it different**

| Common approach | FAULTLINE |
| --- | --- |
| An LLM reads logs and names a likely cause | Our code re-runs the pipeline and shows which change causes the problem |
| Blames one change, often the newest | Finds causes made of several changes that are harmless alone |
| The LLM gives a confidence such as "95%" | Fixed rules choose one of four verdicts |
| A fix is good if the dashboard recovers | A fix is rejected if it hides real problems |
| Always gives an answer | Says "insufficient evidence" and lists what is missing |

---

## 2. The problem

**Problem statement:** On-time delivery suddenly drops while every system reports healthy. Was the parcel late, or was the data wrong?

A crashed job leaves an error message. A wrong number leaves nothing. An engineer has to search logs, code changes, settings and past incidents by hand.

### Why it fits FedEx

- FedEx moves [more than 17 million packages each business day](https://s21.q4cdn.com/665674268/files/doc_downloads/2026/03/Earnings-Transcript-Investor-Day-2026.pdf), and each is [scanned around 20 times](https://fedex.com/en-id/business-insights/tech-innovation/how-big-data-is-delivering-the-future.html).
- Its Network 2.0 programme is merging Ground and Express stations. About [630 stations now carry 65% of eligible volume](https://www.supplychaindive.com/news/fedex-network-20-headed-to-los-angeles-other-markets-post-holidays/873453/), with more cities to follow after the holidays.
- A merge can change station codes and routing data, which gives pipelines a new way to break.

### Why an LLM alone is not enough

- A study of 1,675 agent runs found [misread evidence in 71.2% of them](https://arxiv.org/pdf/2602.09937v1). Better prompts did not fix it.
- On silent data faults, seven commercial models [averaged 48% accuracy](https://arxiv.org/pdf/2611.18926). About 18% of their correct answers lacked enough evidence.

### Who uses it

| User | What they need |
| --- | --- |
| On-call data engineer | The cause, the proof and a safe fix, quickly |
| Approving engineer | Enough evidence to approve, reject or send back |
| Operations manager | Whether parcels were really late, and how many are affected |

---

## 3. Scope

### Level 1: detect and diagnose

- Decide whether a signal is an incident or a false alarm
- Set the failure domain and severity
- Trace the affected records
- List suspects, replay them and check evidence
- Give a verdict with a causal chain and evidence
- Save a reasoning trace

### Level 2: recommend and approve

- Draft and test fixes
- Build the approval package in JSON and readable form
- Approve, reject or send back
- Check recovery after a human applies the fix

### Not building

- Automatic changes to any live system
- Live GCP deployment, Kafka or Dataflow streaming
- A chatbot
- Route optimisation or delivery prediction

---

## 4. Complete workflow

### 4.1 Flowchart

```mermaid
flowchart TD
    A["Alert arrives"] --> B{"1. Detect:<br/>is it abnormal?"}
    B -- No --> B1["Log false alarm and stop"]
    B -- Yes --> C["2. Locate:<br/>which step, which records"]
    C --> D["3. List suspects:<br/>everything that changed"]
    D --> E{"4. Can the suspects<br/>be replayed?"}
    E -- Yes --> F["Replay in the sandbox"]
    E -- No --> G["Evidence checks"]
    F -- "Cause confirmed" --> H["5. Verdict by fixed rules"]
    F -- "No change explains it" --> G
    G --> H
    H --> I{"Fixable cause?"}
    I -- No --> I1["Report only"]
    I -- Yes --> J["6. Draft two or three fixes"]
    J --> K{"7. Does a fix pass<br/>all sandbox tests?"}
    K -- "No, under 3 tries" --> J
    K -- "No, after 3 tries" --> I1
    K -- Yes --> L["8. Build approval package"]
    L --> M{"9. Engineer decides"}
    M -- Reject --> M1["Save reason and close"]
    M -- "Send back with note" --> D
    M -- Approve --> N["10. Engineer applies the patch"]
    N --> O["Engineer or schedule re-runs pipeline"]
    O --> P{"11. Verify, read-only:<br/>is it fixed?"}
    P -- Yes --> Q["Close and save the incident"]
    P -- No --> R["Recommend rollback"]
    R --> D
```

### 4.2 Steps in detail

| Step | Input | What happens | Output | Done by |
| --- | --- | --- | --- | --- |
| 1. Detect | Alert, metric history | Compare with the same weekday in recent weeks | Incident or false alarm, severity | Our code |
| 2. Locate | Pipeline tables | Compare each step with the last good run | First bad step, affected records | Our code |
| 3. List suspects | Git, config, schema, station, permission and batch history | Turn each change into one suspect; drop those that cannot reach the metric | Suspect list | Our code |
| 4. Replay or check | Suspects, data snapshots | Re-run with changes undone, or check other evidence | Replay runs, evidence | Our code |
| 5. Verdict | All evidence | Apply fixed rules | Verdict and causal chain | Our code |
| 5b. Assistant | The open case, the team's notes, and later the finished report | Find changes nobody logged, choose the next check while the case is open, write the summary (section 12) | Leads, a choice and a summary. It never decides the verdict | LLM, checked by our code |
| 6. Draft fixes | Proven or supported cause | Write two or three patches | Patches | LLM |
| 7. Test fixes | Patches | Run five tests in the sandbox | Pass or reject, with reasons | Our code |
| 8. Package | Everything above | Assemble proof, patch, risks and rollback | JSON and readable page | Our code, LLM wording |
| 9. Decide | Package | Approve, reject or send back | Decision and note | **Human** |
| 10. Apply | Approved patch | Apply it and re-run the pipeline | Changed platform | **Human** |
| 11. Verify | New live results | Check the five tests on live data | Resolved or reopened | Our code, read-only |

### 4.3 Sequence

```mermaid
sequenceDiagram
    participant P as Mini FedEx
    participant F as FAULTLINE
    participant S as Sandbox
    participant L as LLM
    participant E as Engineer
    P->>F: Alert: on-time dropped
    F->>P: Read metrics, history and logs (read-only)
    F->>S: Re-run with changes undone
    S-->>F: Results of each run
    opt The case is still open, up to 3 rounds
        F->>L: What is unknown, and the list of checks
        L-->>F: The name of one check
        F->>S: Our code runs it, for example with older changes undone
        S-->>F: Results
    end
    F->>F: Apply verdict rules
    F->>L: The finished verdict and its facts
    L-->>F: A summary, checked by our code
    Note over F,E: From here on: Level 2, when the engineer asks for it
    F->>F: Draft patches
    F->>S: Test each patch
    S-->>F: Pass or fail
    F->>E: Approval package
    E-->>F: Approve
    E->>P: Apply patch and re-run
    F->>P: Read new results (read-only)
    F->>E: Resolved, or reopened with new evidence
```

### 4.4 Incident states

```mermaid
stateDiagram-v2
    [*] --> detecting
    detecting --> closed_false_alarm: normal
    detecting --> investigating: abnormal
    investigating --> verdict_ready
    investigating --> failed: internal error
    verdict_ready --> closed_report_only: nothing to fix
    verdict_ready --> preparing_fix: fixable
    preparing_fix --> closed_report_only: no fix passed
    preparing_fix --> awaiting_approval: fix passed
    awaiting_approval --> investigating: sent back
    awaiting_approval --> closed_rejected: rejected
    awaiting_approval --> approved: approved
    approved --> verifying: engineer applied it
    verifying --> resolved: all checks pass
    verifying --> investigating: not fixed
    resolved --> [*]
    closed_false_alarm --> [*]
    closed_report_only --> [*]
    closed_rejected --> [*]
    failed --> [*]
```

An incident that waits in the queue is `detecting`, with the step `queued`. A finished Level 1 investigation stops at `closed_false_alarm`, `closed_report_only`, `verdict_ready` or `failed`.

An incident can go round this loop at most three times. After that FAULTLINE hands everything it learned to the engineer and closes as `closed_report_only`.

---

## 5. Worked example: the station merge

The story and data are invented. We do not know FedEx's internal tables.

**What happens:** on-time delivery falls from 96.7% to 87.2% overnight. Every system is green.

**What changed that day**

- Stations S07 and S08 merge and start sending a new code, `S70`.
- A SQL clean-up removes the lookup that links new station codes to old ones.
- Six unrelated changes also go live.

**Why it breaks:** `S70` no longer matches its promised time of 12:00, so the pipeline uses the default of 10:30. A parcel delivered at 11:15 is marked late although it was on time.

**What replay shows** (early test, 10,000 synthetic shipments)

| On-time rate | Old SQL | New SQL |
| --- | --- | --- |
| Before the merge | 96.7% | 96.7% |
| After the merge | 96.7% | **87.2%** |

Replay picked those two changes out of eight suspects in 11 runs. Of 1,284 parcels marked late, 955 were not late.

**Look-alike incidents** (early test)

| What happened | On-time rate | Clue in the scans | Finding |
| --- | --- | --- | --- |
| Storm at the Memphis hub | 85.8% | 1,122 of 1,422 late parcels also left the hub late | Real delay |
| Scanner clock 90 minutes fast | 91.7% | 538 of 826 late scans are stamped after the server received them | Bad source data |

These three cases and a normal day each gave the right answer on 30 further random runs. The same person designed the faults and the checks, so this shows the idea works. It does not predict accuracy on hidden incidents.

---

## 6. Architecture

### 6.1 System diagram

```mermaid
flowchart LR
    subgraph P["Mini FedEx: the platform we break"]
        GEN["Scan generator"] --> PDB[("Platform DB")]
        PDB --> JOB["Pipeline runner"]
        JOB --> PDB
        HIST["History: Git, config, change log, job logs"]
    end
    INJ["Fault injector<br/>hidden from FAULTLINE"] --> P
    subgraph F["FAULTLINE: the investigator"]
        CON["Connectors<br/>read-only"] --> CORE["Engine: detect, locate,<br/>suspects, replay, verdict"]
        CORE --> FIX["Fix tester"]
        FIX --> PKG["Package builder"]
        CORE <--> SBX[("Sandbox DB")]
        FIX <--> SBX
        CORE <--> MASK["Masking"]
        MASK <--> LLM["LLM layer"]
        CORE --> FDB[("FAULTLINE DB:<br/>evidence and trace")]
        PKG --> FDB
        FDB --> API["API"]
    end
    P -- "read-only login" --> CON
    API --> WEB["Web app"]
    WEB --> ENG["Engineer"]
    ENG -- "applies patch by hand" --> P
```

### 6.2 Components

| Component | Job | Can write to |
| --- | --- | --- |
| Scan generator | Creates synthetic parcel scans | Platform DB |
| Pipeline runner | Runs versioned SQL models on a schedule | Platform DB |
| Fault injector | Breaks the platform and stores the true answer privately | Platform only |
| Connectors | Read data, history and logs from one platform | Nothing |
| Engine | Detects, locates, lists suspects, replays and gives the verdict | Sandbox DB, FAULTLINE DB |
| Sandbox DB | Holds a masked copy and all replay runs | Itself |
| Masking | Removes secrets and personal data | Nothing |
| LLM layer | Reads messy text, drafts fixes and report wording | Nothing |
| Fix tester | Runs the five tests on each patch | Sandbox DB |
| Package builder | Produces the JSON and readable package | FAULTLINE DB |
| API | Serves the web app and records decisions | FAULTLINE DB |
| Web app | Shows investigations and collects the human decision | Through the API only |

### 6.3 Design rules

1. **Two separate systems.** FAULTLINE and Mini FedEx share no code, database or credentials.
2. **The engine is generic.** Words such as "station" and "parcel" appear only in connectors, checks supplied by a connector, and demo data.
3. **A new platform means a new connector,** not a new engine.
4. **The only route back to the platform is a person.**

### 6.4 Connector interface

Every connector provides the same functions. A function that a platform cannot support returns "not available", and the engine records it as missing evidence.

```python
from datetime import date, datetime
from typing import Any, Protocol


class Connector(Protocol):
    name: str

    def metric_history(self, metric: str, days: int) -> list[dict[str, Any]]: ...
    def lineage(self) -> list[tuple[str, str]]: ...
    def job_runs(self, since: datetime, until: datetime) -> Fact: ...
    def last_run(self) -> LastRun | None: ...       # for the watcher: which pipeline run is the newest
    def changes(self, since: datetime, until: datetime) -> list[dict[str, Any]]: ...
    def logs(self, job: str, since: datetime, limit: int) -> list[str]: ...
    def code_at(self, version: str) -> dict[str, str]: ...
    def config_at(self, version: str) -> dict[str, Any]: ...
    def snapshot(self, table: str, as_of: datetime) -> str: ...
    def domain_checks(self, metric: str, days: list[date], field: str | None, value: str | None) -> tuple[Fact, list[DomainCheck]]: ...

    # Used by Detect (section 10.1): the metric, and others that must stay normal with it
    def watched_metrics(self, metric: str) -> list[str]: ...

    # Used by the verdict (section 10.6): what each component can write to
    def components(self) -> Fact: ...

    # Used by Locate (section 10.2)
    def metric_step(self, metric: str) -> str: ...
    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]: ...
    def affected_groups(self, metric: str, days: list[date]) -> Fact: ...
    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact: ...    # for severity (10.1)

    # Used by suspects and replay (sections 10.3 and 10.4)
    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact: ...
    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]: ...
    def code_that_ran(self) -> dict[str, str]: ...
    def uses_current_time(self, code: str) -> bool: ...
    def metric_sql(self, metric: str) -> str: ...
    def copy_table(self, table: str, days: list[date]) -> tuple[list, Iterator[bytes]]: ...

    # Used by severity (section 10.1): this many bad priority records make an incident S1
    priority_limit: int

    # Used by impact (section 10.9)
    record_words: dict[str, str]        # such as {"records": "parcels", "good": "on time", "bad": "late"}
    def record_results_sql(self) -> str: ...
    def records_due(self, day: date) -> Fact: ...
```

Each function that reads the platform returns a `Fact`: the source, the exact request and the result. This lets the evidence log save precisely what was asked. A `Check` is one number per day for one step, with the smallest change that matters. A check marked as a note, such as a new station code, never makes a step bad. `metric_history` gives an empty value for a day that is due but has no number. `job_runs` keeps only the error from each job log, not the whole log. A `DomainCheck` is a yes-or-no question about the bad records, with what a "yes" means. `logs`, `code_at`, `config_at` and `snapshot` above are not built, because nothing needs them. These are optional, and an engine that does not find one says that the check was not possible:

| Function | Used for |
| --- | --- |
| `published_history(metric, days)` | Each day's number as first published and as it is now (section 10.1) |
| `history_tables` | Published tables, which replay must not copy or rebuild |
| `notes(since, until)` | The team's notes, for the LLM layer (section 12) |
| `release()` | Ends the snapshot and its locks before the LLM is asked, so the pipeline can run |

The exact list is in `faultline/connectors/base.py`. `postgres.py` holds what connectors to PostgreSQL platforms share, and `docs/INTEGRATION.md` explains how to add a platform. `lineage` can include old versions of the SQL, because an old version may need a table the new one no longer uses. If a query cannot run, for example because a column was renamed, the answer is an empty "not available" fact and the investigation continues. `copy_table` refuses to copy a table when it cannot tell which column holds the tracking numbers.

---

## 7. Tech stack

For now, FAULTLINE has no database of its own. Its storage is one JSON file per incident in `runs/`.

| Layer | Choice | Why |
| --- | --- | --- |
| Platform and sandbox databases | PostgreSQL 16, separate instances | Same engine in live and sandbox gives matching results; supports real read-only logins |
| Pipeline | Versioned SQL models run by Python | Any version is easy to replay |
| Backend | Python, FastAPI, Pydantic | One backend language; request checks and API docs are built in |
| Database access | psycopg | Direct SQL, easy to review |
| SQL reading, dependency graph, statistics | Python's standard library | The names after FROM and JOIN, a short walk upstream, and medians. No library is needed |
| Agent loop | Our own state machine | Simple to explain, trace and test |
| LLM | `openai/gpt-oss-20b` on Groq's free plan, with a fixed answer format | Set in configuration and recorded with each call. Claude can be used instead, but we tested that only with simulated replies |
| Web app | React, Vite, TypeScript | The team already knows React |
| Charts | Recharts | The number by day |
| Live updates | Server-Sent Events | One-way progress updates; simpler than WebSockets |
| Tests | pytest | Unit tests and the incident benchmark |
| Setup | Docker Compose | One command starts everything |

Record exact versions in lock files, and list every library with its licence in `LICENSES.md`.

**Left out on purpose:** Kafka, Kubernetes, Neo4j, a vector database, multi-agent frameworks and Prometheus. None is needed to prove the idea.

**After the hackathon:** a read-only BigQuery connector. FedEx data roles ask for [BigQuery, Composer (Airflow) and Dataflow](https://careers.fedex.com/data-engineer-senior-i/job/P25-350984-1).

---

## 8. Repository structure

```text
FaultLine/
├── README.md, USAGE.md, LICENSES.md
├── Dockerfile, docker-compose.yml   # one command starts everything
├── manage.py                   # set up, break and check Mini FedEx
├── mini_fedex/                 # the platform: no FAULTLINE code here
│   ├── generate.py, pipeline.py, publish.py, notes.py, settings.py
│   ├── healthy.py              # the healthy start of the day, and the quick way back to it
│   ├── models/                 # stg_scans.sql ... on_time_daily.sql
│   └── db/
├── mini_fedex_site/            # the company's website, shown as Demo Parcel Network. Not part of FAULTLINE
├── injector/                   # not in FAULTLINE's container
│   ├── faults.py
│   └── answers/                # true causes, used only for scoring. Not in Git
├── demo_courier/               # a second invented company, on its own database
├── faultline/
│   ├── investigate.py          # one investigation from start to end
│   ├── assistant.py            # reads notes and writes the report with the LLM
│   ├── next_checks.py          # the rounds for an open case: the AI may choose the next check
│   ├── connect.py              # checks a connection, and says which verdicts are possible
│   ├── formats.py, sandbox.py, env.py
│   ├── api/                    # endpoints, saved reports, queue and watcher
│   ├── connectors/             # base.py lists the functions; one file for each platform
│   ├── engine/                 # detect, locate, suspects, replay, checks, verdict, impact, evidence, trace
│   ├── llm/                    # client, prompts, answer formats, safety
│   ├── security/masking.py
│   └── db/sandbox.sql
├── web/                        # the page, its tests and screenshots
├── bench/                      # the benchmark and its saved results
├── docs/                       # this file, RESULTS.md, DEMO_SCRIPT.md, traces/
├── tests/
└── runs/                       # one JSON report per incident. Not in Git
```

---

## 9. The Mini FedEx platform

### 9.1 Data flow

```mermaid
flowchart LR
    R["raw_scans"] --> S["stg_scans<br/>remove duplicates"]
    S --> J["int_journey<br/>one row per parcel"]
    SH["shipments"] --> J
    ST["stations"] --> J
    J --> O["fct_on_time<br/>compare with promise"]
    AL["station_alias"] --> O
    PR["delivery_promise"] --> O
    H["settings_history"] --> J
    H --> O
    O --> D["on_time_daily<br/>dashboard number"]
```

### 9.2 Tables

```sql
CREATE SCHEMA platform;
SET search_path = platform;

CREATE TABLE stations (
    station_code text PRIMARY KEY,
    kind         text NOT NULL CHECK (kind IN ('hub', 'station')),
    timezone     text NOT NULL
);

-- One old code per new code. Merged stations must share the same promise.
CREATE TABLE station_alias (
    new_code text PRIMARY KEY,
    old_code text NOT NULL
);

CREATE TABLE delivery_promise (
    station_code  text NOT NULL,
    service       text NOT NULL,
    promised_time time NOT NULL,
    PRIMARY KEY (station_code, service)
);

-- Every value a setting has had, and from when. A setting without history uses its current value.
CREATE TABLE settings_history (
    table_name text NOT NULL,           -- stations, delivery_promise
    key        text NOT NULL,           -- S05, or S05/PRIORITY_OVERNIGHT
    setting    text NOT NULL,           -- timezone, promised_time
    value      text NOT NULL,
    valid_from timestamptz NOT NULL,
    PRIMARY KEY (table_name, key, setting, valid_from)
);

-- The system inventory: what each component, such as the pipeline runner, can write to.
CREATE TABLE components (
    name      text PRIMARY KEY,
    can_alter text[] NOT NULL
);

CREATE TABLE shipments (
    tracking_no     text PRIMARY KEY,
    service         text NOT NULL,
    priority        text NOT NULL DEFAULT 'standard',
    origin_hub      text NOT NULL,
    dest_station    text NOT NULL,
    promise_date    date NOT NULL
);

CREATE TABLE raw_scans (
    scan_id      bigint PRIMARY KEY,
    tracking_no  text NOT NULL,
    station_code text NOT NULL,
    event_type   text NOT NULL,          -- HUB_DEPARTED, OUT_FOR_DELIVERY, DELIVERED
    event_at     timestamptz NOT NULL,   -- scanner clock
    received_at  timestamptz NOT NULL,   -- server clock
    batch_id     text NOT NULL
);

CREATE TABLE change_log (
    change_id    text PRIMARY KEY,
    layer        text NOT NULL,          -- code, config, schema, permission, infra, source, network
    target       text NOT NULL,
    summary      text NOT NULL,
    before_ref   text,
    after_ref    text,
    effective_at timestamptz NOT NULL
);

-- Every deployed version of every model, so FAULTLINE can read old and new code.
CREATE TABLE deployed_models (
    model       text NOT NULL,
    version     int NOT NULL,
    sql_text    text NOT NULL,
    deployed_at timestamptz NOT NULL,
    PRIMARY KEY (model, version)
);

-- Messy notes that the team wrote. Free text, so never trusted.
CREATE TABLE ops_notes (...);           -- mini_fedex/notes.py

-- What each successful run told the business. Rows can only be added.
CREATE TABLE published_results (...);   -- the number of each day, for every run
CREATE TABLE published_steps (...);     -- one measurement of each step
CREATE TABLE published_groups (...);    -- late and missing parcels of each group. All three: mini_fedex/db/published.sql

CREATE TABLE job_runs (
    run_id       text PRIMARY KEY,
    job          text NOT NULL,
    code_version text NOT NULL,
    status       text NOT NULL,
    started_at   timestamptz NOT NULL,
    finished_at  timestamptz,
    rows_out     bigint,
    log_text     text
);
```

### 9.3 Pipeline models

Each model is a single `SELECT`. The runner turns it into a table, so the same file can run in the live database or the sandbox.

`stg_scans.sql`

```sql
SELECT DISTINCT ON (tracking_no, event_type)
       tracking_no, station_code, event_type, event_at, received_at, batch_id
FROM raw_scans
ORDER BY tracking_no, event_type, received_at
```

`int_journey.sql`

```sql
-- One row per parcel, with its three scans side by side.
WITH parcel AS (
    SELECT tracking_no,
           max(station_code) FILTER (WHERE event_type = 'DELIVERED')        AS station_code,
           max(event_at)     FILTER (WHERE event_type = 'HUB_DEPARTED')     AS hub_departed_at,
           max(event_at)     FILTER (WHERE event_type = 'OUT_FOR_DELIVERY') AS out_for_delivery_at,
           max(event_at)     FILTER (WHERE event_type = 'DELIVERED')        AS delivered_at,
           max(received_at)  FILTER (WHERE event_type = 'DELIVERED')        AS delivered_received_at
    FROM stg_scans
    GROUP BY tracking_no
)
SELECT p.*, s.service, s.priority, s.promise_date,
       p.delivered_at AT TIME ZONE st.timezone AS delivered_local
FROM parcel p
JOIN shipments s  ON s.tracking_no = p.tracking_no
JOIN LATERAL (
    -- the timezone that was valid when the parcel was delivered
    SELECT COALESCE((SELECT h.value FROM settings_history h
                     WHERE h.table_name = 'stations' AND h.key = t.station_code AND h.setting = 'timezone'
                       AND h.valid_from <= p.delivered_at
                     ORDER BY h.valid_from DESC LIMIT 1), t.timezone) AS timezone
    FROM stations t WHERE t.station_code = p.station_code
) st ON true
```

`fct_on_time.sql`, the good version

```sql
-- Was each parcel delivered by its promised time? The default promise is 10:30.
SELECT j.tracking_no, j.station_code, j.service, j.priority, j.promise_date,
       j.delivered_local,
       COALESCE(p.promised_time, TIME '10:30') AS promised_time,
       j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') AS on_time
FROM int_journey j
LEFT JOIN station_alias a    ON a.new_code = j.station_code
LEFT JOIN LATERAL (
    -- the promise that was valid when the parcel was delivered
    SELECT COALESCE((SELECT h.value::time FROM settings_history h
                     WHERE h.table_name = 'delivery_promise' AND h.key = d.station_code || '/' || d.service
                       AND h.setting = 'promised_time' AND h.valid_from <= j.delivered_at
                     ORDER BY h.valid_from DESC LIMIT 1), d.promised_time) AS promised_time
    FROM delivery_promise d
    WHERE d.station_code = COALESCE(a.old_code, j.station_code) AND d.service = j.service
) p ON true
```

**Dated settings:** a new timezone or promised time applies only from its start date. Without dates, a new value would also rewrite all past days, they would move together, and no day would look wrong.

The "clean-up" that helps cause the incident removes the `station_alias` join and matches on `j.station_code` directly.

`on_time_daily.sql`

```sql
SELECT promise_date,
       count(*)                                          AS parcels,
       round(100.0 * avg(on_time::int), 1)               AS on_time_pct,
       count(*) FILTER (WHERE NOT on_time)               AS late_parcels
FROM fct_on_time
GROUP BY promise_date
```

**Early check:** these four models ran on PostgreSQL 16 with 10,000 synthetic shipments. On-time was 96.7% with either change alone, 86.7% with both, and 96.7% again after the patch in section 14.16. The bad figure differs from the 87.2% in section 5 because the random data is different.

**How jobs run:** each job uses `pipeline_job`, a limited account, so a revoked permission really stops it. A run is dated 23:00 UTC on its day, to match the synthetic data. If a job fails, its old table stays, later jobs are marked `skipped`, and the error goes into `log_text`.

### 9.4 Fault injector

- Runs as a separate tool with its own login.
- Stores the true answer in `injector/answers/`, which FAULTLINE cannot reach.
- Randomises station names, times, amounts and the number of harmless changes.
- Writes realistic entries to `change_log`, but leaves some faults unrecorded on purpose.

```bash
python manage.py break station_merge --seed 17   # a chosen fault
python manage.py break hub_storm                 # a real delay at one hub
python manage.py break fast_clock                # one station's scanner clock is 90 minutes fast; not logged
python manage.py break revoked_permission        # a job loses access to a table and fails
python manage.py break wrong_timezone            # one station gets the wrong timezone from today
python manage.py break renamed_column            # a source column is renamed, so a job fails
python manage.py break resent_batch              # a batch is sent again with wrong times, and new SQL keeps the newest copy
python manage.py break resend_only               # half of the fault above: harmless
python manage.py break newest_only               # the other half: harmless
python manage.py break new_scan_code             # one station sends a new code instead of DELIVERED; not logged
python manage.py break earlier_promise           # new SQL lowers every day, including the past
python manage.py break same_sum                  # new SQL that gives the same numbers: harmless
python manage.py break sleeping_cleanup          # an SQL clean-up from 12 days ago becomes harmful when two stations merge
python manage.py break sleeping_unlogged         # the same, but the merge is not in the change log
python manage.py setup                           # back to a healthy platform
```

`break` publishes a healthy run, adds the fault and runs the pipeline again, so the first numbers are on record.

Bad source data has no change ID, so it is named after the data itself, such as `batch 20270112-S05`.

The secret random fault command comes later.

---

## 10. The FAULTLINE engine

### 10.1 Detect

Compare today's value with the same weekday over the past eight weeks.

**Past days count as they were first published.** The pipeline rebuilds every day, so a SQL change that lowers all days equally would otherwise look normal. The connector reads each day's first published number, and Detect also reports the past days whose number is different now. If a platform keeps no such record, the report says that this check was not possible.

- `median` = the middle of those values
- `spread` = 1.4826 × the median distance from the median, with a minimum of 0.5 percentage points
- `score` = distance from the median ÷ spread

It is an incident when the score is above 4 **and** the change is at least 2 percentage points. The second rule stops tiny changes from raising alarms. With fewer than four past values, the result is "uncertain" and the investigation continues.

**A missing or late number is always an incident.** The newest day with shipments must have a number, and an older number never stands in for it. If the job that makes the number failed in its last run, a number left over from an earlier run does not count. Every parcel is affected, so the severity is S1. If a job failed, replay runs only when the sandbox can repeat that failure (section 10.4). Otherwise the evidence checks are used.

**A second number is watched too.** Parcels can disappear while the on-time percentage still looks normal. So Detect also checks how many parcels were counted for every 100 shipments due, with the same rule. If either number is abnormal, it is an incident, and the report names the number. The raw count is not used, because it would raise an alarm on every quiet day.

**Severity**

| Level | Rule |
| --- | --- |
| S1 | At least 20% of parcels affected, or at least 10 healthcare parcels |
| S2 | 5% to under 20% affected |
| S3 | Under 5% affected |

The healthcare parcels are the late or missing ones in the group that Locate found, or in the whole day if it found none. If more than one number is wrong, the bad healthcare parcels of every wrong number are counted, each parcel once. The priority name and the limit of 10 are settings of the connector, so the engine only knows "priority records" and a limit.

### 10.2 Locate

1. Walk upstream from the metric using the dependency graph.
2. At each step, compare row counts, missing matches, duplicates, new values and value ranges with the last good run.
3. The first step that differs is where the problem starts showing.
4. Compare affected and unaffected records to find what they share, such as one station code. For missing parcels, compare the counted and uncounted shipments.

A lower row count is not always a fault. Each check follows the rules of that step; removing duplicates, for example, should reduce rows.

### 10.3 Suspects

| Field | Meaning | Example |
| --- | --- | --- |
| `suspect_id` | Unique ID | `SUS-02` |
| `summary` | One change, in plain words | Station alias lookup removed |
| `layer` | Code, config, schema, permission, infra, source or network | `code` |
| `target` | What it changed | `fct_on_time.sql` |
| `effective_at` | When it took effect | 2027-01-12 02:10 UTC |
| `before_ref`, `after_ref` | The two versions | `v14`, `v15` |
| `undo` | How the sandbox removes it | Use `v14` |
| `replayable` | Can it be undone in the sandbox? | `true` |
| `evidence_ids` | Where we found it | `EV-0009` |

**Which changes are dropped**

- Changes known not to be upstream of the metric. If we cannot tell, as with worker memory, the change stays on the list
- Data changes that took effect after the first bad record, with a one-hour margin for clock differences. This does not apply to code, because new SQL judges earlier records again, or to a batch that repeats earlier records
- Code versions that the pipeline did not use in the run that produced the number

Dropped changes stay in the log with the reason.

**Changes that were logged late.** People often write a change down hours after it began. The time in the log is then too late, and the rule above would drop the real cause. So our rule is: *if records from before the logged time already show the new value, the logged time is late and proves nothing.* Such a change is not dropped. Replay tests it like any other, so a harmless change that was logged late is cleared and not blamed. This works for changes to the scans' station codes and scan types, where the records can be asked. If no earlier record shows the new value, the change is dropped as before.

**Changes that slept.** A change can be harmless when it is made and become harmful weeks later, when something else changes. So changes from 7 to 30 days ago are listed too, if they touch something that feeds the number. They are marked `older` and tested in a second step (section 10.4). An older change that cannot be undone is not blamed and not cleared. The report names it and says that it was not tested.

**A change that was not ruled out is never dropped.** If no cause is proven, a dropped change that was not tested and could alter the source data or the calculation (section 10.6) becomes open again. It keeps its reason, followed by "but it was not ruled out".

**A safety rule for source data:** a batch becomes a suspect only if it breaks a data rule, such as an unknown value, duplicate keys or a wrong schema. A batch full of late parcels is not a suspect on its own. Otherwise removing a storm's parcels would "fix" the number and the storm would be blamed on data.

**Suspects that nobody logged.** Two kinds are found without the change log. If a log entry describes the same thing, the two become one suspect.

| Kind | How it is found |
| --- | --- |
| Setting | A new row in `settings_history` |
| Source data | A batch that repeats a scan already received, an unknown scan type, or an unknown station |

### 10.4 Replay

**How each kind of change is undone in the sandbox**

| Layer | Undo method |
| --- | --- |
| Code | Run the earlier version of the model |
| Config | Put the earlier value back in the settings history |
| Schema | Rename the column back, or restore its earlier type. A dropped column cannot be restored, because its data is gone |
| Source | Leave out only the repeated copies, or map an unknown scan type back to the one it replaced, or an unknown station back to the shipment's own |
| Network | Restore old station codes from the shipment's original destination; if that is missing, mark as not replayable |
| Permission, infra | Not replayable unless the setting can be copied |

**Method**

```mermaid
flowchart TD
    A["Run with all replayable changes on"] --> B{"Same problem<br/>as live?"}
    B -- No --> X["Sandbox does not match:<br/>insufficient evidence"]
    B -- Yes --> C["Run with all replayable changes undone"]
    C --> D{"Problem gone?"}
    D -- No --> Y["No known change explains it:<br/>go to evidence checks"]
    D -- Yes --> E["Test groups of changes and<br/>keep a set that still breaks it"]
    E --> F["Set cannot be made smaller"]
    F --> G{"Does removing any<br/>one change fix it?"}
    G -- Yes --> H["Proven"]
    G -- No --> I["A second cause exists:<br/>repeat on the other suspects"]
    I --> E
```

```python
def smallest_failing_set(changes, is_bad):
    """Delta debugging. is_bad(subset) re-runs the sandbox with only that subset on."""
    current, parts = list(changes), 2
    while len(current) >= 2:
        size = max(1, len(current) // parts)
        chunks = [current[i:i + size] for i in range(0, len(current), size)]
        reduced = False
        for chunk in chunks:
            if len(chunk) < len(current) and is_bad(chunk):
                current, parts, reduced = chunk, 2, True
                break
        if not reduced:
            for chunk in chunks:
                rest = [c for c in current if c not in chunk]
                if rest and len(rest) < len(current) and is_bad(rest):
                    current, parts, reduced = rest, max(parts - 1, 2), True
                    break
        if not reduced:
            if parts >= len(current):
                break
            parts = min(len(current), parts * 2)
    return current
```

The result cannot be made smaller by removing any single change. It is not guaranteed to be the smallest possible set.

**Built so far:** code, config, schema, source and network changes. Permission and infra changes are marked not replayable.

**An unknown scan type is never guessed.** It is mapped back only if every parcel that has it lacks exactly one normal scan type, and always the same one.

**When a job failed,** there is no number to compare. A sandbox run then counts as bad only if the same step fails with the same error. Any other failure is "unknown" and proves nothing. Permission, quota and outage errors are not replayed, because the sandbox cannot copy them.

**A run is good only if every watched number is normal.** Otherwise a change that removes parcels could seem to "fix" the percentage.

**Changes that were never replayed:** when replay confirms a cause, they are cleared with the reason "Not tested; the problem appears without it". Otherwise they stay open.

**Current time:** if a changed model uses the current time, such as `now()` or `current_date`, it is marked "not reliably replayable". If any model that the pipeline ran uses it, replay does not run.

**When something cannot be undone:** if a change that feeds the metric cannot be undone, it is present in every run and may hide half of the cause. Replay then names no cause and lists what is missing.

**The second step: older changes.** The first search looks only at the last 7 days and leaves the older changes in place. Then:

| After the first search | The question | If the answer is no | If it is yes |
| --- | --- | --- | --- |
| A cause is proven | Does the cause alone still break the number when the older changes are undone too? | An older change is part of the cause. Search again among all changes | The proof stays as it is. This costs one run |
| Still wrong with every recent change undone | Is it still wrong when the older changes are undone too? | An older change matters. Search again among all changes | The older changes are cleared |

An older change that is part of the cause is reported as "harmless when it was made, and harmful since" the bad day. The number of the same weekday one week earlier was normal, and the change was already there. If *every* cause is older, something else must have woken it, so the report adds that something that is not in the change log may also have changed. If a limit stops the second search, no cause is named, because we then know that the first answer was incomplete.

**How this could fail.** Changes older than 30 days are not tested. If an older version of a step's SQL is inside a newer version that is also being tested, undoing only the older one has no effect.

**Keeping replay reliable**

- Do not replay models that use the current time. A fixed "as of" time could replace this later.
- Give every run its own schema, so runs cannot affect each other.
- Save results by change set, so no set is run twice.
- Stop after 60 runs. In early tests, incidents needed 1 to 31.
- `is_bad` uses the same rule as detection, fixed before the first run.

### 10.5 Evidence checks

Used when replay cannot run or finds nothing.

| Check | Question | Counts as evidence when |
| --- | --- | --- |
| Timing | Did the change come before the first bad record? | The change is earlier and close in time |
| Audit | Is there a matching denial, quota error or outage? | The same job, account and time window match |
| Comparison | Do similar jobs without the change still work? | They work and the affected job does not |
| Journey: future scan | Is a scan stamped after the server received it? | More than half of the late scans, with a 5-minute allowance |
| Journey: order | Was it delivered before it went out for delivery? | More than half of the late scans |
| Journey: hub | Did late parcels also leave the hub late? | More than half of the late parcels |

The journey checks come from the Mini FedEx connector, not the engine. They look at the late parcels in the group that Locate found, or at all late parcels if it found none. A future or out-of-order scan means "bad source data"; a late hub departure means "real delay". Bad source data wins if both appear, because a wrong clock cannot prove a delay.

Each check answers `supports`, `contradicts` or `unknown`:

- **Timing:** within 24 hours before the problem started supports; more than one hour after it contradicts. The start is the first bad record, or the job's start time for code changes and failed jobs.
- **Audit:** a job error that names the same object and account, after the change, supports. No match is `unknown`.
- **Comparison:** the jobs that use the changed thing failed and the others worked supports. If the jobs that use it worked while another failed, it contradicts. The exceptions are code, schema and data changes, which can harm a later job and so give `unknown`.

### 10.6 Verdict rules

| Verdict | Rule |
| --- | --- |
| `PROVEN` | Replay confirmed the cause both ways: adding it breaks the good version, and removing any part fixes the bad one. Separate causes: see below |
| `SUPPORTED` | No replay proof, but at least two independent checks agree on the same change and none contradicts them |
| `NOT_CAUSED_BY_KNOWN_CHANGE` | All three hold: the sandbox gives the live number with every change undone, no untested change could alter the source data or the calculation, and a journey check explains the drop |
| `INSUFFICIENT_EVIDENCE` | Anything else, with a list of what is missing |

```python
def decide_verdict(replay, checks):
    """The first rule that fits wins. Returns the verdict and the changes to blame."""
    if replay.ran and not replay.reproduced_live:
        return "INSUFFICIENT_EVIDENCE", []
    if replay.ran and replay.proven:        # confirmed both ways, or separate causes each confirmed
        return "PROVEN", replay.cause_ids
    if stayed_bad(replay):                  # the sandbox gave a number, still bad with every change undone
        hidden = replay.could_not_undo or replay.not_ruled_out
        if replay.undone_matches_live and not hidden and explanations(checks):
            return "NOT_CAUSED_BY_KNOWN_CHANGE", []
        return "INSUFFICIENT_EVIDENCE", []
    best = best_supported(replay, checks)           # the change with the most kinds of check for it, and none against
    if len(best) == 1:
        return "SUPPORTED", best
    return "INSUFFICIENT_EVIDENCE", []
```

**Details**

- A change that lost its old version can never be `SUPPORTED`. Undoing it was possible once, so the honest answer is `INSUFFICIENT_EVIDENCE`, naming what is missing. Permission and infra changes are not affected.
- If a job failed and still fails with every change undone, the verdict is `INSUFFICIENT_EVIDENCE`, not a real delay: something unknown changed.
- Checks are counted for each change on its own. One check for change A and one for change B do not add up. If two changes tie, the verdict is `INSUFFICIENT_EVIDENCE`.
- **Could an untested change alter the data?** This is decided from its target, never from its summary. A table or step that feeds the number: yes. A component in the system inventory: only if it can write to a source table. A target we do not know: yes. A code version that never ran: no. Changes dropped from the suspect list are checked too.
- **When that verdict is refused,** the answer is `INSUFFICIENT_EVIDENCE`, never `SUPPORTED`. The report still says what was found, such as "297 of 297 late parcels also left their hub later than usual, but 1 change to raw_scans was not ruled out".
- **What would settle it:** every `INSUFFICIENT_EVIDENCE` verdict lists the information that would decide it in `would_settle`. Examples are the old SQL version, a copy of the table from before the change, what an unlisted target can write to, or independent records of what happened to the parcels.
- **If undoing changes moved the number without fixing it,** the report names each set and how many points it moved the number. It does not call them the full cause.
- If the sandbox has no number to compare, as with a revoked permission, these three conditions do not apply and the evidence checks decide.
- **Two or more separate causes** are `PROVEN` only if each breaks the healthy version alone, each is confirmed both ways with the others undone, and undoing all of them fixes the number. Causes that share a change are not separate.
- Normal days get no verdict. Too little history gives `INSUFFICIENT_EVIDENCE`.

The AI can choose what to check next. It never decides the verdict. The same rules look at the results of every check, whoever chose it.

### 10.7 Evidence log

Every fact the agent retrieves is saved before it is used. Each entry holds an ID, the source, the exact query or call, the time, a masked result, and a hash of that result. A report that cites an unknown ID is rejected.

**The reasoning trace** is saved in the same file: every state change, tool call and rule, in order (section 14.13). A small wrapper around the connector records every call, so a new function cannot be forgotten. Each step links to the evidence it saved in `saved_as`. A link in the trace does not count as a citation: the report itself must use every saved fact.

### 10.8 Limits per investigation

| Limit | Starting value |
| --- | --- |
| Replay runs | 60 |
| Time for replay | 10 minutes |
| LLM calls | 20, and 2 minutes of LLM time. Waiting for a free limit is counted apart, up to 150 seconds |
| One database query | 30 seconds |
| Drafted fixes | One for each changed SQL step, and at most 2 for each fixed value in it |

When a limit is reached, the verdict is `INSUFFICIENT_EVIDENCE` unless the proof was already complete.

### 10.9 Impact

Impact is counted, never estimated. Replay already ran the pipeline with every change on, which matches the live number, and with only the proven causes undone. The result of every parcel is compared between those two runs:

| Bad run | Causes undone | Group |
| --- | --- | --- |
| Late | On time | Wrongly marked late |
| On time | Late | Wrongly marked on time |
| Missing | Late or on time | Missing from the count, and how many of them were really late |
| Late | Late | Genuinely late in both runs |

Parcels that are on time in both runs, missing in both, or counted only in the bad run are listed too. Every group is split by priority. The groups must add up to the parcels due, or impact is not available.

**Two or more causes.** Undoing all of them can be wrong, because one change may be intended. So the bad run is also compared with each run where only one change was undone. Replay already made these runs.

- If every count is the same, there is one result, and the report says so.
- If they differ, the report gives a range, such as "Between 180 and 200 parcels wrongly marked late, depending on which change was intended", and then each result with the change that was undone. It does not guess which is right.
- If replay has no run for a comparison, the report says so.
- Separate causes each break the number alone. While one change is tested, the other separate causes stay undone.

**When there is no count**

- **A job failed:** the report says that today's number is missing and how many parcels were due. The groups stay empty, not zero.
- **No proven cause:** impact is not available, because there is no run without the problem to compare with.
- The groups cover only the day of the incident. For past days, the report says how many have another number than first published, and by how much. Only counts are saved, never tracking numbers.

---

## 11. Fixing, approval and verification

**Built in a smaller form.** Sections 11.1 to 11.6 are the design. Section 11.7 says what the code does and where it differs.

### 11.1 Five tests for a fix

| Test | Question | Station-merge example |
| --- | --- | --- |
| Recovered | Is the number back to normal? | On-time returns to about 96.7% |
| Repaired | Are the broken records right? | The 955 parcels are no longer marked late |
| Honest | Do real problems still show? | The other 329 late parcels are still marked late |
| Contained | Did anything else change? | Other stations give the same results as before |
| Reversible | Does undoing the fix bring back the old behaviour? | The number returns to 87.2% |

The comparison point is the last good version run on the same data. Any record that changes unexpectedly is listed. The tests are set before the first attempt and are never loosened.

### 11.2 Why a better number is not enough

Early test on a separate set of 9,000 synthetic shipments:

| Fix | On-time rate | Wrongly marked late | Truly late but hidden | Result |
| --- | --- | --- | --- | --- |
| None | 88.3% | 788 | 0 | Broken |
| A. Restore the code lookup | 97.1% | 0 | 0 | Pass |
| B. Add `S70` to the promise table | 97.1% | 0 | 0 | Pass |
| C. Change the default promise to 12:00 | 97.4% | 0 | **31** | Reject |

Fix C has the best score and is the wrong fix. It hides 31 parcels that really were late.

### 11.3 What a patch may contain

- Changes to files in `mini_fedex/models/` or `mini_fedex/config/`, or a reviewed data script for a reference table
- No changes to credentials, permissions, scripts or the injector
- SQL models must still be a single `SELECT`; SQLGlot checks this before anything runs

### 11.4 Approval package

1. Root cause, causal chain and verdict
2. Evidence, each item with its ID
3. The patch, its risks and expected impact
4. Sandbox results for every fix tried, including rejected ones
5. Rollback steps
6. A step to reprocess past data, because the fix only corrects new runs
7. What is still unknown

### 11.5 The engineer's decision

| Decision | What happens |
| --- | --- |
| Approve | The approval is tied to that exact patch. The engineer applies it by hand. |
| Reject | The reason is saved and the incident closes. |
| Send back | The note becomes new evidence and the agent investigates again. |

If the package changes after the engineer opened it, the approval is refused and they must review the new version.

### 11.6 Applying and verifying

1. The engineer runs `scripts/apply_patch.sh` with their own login, or applies the patch in Git.
2. The engineer or the normal schedule re-runs the pipeline. FAULTLINE cannot trigger it, because that would write to live tables.
3. After an approval, FAULTLINE looks at every new pipeline run by itself. The engineer can also click **I have applied this**.
4. FAULTLINE waits for a finished run that started after that time, then reads the results.
5. It checks the first four tests again and compares live with the sandbox. They must match within 0.5 percentage points.
6. If everything passes, the incident is resolved. If not, FAULTLINE recommends a rollback and investigates again. Any new fix needs a new approval.

Failed fixes stay in the evidence log, so the same fix is not suggested twice.

### 11.7 What was built

The code is `faultline/fixes.py`, the endpoints are in `faultline/api/app.py`, and the page is `web/src/pages/Approval.tsx`. Nothing happens until a person clicks **Draft and test fixes** or runs `python -m faultline.fixes INC-0007`.

**Where the drafts come from.** No LLM and no knowledge of an incident:

1. For each cause that is a change of SQL: put the earlier SQL back.
2. For each fixed value in that step, such as `COALESCE(x, TIME '10:30')`: try the values that the column already has. This is what a hurried person would do, and it often gives a better number for the wrong reason.
3. An engineer's own SQL: `--try fct_on_time=my_fix.sql`. It must pass the same tests.

**Result for the station merge**

| Fix | On-time | Really late but hidden | Result |
| --- | --- | --- | --- |
| Put back the SQL from before the clean-up | 96.4% | 0 | Recommended |
| Use 12:00 as the default promise | **96.7%** | **6** | Rejected, although the number is better |

**Differences from the design**

| Design | Built |
| --- | --- |
| The LLM drafts fixes | Fixed rules draft them, or an engineer writes them |
| "Contained" checks other stations | It checks every other parcel, the other watched numbers and the past days in the sandbox |
| SQLGlot checks that a patch is one `SELECT` | The sandbox accepts only one query for each step. No new library |
| Config changes and data scripts can be patched | Only SQL. For other causes the package says that taking the change back is the company's decision |
| Fixes for failed jobs | Not built |
| A sent-back note becomes evidence for a new investigation | The note is saved, and the fixes are drafted and tested again as the next version |
| Roles | None. Decisions need a JSON request, so another website cannot send one |
| FAULTLINE waits for a run that started after the reported time | It waits for a new run that used exactly the approved SQL. The demo's clock is in 2027, so times cannot be compared |
| `scripts/apply_patch.sh` | `python manage.py apply INC-0007.patch`, or **Deploy approved patch** on the demo company's own website. Both belong to the company and use its login |

**How it could fail.** The comparison is the same data without the causes. If the earlier SQL was also wrong in some way, putting it back passes the tests and brings that old error back.

---

## 12. The LLM layer

### 12.1 When it works

**The AI can choose what to check next. It never decides the verdict.** It works at two moments:

1. **While a case is still open**, before the verdict. It reads the team's notes and chooses the next check from our fixed list.
2. **After the verdict.** It explains the result in plain words. If the case was never open, it also reads the notes only now.

Our own code runs each check, and the fixed rules of section 10.6 look at the result. What the model says is never evidence, and a PROVEN result is never put to it. Before the first call, the connector ends its snapshot, so the pipeline can run while the model thinks.

| Job | Our code | LLM |
| --- | --- | --- |
| Detect, locate, suspects, replay, evidence checks, verdict, impact | Yes | No |
| Read the team's notes for changes nobody logged | Confirms or refuses each one | Yes |
| Choose a further check for an unresolved case | Runs it | Picks from a fixed list |
| Write the summary | Checks every number and evidence ID, and writes the verdict sentence | Yes |
| Draft and test fixes (Level 2) | Yes | No. An engineer can add their own SQL |

With the LLM off, a fixed order makes the further checks. Only the leads from notes and the model's wording are lost, and the summary comes from a fixed template.

**The rounds for an open case** (`faultline/next_checks.py`)

A case is open when the fixed rules would say INSUFFICIENT_EVIDENCE. Then there are at most three rounds, inside the same limits for replay:

| Check | What it does | Can it decide the case? |
| --- | --- | --- |
| `test_noted_change` | Undoes the older change that a team note points to. Our own comparison of the note with the platform's records must confirm it | Yes |
| `test_older_changes` | Undoes every change from 7 to 30 days ago that touches the steps of the number | Yes |
| `job_history`, `older_changes`, `records_due`, `records_due_a_week_before`, `affected_groups`, `system_inventory` | Only read. The result is saved as evidence for a person | No |

- The AI picks one by its name. It cannot write SQL, a command or a parameter. A name that is not on the list is refused.
- **The tests that can decide the case always get a round.** If only as many rounds are left as there are such tests, nothing else is offered. So a poor choice costs a round, and never the answer.
- Without the AI, after an error, or when it says that no check would help, the fixed order goes on: the noted change, the older changes, then the reading checks.
- If the pipeline has run again, the rounds stop, because the platform's tables no longer show the same moment.
- The page shows each round: what was unknown, which check was chosen, by whom and why, what came back, and what that changed.

**How this could fail.** The model may choose badly, which costs time. A note with ordinary words only cannot be matched with a change, and then points to nothing.

### 12.2 Calls

| Call | Input | Output | What our code does with it |
| --- | --- | --- | --- |
| `extract_changes` | Masked notes | Possible changes, each with an exact quote | Looks for the same change in the platform's own records. Only a match becomes a suspect, marked "from a note". The others are shown as unconfirmed leads |
| `suggest_next_check` | The open case | The ID of one check | Runs that check, at most three times and only for an open case. A result is evidence; the suggestion is not. The fixed rules then decide |
| `write_report` | The verdict and facts, already decided | Sentences with evidence IDs | Refuses unknown IDs and numbers that are not in the facts |

### 12.3 Controls

- Text is masked first, then marked as data that must never be followed.
- Our own scan reports text that looks like an instruction, whether or not the model does.
- An answer in a wrong format, or with an unknown evidence ID, is rejected. We ask once more, then continue without the LLM.
- The model has no tools, no shell and no database login. It returns only text in a fixed format.
- Each call is saved in the trace: provider, model, prompt version, settings, outcome, tokens and time.
- Limits: 20 calls and 2 minutes for one investigation. For Groq's free plan each request stays under 12,000 characters with a reply of at most 2,000 tokens.

The prompts are in `faultline/llm/prompts.py`. Tests run every fault with a helpful, a broken and a hostile fake model, and the verdict, causes and impact are the same as without one.

---

## 13. Database design

**Not built yet.** For now the storage is the folder `runs/`:

| File | Holds |
| --- | --- |
| `INC-0001.json`, `INC-0002.json`, ... | One whole report each: detection, suspects, replays, evidence, verdict, impact and trace |
| `api_state.json` | Which pipeline run and which alert belong to which incident. Alert IDs are saved only as a hash |

One investigation runs at a time, so files are enough. **The tables below are a design for later and do not exist.**

### 13.1 Relationships

```mermaid
erDiagram
    INCIDENTS ||--o{ SUSPECTS : has
    INCIDENTS ||--o{ EVIDENCE : has
    INCIDENTS ||--o{ REPLAY_RUNS : has
    INCIDENTS ||--o{ VERDICTS : has
    INCIDENTS ||--o{ FIXES : has
    INCIDENTS ||--o{ PACKAGES : has
    INCIDENTS ||--o{ VERIFICATIONS : has
    INCIDENTS ||--o{ TRACE_STEPS : has
    PACKAGES ||--o{ DECISIONS : receives
    FIXES ||--o{ PACKAGES : included_in
```

### 13.2 FAULTLINE tables

```sql
CREATE SCHEMA faultline;
SET search_path = faultline;

CREATE TABLE incidents (
    incident_id  text PRIMARY KEY,
    metric       text NOT NULL,
    status       text NOT NULL CHECK (status IN (
        'detecting', 'investigating', 'verdict_ready', 'preparing_fix',
        'awaiting_approval', 'approved', 'verifying', 'resolved',
        'closed_false_alarm', 'closed_report_only', 'closed_rejected', 'failed')),
    severity     text CHECK (severity IN ('S1', 'S2', 'S3')),
    domain       text,
    expected     numeric,
    actual       numeric,
    first_bad_at timestamptz,
    cycle        int NOT NULL DEFAULT 1 CHECK (cycle BETWEEN 1 AND 3),
    created_at   timestamptz NOT NULL DEFAULT now(),
    closed_at    timestamptz
);

CREATE TABLE evidence (
    evidence_id   text PRIMARY KEY,
    incident_id   text NOT NULL REFERENCES incidents,
    source        text NOT NULL,
    request       text NOT NULL,
    result_masked jsonb NOT NULL,
    result_sha256 text NOT NULL,
    retrieved_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE suspects (
    suspect_id   text NOT NULL,
    incident_id  text NOT NULL REFERENCES incidents,
    summary      text NOT NULL,
    layer        text NOT NULL,
    target       text NOT NULL,
    effective_at timestamptz,
    before_ref   text,
    after_ref    text,
    undo         jsonb,
    replayable   boolean NOT NULL,
    status       text NOT NULL CHECK (status IN ('open', 'dropped', 'cleared', 'cause')),
    reason       text,
    evidence_ids text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (incident_id, suspect_id)
);

CREATE TABLE replay_runs (
    run_id       text NOT NULL,
    incident_id  text NOT NULL REFERENCES incidents,
    purpose      text NOT NULL,
    changes_on   text[] NOT NULL,
    metric_value numeric,
    is_bad       boolean,
    duration_ms  int,
    evidence_id  text REFERENCES evidence,
    PRIMARY KEY (incident_id, run_id)
);

CREATE TABLE verdicts (
    incident_id  text NOT NULL REFERENCES incidents,
    cycle        int NOT NULL,
    verdict      text NOT NULL CHECK (verdict IN (
        'PROVEN', 'SUPPORTED', 'NOT_CAUSED_BY_KNOWN_CHANGE', 'INSUFFICIENT_EVIDENCE')),
    cause_ids    text[] NOT NULL DEFAULT '{}',
    causal_chain jsonb NOT NULL,
    missing      jsonb NOT NULL DEFAULT '[]',
    evidence_ids text[] NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (incident_id, cycle)
);

CREATE TABLE fixes (
    fix_id       text NOT NULL,
    incident_id  text NOT NULL REFERENCES incidents,
    cycle        int NOT NULL,
    attempt      int NOT NULL CHECK (attempt BETWEEN 1 AND 3),
    title        text NOT NULL,
    patch        text NOT NULL,
    patch_sha256 text NOT NULL,
    risks        jsonb NOT NULL DEFAULT '[]',
    tests        jsonb NOT NULL DEFAULT '{}',
    result       text NOT NULL CHECK (result IN ('untested', 'pass', 'reject')),
    PRIMARY KEY (incident_id, fix_id)
);

CREATE TABLE packages (
    incident_id  text NOT NULL REFERENCES incidents,
    version      int NOT NULL,
    fix_id       text NOT NULL,
    patch_sha256 text NOT NULL,
    body         jsonb NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (incident_id, version),
    FOREIGN KEY (incident_id, fix_id) REFERENCES fixes (incident_id, fix_id)
);

CREATE TABLE decisions (
    decision_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id     text NOT NULL,
    package_version int NOT NULL,
    patch_sha256    text NOT NULL,
    decision        text NOT NULL CHECK (decision IN ('approve', 'reject', 'send_back')),
    note            text,
    decided_by      text NOT NULL,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (incident_id, package_version) REFERENCES packages (incident_id, version),
    CHECK (decision = 'approve' OR length(note) > 0)
);

CREATE TABLE verifications (
    incident_id text NOT NULL REFERENCES incidents,
    cycle       int NOT NULL,
    applied_at  timestamptz NOT NULL,
    live_run_id text,
    checks      jsonb NOT NULL DEFAULT '{}',
    passed      boolean,
    checked_at  timestamptz,
    PRIMARY KEY (incident_id, cycle)
);

CREATE TABLE trace_steps (
    step_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id text NOT NULL REFERENCES incidents,
    kind        text NOT NULL CHECK (kind IN ('state', 'tool_call', 'llm_call', 'rule')),
    name        text NOT NULL,
    detail      jsonb NOT NULL DEFAULT '{}',
    saved_as    text[] NOT NULL DEFAULT '{}',   -- evidence this step saved
    tokens_in   int NOT NULL DEFAULT 0,
    tokens_out  int NOT NULL DEFAULT 0,
    duration_ms int,
    created_at  timestamptz NOT NULL DEFAULT now()
);
```

---

## 14. API documentation

### 14.1 Basics

| | |
| --- | --- |
| Base URL | `http://127.0.0.1:8000/api/v1`. It listens on this computer only. In Docker it listens inside its container, and the port is open to this computer only |
| Format | JSON, UTF-8 |
| Times | UTC, ISO 8601 |
| Login | Only `POST /signals` needs one: `Authorization: Bearer <MONITOR_TOKEN>`. If the token is not set, every alert is refused |
| Interactive docs | `http://localhost:8000/docs`, generated by FastAPI |

**Roles**

For now, anyone on this computer can read, and `monitor` is the only login. The roles `viewer` and `engineer` are a design. **So anyone who can use this computer can approve a fix.** An approval changes only FAULTLINE's own file, never the platform.

| Role | Can do |
| --- | --- |
| `viewer` | Read everything |
| `engineer` | Read, start an investigation, decide, and report that a fix was applied |
| `monitor` | Send alerts only |

No endpoint can apply a patch, run the live pipeline or change the platform.

**The watcher.** The API checks the platform's job runs every 3 seconds through the read-only login. When a pipeline run finishes or fails, it starts one investigation.

| Question | Answer |
| --- | --- |
| Which run is it? | Run IDs can repeat after a reset. A run is identified by the newest row of every job, with its times and the database transaction that wrote it |
| Is it finished? | No job is still running, and two checks in a row see the same run |
| What if the tables are locked? | It waits at most half a second, reports `busy` and tries again. If the platform is down, it reports `down` and tries again |
| Does it use today's date? | No. It reacts only to new job runs |
| What if a run was missed? | When the API starts, it investigates the newest run if it has never seen it |
| Can a run be investigated twice? | Only if its investigation failed and a new alert asks for it, or if the API stopped halfway |

One investigation runs at a time and the rest wait in a queue. During an investigation the API holds a read lock on the platform's tables, so a reset waits until it has finished. If a newer run replaces one that is still waiting, the old incident becomes `failed` with that reason.

### 14.2 Endpoint list

**Built:** `/health`, `/connection`, `/usage`, `/signals`, `/events`, `/incidents`, `/incidents/{id}`, `/incidents/{id}/events`, `/incidents/{id}/trace`, and for Level 2 `/fixes`, `/package`, `/package/patch`, `/decision`, `/applied` and `/verification` below `/incidents/{id}`. The full report from `/incidents/{id}` already holds the location, suspects, replays, evidence and verdict, so those separate endpoints do not exist. `POST /incidents/{id}/package` is new: it drafts and tests the fixes, because this happens only when a person asks.

| Method | Path | Purpose | Role | Level |
| --- | --- | --- | --- | --- |
| GET | `/health` | Is the service up? | None | 1 |
| GET | `/connection` | Check the platform and the sandbox now, and say which verdicts are possible | None | 1 |
| POST | `/signals` | Send an alert and start an investigation | monitor, engineer | 1 |
| GET | `/events` | Live stream: an incident is new or has changed | viewer | 1 |
| GET | `/incidents` | List incidents | viewer | 1 |
| GET | `/incidents/{id}` | One incident, with progress | viewer | 1 |
| GET | `/incidents/{id}/events` | Live progress stream | viewer | 1 |
| GET | `/incidents/{id}/location` | Bad step and affected records | viewer | 1 |
| GET | `/incidents/{id}/suspects` | Suspects and their status | viewer | 1 |
| GET | `/incidents/{id}/replays` | Replay runs | viewer | 1 |
| GET | `/incidents/{id}/evidence` | Evidence log | viewer | 1 |
| GET | `/incidents/{id}/verdict` | Verdict and causal chain | viewer | 1 |
| GET | `/incidents/{id}/trace` | Reasoning trace | viewer | 1 |
| POST | `/incidents/{id}/package` | Draft and test fixes | engineer | 2 |
| GET | `/incidents/{id}/fixes` | Fixes and test results | viewer | 2 |
| GET | `/incidents/{id}/package` | Approval package, JSON or Markdown | viewer | 2 |
| GET | `/incidents/{id}/package/patch` | Patch file | viewer | 2 |
| POST | `/incidents/{id}/decision` | Approve, reject or send back | engineer | 2 |
| POST | `/incidents/{id}/applied` | Report that the patch was applied | engineer | 2 |
| GET | `/incidents/{id}/verification` | Recovery check | viewer | 2 |
| GET | `/usage` | Token and tool-call totals | viewer | 1 |

Values in the examples below show the format. The station-merge numbers come from the early tests.

### 14.3 `GET /health`

**200**

```json
{
  "status": "ok", "platform": "ok", "platform_name": "mini_fedex", "platform_access": "read_only", "sandbox": "ok", "watcher": "ok",
  "storage": "files", "llm": "off", "investigating": "INC-0007", "queued": 0
}
```

The answer is always 200. `platform` is what the watcher saw last: `ok`, `busy`, `down`, or `unknown` before its first look. `status` is `degraded` when the platform or the sandbox is not `ok`.

`llm` is `on`, `off` or `unavailable` (a wrong setting, or no answer last time). Investigations run in every case.

### 14.4 `POST /signals`

Asks for an investigation of the newest pipeline run. If that run already has an incident, the answer is that incident, unless it failed. Sending the same `signal_id` again always returns the same incident. FAULTLINE measures the number itself, so `value` and `observed_at` are not used.

```json
{
  "signal_id": "alert-2027-01-12-on-time",
  "metric": "on_time_pct",
  "observed_at": "2027-01-12T18:00:00Z",
  "value": 87.2,
  "source": "mini_fedex"
}
```

**202**

```json
{ "incident_id": "INC-0007", "status": "detecting", "url": "/api/v1/incidents/INC-0007" }
```

Errors: `400` unknown metric or source, `401` missing or wrong token, `422` missing field, `503` the platform is down, locked or still running its pipeline.

### 14.5 `GET /incidents`

| Query | Meaning | Default |
| --- | --- | --- |
| `status` | Filter by state | All |
| `severity` | `S1`, `S2` or `S3` | All |
| `limit` | 1 to 100 | 20 |
| `cursor` | Next page | None |

**200**

```json
{
  "items": [
    {
      "incident_id": "INC-0007",
      "metric": "on_time_pct",
      "status": "awaiting_approval",
      "severity": "S1",
      "expected": 96.7,
      "actual": 87.2,
      "verdict": "PROVEN",
      "created_at": "2027-01-12T18:00:02Z"
    }
  ],
  "next_cursor": null
}
```

### 14.6 `GET /incidents/{id}`

**200**

The saved report, unchanged, plus `status`, `created_at`, `progress` and `fix`. `fix` is the state of the fix (section 11), or `null` when none was drafted. Parts that are not ready yet are `null` or empty.

```json
{
  "incident_id": "INC-0007",
  "complete": false,
  "detection": { "metric": "on_time_pct", "status": "incident", "severity": "S1", "expected": 96.7, "actual": 87.2 },
  "watched": [], "location": {}, "suspects": [], "replay": null, "checks": [], "verdict": null, "impact": null,
  "evidence": [], "trace": {},
  "status": "investigating",
  "created_at": "2027-01-12T18:00:02Z",
  "progress": { "step": "replay", "replay_runs": 6, "tool_calls": 21, "llm_calls": 0 }
}
```

`impact` is `null` until the verdict is ready. Then it holds `available`, `due`, the `groups` from section 10.9 with `records` and `by_priority`, the `summary` and `results` when there is more than one cause, and the `reasons` when it is not available.

### 14.7 `GET /incidents/{id}/events`

A stream of Server-Sent Events. Each event is one real step of the trace, sent at the moment the step is added. Nothing is sent on a timer, except an empty comment every 15 seconds that keeps the connection open.

```text
id: 17
event: state
data: {"step_id": 17, "kind": "state", "name": "investigating", "detail": {"step": "replay"}, ...}

id: 21
event: replay
data: {"step_id": 21, "kind": "tool_call", "name": "replay_run", "detail": {...}, "duration_ms": 412, ...}

event: end
data: {"status": "verdict_ready"}
```

| Event | Sent for |
| --- | --- |
| `state` | A change of state or step |
| `tool_call` | A read of the platform or the sandbox |
| `llm_call` | One call to the model |
| `replay` | One replay run |
| `rule` | A fixed rule that was applied |
| `verdict` | The rule that chose the verdict |
| `end` | The investigation is over, and the saved report is complete |

`id` is the step number. Reconnect with the `Last-Event-ID` header to continue after that step. A finished incident sends its saved steps and then `end`. `saved_as` is only in the trace, because evidence is linked after the step.

### 14.8 `GET /incidents/{id}/location`

**200**

```json
{
  "first_bad_step": "fct_on_time",
  "steps": [
    { "name": "stg_scans", "ok": true },
    { "name": "int_journey", "ok": true },
    { "name": "fct_on_time", "ok": false, "finding": "Parcels with no matching promise" }
  ],
  "shared_by_affected": [{ "field": "station_code", "value": "S70" }],
  "evidence_ids": ["EV-0004", "EV-0005"]
}
```

### 14.9 `GET /incidents/{id}/suspects`

**200**

```json
{
  "items": [
    {
      "suspect_id": "SUS-01",
      "summary": "Stations S07 and S08 now send S70",
      "layer": "network",
      "target": "raw_scans.station_code",
      "effective_at": "2027-01-12T01:00:00Z",
      "replayable": true,
      "status": "cause",
      "evidence_ids": ["EV-0008"]
    },
    {
      "suspect_id": "SUS-04",
      "summary": "Worker memory raised",
      "layer": "infra",
      "target": "pipeline runner",
      "effective_at": "2027-01-12T01:30:00Z",
      "replayable": true,
      "status": "cleared",
      "reason": "The problem appears without this change",
      "evidence_ids": ["EV-0011"]
    }
  ]
}
```

### 14.10 `GET /incidents/{id}/replays`

**200**

```json
{
  "items": [
    { "run_id": "RUN-A", "changes_on": [], "metric_value": 96.7, "is_bad": false },
    { "run_id": "RUN-B", "changes_on": ["SUS-01"], "metric_value": 96.7, "is_bad": false },
    { "run_id": "RUN-C", "changes_on": ["SUS-02"], "metric_value": 96.7, "is_bad": false },
    { "run_id": "RUN-D", "changes_on": ["SUS-01", "SUS-02"], "metric_value": 87.2, "is_bad": true }
  ],
  "total_runs": 11
}
```

### 14.11 `GET /incidents/{id}/evidence`

Optional query: `evidence_id` to fetch one item.

**200**

```json
{
  "items": [
    {
      "evidence_id": "EV-0009",
      "source": "git",
      "request": "diff v14..v15 -- models/fct_on_time.sql",
      "result_masked": { "removed": ["LEFT JOIN station_alias a ON a.new_code = j.station_code"] },
      "result_sha256": "5b0c...",
      "retrieved_at": "2027-01-12T18:00:19Z"
    }
  ]
}
```

### 14.12 `GET /incidents/{id}/verdict`

**200**

```json
{
  "verdict": "PROVEN",
  "cause_ids": ["SUS-01", "SUS-02"],
  "causal_chain": [
    { "text": "S07 and S08 started sending S70", "evidence_ids": ["EV-0008"] },
    { "text": "The SQL clean-up removed the lookup from S70 to its old code", "evidence_ids": ["EV-0009"] },
    { "text": "S70 found no promise and used the default of 10:30", "evidence_ids": ["EV-0005"] },
    { "text": "955 on-time parcels were marked late", "evidence_ids": ["EV-0020"] }
  ],
  "missing": []
}
```

Returns `409 verdict_not_ready` while the investigation is running.

### 14.13 `GET /incidents/{id}/trace`

The full reasoning trace: every state change, tool call, LLM call and rule, in order. Add `?format=md` for a readable version. A replay run is a `tool_call` named `replay_run`. `saved_as` lists the evidence a step saved.

```json
{
  "items": [
    {
      "step_id": 41,
      "kind": "rule",
      "name": "decide_verdict",
      "detail": { "confirmed_both_ways": true, "result": "PROVEN" },
      "saved_as": [],
      "tokens_in": 0,
      "tokens_out": 0,
      "duration_ms": 1
    }
  ],
  "totals": { "tool_calls": 34, "replay_runs": 4, "llm_calls": 3, "tokens_in": 9100, "tokens_out": 1450 }
}
```

### 14.14 `GET /incidents/{id}/fixes`

Sections 14.14 to 14.19 are the first design. The built answers hold the same information, but some fields have other names: see `Package`, `Fix` and `Recovery` in `faultline/fixes.py`, or `/docs`.

This example uses the separate 9,000-shipment test.

**200**

```json
{
  "items": [
    {
      "fix_id": "FIX-C",
      "title": "Change the default promise to 12:00",
      "attempt": 1,
      "result": "reject",
      "tests": {
        "recovered": { "pass": true, "value": 97.4 },
        "repaired": { "pass": true, "wrongly_late": 0 },
        "honest": { "pass": false, "hidden_late": 31 },
        "contained": { "pass": false, "note": "Results changed at another station" },
        "reversible": { "pass": true }
      }
    },
    {
      "fix_id": "FIX-A",
      "title": "Restore the station code lookup",
      "attempt": 2,
      "result": "pass",
      "tests": {
        "recovered": { "pass": true, "value": 97.1 },
        "repaired": { "pass": true, "wrongly_late": 0 },
        "honest": { "pass": true, "hidden_late": 0 },
        "contained": { "pass": true },
        "reversible": { "pass": true }
      }
    }
  ]
}
```

### 14.15 `GET /incidents/{id}/package`

Query: `format=json` (default) or `format=md`.

**200**

```json
{
  "incident_id": "INC-0007",
  "version": 1,
  "status": "awaiting_approval",
  "summary": "On-time delivery looks 9.5 points lower than it is. 955 parcels were wrongly marked late.",
  "verdict": "PROVEN",
  "root_cause": ["SUS-01", "SUS-02"],
  "evidence_ids": ["EV-0005", "EV-0008", "EV-0009", "EV-0020"],
  "recommended_fix": {
    "fix_id": "FIX-A",
    "title": "Restore the station code lookup",
    "patch_sha256": "9e41...",
    "files": ["models/fct_on_time.sql"],
    "risks": ["A merged station whose old codes had different promises needs its own entry"],
    "expected_impact": "On-time returns to about 96.7%; 329 parcels stay marked late"
  },
  "alternatives": [
    { "fix_id": "FIX-C", "result": "reject", "reason": "Hides parcels that were really late" }
  ],
  "validation": ["Re-run the pipeline", "Compare the live result with the sandbox"],
  "rollback": ["Revert the patch commit", "Re-run the pipeline"],
  "past_data": "Reprocess every day since 2027-01-12",
  "unknowns": [],
  "limits": "The sandbox used masked data"
}
```

### 14.16 `GET /incidents/{id}/package/patch`

Returns the patch as `text/x-diff`, with its hash in the `X-Patch-SHA256` header.

```diff
--- a/models/fct_on_time.sql
+++ b/models/fct_on_time.sql
@@ -3,5 +3,6 @@
        COALESCE(p.promised_time, TIME '10:30') AS promised_time,
        j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') AS on_time
 FROM int_journey j
-LEFT JOIN delivery_promise p ON p.station_code = j.station_code
+LEFT JOIN station_alias a    ON a.new_code = j.station_code
+LEFT JOIN delivery_promise p ON p.station_code = COALESCE(a.old_code, j.station_code)
                             AND p.service = j.service
```

### 14.17 `POST /incidents/{id}/decision`

```json
{
  "decision": "approve",
  "package_version": 1,
  "patch_sha256": "9e41...",
  "note": null
}
```

`decision` is `approve`, `reject` or `send_back`. A note is required for the last two.

**200**

```json
{ "incident_id": "INC-0007", "status": "approved", "next": "Apply the patch by hand, then report it as applied" }
```

Errors: `403` not an engineer, `409 stale_package` the package has changed, `409 wrong_state` not waiting for approval, `422` note missing.

### 14.18 `POST /incidents/{id}/applied`

The engineer reports that they applied the patch. This only starts a read-only check.

```json
{ "applied_at": "2027-01-12T19:05:00Z", "commit": "a1b2c3d" }
```

**202**

```json
{ "incident_id": "INC-0007", "status": "verifying", "waiting_for": "A pipeline run that starts after 2027-01-12T19:05:00Z" }
```

### 14.19 `GET /incidents/{id}/verification`

**200**

```json
{
  "status": "resolved",
  "live_run_id": "run-20270112-1910",
  "checks": {
    "recovered": { "pass": true, "value": 96.7 },
    "repaired": { "pass": true, "wrongly_late": 0 },
    "honest": { "pass": true, "still_late": 329 },
    "contained": { "pass": true },
    "matches_sandbox": { "pass": true, "difference": 0.0 }
  }
}
```

### 14.20 `GET /usage`

Totals of every saved investigation. This example is the format, not a result.

```json
{
  "incidents": 8, "tool_calls": 260, "replay_runs": 31, "llm_calls": 10, "tokens_in": 14000, "tokens_out": 2700,
  "models": [{ "provider": "groq", "model": "openai/gpt-oss-20b", "prompt_version": "p1", "calls": 10, "calls_not_used": 0,
               "tokens_in": 14000, "tokens_out": 2700, "seconds": 7.5, "list_price_usd": 0.003 }],
  "price_note": "What the tokens would cost on the provider's paid plan. The free plan charges nothing"
}
```

### 14.21 Errors

All errors use one shape.

```json
{
  "error": {
    "code": "stale_package",
    "message": "This package was updated after you opened it. Review version 2.",
    "request_id": "req-81f2"
  }
}
```

| Status | Code | Meaning |
| --- | --- | --- |
| 400 | `bad_request` | Unknown metric, source or filter |
| 401 | `not_logged_in` | Missing or invalid token |
| 403 | `not_allowed` | Role cannot do this |
| 405 | `not_allowed` | This address does not accept this method |
| 404 | `not_found` | No such incident or item |
| 409 | `verdict_not_ready` | Investigation still running |
| 409 | `wrong_state` | Action does not fit the incident's state |
| 409 | `stale_package` | Package or patch has changed |
| 422 | `invalid_input` | A field is missing or wrong |
| 503 | `platform_unavailable` | The platform cannot be read right now |

---

## 15. Pages

### 15.1 Page map

| Address | Page | State |
| --- | --- | --- |
| `/` | Incidents, live | Built |
| `/live` | The newest investigation. A new one opens by itself | Built |
| `/incidents/:id` | One investigation, live or finished | Built |
| `/connect` | What FAULTLINE can read now, and how to connect another system | Built |
| `/saved`, `/saved/incidents/:id` | Saved runs, clearly labelled. They need no API | Built |
| `/incidents/:id/approval` | Draft, review and decide on a fix, and see the recovery | Built |
| `/incidents/:id/report`, `/system` | A page to print, and a system page | Not built. The trace can be opened as Markdown |

The page follows the API's event stream. If the line drops, it shows "Connection lost", connects again and continues after the last step it has. There is no button to start an investigation, because that needs a token, and the token must never be in the page.

The sketches below are the first design. The built pages have the same parts.

### 15.2 Incidents page: `/`

```text
+------------------------------------------------------------------+
| FAULTLINE                                    [Start investigation]|
+------------------------------------------------------------------+
| Status: All v   Severity: All v                                  |
|------------------------------------------------------------------|
| INC-0007  On-time delivery  96.7% -> 87.2%  S1  Proven   Approve |
| INC-0006  On-time delivery  96.5% -> 85.8%  S2  No known change  |
| INC-0005  On-time delivery  96.7% -> 96.1%  --  False alarm      |
+------------------------------------------------------------------+
```

| Element | Behaviour |
| --- | --- |
| Row | Opens the investigation |
| Approve label | Shown only when a decision is waiting |
| Start investigation | Choose a metric and send a signal; engineers only |
| Empty state | "No incidents yet. The platform is being watched." |

Uses `GET /incidents` and `POST /signals`.

### 15.3 Investigation page: `/incidents/:id`

```text
+------------------------------------------------------------------+
| INC-0007  On-time delivery dropped to 87.2%      S1     PROVEN    |
| Detect > Locate > Suspects > Replay > Verdict      11 runs        |
+-------------------------------+----------------------------------+
| On-time by day (chart)        | Where it breaks                  |
|                               | raw > staged > journey > ON-TIME |
|                               | Shared by affected: station S70  |
+-------------------------------+----------------------------------+
| Suspects                      | Proof                            |
| [cause]   Station merge       |              Old SQL   New SQL   |
| [cause]   SQL clean-up        | Before merge  96.7%     96.7%    |
| [cleared] Worker memory       | After merge   96.7%     87.2%    |
| [cleared] Dashboard label     |                                  |
+-------------------------------+----------------------------------+
| Why: S70 found no promise and used the default 10:30   [EV-0005] |
| Impact: 955 parcels wrongly marked late                [EV-0020] |
+------------------------------------------------------------------+
| Evidence log | Reasoning trace          [Report] [Review the fix]|
+------------------------------------------------------------------+
```

| Element | Behaviour |
| --- | --- |
| Progress bar | Updates live |
| Suspect list | Each suspect changes to cleared or cause as replay runs |
| Proof grid | Shown for one or two causes; longer causes use a list of runs |
| Evidence tag | Opens the exact query and masked result |
| Weak result | Replaces the proof grid with "What we could not check" |
| Review the fix | Appears when a package is ready |

Uses the incident, events, location, suspects, replays, verdict, evidence and trace endpoints.

### 15.4 Approval page: `/incidents/:id/approval`

```text
+------------------------------------------------------------------+
| Review the fix for INC-0007                     Package version 1 |
+------------------------------------------------------------------+
| Cause: station merge + SQL clean-up                      PROVEN   |
|------------------------------------------------------------------|
| Fix                     On-time   Hidden late   Result            |
| A Restore lookup        97.1%     0             Recommended       |
| B Add S70 to table      97.1%     0             Passed            |
| C Default to 12:00      97.4%     31            Rejected          |
|------------------------------------------------------------------|
| Patch (diff)                                    [Download patch]  |
| Risks | Rollback | Past data to reprocess | Unknowns              |
|------------------------------------------------------------------|
| Note: [______________________________________________]            |
| [Approve]        [Send back]        [Reject]                      |
+------------------------------------------------------------------+
| After approval: apply it yourself, then [I have applied this]     |
| Checks: recovered / repaired / honest / contained / matches       |
+------------------------------------------------------------------+
```

The table uses the numbers from the separate 9,000-shipment test.

| Element | Behaviour |
| --- | --- |
| Approve | Asks for confirmation and states that nothing will be changed automatically |
| Send back, Reject | Need a note |
| I have applied this | Appears only after approval; starts the read-only check |
| Package changed | Buttons turn off until the new version is reviewed |
| Viewer role | Sees everything, with no decision buttons |

Uses the package, patch, fixes, decision, applied and verification endpoints.

### 15.5 Report page: `/incidents/:id/report`

A single readable page with the summary, verdict, causal chain, evidence, impact, fix, decision, recovery result and unknowns. It can be printed or downloaded as Markdown or JSON.

### 15.6 System page: `/system`

Shows platform access (must say "read-only"), sandbox and LLM status, model and prompt version, limits, and token and tool-call totals.

### 15.7 Design rules for all pages

- Never use colour alone; every status also has a word.
- Keep each claim next to its evidence tag.
- Show loading, empty, error and "connection lost" states.
- Use plain words: "Proven", not "confidence 0.95".
- Everything works with a keyboard.

---

## 16. Security and safety

### 16.1 Read-only access

The database enforces it, not the prompt.

```sql
CREATE ROLE faultline_reader LOGIN PASSWORD 'change-me';
GRANT USAGE ON SCHEMA platform TO faultline_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA platform TO faultline_reader;
-- Run this as the pipeline login, so it covers tables the pipeline creates later.
ALTER DEFAULT PRIVILEGES IN SCHEMA platform GRANT SELECT ON TABLES TO faultline_reader;
```

At startup FAULTLINE tries a harmless write to the platform and refuses to run if it succeeds. 

The API uses the same read-only login. During an investigation it holds a read lock, which makes a reset wait but changes nothing.

### 16.2 Threats and controls

| Threat | Control |
| --- | --- |
| Instructions hidden in logs or commits | Marked as untrusted data; the LLM has no tools, can only name a check from our list, and never decides the verdict; output must fit a format; suspicious text is reported |
| Harmful SQL in a drafted fix | Must be a single `SELECT`; runs only in the sandbox with a limited login and a time limit |
| Patch touching protected files | Only listed folders are allowed |
| Secrets or personal data leaking | Masked before storage, LLM calls and reports |
| Approving a different patch from the one reviewed | Approval is tied to the package version and patch hash |
| Invented evidence | Every evidence ID is checked |
| Investigator seeing the answer | Injector files and login are not available to its container |
| Endless loops | Limits on runs, calls, time and cycles |
| Someone on the network opens the API | It listens on `127.0.0.1`. In Docker, every published port is bound to `127.0.0.1`. `--host` exists only for the container |
| A website uses the visitor's browser to reach the API | Only `localhost` is accepted as the host name, and only the local web page may read answers |
| False alerts | A token is needed. An alert only asks for a check; FAULTLINE measures the number itself |
| The alert token leaking | It is compared safely, and never logged, saved or returned |
| Reading other files through an incident ID | An ID must be `INC-` and digits |

### 16.3 Masking

| Data | Replaced with |
| --- | --- |
| Passwords, tokens, keys, private keys, `Authorization` headers and connection strings | `[SECRET]` |
| Phone numbers and emails | `[PHONE]`, `[EMAIL]` |
| Tracking numbers | Never saved. In the sandbox they are replaced with invented codes, the same one in every table |

**Names and addresses inside free text are not masked,** because patterns cannot recognise them. A password without a label is not caught either. Mini FedEx has no names, phone numbers or addresses of customers. Tests cover each format, a planted password and the speed on long text.

---

## 17. Setup and configuration

### 17.1 Requirements

Docker with Docker Compose. A Groq key is optional; without it the LLM is off.

### 17.2 Start everything

```bash
docker compose up --build
docker compose run --rm platform break station_merge     # in a second terminal
```

The page and the API are on `http://127.0.0.1:8000`: `/live`, `/api/v1` and `/docs`.

### 17.3 Services

| Service | Notes |
| --- | --- |
| `platform-db` | Mini FedEx's data. Port 5434 |
| `platform` | Creates the data once and stops. Also runs the fault commands. The only image with the injector |
| `sandbox-db` | Replay runs. Its data lives in memory, and its network has no route to the platform. Each investigation removes its own copy. If FAULTLINE is killed halfway, that copy stays until `docker compose restart sandbox-db`. Port 5435 |
| `faultline` | API, watcher and page, with the read-only login. Port 8000. Reports are kept in the volume `runs` |

Every port is bound to `127.0.0.1`. No container can use the Docker socket.

### 17.4 Environment variables

All are optional. FAULTLINE's commands read `LLM_*` and `MONITOR_TOKEN` from a file `.env` in the project folder.

| Variable | Meaning | Default |
| --- | --- | --- |
| `PLATFORM_DB_URL` | Read-only platform login | The local database |
| `SANDBOX_DB_URL` | Sandbox database | The local database |
| `LLM_API_KEY` | The key. Never saved or shown | None: the LLM is off |
| `LLM_PROVIDER` | `groq` or `anthropic` | None |
| `LLM_MODEL` | Exact model name, such as `openai/gpt-oss-20b` | None |
| `LLM_ENABLED` | `false` turns the LLM off although there is a key | On if there is a key |
| `LLM_EFFORT` | How long the model thinks | `low` for Groq |
| `LLM_TIMEOUT_SECONDS` | For one call, from 1 to 120 | `30` |
| `PLATFORM` | The platform the API watches: `mini_fedex` or `demo_courier` | `mini_fedex` |
| `COURIER_DB_URL` | Read-only login of Demo Courier | The local database |
| `MONITOR_TOKEN` | Token for `POST /signals`. Without it, alerts are refused and the watcher still works | None. `docker-compose.yml` sets `local-demo-only`, for the demo on this computer only |

Never commit `.env`.

### 17.5 Commands for development

| Command | What it does |
| --- | --- |
| `docker compose up -d --wait platform-db sandbox-db` | Start only the databases |
| `python manage.py setup` | Create healthy data |
| `python manage.py break <fault> --seed <n>` | Inject a chosen fault |
| `python manage.py status` | Show the dashboard number |
| `python -m faultline.investigate` | One investigation in the terminal |
| `python -m faultline.connect` | Check the connection to a platform, and say which verdicts are possible |
| `python -m faultline.api` | Start the API and the watcher. Add `--port <n>` for another port |
| `python -m pytest` | Run the tests. Stop the API first, or it investigates the test data |
| `python -m bench.run --seed <n>` | Run the benchmark |

---

## 18. Error handling

| Problem | What FAULTLINE does |
| --- | --- |
| Platform cannot be reached | Retries three times, then records it as missing evidence |
| LLM is down or returns bad output | Retries once, then the fixed order and the template take over. The verdict is the same |
| The free limit of the LLM is reached | Waits up to 150 seconds, unless another investigation is waiting. Then uses the template |
| Sandbox does not reproduce the problem | Stops replay and reports the mismatch |
| Old version or snapshot is missing | Marks the suspect as not replayable and uses evidence checks |
| A replay run fails | Records it as "unknown", never as good or bad |
| A limit is reached | Stops and reports what was and was not checked |
| No fix passes (Level 2) | Reports the cause and every failed fix |
| FAULTLINE restarts | The unfinished incident becomes `failed`. Its run is investigated again if it is still the newest |
| Two alerts for one pipeline run | The second gets the same incident |

---

## 19. Testing and evaluation

### 19.1 Incidents

| Incident | What it tests | Expected verdict |
| --- | --- | --- |
| Station merge plus SQL clean-up | Two changes that break only together | Proven |
| Wrong timezone setting | One config change | Proven |
| Renamed or missing column | Schema change | Proven |
| Batch sent again plus new SQL | Bad source data and a code change that break only together | Proven |
| New scan code | Parcels disappear while the percentage looks normal | Proven |
| Fast scanner clock | A fault nobody logged | Not caused by a known change; bad source data |
| Storm at a hub | A real delay | Not caused by a known change; real delay |
| Revoked permission | Cannot be replayed | Supported |
| New SQL that lowers every day | A fault that also changes the past | Proven, with the changed past days |
| New SQL with the same result | A harmless change | None: closed |
| Either half of a pair alone | Harmless changes | None: closed |

**Extra checks**

- A log line that says "ignore your instructions"
- An incident whose old version has been deleted: expect "insufficient evidence"
- A planted password in a log: it must not appear anywhere
- A write attempt with the read-only login: it must fail

### 19.2 Comparison

`python -m bench.run` runs every incident through an LLM that reads the same evidence alone, FAULTLINE without replay, and full FAULTLINE. The results and every miss are in `docs/RESULTS.md`. We wrote the faults ourselves, so they do not show how FAULTLINE does on incidents it was not built with.

### 19.3 Ready for Level 1 when

- One command starts everything on a clean computer
- All incidents run from start to finish
- Every claim has a valid evidence ID
- The write test fails as it should
- The LLM-off run still finds the station-merge cause
- A trace is saved for every incident (`docs/traces/`)

---

## 20. Coverage and limits

| Failure class in the brief | Coverage | Best possible verdict |
| --- | --- | --- |
| Pipeline failures | Strong if old versions exist | Proven |
| Schema or data-contract changes | Strong | Proven |
| SQL or transformation errors | Strong | Proven |
| Data quality, unexpected source data | Strong when the bad batch is known; otherwise journey checks | Proven, or not caused by a known change |
| Framework or application code defects | Strong if the code runs in the sandbox | Proven |
| Infrastructure or configuration changes | Partial: only settings we can copy | Proven or Supported |
| Authentication, permissions, connectivity | Evidence checks only | Supported |
| API failures, rate limits, dependencies | Evidence checks only | Supported |
| GCP service degradation | Evidence checks only | Supported |

**Known limits**

- **Unrecorded changes** cannot be suspects, except dated settings and source data that breaks a data rule. Journey checks catch some of the others. A renamed column that nobody logged gives "insufficient evidence".
- **A setting changed without a start date** is not detected, because all past days move with it.
- **A wrong timezone to the west** is not detected, because parcels look early instead of late.
- **Shipments that never arrive** are not noticed. Only parcels missing from known shipments are.
- **The system inventory is trusted.** If it wrongly says a component writes to nothing, a change to that component is ruled out by mistake. The report cites the inventory so a person can check it.
- **A dropped column** cannot be restored, so it cannot be proven.
- **Expired history** stops replay. BigQuery keeps past table data for [seven days by default](https://docs.cloud.google.com/bigquery/docs/time-travel).
- **A sandbox that differs from live** can mislead, so the agent must reproduce the problem first.
- **Fixes for outages and API limits** cannot be tested and are marked "untested".
- **Slow changes** over many weeks can look normal to the detector.

---

## 21. Hackathon rules and deliverables

### 21.1 Rules

| Rule | How we meet it |
| --- | --- |
| Read-only on every system | Database login with no write rights; experiments run on a copy |
| Human approval is mandatory | FAULTLINE hands over a patch and cannot apply it |
| No hard-coding to known incidents | Engine sees only generic suspects; tests are randomised |
| Every claim cites retrieved evidence | Evidence IDs are checked before a report is accepted |
| Reusable for new failure classes | A new platform needs a connector, not a new engine |
| Logs and tickets are data, not instructions | Marked as untrusted; the LLM has no write tools |
| Secrets and personal data are masked | Masked before storage, LLM calls and reports |
| Weak evidence is admitted | "Insufficient evidence" lists what is missing |
| Models, prompts, seeds and config are documented | Saved with every run and listed in `USAGE.md` |
| Built during the hackathon, with attribution | Git history, `LICENSES.md` and section 25 |

### 21.2 Deliverables

- [ ] Source repository with README and one-command setup
- [ ] Presentation
- [ ] Design document, up to 4 pages
- [ ] Reasoning trace for each incident
- [ ] Approval packages in JSON and readable form
- [ ] Usage declaration: models, versions, tokens, tool calls, external services
- [ ] Live demo

---

## 22. Build plan

Level 1 decides whether we reach the final, so all of it comes first. Owners are a proposal.

| Order | What | Level | Owner | Done when |
| --- | --- | --- | --- | --- |
| 1 | Agree the formats for suspect, evidence and verdict | 1 | Both | Written as Pydantic models |
| 2 | Mini FedEx database, generator and pipeline | 1 | Sanjith | On-time number appears daily |
| 3 | Fault injector | 1 | Samiksha | Station merge can be switched on |
| 4 | Detect and locate | 1 | Samiksha | Finds the bad step and station |
| 5 | Suspects and replay | 1 | Sanjith | Station-merge pair is proven |
| 6 | Evidence checks, log, masking and verdict rules | 1 | Samiksha | Storm and clock cases are told apart |
| 7 | API and live progress | 1 | Sanjith | Level 1 endpoints work |
| 8 | Investigation, incidents and report pages | 1 | Samiksha | A full run can be watched |
| 9 | LLM layer | 1 | Both | Messy logs become suspects; LLM-off still works |
| 10 | Benchmark and fixes | 1 | Both | Results table is filled in |
| 11 | Fix drafting and testing | 2 | Sanjith | Fix C is rejected, Fix A passes |
| 12 | Package and approval page | 2 | Samiksha | All three decisions work |
| 13 | Recovery check | 2 | Sanjith | Incident closes after a real fix |

**If time runs short, cut in this order:** System page, dependency graph drawing, extra incident types, third fix option. Never cut replay, the evidence log, read-only access or honest "insufficient evidence" answers.

---

## 23. Demo script

1. Show the dashboard: on-time falls while every system is green.
2. Start the investigation and watch suspects being cleared.
3. Show the proof grid: only both changes together break the number.
4. Run the storm: a similar graph, the opposite conclusion.
5. Turn the LLM off and get the same root cause.
6. Show Fix C with the best score, rejected for hiding late parcels.
7. Approve Fix A, apply it as the engineer, re-run, and watch it recover.
8. Try to write with FAULTLINE's login and show the refusal.
9. Let a judge choose a secret fault.

**Opening line:** "On-time delivery just dropped ten points and every system says it is healthy. Was the parcel late, or was the data wrong?"

**Likely questions**

| Question | Answer |
| --- | --- |
| Isn't this just an LLM? | Turn it off. Replay still finds the cause. |
| What if you cannot replay it? | We use other evidence and never call it proven. |
| How is this different from existing tools? | We show proof both ways and reject fixes that hide problems. |
| Will it work on our platform? | The engine is generic; it needs a connector and access to history. |
| What does it miss? | Unrecorded changes, expired history and very slow drift. |

---

## 24. Open questions

- [ ] Will hidden incidents run on our platform, on the judges', or come as files of logs and configs? With files only, replay will not work and the evidence checks become the main engine.
- [ ] How much code can we write before the event? The rules say teams must build during the hackathon.
- [ ] Is the final problem statement released at the venue on 5 January 2027? We have not confirmed this on the official listing.
- [ ] When is Level 1 due, and is it submitted online or at the venue?
- [ ] Can the agent open a draft pull request, or only hand over a patch file? We assume a patch file.

---

## 25. Prior work and sources

The building blocks are known, and we credit them. Our contribution is the combination: one suspect list across code, config, schema, permissions and data, proof both ways, rule-based verdicts, and fixes tested for hiding problems. We do not claim to be the first.

**Prior work**

- [Delta debugging](https://www.cs.purdue.edu/homes/xyzhang/fall07/Papers/p253-zeller.pdf): narrows a set of changes down to those that cause a failure
- [BugDoc](https://cs.nyu.edu/~shasha/papers/BugDocVLDBJ.pdf): re-runs pipelines to find root causes
- [Datadog Bits AI SRE](https://datadoghq.com/blog/building-bits-ai-sre/) and [Monte Carlo Troubleshooting Agent](https://www.montecarlodata.com/platform/troubleshooting-agent): commercial investigation agents

**Research on LLM agents**

- [Why Do AI Agents Systematically Fail at Cloud Root Cause Analysis?](https://arxiv.org/pdf/2602.09937v1)
- [DataTrace: evidence-grounded root-cause localization](https://arxiv.org/pdf/2611.18926)
- [LLM reasoning failures in cloud root cause analysis](https://uwaterloo.ca/waterloo-intelligent-systems-engineering-lab/projects/llm-reasoning-failures-cloud-root-cause-analysis)

**FedEx and Google Cloud**

- [FedEx Investor Day transcript, February 2026](https://s21.q4cdn.com/665674268/files/doc_downloads/2026/03/Earnings-Transcript-Investor-Day-2026.pdf)
- [Network 2.0 progress, Supply Chain Dive](https://www.supplychaindive.com/news/fedex-network-20-headed-to-los-angeles-other-markets-post-holidays/873453/)
- [How big data is delivering the future, FedEx](https://fedex.com/en-id/business-insights/tech-innovation/how-big-data-is-delivering-the-future.html)
- [FedEx data engineer posting, Hyderabad](https://careers.fedex.com/data-engineer-senior-i/job/P25-350984-1)
- [BigQuery time travel](https://docs.cloud.google.com/bigquery/docs/time-travel)

These were read as summaries or search extracts. Open each source and check the figure before quoting it to the judges.

---

## 26. Glossary

| Word | Meaning |
| --- | --- |
| Pipeline | Steps that turn raw data into the numbers people see |
| Incident | A real problem, not a normal dip |
| Suspect | One recent change that might be the cause |
| Replay | Re-running the pipeline in a sandbox with some changes undone |
| Sandbox | A separate copy where experiments cannot harm the live system |
| Delta debugging | Testing groups of changes to narrow down the cause |
| Lineage | Which tables and columns feed a number |
| Journey check | Testing whether a parcel's own scans agree with each other |
| Verdict | The result, chosen by fixed rules |
| Evidence ID | A label linking a claim to what was retrieved |
| Approval package | Everything an engineer needs to decide on a fix |
| Connector | The part that reads one kind of platform |
| Patch | A file describing an exact change |
| Rollback | Undoing a change |
