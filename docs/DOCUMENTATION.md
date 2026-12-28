# FAULTLINE: complete project documentation

**An AI incident investigator that proves the root cause instead of guessing it.**

| | |
| --- | --- |
| Team | CodeX (Samiksha and Sanjith) |
| Event | IITM FedEx SMART Center Hackathon: Self-Healing Platform |
| Last updated | 28 December 2026 |

> The LLM suggests, our code proves, and a human decides.

This file describes what the code does today. [Section 22](#22-not-built) lists what is not built. Measured results are in [RESULTS.md](RESULTS.md).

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
13. [Storage](#13-storage)
14. [API documentation](#14-api-documentation)
15. [Pages](#15-pages)
16. [Security and safety](#16-security-and-safety)
17. [Setup and configuration](#17-setup-and-configuration)
18. [Error handling](#18-error-handling)
19. [Testing and evaluation](#19-testing-and-evaluation)
20. [Coverage and limits](#20-coverage-and-limits)
21. [Hackathon rules and deliverables](#21-hackathon-rules-and-deliverables)
22. [Not built](#22-not-built)
23. [Demo](#23-demo)
24. [Prior work and sources](#24-prior-work-and-sources)
25. [Glossary](#25-glossary)

---

## 1. Overview

FAULTLINE is a read-only AI agent for data platforms. When a number suddenly looks wrong, it:

1. decides whether the problem is real
2. finds where the data goes wrong
3. lists everything that changed
4. undoes those changes in a sandbox and re-runs the pipeline until it finds the cause
5. drafts and tests fixes, when a person asks for them
6. hands an engineer a package to approve
7. checks that the applied fix worked

An engineer who knows more can send an incident back with a note, and FAULTLINE investigates it again.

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

**Level 1: detect and diagnose**

- Decide whether a signal is an incident or a false alarm
- Set the severity
- Find the first wrong step and what the affected records share
- List suspects, replay them and check other evidence
- Give a verdict with a causal chain and evidence
- Count what happened to the affected records
- Save a reasoning trace

**Level 2: recommend and approve**

- Draft and test fixes for a proven cause
- Build the approval package in JSON and readable form
- Approve, reject or send back
- Check recovery after a human applies the fix

**Outside the project:** automatic changes to any live system, a chatbot, route optimisation and delivery prediction.

---

## 4. Complete workflow

### 4.1 Flowchart

```mermaid
flowchart TD
    A["A pipeline run ends,<br/>or an alert arrives"] --> B{"1. Detect:<br/>is it abnormal?"}
    B -- No --> B1["Close as a false alarm"]
    B -- Yes --> C["2. Locate:<br/>which step, which records"]
    C --> D["3. List suspects:<br/>everything that changed"]
    D --> E{"4. Can the suspects<br/>be replayed?"}
    E -- Yes --> F["Replay in the sandbox"]
    E -- No --> G["Evidence checks"]
    F -- "Cause confirmed" --> H["5. Verdict by fixed rules"]
    F -- "Not confirmed" --> G
    G -- "Still open" --> N["Up to 3 further checks"]
    G -- "Settled" --> H
    N --> H
    H --> I["6. Impact and report"]
    I --> J{"Proven, and a<br/>person asks for a fix?"}
    J -- No --> J1["The report stays"]
    J -- Yes --> K["7. Draft fixes and run<br/>five tests on each"]
    K --> L["8. Approval package"]
    L --> M{"9. A person decides"}
    M -- Reject --> M1["The reason is saved"]
    M -- "Send back with a note" --> D
    J1 -- "Send back with a note" --> D
    M -- Approve --> O["10. A person applies the patch<br/>and the pipeline runs"]
    O --> P{"11. Verify, read-only:<br/>is it right again?"}
    P -- Yes --> Q["Resolved"]
    P -- No --> R["Not recovered:<br/>take the patch back"]
```

### 4.2 Steps in detail

| Step | Input | What happens | Output | Done by |
| --- | --- | --- | --- | --- |
| 1. Detect | Metric history | Compare with the same weekday in recent weeks | Incident or false alarm | Our code |
| 2. Locate | Pipeline tables | Compare each step with past days | First bad step, affected records, severity | Our code |
| 3. List suspects | Change log, SQL versions, settings history, source data | Turn each change into one suspect; drop those that cannot reach the number | Suspect list | Our code |
| 4. Replay or check | Suspects, copies of the inputs | Re-run with changes undone, or check other evidence | Replay runs, evidence | Our code |
| 5. Verdict | All evidence | Apply fixed rules | Verdict and causal chain | Our code |
| 6. Impact and report | Replay runs, verdict | Count records, then explain the verdict in plain words | Counts, summary, and next steps when a job was stopped from outside | Our code. The LLM can write the summary |
| 7. Fixes | Proven cause | Draft fixes and run five tests on each in the sandbox | Pass or reject, with reasons | Our code. The LLM can add drafts |
| 8. Package | Everything above | Put together proof, patch, risks and rollback | JSON and Markdown | Our code |
| 9. Decide | Package | Approve, reject or send back | Decision, name and note | **Human** |
| 10. Apply | Approved patch | Apply it and re-run the pipeline | Changed platform | **Human** |
| 11. Verify | A new pipeline run | Compare the live result with the sandbox | Resolved or not recovered | Our code, read-only |

While a case is open, the LLM can also read the team's notes and choose the next check (section 12). It never decides the verdict.

### 4.3 Sequence

```mermaid
sequenceDiagram
    participant P as Platform
    participant F as FAULTLINE
    participant S as Sandbox
    participant L as LLM
    participant E as Engineer
    F->>P: Has a pipeline run ended? (every 3 seconds, read-only)
    F->>P: Read metrics, history and changes (read-only)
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
    Note over F,E: Level 2, when the engineer asks for it
    F->>L: The SQL of the broken step and the proven cause
    L-->>F: Up to two drafts
    F->>S: Test every draft, also those of the fixed rules
    S-->>F: Pass or fail
    F->>E: Approval package
    E-->>F: Approve, with a name
    E->>P: Apply the patch and re-run
    F->>P: Read the new results (read-only)
    F->>E: Resolved, or not recovered
```

### 4.4 States

An investigation and its fix each have their own state.

```mermaid
stateDiagram-v2
    [*] --> detecting
    detecting --> closed_false_alarm: normal
    detecting --> investigating: abnormal
    investigating --> verdict_ready
    detecting --> failed: error
    investigating --> failed: error
    verdict_ready --> detecting: sent back with a note
```

An incident that waits in the queue is `detecting`, with the step `queued`. While the platform cannot be read, the step is `waiting_for_platform`. `closed_report_only` is given only to old reports that were saved without a trace and have no verdict.

```mermaid
stateDiagram-v2
    [*] --> awaiting_approval: a fix passed
    [*] --> no_fix: none passed
    awaiting_approval --> approved
    awaiting_approval --> rejected
    awaiting_approval --> sent_back
    no_fix --> sent_back
    approved --> verifying: a person says it was applied
    approved --> resolved: a new run used the patch
    approved --> not_recovered
    verifying --> resolved
    verifying --> not_recovered
```

From `no_fix`, `sent_back` and `not_recovered` a person can draft again. That makes the next version of the package.

### 4.5 Sending an incident back

An engineer may know something that FAULTLINE did not test, such as a change from two months ago. The code is `faultline/again.py`. There are three ways to send an incident back:

- the decision **Send back** on the approval page
- **Send it back with a note** on the investigation page, when there is no fix waiting
- `faultline again INC-0007 --note "The lookup in fct_on_time was removed about six weeks ago" --name "Asha"`

What happens:

1. Our code looks for the changes that the note points to in the platform's own records, up to 90 days back. It matches a change ID, the exact name of what was changed, or a name together with another shared word. No AI is needed.
2. The whole investigation runs again under the same incident ID. The changes from the note are tested like all others, however old they are.
3. The same fixed rules decide.

**A note chooses what is tested. It is never evidence.** The report shows the note, the name, each change it pointed to with what the test showed, and the results before and now.

| Rule | Detail |
| --- | --- |
| Limit | 3 rounds for one incident |
| The note must lead somewhere | A note that points to no recorded change, or to more than 5, is refused and uses no round |
| Same pipeline run | If the pipeline has run again since, the incident cannot be sent back. The new run has its own investigation |
| The earlier result is kept | In `runs/earlier/`. If a round fails or the API stops halfway, the earlier report counts again |
| Decision **Send back** | The decision is saved even when no new round can start. The answer says why |

The name is typed by the person and is not verified. Note and name are masked before they are saved.

---

## 5. Worked example: the station merge

The story and data are invented. We do not know FedEx's internal tables. The numbers are from the benchmark run in `bench/results-mini_fedex-seed-1.json` and from [RESULTS.md](RESULTS.md).

**What happens:** on-time delivery for 12 January 2027 is 87.7%. Healthy data gives 96.4%, and the usual number for that weekday is 96.8%. No job failed.

**What changed that day**

- Stations S07 and S08 merge and start sending a new code, `S70`.
- A SQL clean-up removes the lookup that links new station codes to old ones.
- Six unrelated changes also go live.

**Why it breaks:** `S70` no longer matches its promised time of 12:00, so the pipeline uses the default of 10:30. A parcel delivered at 11:15 is marked late although it was on time.

**What replay shows**

| On-time rate | Old SQL | New SQL |
| --- | --- | --- |
| Before the merge | 96.4% | 96.4% |
| After the merge | 96.4% | **87.7%** |

The verdict is PROVEN, with both changes as the cause. Of 2,000 parcels due, 173 were wrongly marked late and 73 really were late.

**Look-alike incidents**

| What happened | On-time rate | Clue in the scans | Finding |
| --- | --- | --- | --- |
| Storm at the Memphis hub | 82.6% | 297 of 297 late parcels also left the hub late | Real delay |
| Scanner clock 90 minutes fast | 89.5% | 144 of 144 late parcels were stamped as delivered after the server received the scan | Bad source data |

We wrote the faults and the checks ourselves. So this does not predict accuracy on hidden incidents.

---

## 6. Architecture

### 6.1 System diagram

```mermaid
flowchart LR
    subgraph P["Demo Parcel Network: the platform we break"]
        GEN["Data generator"] --> PDB[("Platform DB")]
        PDB --> JOB["Pipeline runner"]
        JOB --> PDB
        SITE["Company website"] --> PDB
    end
    INJ["Fault injector<br/>hidden from FAULTLINE"] --> P
    subgraph F["FAULTLINE: the investigator"]
        CON["Connector<br/>read-only"] --> CORE["Engine: detect, locate,<br/>suspects, replay, verdict"]
        CORE --> FIX["Fix tester and<br/>approval package"]
        CORE <--> SBX[("Sandbox DB")]
        FIX <--> SBX
        CORE <--> LLM["LLM layer,<br/>with masking"]
        FIX <--> LLM
        CORE --> FILES["runs/: reports<br/>and packages"]
        FIX --> FILES
        FILES --> API["API and watcher"]
    end
    P -- "read-only login" --> CON
    API --> WEB["Web page"]
    WEB --> ENG["Engineer"]
    ENG -- "applies the patch" --> P
```

### 6.2 Components

| Component | Job | Can write to |
| --- | --- | --- |
| Data generator | Creates synthetic parcels and scans | Platform DB |
| Pipeline runner | Runs the versioned SQL models | Platform DB |
| Company website | Books and tracks parcels, runs the pipeline, deploys a patch, and causes problems with buttons | Platform DB |
| Fault injector | Breaks the platform and stores the true answer privately | Platform DB, `injector/answers/` |
| Connector | Reads data, history and changes from one platform | Nothing |
| Engine | Detects, locates, lists suspects, replays and gives the verdict | Sandbox DB, `runs/` |
| Sandbox DB | Holds copies of the inputs, with record IDs replaced, and all replay runs | Itself |
| Masking | Removes secrets and personal data | Nothing |
| LLM layer | Reads notes, chooses a check, drafts SQL and writes the summary | Nothing |
| Fix tester | Runs the five tests on each draft and builds the package | Sandbox DB, `runs/packages/` |
| API and watcher | Starts investigations, serves the page and records decisions | `runs/` |
| Web page | Shows investigations and collects the human decision | Through the API only |

### 6.3 Design rules

1. **Two separate systems.** FAULTLINE and the platform share no code, database or write access.
2. **The engine is generic.** Words such as "station" and "parcel" appear only in connectors and demo data.
3. **A new platform means a new connector,** not a new engine.
4. **The only route back to the platform is a person.**

### 6.4 Connector interface

Every connector provides the same functions. The exact list, with what each one must return, is in `faultline/connectors/base.py`.

**The short way:** a company says only what it has (its number, its records, its steps, runs and changes, and what may be copied), and `faultline/connectors/company.py` answers every function from that. A kind of change that is not in our list counts as able to alter anything, so it is never dropped wrongly. The full way stays for special cases, and a short connector can replace single functions. `docs/INSIDE.md` shows how the parts fit together.

| Part | Used for |
| --- | --- |
| `name`, `title`, `main_metric`, `metrics`, `record_words`, `priority_limit` | The platform's names and words, and the limit for severity (section 10.1) |
| `metric_history`, `watched_metrics` | Detect (10.1) |
| `metric_step`, `lineage`, `step_checks`, `affected_groups`, `priority_bad`, `first_bad_at` | Locate (10.2) and severity |
| `changes`, `components`, `undo` | Suspects (10.3) |
| `code_that_ran`, `uses_current_time`, `metric_sql`, `record_results_sql`, `copy_table` | Replay (10.4) |
| `job_runs`, `domain_checks` | Evidence checks (10.5) |
| `records_due` | Impact (10.9) |
| `last_run`, `newest_run`, `holding` | The watcher and the queue (14.1) |
| `run_every`, `run_grace`, `time_now` | The warning about a missing run (14.1) |

These are optional. An engine that does not find one says that the check was not possible, or leaves the part out:

| Part | Used for |
| --- | --- |
| `published_history` | Each day's number as first published and as it is now (10.1) |
| `history_tables` | Append-only tables. Writing to them makes no change suspicious |
| `notes` | The team's notes, for the LLM layer (section 12) |
| `release` | Ends the snapshot and its locks before the LLM is asked, so the pipeline can run |
| `kept_versions` | The connection check |
| `setting_now`, and a `SettingFix` in `undo` | Fixes of settings (section 11.4) |

Most functions that read the platform return a `Fact`: the source, the exact request and the result. So the evidence log saves precisely what was asked. A `Check` is one number per day for one step, with the smallest change that matters. A check marked as a note, such as a new station code, never makes a step bad. A `DomainCheck` is a yes-or-no question about the bad records, with what a "yes" means.

`metric_history` gives an empty value for a day that is due but has no number. `job_runs` keeps only the error from each job log, not the whole log. `lineage` can include old versions of the SQL, because an old version may need a table that the new one no longer uses. If a query cannot run, for example because a column was renamed, the answer is an empty "not available" fact and the investigation continues. `copy_table` refuses to copy a table when it cannot tell which column holds the record IDs.

A company keeps its connector in its own code. `FAULTLINE_CONNECTOR=module:Class` loads it (`faultline/load.py`), and there is no default. If it is missing or a function is not there, the message names exactly what is wrong. `faultline new-connector` writes a starter. FAULTLINE itself holds only bases without any company's tables: `postgres.py`, `dbt.py`, `duck.py`, `mongo.py` and `mysql.py`, and one for files (section 6.5). Our demo companies are in `demo_connectors/`, outside the package, and are loaded by the same setting. Section 6.6 has the company's other systems. [INTEGRATION.md](INTEGRATION.md) explains how to add a platform.

`faultline check` asks the platform and the sandbox real questions. It prints what is ready, missing or not possible, and the best verdict that is possible. It also runs the pipeline's current SQL once in the sandbox, and says that PROVEN is possible only if every watched number is the same as on the platform. On the platform it only reads.

A company can have several schemas, and its SQL may name them. `faultline/names.py` holds the rule: a table has its plain name, or `schema.table` if two schemas have that name. The sandbox makes one schema for each of the company's. Only the SQL that is sent there gets other schema names; what is saved, shown, compared or put into a patch is the company's own text.

### 6.5 Incidents given as files

Sometimes there is no system to connect to, only a folder or a ZIP with exports and logs. `faultline open-files <folder or ZIP>` reads it with a connector for files, `faultline/connectors/files.py`. The engine and the verdict rules are the same.

1. Our code reads the files into memory. Unsafe paths and files that are too large are refused. Nothing is extracted or run at this point.
2. A plan says what each file is. For the standard layout (`metric.csv`, `runs.csv`, `changes.csv`, `records.csv`, `steps.csv`, `settings.csv`, `notes.csv`, `sql/<step>/<version>.sql`, `tables/<table>.csv`, `logs/`, `incident.json`) our rules write the plan and the investigation starts.
3. For other names, rules and the AI suggest a plan, and nothing is investigated yet. A person checks the plan and starts again with `--plan` and `--name`. The name is not verified.
4. A change that is described only in a log counts only if our code finds the exact line with its own time.

Replay needs the SQL of the steps, copies of the input tables, and `records` in `incident.json`, which says where the result of each record is. Without them there is no replay, so the verdict is never `PROVEN`. The report then lists what the files leave open and which file would settle it. Every fact names the file and the lines that it was read from.

The page `/files` does the same: choose a ZIP or an example, check the suggestion, and start. A ZIP that is sent to the API stays in memory and is not saved. Such an incident cannot be sent back with a note, and gets no drafted fixes. `python -m mini_fedex.export_files my_incident.zip` lets the demo company hand over its own incident in this form.

### 6.6 The company's other systems

One investigation can read several systems. `faultline/connectors/others.py` opens each one that has an address: MongoDB (built on `mongo.py`), MySQL (built on `mysql.py`) and Git or GitHub (`code_history.py`). It adds their changes to the same list of suspects, and the same replay and rules decide.

- Each system gives its own `Fact`, so each piece of evidence names its own source, request and time.
- A change of another system says which source tables it fills. To undo it, the connector gives the rows that the repair joins, with record IDs replaced in the same way as in the main copy.
- A system without an address is not connected, and nothing is different. A system that does not answer is named in the report, and the others go on.
- A commit is never evidence that code ran. It is linked only if its file is exactly the SQL that the pipeline used.

`dbt.py` reads the versions, lineage and runs from dbt's own files. `duck.py` reads a DuckDB file and replays in a second one; the sandbox comes from the connector, so the engine does not know the database. `storage.py` gives the files of an S3-compatible bucket to the connector for files. [INTEGRATION.md](INTEGRATION.md#other-databases-and-systems) says what each one can and cannot do.

---

## 7. Tech stack

| Layer | Choice | Why |
| --- | --- | --- |
| Platform and sandbox databases | PostgreSQL 16, separate instances | Same engine in live and sandbox gives matching results; supports real read-only logins |
| Pipeline | Versioned SQL models run by Python | Any version is easy to replay |
| Backend | Python, FastAPI, Pydantic | One backend language; request checks and API docs are built in |
| Database access | psycopg | Direct SQL, easy to review |
| SQL reading, dependency graph, statistics | Python's standard library | The names after FROM and JOIN, a short walk upstream, and medians. No library is needed |
| Agent loop | Our own code, in fixed steps | Simple to explain, trace and test |
| LLM | `openai/gpt-oss-20b` on Groq's free plan, with a fixed answer format | Set in configuration and recorded with each call. Claude can be used instead, but we tested that only with simulated replies |
| Web page | React, Vite, TypeScript | The team already knows React |
| Charts | Recharts | The number by day |
| Live updates | Server-Sent Events | One-way progress updates; simpler than WebSockets |
| Storage | JSON files in `runs/` | One investigation runs at a time, so files are enough |
| Tests | pytest | Unit tests, and whole incidents on real databases |
| Setup | Docker Compose | One command starts everything |

`LICENSES.md` lists every library with its licence.

**Left out on purpose:** Kafka, Kubernetes, Neo4j, a vector database, multi-agent frameworks and Prometheus. None is needed to prove the idea.

---

## 8. Repository structure

```text
FaultLine/
├── README.md, USAGE.md, LICENSES.md
├── Dockerfile, docker-compose.yml   # one command starts everything
├── manage.py                   # set up, break, check and patch Mini FedEx
├── manage_demo_courier.py      # the same for the second company
├── manage_dbt.py, manage_duckdb.py     # the same pipeline as a dbt project, and in a DuckDB file
├── connectors.env              # starts the company's other systems too
├── dbt_project/                # the four steps as a real dbt project
├── mini_fedex/                 # the platform: no FAULTLINE code here
│   ├── generate.py, pipeline.py, publish.py, notes.py, settings.py
│   ├── services.py             # two services that jobs call before they start
│   ├── devices.py, bookings.py, code_repo.py, storage.py       # the other systems: MongoDB, MySQL, Git and file storage
│   ├── export_files.py         # hands over an incident as files
│   ├── apply_patch.py          # what a person does with an approved patch
│   ├── healthy.py              # the healthy start of the day, and the quick way back to it
│   ├── models/                 # stg_scans.sql ... on_time_daily.sql
│   └── db/
├── mini_fedex_site/            # the company's website, shown as Demo Parcel Network. Not part of FAULTLINE
├── injector/                   # not in FAULTLINE's container
│   ├── faults.py, connected_faults.py, demo_courier_faults.py
│   └── answers/                # true causes, used only for scoring. Not in Git
├── demo_courier/               # a second invented company, on its own database
├── demo_connectors/            # the connectors of our demo companies. Not in the installed package
├── pyproject.toml              # what `pip install` takes: only faultline/
├── faultline/
│   ├── names.py                # tables in several schemas
│   ├── cli.py, load.py         # the command `faultline`, and loading the company's connector
│   ├── new_connector.py, guess.py, templates/    # the first files for a company, with guesses from its tables
│   ├── hints.py                        # what to write for a part that is missing
│   ├── page/                   # the built web page, so a company needs no Node
│   ├── investigate.py          # one investigation from start to end
│   ├── again.py                # another round, after an engineer sent it back with a note
│   ├── assistant.py            # reads notes and writes the report with the LLM
│   ├── next_checks.py          # the rounds for an open case: the AI may choose the next check
│   ├── fixes.py                # drafts and tests fixes, and checks the recovery
│   ├── open_files.py           # opens an incident that was given as files
│   ├── connect.py              # checks a connection, and says which verdicts are possible
│   ├── formats.py, sandbox.py, env.py
│   ├── api/                    # endpoints, saved reports, queue and watcher
│   ├── connectors/             # base.py lists the functions; bases for each kind of system, without any company
│   ├── engine/                 # detect, locate, suspects, replay, checks, verdict, impact, advice, evidence, trace
│   ├── llm/                    # client, prompts, answer formats, tasks, fix_writer, file_reader, safety
│   ├── security/masking.py
│   └── db/sandbox.sql
├── incident_files/             # examples of incidents given as files
├── web/                        # the page, its tests and screenshots
├── bench/                      # the benchmark and its saved results
├── docs/                       # this file, RESULTS.md, INTEGRATION.md, DEMO_SCRIPT.md, traces/, packages/
├── video/                      # the scripts that made the demo video
├── tests/
└── runs/                       # one JSON report per incident. Not in Git
```

---

## 9. The Mini FedEx platform

`mini_fedex/` is only the folder name. On screen the company is **Demo Parcel Network**. All data is synthetic: 57 days with 2,000 parcels each. The date stands still at 12 January 2027, so every run gives the same result.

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

The full definitions are in `mini_fedex/db/init.sql` and `published.sql`, and in `pipeline.py`, `notes.py` and `services.py`.

| Table | Holds |
| --- | --- |
| `shipments` | One row per parcel: service, priority, hub, station and promise date |
| `raw_scans` | Every scan, with the scanner's clock, the server's clock and its batch |
| `stations` | Hubs and stations, with their timezone |
| `station_alias` | One old code for each new station code |
| `delivery_promise` | The promised time for each station and service |
| `settings_history` | Every value a setting has had, and from when |
| `services` | Two services that jobs call: whether each is running, and its daily limit |
| `components` | The system inventory: what each component can write to |
| `deployed_models` | Every deployed version of every SQL model |
| `change_log` | Who changed what, with a layer, a target, before, after, and from when it applies |
| `job_runs` | Each job of each run: version, status, times and log |
| `ops_notes` | Messy notes that the team wrote. Free text, so never trusted |
| `published_results`, `published_steps`, `published_groups` | What each successful run told the business. Rows can only be added |

### 9.3 Pipeline models

| Model | Does |
| --- | --- |
| `stg_scans` | Keeps the first copy of each scan |
| `int_journey` | One row per parcel, with its three scans side by side and the local delivery time |
| `fct_on_time` | Compares each delivery with its promise |
| `on_time_daily` | The dashboard number |

Each model is a single `SELECT` in `mini_fedex/models/`. The runner turns it into a table, so the same file can run in the live database or the sandbox. This is the healthy `fct_on_time.sql`:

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

**How jobs run:** each job uses `pipeline_job`, a limited account, so a revoked permission really stops it. `stg_scans` first calls `scan_gateway`, and `fct_on_time` first calls `promise_api`. The table `services` stands in for these two services, and a job stops with the kind of error a real service would give. A run is dated 23:00 UTC on its day. If a job fails, its old table stays, later jobs are marked `skipped`, the error goes into `log_text`, and nothing is published.

### 9.4 Fault injector

- It is a separate tool, and FAULTLINE never imports it.
- It stores the true answer in `injector/answers/`, which FAULTLINE's container does not have.
- `--seed` changes the change IDs, their times and which station, hub, table or service is hit.
- It writes realistic entries to `change_log`, but leaves some faults unrecorded on purpose.

`python manage.py break <fault> --seed 17` resets the data, adds the fault and runs the pipeline. `break` publishes a healthy run first, so the first numbers are on record.

| Fault | What happens | Expected verdict |
| --- | --- | --- |
| `station_merge` | A station merge and a SQL clean-up | PROVEN |
| `merge_only`, `cleanup_only` | Either half alone: harmless | None |
| `sleeping_cleanup` | A SQL clean-up from 12 days ago becomes harmful when two stations merge | PROVEN |
| `sleeping_unlogged` | The same, but the merge is not in the change log | PROVEN, for the old change |
| `forgotten_cleanup` | The clean-up is 40 days old, and FAULTLINE looks back 30 days by itself | PROVEN with the merge only. Send it back with a note to get both |
| `hub_storm` | A real delay at one hub | NOT_CAUSED_BY_KNOWN_CHANGE, real delay |
| `fast_clock` | One station's scanner clock is 90 minutes fast; not logged | NOT_CAUSED_BY_KNOWN_CHANGE, bad source data |
| `revoked_permission` | A job loses access to a table and fails | SUPPORTED |
| `wrong_timezone` | One station gets the wrong timezone from today | PROVEN |
| `renamed_column` | A source column is renamed, so a job fails | PROVEN |
| `resent_batch` | A batch is sent again with wrong times, and new SQL keeps the newest copy | PROVEN |
| `resend_only`, `newest_only` | Either half alone: harmless | None |
| `new_scan_code` | One station sends a new code instead of DELIVERED; not logged | PROVEN |
| `earlier_promise` | New SQL lowers every day, including the past | PROVEN |
| `same_sum` | New SQL that gives the same numbers: harmless | None |
| `gateway_down` | A service moves to a new server and does not answer, so a job fails | SUPPORTED |
| `gateway_down_unlogged` | The same, but nobody logged the move | INSUFFICIENT_EVIDENCE |
| `quota_cut` | The account may make fewer calls a day than it needs, so a job fails | SUPPORTED |
| `quota_cut_unlogged` | The same, but nobody logged it | INSUFFICIENT_EVIDENCE |
| `scanners_and_sql` | A scanner setting in MongoDB and new SQL, harmful only together. Needs MongoDB | PROVEN |
| `scanners_only`, `server_time_only` | Either half alone: harmless | None |
| `new_service_code` | A new service code in MySQL. Needs MySQL | PROVEN |

Bad source data has no change ID, so it is named after the data itself, such as `batch 20270112-S05`.

`python manage.py missing_run` lets 26 hours pass without a pipeline run, so the page warns (section 14.1).

### 9.5 The company's website

`python -m mini_fedex_site` (port 8010) is the company's own site and uses the company's own login. FAULTLINE does not know it. A visitor can book, scan and track parcels, see the on-time number, run the pipeline and deploy an approved patch. **Demo controls** makes the same real changes as the injector, one problem at a time, and **Surprise me** picks one and hides the answer. After each run the site compares its number with the usual one. If it is clearly lower, or a job failed, it sends FAULTLINE an alert.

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

**A connector may leave such a day out,** although its guide asks for an empty value. Then the day before looks like the newest one, and it looks fine. So `engine/newest.py` also looks at the pipeline's runs:

- How long after the start of a day did its number usually come? The answer is in the earlier reports, and if the newest run failed, also in the last run that worked. A later day that should have a number by now is the day of the incident. A weekday that usually has no number is never missed.
- If the newest run failed and the day still has a number, that number may be from an earlier run. This is an incident too, unless the number is wrong by itself. The report says what the platform still shows.
- In the very first investigation nothing is known about this company's timing. If a whole day passed between the newest number and the newest run, the result is "uncertain" and not "normal". The next investigation knows.

`faultline check` warns about a connector that leaves days out. **How this could fail.** If the platform keeps no record of its runs, a day that was left out cannot be noticed.

**A second number is watched too.** Parcels can disappear while the on-time percentage still looks normal. So Detect also checks how many parcels were counted for every 100 shipments due, with the same rule. If either number is abnormal, it is an incident, and the report names the number. The raw count is not used, because it would raise an alarm on every quiet day.

**Other kinds of numbers.** The connector says what each number is. Without that, it is a percentage. The limits are set once, saved in the report as `measure`, and used by detection, replay and the check of fixes.

| Kind | Smallest change | Smallest spread | Sandbox and live may differ by |
| --- | --- | --- | --- |
| Percent | 2 points | 0.5 points | 0.5 points |
| Rate, 0 to 1 | 0.02 | 0.005 | 0.005 |
| Count | 2% of normal, at least 2 | 0.5% of normal, at least 0.5 | 0.5% of normal |
| Amount, duration | 2% of normal | 0.5% of normal | 0.5% of normal |

**A slow change** gives a warning, never an incident and never a proof: today is far from the three oldest weeks, although each week alone looked normal.

**A problem that lasts** is not the new normal. If the number moved to another level at least three values ago and stayed there, it is an incident since that day, and only the weeks before it count as normal. If the connector says that the new level is the better one, it is accepted. Days that already had an incident are never used as normal days; older weeks take their place, up to 26 weeks back.

**A number that got better** is checked like any other, because it can be wrong too.

**Severity** uses the change in points, or for other kinds the share of the normal value.

| Level | Rule |
| --- | --- |
| S1 | At least 20% of parcels affected, or at least 10 healthcare parcels |
| S2 | 5% to under 20% affected |
| S3 | Under 5% affected |

The healthcare parcels are the late or missing ones in the group that Locate found, or in the whole day if it found none. If more than one number is wrong, the bad healthcare parcels of every wrong number are counted, each parcel once. The priority name and the limit of 10 are settings of the connector, so the engine only knows "priority records" and a limit.

### 10.2 Locate

1. Walk upstream from the metric using the dependency graph.
2. At each step, compare each check with the same weekday of the past weeks: how many rows, averages, shares and new values.
3. The first step that differs is where the problem starts showing.
4. Compare affected and unaffected records to find what they share, such as one station code. For missing parcels, compare the counted and uncounted shipments.

A lower row count is not always a fault. Each check follows the rules of that step; removing duplicates, for example, should reduce rows.

### 10.3 Suspects

| Field | Meaning | Example |
| --- | --- | --- |
| `suspect_id` | Unique ID | `SUS-07` |
| `summary` | One change, in plain words | Simplified the on-time model |
| `layer` | Code, config, schema, permission, infra, source or network | `code` |
| `target` | What it changed | `fct_on_time` |
| `effective_at` | When it took effect | 2027-01-12 01:10 UTC |
| `before_ref`, `after_ref` | The two versions | `v1`, `v2` |
| `undo` | How the sandbox removes it | Run fct_on_time v1 instead of v2 |
| `replayable` | Can it be undone in the sandbox? | `true` |
| `evidence_ids` | Where we found it | `EV-0023` |

**Which changes are dropped**

- Changes known not to be upstream of the metric. If we cannot tell, as with worker memory, the change stays on the list
- Data changes that took effect after the first bad record, with a one-hour margin for clock differences. This does not apply to code, because new SQL judges earlier records again, or to a batch that repeats earlier records
- Code versions that the pipeline did not use in the run that produced the number

Dropped changes stay in the log with the reason.

**Changes that were logged late.** People often write a change down hours after it began. The time in the log is then too late, and the rule above would drop the real cause. So our rule is: *if records from before the logged time already show the new value, the logged time is late and proves nothing.* Such a change is not dropped. Replay tests it like any other, so a harmless change that was logged late is cleared and not blamed. This works for changes to the scans' station codes and scan types, where the records can be asked. If no earlier record shows the new value, the change is dropped as before.

**Changes that slept.** A change can be harmless when it is made and become harmful weeks later, when something else changes. So changes from 7 to 30 days ago are listed too, if they touch something that feeds the number. They are marked `older` and tested in a second step (section 10.4). An older change that cannot be undone is not blamed and not cleared. The report names it and says that it was not tested. Changes from 30 to 90 days ago are tested only when an engineer's note points to them (section 4.5).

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
| Permission, infra | Not replayable |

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

Code, config, schema, source and network changes can be replayed. Permission and infra changes are marked not replayable.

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

**How this could fail.** Changes older than 30 days are not tested unless a note points to them.

**Keeping replay reliable**

- Do not replay models that use the current time.
- Give every run its own schemas, so runs cannot affect each other.
- If a run fails, save the step and the database's error, and show both in the report.
- Save results by change set, so no set is run twice.
- Stop after 60 runs. The incidents of Demo Parcel Network in the benchmark needed 0 to 7.
- `is_bad` uses the same rule as detection, fixed before the first run.
- A table with more than 5 million rows for these days is refused before the copy, if the connector can count. Any copy stops at 1,000 MB.

**Only states that the company had.** Changes of the same thing form a chain: every SQL version of one step, or values of one setting where the later change starts from the earlier one's result. A later change is only on together with the earlier ones, and undoing one also undoes those built on it. So a mistake that was repaired never comes back to life in the sandbox. Inside a chain, FAULTLINE steps back from the newest state until the number is good, and names the change at that point. The code is `faultline/engine/chains.py`.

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

The journey checks come from the connector, not the engine. They look at the late parcels in the group that Locate found, or at all late parcels if it found none. A future or out-of-order scan means "bad source data"; a late hub departure means "real delay". Bad source data wins if both appear, because a wrong clock cannot prove a delay.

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

**Confidence** follows from the verdict by a fixed rule, and is a word, not a percentage: PROVEN is High, SUPPORTED is Medium, INSUFFICIENT_EVIDENCE is Low. NOT_CAUSED_BY_KNOWN_CHANGE is High if every recorded change was really taken back in the sandbox, and Medium if one was ruled out only by the system inventory.

**Failure domain** says which part of the platform failed, from the blamed change, the error of the job or a finding of the connector (`faultline/engine/domain.py`). If nothing shows it, it is "not known yet".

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

| Limit | Value |
| --- | --- |
| Replay runs | 60 |
| Time for replay | 10 minutes. Waiting for the LLM is not counted |
| Further checks for an open case | 3 |
| LLM calls | 20, and 2 minutes of LLM time. Waiting for a free limit is counted apart, up to 150 seconds |
| One database query | 30 seconds |
| Rounds after an engineer sent it back | 3 |

When replay reaches a limit, the verdict is `INSUFFICIENT_EVIDENCE` unless the proof was already complete.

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
- If they differ, the report gives a range, with the words "depending on which change was intended", and then each result with the change that was undone. It does not guess which is right.
- If replay has no run for a comparison, the report says so.
- Separate causes each break the number alone. While one change is tested, the other separate causes stay undone. The report also counts the records that each separate cause made wrong by itself, and one line says why these counts do not simply add up: a record can be wrong because of several causes, or only because they came together. The headline covers every wrong record.

**Records with a value.** If the connector gives a value for each record, such as a price, a record with a wrong value is counted too, and the report shows the total difference in the unit of the number.

**A real event and a wrong change together.** The number stays wrong with the change undone, so nothing is proven. Both parts are still counted: the records that the change made wrong, and those that really are bad.

**When there is no count**

- **A job failed:** the report says that today's number is missing and how many parcels were due. The groups stay empty, not zero.
- **No proven cause:** impact is not available, because there is no run without the problem to compare with.
- The groups cover only the day of the incident. For past days, the report says how many have another number than first published, and by how much. Only counts are saved, never tracking numbers.

### 10.10 Next steps for a job that was stopped from outside

A sandbox has other permissions, limits and services than the live platform. So when a job stopped because of a refused permission, a used-up limit or a service that does not answer, nothing can be replayed. **The verdict is then never PROVEN.**

- `Detection.job_error` keeps what the first failed job said: the job, the kind of error, what it could not use, and the account.
- If a recorded change names the same thing and the same account, the evidence checks can make it `SUPPORTED`.
- If no recorded change explains it, the verdict is `INSUFFICIENT_EVIDENCE`. The report still names what stopped the job, and `would_settle` says whom to ask.
- `next_steps` lists what a person can do, such as asking the owner of the service whether it is running. Each line starts with "Not tested". The code is `faultline/engine/advice.py`.

---

## 11. Fixing, approval and verification

The code is `faultline/fixes.py`, the endpoints are in `faultline/api/app.py`, and the page is `web/src/pages/Approval.tsx`. Nothing happens until a person clicks **Draft and test fixes** or runs `faultline fix INC-0007`. Only a `PROVEN` cause gets a fix, because otherwise we would be guessing.

### 11.1 Five tests for a fix

| Test | Question | Station-merge example |
| --- | --- | --- |
| Recovered | Are the number and the other watched numbers back to normal? | On-time returns to 96.4% |
| Repaired | Are the broken records right? | The 173 parcels are no longer marked late |
| Honest | Do real problems still show? | The 73 parcels that really were late are still marked late |
| Contained | Did anything else change? | No other parcel and no past day in the sandbox changes |
| Reversible | Does undoing the fix bring back the old behaviour? | The number returns to 87.7% |

The comparison is the same data with every cause undone. All five tests must pass. They are the same for every fix, whoever wrote it, and are never loosened.

**A better number is not enough.** In the station merge, 12:00 as the default promise gives a better number than the right fix. It also hides parcels that really were late, so it fails Honest and Contained and is rejected.

### 11.2 Where the drafts come from

| `drafted_by` | Draft |
| --- | --- |
| `faultline` | For each cause that is a change of SQL: put the earlier SQL back |
| `faultline` | For each cause that is a setting: put the earlier value back (11.4) |
| `faultline` | For each fixed value in the changed step or the first wrong step, such as `COALESCE(x, TIME '10:30')`: up to 2 other values that the column already has. This is what a hurried person would do, and it can give a better number for the wrong reason |
| `ai` | Up to 2 drafts of SQL (11.3) |
| `person` | An engineer's own SQL: `faultline fix INC-0007 --try fct_on_time=my_fix.sql` |

None of them uses knowledge of a known incident. A cause that is neither SQL nor a setting, such as the station merge itself, gets no patch. The package says that taking it back is the company's decision.

**The recommendation:** of the fixes that pass, the one with the fewest changed lines. That is the easiest to read. In a tie, fixed rules come before a person, and a person before the AI.

### 11.3 Drafts by the AI

The code is `faultline/llm/fix_writer.py`. The AI gets the SQL of one step, its earlier SQL, the proven cause and the names of the input columns. It sees no records. All text is masked first.

- It may give up to 2 drafts. Each must be one `SELECT`. Our code refuses anything else before it is run.
- Every draft goes through the same five tests.
- Drafts that fail go back once, each with the reason. There is no third try.
- The package warns that the AI wrote it, and lists fixed values in quotes that were not in the SQL before.
- A patch that holds something that looks secret is not saved.

With the LLM off or unavailable, the other drafts are the same. `ai` in the package says what happened.

### 11.4 Fixes of settings

A wrong setting, such as a timezone, is corrected with a patch too. The patch is about a small file with the name `settings/<table>/<key>/<setting>`, such as `settings/stations/S05/timezone`:

```diff
--- a/settings/stations/S05/timezone
+++ b/settings/stations/S05/timezone
@@ -1,2 +1,2 @@
-America/New_York
+America/Chicago
 valid from 2027-01-12T05:00:00+00:00
```

This needs a connector that knows the earlier value. The company's own tool checks the present value before it changes anything. The correction counts from the moment on which the wrong value began, and the history keeps the wrong value too.

### 11.5 The package and the decision

The package holds the cause with its evidence, every fix with its tests, also the rejected ones, the patch with its SHA-256, risks, how to take it back, which past days to run again, and what is still unknown.

| Decision | What happens |
| --- | --- |
| Approve | The approval is tied to that package version and that exact patch |
| Reject | The reason is saved |
| Send back | The note is saved and starts another investigation, if it points to a recorded change (section 4.5). After that, a person can draft again |

Reject and send back need a note. Every decision needs a name. **The name is typed and not verified.** If the package has changed since the engineer opened it, the decision is refused.

### 11.6 Applying and verifying

1. A person downloads the patch and applies it: `python manage.py apply INC-0007.patch`, or **Deploy approved patch** on the company's website. Both belong to the company, use its login and run the pipeline again. Both take patches of SQL and of settings. A patch that does not fit what runs now changes nothing.
2. FAULTLINE looks at every new pipeline run by itself. The engineer can also click **I have applied this**, which starts the same read-only check.
3. It looks for a new run that used exactly the approved SQL or setting. Times are not compared, because the demo's date stands still. If something else was put in place, the approval does not count for it. The results alone decide, and the text says that it was repaired in another way.
4. It then checks recovered, repaired, honest and contained again, and that live and sandbox differ by at most 0.5 percentage points.
5. If everything passes, the state is `resolved`. If not, it is `not_recovered`, and FAULTLINE says to take the patch back and investigate again. This is not final: the next run is judged again.

### 11.7 Try it

On the page of an incident, a person turns changes off and on. Each time, the sandbox really runs the pipeline. The code is `faultline/try_it.py` and `faultline/copies.py`.

- **The kept copy.** What goes to the sandbox during an investigation is also written to `runs/copies/INC-0007/`, compressed, with the SQL and the ways to undo each change. The connector has replaced the record IDs already. A copy that holds something like an e-mail address, a phone number or a secret is not kept. Copies are deleted after 30 days, or earlier, oldest first, when all together need more than 500 MB. An incident that was given as files keeps none.
- **It is checked first.** The copy must still give the result that the investigation saw. Otherwise it is not used, and the page says so.
- **No impossible state.** A change that was built on an earlier one cannot stay without it. The switch is then blocked, with the reason.
- **What a result shows.** The number, whether it is normal, the first step that differs from the healed copy, how many records are wrong, and one record as an example. Without a proven cause there is no healed copy, so no record can be called wrong.
- **Apart from the evidence.** Results are saved in `runs/tries/`, as tested by a person. They never change the verdict or the report.
- **Limits.** One run at a time, 30 seconds each. When a person switches quickly, only the newest choice runs. An identical choice is not run again, and the page says when it was run.

### 11.8 Hand over

FAULTLINE applies nothing. After the approval, the page "Apply it in your own system" shows the same two ways for every company (`faultline/handover.py`): by hand, with the whole new SQL or value and numbered steps, and with Git, with a patch for the company's own file, a branch name, a commit message and the commands. The file comes from the connected repository, or a person types its path. A cause that no SQL and no setting repairs gets steps that are marked "Not tested".

### 11.9 Recovery of any incident

After every pipeline run, FAULTLINE also looks at the newest 20 incidents that are not over and have no approved fix (`faultline/recovery.py`). It does not ask how the company repaired them. For a proven cause it compares the company's number, and how many records have each result, with the healed copy. A right number with other records is "Not recovered". For a number that was missing, it looks whether the number is back and normal. The connector function is `result_counts`. Without it only the number is checked, and the text says so.

### 11.10 Incident memory

Every solved incident becomes a test (`faultline/memory.py`). It is saved after the pipeline run in which the watcher saw the repair, and only for a `PROVEN` cause.

- **What is kept**, in `runs/memory/INC-0007/`: the masked input tables of the affected day, the SQL and settings of that day, the right and the wrong result of every record, and the link to the incident. If the affected day alone does not give the same results, for example because a step looks back a week, the other copied days are kept as well.
- **The data stay as they were, when that is possible.** Some mistakes only do harm together with a change of the data. If the right SQL gives the right results on the data of that day, those data are the test. If the data themselves were wrong, they are repaired in the test.
- **It is tried when it is saved.** The SQL that caused the incident is run on the test, and the list says when no SQL caused it.
- Nothing is deleted. A person can retire a test, with name and reason, when a rule was changed on purpose, and can use it again.

**Check a change before it goes live** (`faultline/check_change.py`). A person gives the new SQL of one step on the page, through the API or with `faultline check-change STEP FILE.sql`. It runs in the sandbox on today's data and on every active test, and the results are compared record by record.

| Answer | When | Exit code of the command |
| --- | --- | --- |
| No known problem found | Nothing is different. It never says "safe", because it knows only today's data and past incidents | 0 |
| This changes results | Records or numbers are different. With the number of records and examples | 2 |
| This brings back INC-0007 | At least a tenth of the records that were wrong in that incident are wrong in the same way again. If no single record shows the incident, the number decides | 3 |
| The new SQL does not run | With the words of the database | 4 |

A test runs first with the other steps as they were on that day, and with those of today if that cannot run. If the new SQL does not fit the data of that day at all, the answer says that this incident could not be tested. A difference that today's SQL already has is not blamed on the change.

**Seen before.** After the suspects are listed, an investigation is compared with the solved ones: the first wrong step, the group of records, and the kind of change. If two of the three are the same, the page shows "This looks like INC-0007", and that kind of change is undone first. The search itself stays the same, so the hint cannot change a cause or a verdict, and it is no evidence.

**How this could fail.** A mistake that never happened before is not known to any test. If a repair was confirmed although the earlier SQL was also wrong, the test keeps that older error as right.

### 11.11 Limits

- The comparison is the same data without the causes. If the earlier SQL was also wrong in some way, putting it back passes the tests and brings that old error back.
- The sandbox holds copies of the days that the check needs, not the whole history.
- A failed job gets no fix. The report names the change to look at.
- A fix corrects only the days that are built again.
- Anyone who can use this computer can approve. An approval changes only FAULTLINE's own file, never the platform.

---

## 12. The LLM layer

### 12.1 When it works

**The AI can choose what to check next. It never decides the verdict.** It works at five moments:

1. **Beside the first replays.** It names the change that it suspects most, with a reason. This is only for the notebook (section 12.4).
2. **While a case is still open**, before the verdict. It reads the team's notes and chooses the next check from our fixed list.
3. **After the verdict.** It explains the result in plain words. If the case was never open, it also reads the notes only now.
4. **When a person asks for fixes.** It drafts SQL for the broken step (section 11.3).
5. **When an incident is given as files.** It suggests what an unknown file is and finds changes in messy logs (section 6.5).

Our own code runs each check, and the fixed rules of section 10.6 look at the result. What the model says is never evidence, and a PROVEN result is never put to it. Before it reads the notes, the connector ends its snapshot, so the pipeline can run while the model thinks.

| Job | Our code | LLM |
| --- | --- | --- |
| Detect, locate, suspects, replay, evidence checks, verdict, impact | Yes | No |
| Read the team's notes for changes nobody logged | Confirms or refuses each one | Yes |
| Choose a further check for an unresolved case | Runs it | Picks from a fixed list |
| Write the summary | Checks every number and evidence ID, and writes the verdict sentence | Yes |
| Draft fixes | Yes | Up to 2 drafts of SQL |
| Test fixes and recommend one | Yes | No |
| Find what an engineer's note points to | Yes | No |

With the LLM off, a fixed order makes the further checks. Only the leads from notes, the model's wording and its drafts are lost, and the summary comes from a fixed template.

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
| `first_suspicion` | The number, the first wrong step, what the wrong records share and the changes. No result of a replay | One change from the list, with a reason | Keeps it, and compares it with the proof at the end. Nothing else uses it |
| `suggest_next_check` | The open case | The ID of one check | Runs that check, at most three times and only for an open case. A result is evidence; the suggestion is not. The fixed rules then decide |
| `write_report` | The verdict and facts, already decided | Sentences with evidence IDs | Refuses unknown IDs and numbers that are not in the facts |
| `write_fix` | The SQL of one step, now and earlier, the proven cause and column names | Up to two drafts, each with a title and SQL | Refuses anything but one `SELECT`, then runs the five tests |
| `guess_files` | Names, columns and first rows of files that our rules did not recognise | What each file is | Checks that the columns exist. A person confirms the whole plan |
| `changes_in_logs` | Log lines that our rules did not understand | Changes, each with an exact quote | Must find the exact line, with its own time and the named target. Otherwise it is not used |

### 12.3 Controls

- Text is masked first, then marked as data that must never be followed.
- Our own scan reports text that looks like an instruction, whether or not the model does.
- An answer in a wrong format, or with an unknown evidence ID, is rejected. We ask once more, then continue without the LLM.
- The model has no tools, no shell and no database login. It returns only text in a fixed format.
- Each call is recorded: provider, model, prompt version, settings, outcome, tokens and time. Calls of an investigation are in its trace, and calls for fixes are in the package.
- Limits: 20 calls and 2 minutes for one investigation, and the same again for one round of drafting. For Groq's free plan each request stays under 12,000 characters with a reply of at most 2,000 tokens.

The prompts are in `faultline/llm/prompts.py`. Tests run every fault with a helpful, a broken and a hostile fake model, and the verdict, causes and impact are the same as without one.

### 12.4 The agent's notebook

The page tells the investigation in simple sentences: what it noticed, its suspects, what it tested, where it was wrong, what it did next and why it stopped (`faultline/notebook.py`).

- Every line is made from one real step of the trace and links to it. The notebook is worked out when somebody reads it, so it can hold nothing that the trace or the report does not hold.
- Every line says who did it: the AI or the code. With the AI off, the code's steps still tell the whole story.
- It grows while the investigation runs.
- **First suspicion** (`faultline/first_suspicion.py`): before the replays, the AI may name one change. The question is asked in a thread of its own, and the investigation never waits for the answer. If there is none at the end, the notebook says so. After a proof, the notebook says whether the AI was right. If nothing was proven, it says that nobody can tell.
- It is not asked when fewer than two changes are left, because then there is nothing to choose.

**How this could fail.** The AI's reason can sound convincing and still be wrong. So it is marked as the AI's, and the result of the proof stands below it.

---

## 13. Storage

FAULTLINE has no database of its own. It stores files in the folder `runs/`:

| File | Holds |
| --- | --- |
| `INC-0001.json`, `INC-0002.json`, ... | One whole report each: detection, suspects, replays, evidence, verdict, impact and trace |
| `packages/INC-0001.json` | The fixes for that incident: drafts, tests, decisions of all versions, and the recovery |
| `earlier/INC-0001-0.json` | The report as it was before the incident was sent back. The last number is the round, and 0 is the first result |
| `copies/INC-0001/` | What the sandbox used, for "Try it". Deleted after 30 days, or when all copies need more than 500 MB |
| `tries/INC-0001.json` | What a person tried. It is no evidence |
| `memory/INC-0001/` | A solved incident as a test (section 11.10). FAULTLINE never deletes it |
| `recovery/INC-0001.json` | What the newest pipeline run showed for this incident |
| `api_state.json` | Which pipeline run and which alert belong to which incident. Alert IDs are saved only as a hash |

One investigation runs at a time, so files are enough. The formats are the Pydantic classes in `faultline/formats.py` and `faultline/fixes.py`. The folder is not in Git.

---

## 14. API documentation

### 14.1 Basics

| | |
| --- | --- |
| Base URL | `http://127.0.0.1:8000/api/v1`. It listens on this computer only. In Docker it listens inside its container, and the port is open to this computer only |
| Format | JSON, UTF-8 |
| Times | UTC, ISO 8601 |
| Login | Only `POST /signals` needs one: `Authorization: Bearer <MONITOR_TOKEN>`. If the token is not set, every alert is refused |
| Other `POST` requests | Must be sent as `application/json`, so another website cannot send one from a visitor's browser |
| Interactive docs | `http://localhost:8000/docs`, generated by FastAPI |

There are no user accounts or roles. **So anyone who can use this computer can read everything and approve a fix.** No endpoint can apply a patch, run the live pipeline or change the platform.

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

**A missing pipeline run.** A pipeline that never starts writes no error, so nothing else would notice it. A connector can say how often a run should start (`run_every`), how late it may be (`run_grace`) and what time it is on the platform (`time_now`). If the next run has not started by then, `missing_run` in `GET /health` holds a warning, and every live page shows it. It ends when a run arrives. It is a warning only: no incident is opened and nothing is saved. A connector without a schedule gives no warning.

For Demo Parcel Network a run is due every day, with one hour of grace. Its date stands still, so its time is that of the newest thing that was written down, not of this computer's clock. Try it with `python manage.py missing_run`.

### 14.2 Endpoint list

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Is the service up, and is a pipeline run missing? |
| GET | `/connection` | Check the platform and the sandbox now, and say which verdicts are possible |
| GET | `/memory` | The tests from solved incidents |
| POST | `/memory/{id}/decision` | Retire a test or use it again. Needs `active`, `name` and `reason` |
| GET | `/steps` | The steps that feed the number, with the SQL that runs now |
| POST | `/check-change` | Run new SQL for one step in the sandbox. Needs `step` and `sql` |
| GET | `/usage` | Token and tool-call totals |
| POST | `/signals` | Send an alert and ask for an investigation. Needs the token |
| GET | `/events` | Live stream: the list of incidents has changed |
| GET | `/incidents` | List incidents |
| GET | `/incidents/{id}` | The full report of one incident, with progress |
| GET | `/incidents/{id}/events` | Live progress stream |
| GET | `/incidents/{id}/trace` | Reasoning trace, JSON or Markdown |
| GET | `/incidents/{id}/notebook` | The same investigation in simple sentences, each with its step, `AI` or `code`, and its evidence |
| POST | `/incidents/{id}/again` | Send an incident without a fix back with a note |
| POST | `/incidents/{id}/package` | Draft and test fixes |
| GET | `/incidents/{id}/fixes` | Fixes and test results |
| GET | `/incidents/{id}/package` | Approval package, JSON or Markdown |
| GET | `/incidents/{id}/package/patch` | Patch file |
| POST | `/incidents/{id}/decision` | Approve, reject or send back |
| POST | `/incidents/{id}/applied` | Report that the patch was applied |
| GET | `/incidents/{id}/verification` | Recovery check |
| GET | `/incidents/{id}/try` | Which changes can be switched, or why none can |
| POST | `/incidents/{id}/try` | Run the pipeline on the kept copy with these changes in place |
| GET | `/incidents/{id}/handover` | How to apply the approved fix by hand and with Git. `?path=` is the file in the company's repository |
| GET | `/incidents/{id}/handover/patch` | The patch for that file |
| GET | `/incidents/{id}/recovery` | What the newest pipeline run showed for this incident |

Examples show the format. They are shortened, and hashes are cut off with `...`.

### 14.3 `GET /health`

**200**

```json
{
  "status": "ok", "platform": "ok", "platform_name": "mini_fedex", "platform_access": "read_only",
  "missing_run": null, "sandbox": "ok", "watcher": "ok", "storage": "files", "llm": "off",
  "investigating": "INC-0007", "queued": 0
}
```

The answer is always 200. `platform` is what the watcher saw last: `ok`, `busy`, `down`, or `unknown` before its first look. `status` is `degraded` when the platform or the sandbox is not `ok`.

`llm` is `on`, `off` or `unavailable` (a wrong setting, or no answer last time). Investigations run in every case.

When a pipeline run is missing, `missing_run` holds:

```json
{
  "last_run": "2027-01-12T23:00:00+00:00", "expected": "2027-01-13T23:00:00+00:00", "platform_time": "2027-01-14T01:02:00+00:00",
  "text": "No pipeline run has arrived. The last one started on 12 Jan 2027 at 23:00 UTC, and the next was expected on 13 Jan 2027 at 23:00 UTC. The newest number may be out of date"
}
```

### 14.4 `POST /signals`

Asks for an investigation of the newest pipeline run. If that run already has an incident, the answer is that incident, unless it failed. Sending the same `signal_id` again always returns the same incident. FAULTLINE measures the number itself, so `value` and `observed_at` are not used.

```json
{
  "signal_id": "alert-2027-01-12-on-time",
  "metric": "on_time_pct",
  "observed_at": "2027-01-12T23:05:00Z",
  "value": 87.7,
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
| `status` | One state of an investigation (section 4.4) | All |
| `severity` | `S1`, `S2` or `S3` | All |
| `limit` | 1 to 100 | 20 |
| `cursor` | Next page | None |

**200**, newest first

```json
{
  "items": [
    {
      "incident_id": "INC-0007", "metric": "on_time_pct", "status": "verdict_ready", "severity": "S2",
      "expected": 96.8, "actual": 87.7, "verdict": "PROVEN", "created_at": "2026-12-25T12:30:58Z", "day": "2027-01-12",
      "result": "incident", "finding": null,
      "causes": ["Stations S07 and S08 merged; scans now use S70", "Simplified the on-time model"],
      "also_wrong": [], "fix": "awaiting_approval"
    }
  ],
  "next_cursor": null
}
```

`fix` is the state of the fix, or `null` when none was drafted.

### 14.6 `GET /incidents/{id}`

The saved report, unchanged, plus `status`, `created_at`, `progress` and `fix`. Parts that are not ready yet are `null` or empty.

**200**

```json
{
  "incident_id": "INC-0007", "platform": "mini_fedex", "platform_title": "Demo Parcel Network", "complete": false, "run_key": "5b0c...",
  "earlier": [], "sent_back": null, "next_steps": [],
  "detection": { "metric": "on_time_pct", "status": "incident", "day": "2027-01-12", "actual": 87.7, "expected": 96.8, "severity": "S2", "job_error": null },
  "watched": [], "location": {}, "suspects": [], "replay": null, "checks": [], "rounds": [], "rounds_stopped": null,
  "verdict": null, "impact": null, "report": null, "assistant": null, "trace": {}, "evidence": [],
  "status": "investigating", "created_at": "2026-12-25T12:30:58Z",
  "progress": { "step": "replay", "replay_runs": 3, "tool_calls": 30, "llm_calls": 0 },
  "fix": null
}
```

If a new round could not finish, `progress` also has `again_problem`, with the reason. Section 14.12 shows the main parts.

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

### 14.8 `GET /events`

A stream for the list of incidents. It sends one `incidents` event at the start and one after every change, with only a number: `{"version": 12}`. The reader then asks for the list again.

### 14.9 `GET /connection`

Asks the platform and the sandbox now. Nothing is saved, and no login or address is shown.

```json
{
  "platform": "mini_fedex", "platform_title": "Demo Parcel Network",
  "items": [
    { "name": "Read-only login", "state": "ready", "text": "It can read. A write was tried and refused, and it has no right to write to any table" }
  ],
  "best": ["PROVEN for changes of SQL and settings", "SUPPORTED at best for permissions and servers"],
  "can_start": true,
  "systems": [
    { "name": "Booking system", "kind": "MySQL", "state": "not connected", "text": "To use it: put CONNECT_BOOKINGS in .env",
      "tested": "A real MySQL 8.4 server in Docker", "best": "PROVEN for the service code of a station" }
  ]
}
```

The `state` of an item is `ready`, `missing` or `not possible`. `systems` lists every connector as `connected`, `not connected` or `cannot be read`.

### 14.10 `GET /usage`

Totals of every saved investigation. Calls for fixes are not in it; they are in the package. This example is the format, not a result.

```json
{
  "incidents": 8, "tool_calls": 260, "replay_runs": 31, "llm_calls": 10, "tokens_in": 14000, "tokens_out": 2700,
  "models": [{ "provider": "groq", "model": "openai/gpt-oss-20b", "prompt_version": "p3", "calls": 10, "calls_not_used": 0,
               "tokens_in": 14000, "tokens_out": 2700, "seconds": 7.5, "list_price_usd": 0.003 }],
  "price_note": "What the tokens would cost on the provider's paid plan. The free plan charges nothing"
}
```

### 14.11 `POST /incidents/{id}/again`

Sends an incident back with a note (section 4.5). Only for an incident whose fix is not waiting, approved or applied. With a fix that waits for a decision, use the decision `send_back`.

```json
{ "note": "The lookup in fct_on_time was removed about six weeks ago", "name": "Asha" }
```

**202**

```json
{
  "incident_id": "INC-0007", "round": 1,
  "points_to": [{ "change_ref": "CHG-682", "summary": "Simplified the on-time model", "result": "Not tested yet" }]
}
```

Errors: `409 wrong_state` when the investigation is still running, there is a fix to send back instead, the note points to nothing, all 3 rounds are used, or the pipeline has run again. `422` when the note or the name is missing. `503` when the platform cannot be read.

### 14.12 The main parts of a report

These are fields of `GET /incidents/{id}`. The values are from the station-merge run of the benchmark, shortened.

```json
{
  "location": {
    "first_bad_step": "fct_on_time",
    "steps": [{ "name": "int_journey", "ok": true, "finding": null, "notes": ["% with station_code S70: 22.2, normally 0.0"], "evidence_ids": ["EV-0011"] }],
    "shared_by_affected": [{ "field": "station_code", "value": "S70", "records": 444, "bad": 186, "explains_pct": 94.8, "evidence_ids": ["EV-0020"] }]
  },
  "suspects": [{
    "suspect_id": "SUS-07", "change_ref": "CHG-682", "summary": "Simplified the on-time model", "layer": "code", "target": "fct_on_time",
    "effective_at": "2027-01-12T01:10:00Z", "before_ref": "v1", "after_ref": "v2", "undo": "Run fct_on_time v1 instead of v2",
    "replayable": true, "older": false, "status": "cause", "reason": "The number breaks with it and is fixed without it", "evidence_ids": ["EV-0023"]
  }],
  "replay": {
    "ran": true, "reproduced_live": true, "cause_ids": ["SUS-05", "SUS-07"], "confirmed_both_ways": true,
    "runs": [{ "run_id": "RUN-03", "purpose": "Search for a smaller set", "changes_on": ["SUS-05"], "older_on": ["SUS-09"], "metric_value": 96.4, "is_bad": false, "duration_ms": 1620, "evidence_id": "EV-0030" }]
  },
  "verdict": {
    "verdict": "PROVEN", "finding": null, "cause_ids": ["SUS-05", "SUS-07"],
    "causal_chain": [{ "text": "The number breaks with these changes together, and undoing any one of them fixes it", "evidence_ids": ["EV-0028"] }],
    "missing": [], "would_settle": []
  },
  "impact": {
    "day": "2027-01-12", "available": true, "due": 2000, "summary": "The count is the same whichever change is undone",
    "groups": [{ "name": "wrongly_bad", "label": "wrongly marked late", "records": 173 }]
  },
  "evidence": [{ "evidence_id": "EV-0030", "source": "sandbox", "request": "Run the pipeline. Search for a smaller set", "result": {}, "result_sha256": "5b0c...", "retrieved_at": "2026-12-25T12:31:08Z" }]
}
```

- The `status` of a suspect is `open`, `dropped`, `cleared` or `cause`.
- `detection.job_error` holds `job`, `kind` (`denial`, `quota`, `outage`, `schema` or `other`), `object`, `account` and `text`, or `null`.
- `sent_back` holds `round`, `note`, `name`, `at` and `points_to`. `earlier` lists the results before it, each with `round`, `verdict`, `causes` and `file`.

### 14.13 `GET /incidents/{id}/trace`

The full reasoning trace: every state change, tool call, LLM call and rule, in order. Add `?format=md` for a readable version. A replay run is a `tool_call` named `replay_run`. `saved_as` lists the evidence a step saved.

```json
{
  "items": [
    {
      "step_id": 75, "kind": "rule", "name": "decide_verdict",
      "detail": { "result": "PROVEN", "cause_ids": ["SUS-05", "SUS-07"], "confirmed_both_ways": true },
      "saved_as": [], "tokens_in": 0, "tokens_out": 0, "duration_ms": 0, "at": "2026-12-25T12:31:11Z"
    }
  ],
  "totals": { "tool_calls": 39, "replay_runs": 5, "llm_calls": 2, "tokens_in": 2877, "tokens_out": 580 }
}
```

### 14.14 `POST /incidents/{id}/package` and `GET /incidents/{id}/fixes`

`POST /package` drafts and tests fixes, and answers **201** with the whole package. After `no_fix`, `sent_back` or `not_recovered` it makes the next version. Errors: `409 wrong_state` when there is a package already, the incident is being investigated, or no fix can be drafted, and `503`.

`GET /fixes` answers `{"items": [...]}` with the fixes of the package.

### 14.15 `GET /incidents/{id}/package`

Query: `format=json` (default) or `format=md`. `404` when nothing was drafted.

**200**

```json
{
  "incident_id": "INC-0007", "platform": "mini_fedex", "version": 1, "status": "awaiting_approval",
  "summary": "on_time_pct shows 87.7 for 2027-01-12. Without the causes it is 96.4",
  "causes": ["CHG-237 (Stations S07 and S08 merged; scans now use S70)", "CHG-682 (Simplified the on-time model)"],
  "causal_chain": [],
  "fixes": [{
    "fix_id": "FIX-A", "title": "Put back the SQL of fct_on_time from before CHG-682", "drafted_by": "faultline", "kind": "sql",
    "step": "fct_on_time", "file": "models/fct_on_time.sql", "patch": "--- a/models/fct_on_time.sql ...", "patch_sha256": "0fc8...", "after_sha256": "828f...",
    "changed_lines": 3, "risks": ["What CHG-682 (Simplified the on-time model) was meant to improve is lost"], "value": 96.4,
    "tests": { "recovered": { "passed": true, "text": "The number is 96.4 and is normal again", "records": null } },
    "result": "pass", "evidence_id": "EV-0050"
  }],
  "recommended": "FIX-A",
  "not_drafted": ["CHG-237 (Stations S07 and S08 merged; scans now use S70): not a change of SQL or of a setting. Whether to take it back is the company's decision"],
  "rollback": ["Take the patch back: git apply -R, or deploy the SQL of fct_on_time that runs now again", "Run the pipeline again"],
  "past_data": "Run the pipeline again for every day since 2027-01-12. The fix corrects only the days that are built again",
  "unknowns": ["Nobody has checked whether another team depends on what is changed"],
  "ai": { "status": "off", "reason": "it is turned off", "drafts": 0, "asked_again": false, "calls": [] },
  "decisions": [], "recovery": null, "evidence": []
}
```

`drafted_by` is `faultline`, `ai` or `person`. `kind` is `sql` or `setting`. `result` is `pass` or `reject`.

### 14.16 `GET /incidents/{id}/package/patch`

Returns the recommended patch as `text/x-diff`, with its hash in the `X-Patch-SHA256` header. `404` when no fix passed.

```diff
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
```

### 14.17 `POST /incidents/{id}/decision`

```json
{ "decision": "approve", "name": "Asha", "package_version": 1, "patch_sha256": "0fc8...", "note": null }
```

`decision` is `approve`, `reject` or `send_back`. `name` is always required and is not verified. A note is required for the last two. When no fix passed, only `send_back` is possible, with `patch_sha256` as `null`.

**200**

```json
{ "incident_id": "INC-0007", "status": "approved", "again": null, "next": "Apply the patch yourself, then report it as applied" }
```

For `send_back`, `again` says whether a new round started: `{"started": true, "round": 1, "points_to": [...]}`, or `{"started": false, "why": "..."}`. The decision is saved either way.

Errors: `409 stale_package` the package has changed, `409 wrong_state` not waiting for a decision, `422` name or note missing.

### 14.18 `POST /incidents/{id}/applied`

The engineer reports that they applied the patch. The request has no fields. It only starts a read-only check.

**202**

```json
{ "incident_id": "INC-0007", "status": "verifying", "waiting_for": "A pipeline run that used the approved SQL" }
```

Error: `409 wrong_state` when the patch is not approved.

### 14.19 `GET /incidents/{id}/verification`

**200**

```json
{
  "status": "resolved", "result": "resolved", "text": "The number and the records are right again",
  "checks": {
    "recovered": { "passed": true, "text": "The platform shows 96.4, which is normal", "records": null },
    "repaired": { "passed": true, "text": "0 parcels still have a wrong result", "records": 0 },
    "honest": { "passed": true, "text": "0 parcels that really were late are hidden", "records": 0 },
    "contained": { "passed": true, "text": "0 other parcels changed", "records": 0 },
    "matches_sandbox": { "passed": true, "text": "The platform and the sandbox differ by 0.0 points", "records": null }
  },
  "evidence": []
}
```

`result` is `waiting`, `resolved` or `not_recovered`. `409 wrong_state` when nothing was checked yet.

### 14.20 Try it, hand over and recovery

`POST /incidents/{id}/try` takes `{"on": ["SUS-02"], "viewer": "k3x"}`: the changes that stay in place, and a random word of the page. The answer:

```json
{ "replaced": false, "on": ["SUS-02"], "value": 33278.62, "shown": "33,278.62 EUR", "is_bad": true, "broken_step": "order_lines", "wrong": 154,
  "example": { "priority": "business", "today": "bad", "now": "good", "right": "good" }, "seconds": 0.1, "earlier": false }
```

`replaced` is true when the same viewer has chosen something newer. `409 wrong_state` for a state that never existed or when the copy is gone, `422` for a path that is not a plain file path.

### 14.21 The page's own files

When the web page is built, the API also serves it: `/`, `/live`, `/check`, `/connect`, `/saved` and the pages below `/incidents` and `/saved/incidents`. They may load nothing from other websites.

### 14.22 Errors

All errors use one shape. The message never repeats what was sent.

```json
{
  "error": {
    "code": "stale_package",
    "message": "The package has changed since you opened it. Read the new version first",
    "request_id": "req-81f20c3a"
  }
}
```

| Status | Code | Meaning |
| --- | --- | --- |
| 400 | `bad_request` | Unknown metric, source, filter or cursor |
| 401 | `not_logged_in` | Missing or invalid token |
| 404 | `not_found` | No such incident or item |
| 405 | `not_allowed` | This address does not accept this method |
| 409 | `wrong_state` | The action does not fit the incident's state |
| 409 | `stale_package` | Package or patch has changed |
| 415 | `bad_request` | Not sent as `application/json` |
| 422 | `invalid_input` | A field is missing or wrong |
| 500 | `internal_error` | Something went wrong inside FAULTLINE |
| 503 | `platform_unavailable` | The platform or the sandbox cannot be used right now |

---

## 15. Pages

### 15.1 Page map

| Address | Page |
| --- | --- |
| `/` | Incidents, live |
| `/live` | The newest investigation. A new one opens by itself |
| `/incidents/:id` | One investigation, live or finished |
| `/incidents/:id/approval` | Draft, review and decide on a fix, and see the recovery |
| `/incidents/:id/apply` | Apply the approved fix in the company's own system |
| `/connect` | What FAULTLINE can read now, and how to connect another system |
| `/files` | Open an incident that was given as files |
| `/saved`, `/saved/incidents/:id` | Saved runs, clearly labelled. They need no API |

The page follows the API's event stream. If the line drops, it shows "Connection lost", connects again and continues after the last step it has. There is no button to start an investigation, because that needs a token, and the token must never be in the page.

Every live page asks for `/health` every 15 seconds and shows a warning at the top when a pipeline run is missing.

### 15.2 Incidents page: `/`

One sentence says how the newest number is. It says "missing" when there is no number. Below is one row for each incident: a small picture of the layers, what happened in one sentence, the causes, the number and what is normal, the verdict and the state of the fix. A step that stopped is named with "Stopped here". A normal day shows no severity. A new investigation appears by itself. An empty list says "No incidents yet. The platform is being watched."

### 15.3 Investigation page: `/incidents/:id`

The page answers in this order. The first two parts fit on the first screen.

| Part | Shows |
| --- | --- |
| What happened | One sentence from fixed templates with the connector's own words, such as "223 orders were counted as unpaid, but they were paid". Then the number and what is normal, the cause or one row for each separate cause, the verdict, confidence and severity. A link to the fix when the verdict is PROVEN |
| The layers | The steps of the pipeline as layers, and the number in the lowest one. See below |
| Try it yourself | One switch for each change that can be undone. The picture above, the number, the wrong records and one example change with it. "Back to today" ends it |
| Proof and impact | A grid for one or two causes, a list of runs for more, and how many records got the wrong result |
| How we know | The claims of the verdict, each with its evidence. When nothing is proven, this comes first, and then what we could not check and what would settle it |
| What we could not check | What was missing for the verdict, and that changes from more than 30 days ago were not looked at. Also shown for a proof |
| The agent's notebook | The investigation in simple sentences, each marked AI or code and linked to its step in the trace (section 12.4). While it runs, the newest lines. Afterwards the first six, and a button for all |
| Only when needed | What a person can do now, "Sent back by an engineer", "Send it back with a note" |
| Details, closed | Checks of an open case, the number by day, every change, each step, other numbers, timeline, the report as text, what the AI added, the trace and the evidence log |

While an investigation runs, the page also shows its progress, the notebook as it grows and the newest steps.

**The layers.** Time runs from left to right. From the first wrong step on, the layers have slipped, by a distance that follows the size of the change. The picture shows no break when no wrong step was found, and says so. It also shows none for NOT_CAUSED_BY_KNOWN_CHANGE, because then the pipeline did its work. A step that stopped has a look of its own, the same for every company: from that step on, today's part of the layers is empty behind a wall, with the words "Stopped here". With more than six steps, healthy neighbours are drawn as one layer. The colours of the layers are too similar to tell steps apart, so every layer has its name on it.

**Codes.** Sentences show a change by its summary and a step by its plain name. The IDs stay in Details and in the evidence. Reports that were saved before the plain names are shown word for word.

### 15.4 Approval page: `/incidents/:id/approval`

| Part | Behaviour |
| --- | --- |
| Draft and test fixes | Starts the drafting. It is offered again after no fix passed, a send-back or a failed recovery |
| Now, and with the fix | "Recommended: passed all 5 tests", only when that is true. The number and the wrong records now and in the sandbox with the recommended fix, how many records are repaired, how many really were bad and stay bad, and one record as an example. The layers can be shown today and with the fix. Below are the other fixes, each with one sentence that says what it would hide or leave broken |
| Every fix and its five tests | One block for each fix: title, who wrote it (fixed rules, AI or engineer), changed lines, the number, then the five tests below each other with Pass or Fail and the reason, and the result. Nothing needs sideways scrolling on a phone. A line below says what the AI did |
| Patch | The diff of the recommended fix, its SHA-256 and a download link |
| Before you decide | Risks, past data, how to take it back, and what is unknown |
| Your decision | Needs a name, which is not verified. Approve this patch, Send back, Reject. The last two need a note |
| After the approval | A link to "Apply it in your own system", and "I have applied this". The page looks for the recovery every 5 seconds and shows each check |

### 15.5 Connect page: `/connect`

What FAULTLINE can read now comes first, then the best verdict that is possible, and every connector with its state, how we tested it and its best verdict. At the end are the three steps to connect a system. No login is typed here.

### 15.6 Check a change: `/check`

A form with the step and its SQL, which starts with what runs today. Below it the answer, one row for today's data and one for each solved incident, with up to three examples. Then the tests from solved incidents: from which incident, how large, last used, active or retired.

### 15.7 Design rules for all pages

- Never use colour alone; every status also has a word.
- Each claim has a link that opens its evidence at the side: source, exact request, masked result, time and ID. Several pieces are one link, such as "5 pieces of evidence", which opens the list.
- Numbers have the company's label and unit, such as 87.7% or 30,212.40 EUR. Dates are written like 12 January 2027.
- Blue is only for what can be clicked. Text is never smaller than 14 px and has a contrast of at least 4.5 to 1.
- The font Archivo (SIL OFL) comes from our own package, never from another server.
- Everything works with the keyboard, from 360 to 1600 px, and without movement when the computer asks for that.
- Show loading, empty, error and "connection lost" states.
- Use plain words: "Proven", not "confidence 0.95".

---

## 16. Security and safety

### 16.1 Read-only access

The database enforces it, not the prompt. This is in `mini_fedex/db/init.sql`:

```sql
CREATE ROLE faultline_reader LOGIN PASSWORD 'reader';      -- local development password only
GRANT USAGE ON SCHEMA platform TO faultline_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA platform TO faultline_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA platform GRANT SELECT ON TABLES TO faultline_reader;
```

Each time it connects for an investigation, FAULTLINE tries a harmless write to the platform and refuses to go on if it is allowed. All reads then happen in a read-only transaction.

The API uses the same read-only login. During an investigation it holds a read lock, which makes a reset wait but changes nothing.

### 16.2 Threats and controls

| Threat | Control |
| --- | --- |
| Instructions hidden in logs, notes or SQL comments | Marked as untrusted data; the LLM has no tools and never decides the verdict; output must fit a format; suspicious text is reported |
| An engineer's note that tries to change the verdict | A note only chooses which recorded changes are tested. It is never evidence |
| Harmful SQL in a drafted fix | A draft of the AI must be one `SELECT`. The sandbox refuses more than one statement, uses a limited login, has a time limit and rolls every run back |
| A fix that hides real problems | The tests Honest and Contained |
| A patch for something else | The company's tool accepts only a patch for one of its steps or settings, and only if it fits what runs now |
| Secrets or personal data leaking | Masked before storage and LLM calls. A patch that holds something that looks secret is not saved |
| Approving a different patch from the one reviewed | A decision is tied to the package version and patch hash |
| Somebody approves under another name | Not prevented. The name is typed, and every page and file says that it is not verified |
| Invented evidence | Every evidence ID is checked |
| Investigator seeing the answer | Injector files and login are not available to its container |
| Endless loops | Limits on runs, calls, time and cycles |
| Someone on the network opens the API | It listens on `127.0.0.1`. In Docker, every published port is bound to `127.0.0.1`. `--host` exists only for the container |
| A website uses the visitor's browser to reach the API | Only `localhost` and `127.0.0.1` are accepted as the host name, only the local web page may read answers, and decisions must be sent as JSON |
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

Docker with Docker Compose. A Groq key is optional; without it the LLM is off. For development also Python 3.12 or newer, and Node 22 or newer for the page.

### 17.2 Start everything

```bash
docker compose up --build
docker compose run --rm platform break station_merge     # in a second terminal
```

The page and the API are on `http://127.0.0.1:8000`: `/live`, `/api/v1` and `/docs`. The company's website is on `http://127.0.0.1:8010`.

### 17.3 Services

| Service | Notes |
| --- | --- |
| `platform-db` | The company's data. Port 5434 |
| `platform` | Creates the data once and stops. Also runs the fault commands and `apply` |
| `company` | The company's website, with the company's own login. Port 8010. It uses the same image as `platform`, the only one with the injector |
| `sandbox-db` | Replay runs. Its data lives in memory, and its network has no route to the platform. Each investigation removes its own copy. If FAULTLINE is killed halfway, that copy stays until `docker compose restart sandbox-db`. Port 5435 |
| `faultline` | API, watcher and page, with the read-only login. Port 8000. Reports are kept in the volume `runs` |

With `--env-file connectors.env` three more start, each with a small memory limit: `scanner-db` (MongoDB, port 27018), `booking-db` (MySQL, port 3307) and `file-storage` (SeaweedFS, port 8333).

Every port is bound to `127.0.0.1`. No container can use the Docker socket.

### 17.4 Environment variables

Only `FAULTLINE_CONNECTOR` is needed, and in Docker it is already set. FAULTLINE reads `FAULTLINE_CONNECTOR`, `PLATFORM_DB_URL`, `SANDBOX_DB_URL`, `LLM_*`, `MONITOR_TOKEN` and the addresses of the other systems from a file `.env` in the folder where it starts. Set the others in the terminal.

| Variable | Meaning | Default |
| --- | --- | --- |
| `PLATFORM_DB_URL` | Read-only platform login | The local database |
| `SANDBOX_DB_URL` | Sandbox database | The local database |
| `LLM_API_KEY` | The key. Never saved or shown | None: the LLM is off |
| `LLM_PROVIDER` | `groq` or `anthropic` | None |
| `LLM_MODEL` | Exact model name, such as `openai/gpt-oss-20b` | None |
| `LLM_ENABLED` | `false` turns the LLM off although there is a key | On if there is a key |
| `LLM_EFFORT` | How long the model thinks | `low` for Groq, `medium` for Claude |
| `LLM_TIMEOUT_SECONDS` | For one call, from 1 to 120 | `30` |
| `CONNECT_SCANNERS`, `CONNECT_BOOKINGS`, `CONNECT_CODE`, `CONNECT_STORAGE` | Read-only addresses of the other systems (section 6.6) | None: not connected |
| `CONNECT_DBT`, `CONNECT_DUCKDB` | Where dbt's files and the DuckDB file are. Set these in the terminal | Folders in `runs/` |
| `FAULTLINE_CONNECTOR` | The company's connector, as `module:Class`. For the demo: `demo_connectors.mini_fedex:MiniFedexConnector` | None. The page then shows the next step |
| `COURIER_DB_URL` | Read-only login of Demo Courier | The local database |
| `MONITOR_TOKEN` | Token for `POST /signals`. Without it, alerts are refused and the watcher still works | None. `docker-compose.yml` sets `local-demo-only`, for the demo on this computer only |

The company's own programs use `PIPELINE_DB_URL` and, for the website, `FAULTLINE_URL`. FAULTLINE never uses them. Never commit `.env`.

### 17.5 Commands for development

| Command | What it does |
| --- | --- |
| `docker compose up -d --wait platform-db sandbox-db` | Start only the databases |
| `python manage.py setup` | Create healthy data |
| `python manage.py break <fault> --seed <n>` | Inject a chosen fault |
| `python manage.py status` | Show the dashboard number |
| `python manage_dbt.py break <fault>`, `python manage_duckdb.py` | Run the pipeline with dbt, or copy the platform to a DuckDB file (see INTEGRATION.md) |
| `python -m mini_fedex.storage` | Fill the company's file storage with the example incidents |
| `python manage.py missing_run` | Let the next evening pass without a pipeline run |
| `python manage.py apply INC-0007.patch` | Apply an approved patch as the company, and run the pipeline |
| `python -m mini_fedex_site` | Start the company's website |
| `pip install -e .` | The command `faultline`, from this folder |
| `faultline new-connector` | Asks for a read-only login, looks at the tables, and writes a first short connector with marked guesses, its test, a sandbox and `.env`. `--full` writes the long example |
| `faultline investigate` | One investigation in the terminal. Add `--connector demo_connectors.demo_courier:DemoCourierConnector` for the second company |
| `faultline again INC-0007 --note ... --name ...` | Investigate again with a note |
| `faultline fix INC-0007` | Draft and test fixes. Add `--try STEP=FILE` for your own SQL |
| `faultline check-change STEP FILE.sql` | Run new SQL of a step on today's data and on every solved incident, before it goes live |
| `faultline open-files <folder or ZIP>` | Investigate an incident that was given as files |
| `faultline check` | Check the connection to a platform, and say which verdicts are possible |
| `faultline start` | Start the API, the watcher and the page, on this computer only. Add `--port <n>` for another port |
| `npm --prefix web run dev` | The page, on port 5173 |
| `python -m pytest`, `npm --prefix web test` | The tests. Stop the API first, or it investigates the test data |
| `python -m bench.run --seed <n>`, `python -m bench.report <results>` | Run the benchmark, and write the tables |
| `python -m bench.packages` | Make the example packages in `docs/packages/` |

---

## 18. Error handling

| Problem | What FAULTLINE does |
| --- | --- |
| Platform cannot be reached | Tries three times. In the API the incident then waits in the queue and is tried again. In the terminal the command stops and says why |
| The platform's tables are locked | The API waits at most half a second, then tries again later |
| No pipeline run arrives | Shows a warning on every live page (section 14.1) |
| LLM is down or returns bad output | Asks once more, then the fixed order and the template take over. The verdict is the same |
| The free limit of the LLM is reached | Waits up to 150 seconds, unless another investigation is waiting. Then uses the template |
| Sandbox does not reproduce the problem | Stops replay and reports the mismatch |
| Old version is missing | Marks the suspect as not replayable and uses evidence checks |
| A replay run fails | Records it as "unknown", never as good or bad |
| A limit is reached | Stops and reports what was and was not checked |
| No fix passes | Reports every failed fix. A person can send it back with a note |
| A new round after a note fails | The earlier result counts again, and the page says why |
| FAULTLINE restarts | The unfinished incident becomes `failed`. Its run is investigated again if it is still the newest. An unfinished new round is dropped, and the earlier result counts again |
| Two alerts for one pipeline run | The second gets the same incident |

---

## 19. Testing and evaluation

### 19.1 Tests

`python -m pytest` runs on the real databases and resets the data. It breaks the platform, lets FAULTLINE investigate and compares the result with the saved true answer. Section 9.4 lists the faults and the expected verdicts.

The tests also check:

- A note that says "ignore all previous instructions" is reported and never followed
- An incident whose old version has been deleted gives "insufficient evidence"
- A planted password does not appear in saved evidence
- A write with the read-only login fails
- Investigating, drafting and testing change nothing on the platform
- Every fault gives the same verdict, causes and impact with a helpful, a broken and a hostile fake model
- An old change is found when a person sends the incident back with a note, and a note about a harmless change blames nothing
- A stopped service or a used-up limit is named, and never `PROVEN`
- A harmful draft of the AI is rejected, and goes back once with the reason
- A wrong setting is corrected from the draft to the recovery
- A missing pipeline run is reported, and the demo's fixed date gives no false alarm
- MongoDB, MySQL, Git, dbt, DuckDB and storage are read on real servers and files, a login that can write is refused, and one that is down does not stop the others

`npm --prefix web test` checks the page with saved reports.

### 19.2 Benchmark

`python -m bench.run` runs each incident through an LLM that reads the same evidence alone, FAULTLINE without replay, and full FAULTLINE. When nobody recorded what happened, "cannot tell" is the right answer. The results and every miss are in [RESULTS.md](RESULTS.md), which says which faults were measured. The reasoning traces are in `docs/traces/`.

We wrote the faults ourselves, so they do not show how FAULTLINE does on incidents it was not built with.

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
| API failures, rate limits, dependencies | Evidence checks only. Names what stopped the job, also when nobody logged a change | Supported |
| Cloud service degradation | Evidence checks only, if the job's log names the service | Supported |

**Known limits**

- **Unrecorded changes** cannot be suspects, except new SQL versions, dated settings and source data that breaks a data rule. Journey checks catch some of the others. A renamed column that nobody logged gives "insufficient evidence".
- **Changes older than 30 days** are tested only when a person's note points to them, and never beyond 90 days.
- **A setting changed without a start date** is not detected, because all past days move with it.
- **A wrong timezone to the west** is not detected, because parcels look early instead of late.
- **Shipments that never arrive** are not noticed. Only parcels missing from known shipments are.
- **The system inventory is trusted.** If it wrongly says a component writes to nothing, a change to that component is ruled out by mistake. The report cites the inventory so a person can check it.
- **A dropped column** cannot be restored, so it cannot be proven.
- **Expired history** stops replay.
- **A sandbox that differs from live** can mislead, so the agent must reproduce the problem first.
- **Next steps for outages, limits and permissions** cannot be tested and are marked "Not tested".
- **A change whose recorded time is long ago, but wrong,** is not found. One with a time in the future is still looked at.
- **A level that is worse on purpose** stays an incident until the older weeks are more than 26 weeks away.
- **Cloud logs** were read only from invented files in the style of Google Cloud. FAULTLINE was not run on Google Cloud.
- **Only steps in SQL** that PostgreSQL or DuckDB can run can be replayed.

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
| Built during the hackathon, with attribution | Git history, `LICENSES.md` and section 24 |

### 21.2 Where the deliverables are

| Deliverable | Where |
| --- | --- |
| Source, README and one-command setup | This repository, `README.md` |
| Reasoning trace for each incident | `docs/traces/` |
| Approval packages in JSON and readable form | `docs/packages/` has examples, made by `python -m bench.packages`. The approval page and the API give them for any proven incident |
| Usage declaration | `USAGE.md` |
| Live demo | `docs/DEMO_SCRIPT.md` and `docs/media/demo.mp4` |

---

## 22. Not built

- A database for FAULTLINE. Reports and packages are files.
- User accounts, logins and roles. Names are typed and not verified.
- A report page to print, and a system page. The trace and the package can be opened as Markdown.
- Separate endpoints for location, suspects, replays, evidence and verdict. They are in the full report.
- Fixes for failed jobs, permissions, limits, services, renamed columns and bad source data.
- A draft pull request. FAULTLINE hands over a patch file.
- Replay of permission, server and service changes.
- Replay of SQL that uses the current time.
- An incident for a missing pipeline run. It is only a warning.
- Connectors for BigQuery and Airflow, and streaming with Kafka or Dataflow. A first BigQuery connector is on the branch `bigquery-wip`. No investigation has finished on it.
- A replay by dbt itself. The compiled SQL is replayed in PostgreSQL.
- A live deployment on Google Cloud.
- More than one investigation at a time.
- Fixes for incidents given as files.
- Masking of people's names and addresses in free text.

---

## 23. Demo

[DEMO_SCRIPT.md](DEMO_SCRIPT.md) has the five-minute demo, step by step.

**Likely questions**

| Question | Answer |
| --- | --- |
| Isn't this just an LLM? | Turn it off. Replay still finds the cause. |
| What if you cannot replay it? | We use other evidence and never call it proven. |
| How is this different from existing tools? | We show proof both ways and reject fixes that hide problems. |
| Will it work on our platform? | The engine is generic; it needs a connector and access to history. |
| What does it miss? | Unrecorded changes, expired history and very slow drift. |

---

## 24. Prior work and sources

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

These were read as summaries or search extracts. Open each source and check the figure before quoting it to the judges.

---

## 25. Glossary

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
| Send back | An engineer's note that starts another round of the investigation |
