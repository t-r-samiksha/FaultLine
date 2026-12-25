# FAULTLINE

When a business number is suddenly wrong and nothing has failed, FAULTLINE finds which changes broke it, and proves it by re-running the pipeline with those changes undone.

**The LLM suggests, our code proves, and a human decides.**

## Demo

[Watch the full demo with sound](docs/media/demo.mp4) (4:27, with [captions](docs/media/demo-captions.srt)). It shows real runs on invented data. The scripts that made it are in [video/](video/).

https://github.com/user-attachments/assets/d0813827-0a14-44eb-862e-eed4d3e23a1e

## The problem

A data platform turns millions of records into a few numbers that people act on. When a number drops, every job can still be green. Someone then reads change logs and logs by hand, and blames the change that looks suspicious.

That goes wrong when two changes are harmless alone and break the number only together. Neither team did anything wrong, so nobody finds it by reading.

## The proof

Our demo platform, **Demo Parcel Network** (`mini_fedex/` in the code), is a small invented parcel company. On 12 January 2027 its on-time number falls from 96.4% to 87.7%, with 0 failed jobs. Two changes went live that day: two stations got one new code, and someone simplified the SQL that looks up old codes. FAULTLINE re-runs the pipeline with each change in place and undone:

| | SQL change undone | SQL change in place |
| --- | --- | --- |
| **Station merge undone** | 96.4% normal | 96.4% normal |
| **Station merge in place** | 96.4% normal | **87.7% wrong** |

Only the two together break it. Verdict: **PROVEN**.

## Quick start

You need Docker Desktop, running, with about 3 GB of free disk space. The first start downloads images and takes a few minutes.

```
git clone https://github.com/t-r-samiksha/FaultLine.git
cd FaultLine
docker compose up --build
```

Open two pages:

- <http://127.0.0.1:8010>: the company, **Demo Parcel Network**. Book, scan and track parcels, run its pipeline, and see its on-time number.
- <http://127.0.0.1:8000/live>: FAULTLINE, which watches that company.

Then break the platform from a second terminal in the same folder:

```
docker compose run --rm platform break station_merge
```

The new investigation opens by itself and reaches PROVEN in under a minute after the fault is in. To stop: `Ctrl+C`, then `docker compose down` (add `-v` to delete the saved reports too).

- Other faults: `docker compose run --rm platform --help` and the [list below](#the-faults).
- Everything runs without an LLM. To turn it on, create a file `.env` in this folder before you start, with a free [Groq](https://console.groq.com) key: `LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-20b` and `LLM_API_KEY=...`

## How it works

```mermaid
flowchart LR
    P[(Company's platform)] -- "read-only login" --> C[Connector]
    W[Watcher] -- "a pipeline run ended" --> D
    C --> D[1 Detect<br>is the number unusual?]
    D --> L[2 Locate<br>first wrong step]
    L --> S[3 Suspects<br>every recent change]
    S --> R[4 Replay in a sandbox<br>with changes undone]
    R -->|still open| N[Next check, up to 3<br>the AI or a fixed order chooses]
    N --> V[5 Verdict<br>fixed rules]
    R --> V
    V --> I[6 Impact<br>records counted]
    I --> A[AI explains the verdict<br>in plain words]
    A --> H[A human decides]
```

1. **Detect.** Compares the newest number with the same weekday in the past eight weeks, as it was first published then. It also reports past days whose number has changed since.
2. **Locate.** Measures every pipeline step and finds the first one that differs, and what the bad records share.
3. **Suspects.** Lists every change of the last seven days, also those that nobody logged, and older ones (up to 30 days) that touch the same steps. It drops only what cannot matter, and says why.
4. **Replay.** Copies the inputs to a separate database, with record IDs replaced. There it re-runs the pipeline with changes undone, until it knows the smallest set that breaks the number.
5. **Verdict.** Fixed rules choose one of four. No model is involved.
6. **Impact.** Counts which records got the wrong result.

| Verdict | Means |
| --- | --- |
| PROVEN | The number breaks with these changes, and undoing them fixes it |
| SUPPORTED | Two or more independent checks point to one change, but replay could not prove it |
| NOT_CAUSED_BY_KNOWN_CHANGE | It stays wrong with every change undone, and the records explain why. For example, a real delay |
| INSUFFICIENT_EVIDENCE | We cannot tell. The report lists what is missing |

**The AI can choose what to check next. It never decides the verdict.** It reads the team's notes for changes that nobody logged, picks the next check from a fixed list while a case is still open, and writes the summary. Our code confirms each lead in the platform's own records and checks every number and evidence ID in the text.

## From cause to fix

On a proven incident, **Draft and review a fix** opens the approval page. FAULTLINE drafts fixes and tests each one in the sandbox with five tests. For the incident above:

| Fix | On-time | Late parcels it hides | Result |
| --- | --- | --- | --- |
| Put back the SQL from before the clean-up | 96.4% | 0 | Recommended |
| Use 12:00 as the default promise | **96.7%** | **6** | Rejected, although its number is better |

![The approval page after a person applied the patch](web/screenshots/approval-recovered.png)

A person approves one exact patch, downloads it and applies it (use the number of your incident): `python manage.py apply INC-0002.patch`. In Docker, from the folder with the patch: `docker compose run --rm -v "./INC-0002.patch:/fix.patch" platform apply /fix.patch`. FAULTLINE then only reads whether the number and the records are right again.

It drafts fixes for SQL and for settings, there is no login for the approval, and [section 11.7](docs/DOCUMENTATION.md#117-limits) lists the other limits.

Real packages, as FAULTLINE wrote them, are in [`docs/packages/`](docs/packages/README.md).

## Incidents given as files

For a system that you may not connect, open a folder or a ZIP: the page "Open files", or `python -m faultline.open_files incident_files/complete.zip`. With the SQL and the input tables FAULTLINE replays them in its sandbox, so a cause can be PROVEN. Without them it says which files would settle it. [`incident_files/template`](incident_files/template/README.md) shows the layout. If your files have other names, the AI or fixed rules suggest which file is what, and a person confirms it.

| Example | What it holds | Verdict |
| --- | --- | --- |
| `complete.zip` | A real export of a broken run, with SQL and tables | PROVEN |
| `logs_only` | Two logs | SUPPORTED |
| `messy` | Other names and formats, files missing, and an order to the AI in a chat | INSUFFICIENT_EVIDENCE, with what is missing |

## Results

We ran 21 incidents that **we wrote ourselves**: 16 on Demo Parcel Network and 5 on a second invented company. "Right" means the exact set of changes and no other, or "nothing is wrong" for a harmless day.

| | Right |
| --- | --- |
| A language model alone, reading the same evidence | 13 of 21 |
| FAULTLINE without replay | 9 of 21, and "cannot tell" for the other 12 |
| FAULTLINE | 21 of 21 |

The language model is a small, free one, and its answers change: an earlier run on the first 14 Demo Parcel Network incidents gave 7 right, this one 10. Every miss, and what the live model did well and badly, is in [docs/RESULTS.md](docs/RESULTS.md).

## Connect another system

Everything about a platform is in one file, its connector: how to read its numbers, steps, changes and jobs, and how to undo a change in the sandbox. The engine knows no platform.

We tried this with a second invented company, **Demo Courier**. Its connector has 266 lines, and no line of the engine changed. [docs/INTEGRATION.md](docs/INTEGRATION.md) has the steps, what was hard, and what that connector cannot do.

```
docker compose -f demo_courier/docker-compose.yml up -d --wait
python manage_demo_courier.py break double_tap
python -m faultline.investigate --platform demo_courier
```

This needs the [development setup](#develop). Demo Courier is only here to prove that the engine is not tied to one company. The demo does not use it.

It must be a platform whose steps are SQL that PostgreSQL can run, and which keeps the earlier versions of its SQL and settings. Without those, nothing can be undone.

## Safety

- **Read-only.** FAULTLINE has a login that can only read, and refuses to start if it can write. It never applies a fix.
- **Evidence.** Every claim links to a query that was really run and its result.
- **Text is data.** Instructions in logs and notes are reported and never followed. The demo data has one planted.
- **Secrets are masked** before anything is saved or sent to a model. Names and addresses are not recognised.
- **Local.** Every port is open to this computer only, and no container can control Docker.
- **Separate answers.** The program that breaks the platform is not in FAULTLINE's container.

## Limits

- Tested only on synthetic data and on faults that we wrote.
- It can prove only changes that it can undo: SQL, settings, column names and some source data. Permissions, servers and networks cannot be replayed, so those end as SUPPORTED at best.
- Pipelines that use the current time cannot be replayed reliably. It says so.
- It looks at the last 30 days of changes. It needs at least four earlier values for the same weekday.
- Two investigations never run at the same time.
- The page has no login, so do not open it to a network.

## The faults

`docker compose run --rm platform break NAME`, or `python manage.py break NAME` in the development setup.

| Name | What happens | Expected |
| --- | --- | --- |
| `station_merge` | A station merge and a SQL clean-up, together | PROVEN, two causes |
| `resent_batch` | A batch sent again with wrong times, and new SQL that keeps the newest copy | PROVEN, two causes |
| `wrong_timezone` | One station gets the wrong timezone | PROVEN |
| `renamed_column` | A source column is renamed, so a job fails | PROVEN |
| `new_scan_code` | One station sends a new code, so its parcels disappear | PROVEN |
| `earlier_promise` | New SQL lowers every day, including the past | PROVEN |
| `revoked_permission` | A job loses access to a table | SUPPORTED |
| `hub_storm` | A real delay at one hub | NOT_CAUSED_BY_KNOWN_CHANGE |
| `fast_clock` | A scanner's clock is 90 minutes fast | NOT_CAUSED_BY_KNOWN_CHANGE |
| `sleeping_cleanup` | An old, harmless change becomes harmful when two stations merge 12 days later | PROVEN, two causes |
| `sleeping_unlogged` | The same, but nobody logged the merge | PROVEN for the old change. It adds that an unlogged change may be involved |
| `merge_only`, `cleanup_only`, `resend_only`, `newest_only`, `same_sum` | Harmless changes | No incident |

## Develop

Python 3.12 or newer, and Node 22 or newer for the page.

```
python -m venv .venv
.venv\Scripts\Activate.ps1                          (Windows)   or   source .venv/bin/activate
pip install -r requirements.txt
docker compose up -d --wait platform-db sandbox-db
python manage.py setup
python -m mini_fedex_site                           (the company's website, port 8010)
python -m faultline.api                             (API and watcher, port 8000)
npm --prefix web install && npm --prefix web run dev      (page, port 5173)
```

| Command | Does |
| --- | --- |
| `python -m faultline.investigate` | One investigation in the terminal |
| `python -m faultline.connect` | Check the connection to a platform, and say which verdicts are possible |
| `python -m pytest` | All tests. Stop the API first, because they reset the data |
| `npm --prefix web test` | The page's tests |
| `python -m bench.run` | The benchmark |

## Files to read

| File | Holds |
| --- | --- |
| [docs/RESULTS.md](docs/RESULTS.md) | The benchmark, with every miss |
| [docs/traces/](docs/traces/README.md) | The full reasoning trace of every incident |
| [docs/INTEGRATION.md](docs/INTEGRATION.md) | How to connect another system |
| [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) | The whole design |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | A five-minute live demo |
| [USAGE.md](USAGE.md) | Models, prompts, tokens, cost and outside services |
| [LICENSE](LICENSE) | Our code is under the MIT licence |
| [LICENSES.md](LICENSES.md) | Every library and tool, with its licence |

## Team and credits

A two-person student team, for the IITM FedEx SMART Center Hackathon. Claude Code helped to write the code and the documents; see [USAGE.md](USAGE.md).

All data is synthetic and the companies in it are invented. FedEx does not use, test or endorse this project.
