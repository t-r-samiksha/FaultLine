<h1 align="center">FAULTLINE</h1>

<p align="center"><b>Finds which changes broke a business number, and proves it by running the pipeline again without them.</b></p>

<p align="center">
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-1D4FA3"></a>
  <img alt="Python 3.12 or newer" src="https://img.shields.io/badge/python-3.12%2B-1D4FA3">
  <a href="https://github.com/t-r-samiksha/FaultLine/tags"><img alt="Version 0.5.0" src="https://img.shields.io/badge/version-0.5.0-1D4FA3"></a>
  <img alt="Access: read-only" src="https://img.shields.io/badge/access-read--only-0B6E4F">
</p>

<p align="center">
  <a href="https://t-r-samiksha.github.io/FaultLine/">Website</a> &nbsp;|&nbsp;
  <a href="#quick-start">Quick start</a> &nbsp;|&nbsp;
  <a href="docs/INTEGRATION.md">Integration guide</a> &nbsp;|&nbsp;
  <a href="docs/FAULTLINE_Design_Document.pdf">Design document</a> &nbsp;|&nbsp;
  <a href="docs/RESULTS.md">Results</a>
</p>

<p align="center">
  <a href="https://drive.google.com/file/d/1yuo-d7I4q6QxYeS1V_kGu4FSRahrDVbO/view?usp=sharing"><img alt="Play the video: FAULTLINE in five minutes" src="docs/images/video.png" width="760"></a><br>
  <a href="https://drive.google.com/file/d/1yuo-d7I4q6QxYeS1V_kGu4FSRahrDVbO/view?usp=sharing"><b>Watch the video</b></a> (5 minutes)
</p>

## Why

A data platform turns millions of records into a few numbers that people act on. When a number is suddenly wrong, every job can still be green. Someone then reads logs by hand, and blames the change that looks suspicious.

That goes wrong when two changes are harmless alone and break the number only together. Neither team made a mistake, so nobody finds it by reading. FAULTLINE does not guess. It runs the pipeline again on a private copy, with each change in place and undone:

| | Change B undone | Change B in place |
| --- | --- | --- |
| **Change A undone** | normal | normal |
| **Change A in place** | normal | **wrong** |

**The LLM suggests, our code proves, and a human decides.**

## Features

- **Starts by itself** when a pipeline run ends, and stays quiet when the number is normal.
- **Proves the cause** by replay, also when several changes do harm only together.
- **Shows its evidence.** Every claim links to a query that was really run and its result.
- **Counts the records** that got a wrong result, and keeps them apart from the ones that really were bad.
- **Tests every fix** in five ways, and rejects one that only makes the number look right.
- **Never applies anything.** It can only read. A person approves a fix, and your team applies it.
- **Remembers.** It checks new SQL against every solved incident before it goes live.
- **Says when it does not know**, and lists what is missing.
- **Works without an LLM**, with the same verdicts.

<p align="center"><img alt="An incident in FAULTLINE: the headline, the step where it goes wrong, the proof and the impact" src="docs/images/incident.png" width="760"></p>

## Quick start

You need Python 3.12 or newer, Git, Docker for the sandbox, and a login to your database that **can only read**.

**1. Install**, in an empty folder of your own.

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows
source .venv/bin/activate         # Linux and macOS
python -m pip install "git+https://github.com/t-r-samiksha/FaultLine"
```

Always use the full address: the short name on PyPI may belong to somebody else.

**2. Connect.** FAULTLINE looks at your tables and writes `company_connector.py` with marked guesses, which you correct. It also makes a sandbox.

```bash
faultline new-connector
docker compose -f faultline_sandbox/docker-compose.yml up -d --wait
```

**3. Check and start.** The check says what is ready, what is missing, and which verdicts are possible. Then open <http://127.0.0.1:8000>.

```bash
faultline check
faultline start
```

[Connect your first company in 30 minutes](docs/INTEGRATION.md#connect-your-first-company-in-30-minutes) has every step.

## The connector

One file in your own code says what you have, in 30 to 60 lines. FAULTLINE writes all other queries, and nothing inside FAULTLINE changes.

```python
class Connector(SqlCompany):                    # DuckDbCompany for a DuckDB file
    name, title, schemas = "shop", "Example Shop", ["shop"]
    default_url = os.getenv("PLATFORM_DB_URL", "")
    number = TheNumber("revenue", "Revenue", step="daily", kind="amount", unit="EUR", bad="lower",
                       sql="SELECT ordered_on AS day, revenue AS value FROM daily")
    records = Records("orders", good="paid", bad="unpaid", groups=["country"], step="order_payment", sql="...")
    steps = Steps("SELECT step, version, body AS sql FROM sql_versions")
    runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at FROM runs")
    changes = Changes("SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at, country FROM releases")
    copies = {"orders": Copy(private=["order_no"], day="ordered_on"), "tax_rates": Copy()}
    undo = [Setting("tax_rates", "rate", keys={"country": "country"})]
```

[The short connector](docs/INTEGRATION.md#the-short-connector) has the complete file and explains each part.

| Works with | |
| --- | --- |
| Pipelines | SQL steps in PostgreSQL, dbt on PostgreSQL, or DuckDB |
| Changes | Your own change log, Git, dbt, MongoDB, MySQL |
| Incidents as files | [Folders, ZIP files or S3-compatible storage](docs/INTEGRATION.md#other-databases-and-systems), without a connector |

Your platform must keep the earlier versions of its SQL and settings. Without them, nothing can be undone.

## Commands

| Command | Does |
| --- | --- |
| `faultline new-connector` | Makes a starter connector, its test and a sandbox in this folder |
| `faultline check` | Tests the connection, and says which verdicts are possible |
| `faultline start` | Runs the watcher and the web page, on this computer only |
| `faultline investigate` | Looks at the newest number once |
| `faultline fix INC-0007` | Drafts and tests fixes for a proven incident |
| `faultline check-change STEP FILE.sql` | Tests a step's new SQL before it goes live. Ends with an error when it finds a known problem, so it fits in a CI job |
| `faultline again` | Investigates an incident again, with an engineer's note |
| `faultline open-files` | Investigates an incident that was given as files |

**The LLM is optional.** To turn it on, put a free [Groq](https://console.groq.com) key in `.env`: `LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-20b` and `LLM_API_KEY=...`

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
    I --> F[7 Fixes<br>each tested on a copy]
    F --> H[A human decides<br>and applies]
    H --> M[8 Recovery and memory<br>is it right again?]
```

1. **Detect.** Compares the newest number with the same weekday in the past eight weeks, as it was first published then.
2. **Locate.** Measures every step and finds the first one that differs, and what the bad records share.
3. **Suspects.** Lists every change of the last seven days, and older ones (up to 30 days) that touch the same steps. It also finds new SQL that nobody logged.
4. **Replay.** Copies the inputs to a separate database, with record IDs replaced, and runs the pipeline with changes undone until it knows the smallest set that breaks the number.
5. **Verdict.** Fixed rules choose one of four. No model is involved.
6. **Impact.** Counts which records got the wrong result.
7. **Fixes.** Tests each possible fix on a copy, and rejects a fix that only makes the number look right. A person approves one and applies it.
8. **Recovery and memory.** Reads whether the number and the records are right again. It remembers the mistake, and can check new SQL for it before it goes live.

| Verdict | Means |
| --- | --- |
| PROVEN | The number breaks with these changes, and undoing them fixes it |
| SUPPORTED | Two or more independent checks point to one change, but replay could not prove it |
| NOT_CAUSED_BY_KNOWN_CHANGE | It stays wrong with every change undone, and the records explain why. For example, a real delay |
| INSUFFICIENT_EVIDENCE | We cannot tell. The report lists what is missing |

**The AI never decides the verdict.** It reads the team's notes for changes that nobody logged, writes a first suspicion that our code then tests, picks the next check from a fixed list, and writes the summary. Our code checks every number and evidence ID in its text. With the AI off, the verdicts are the same.

## Results

30 incidents, all made by us on two invented companies. They show what each part adds, and not how it would do at a real company. "Right" means the exact set of changes and no other, or "nothing is wrong" for a harmless day.

<!-- readme -->
| Right | Example Ferries, the invented company of our tests | Tadam, built separately by one of us, in its own repository |
| --- | --- | --- |
| LLM alone | 7 of 22 | 6 of 8 |
| FAULTLINE without replay | 10 of 22 | 3 of 8 |
| FAULTLINE | 21 of 22 | 7 of 8 |
<!-- end -->

[docs/RESULTS.md](docs/RESULTS.md) has every case and every miss.

## Safety

- **Read-only.** It has a login that can only read, and never applies a fix.
- **Evidence.** Every claim links to a query that was really run and its result.
- **Text is data.** Instructions in logs and notes are reported and never followed.
- **Secrets are masked** before anything is saved or sent to a model. Card numbers, phone numbers and emails too. Names and addresses are not recognised.
- **Local.** Every port is open to this computer only, and no container can control Docker.

## Limits

- Tested only on synthetic data, and on incidents that we wrote.
- It can prove only changes that it can undo: SQL, settings, column names and some source data. Permissions, servers and networks end as SUPPORTED at best.
- One patch changes one step. When two separate causes are in two steps, each fix is tested alone and rejected, and a person must combine them.
- Pipelines that use the current time cannot be replayed reliably. It says so.
- It looks at the last 30 days of changes. An engineer's note can lead to an older one. It needs at least four earlier values for the same weekday.
- Two investigations never run at the same time.
- A small change on purpose, made together with a mistake, is shown as "Also did harm" when it gives records another result. It cannot know what a change was meant to do.
- If everything was wrong already when it first looked, it takes those numbers for the usual ones.
- The page and the approval have no login, so do not open them to a network.

## Documentation

| Page | Holds |
| --- | --- |
| [Integration guide](docs/INTEGRATION.md) | How to connect a company or another system |
| [Inside FAULTLINE](docs/INSIDE.md) | How it works inside, and how to add a check or a database |
| [Full design](docs/DOCUMENTATION.md) | Every decision, rule and format |
| [Results](docs/RESULTS.md) | The benchmark, with every miss |
| [Traces](docs/traces/README.md) and [approval packages](docs/packages/README.md) | Real examples, one for each kind of incident |
| [Usage](USAGE.md) | Models, prompts, tokens, cost and outside services |

## Develop

Python 3.12 or newer, and Node 22 or newer for the page.

```bash
git clone https://github.com/t-r-samiksha/FaultLine.git
cd FaultLine
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows
source .venv/bin/activate         # Linux and macOS
pip install -r requirements.txt -r requirements-connectors.txt
pip install -e .
docker compose up -d --wait sandbox-db
docker compose -f tests/docker-compose.yml --profile more up -d --wait
python -m pytest
npm --prefix web install && npm --prefix web test
```

| Folder | Holds |
| --- | --- |
| `faultline/` | The framework, and the only folder that is installed |
| `web/` | The source of the page. After a change, run `npm --prefix web run build:package` |
| `tests/`, `bench/` | The tests and the benchmark, with their own invented companies |
| `incident_files/` | Examples of incidents given as files |
| `docs/` | The documents |

## Try it with an example company

You do not need this part to use FAULTLINE. It is only here to understand it, before you connect your own system. [Tadam](https://github.com/trsanjith07-ops/tadam) is an invented parcel company with its own repository, website, staff pages and pipeline. All its data is synthetic.

You need Docker Desktop, running, and about 3 GB of free disk space. In a clone of this repository:

```bash
docker compose up --build
```

<details>
<summary><b>Break it, and watch FAULTLINE find the cause</b></summary>

| Page | What it is |
| --- | --- |
| <http://127.0.0.1:8030> | Tadam's website. Track the parcel `TDM000073177` |
| <http://127.0.0.1:8030/staff> | Tadam's staff pages. Operations: `meera@tadam.example`, password `local-demo-meera`. Engineer: `arun@tadam.example`, password `local-demo-arun` |
| <http://127.0.0.1:8000/live> | FAULTLINE, which watches every run of Tadam's pipeline by itself |

1. As **Meera**: **Stations**, **Merge two stations**, Guindy and Velachery, name `Guindy Velachery`, code `GVY`. Then **Close the day**. FAULTLINE says that the number is normal.
2. As **Arun**, in a private window: **Pipeline**, **Parcel promises**, **Open draft**, **Check**, **Deploy**. Then **Run now**. Every step finishes, and on-time delivery falls from 97% to 88%.
3. Look at FAULTLINE. It has started by itself, and a few seconds later it says PROVEN and names both changes.
4. On its page: turn each change off and on with **Try it**, read the notebook, and open **Draft and test a fix**. Approve one, and FAULTLINE shows what to copy and where. It never changes Tadam.
5. As **Arun**, deploy the approved SQL on the same pipeline page and run again. FAULTLINE shows **Recovered**.

</details>

To stop: `Ctrl+C`, then `docker compose down`. Add `-v` to start again with fresh data.

## Team, licence and credits

Made by Team CodeX, T R Samiksha and T R Sanjith, for the IITM FedEx SMART Center Hackathon. Claude Code helped to write the code and the documents, and to film and edit the video; see [USAGE.md](USAGE.md).

The code is under the [MIT licence](LICENSE). [LICENSES.md](LICENSES.md) lists every library and tool. All data is synthetic and the companies in it are invented. FedEx does not use, test or endorse this project.
