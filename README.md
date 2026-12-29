# FAULTLINE

When a business number is suddenly wrong and no job has failed, FAULTLINE finds which changes broke it, and proves it by running the pipeline again without them. It only reads. It is a framework: a company connects it with one file.

**The LLM suggests, our code proves, and a human decides.**

[Website](https://t-r-samiksha.github.io/FaultLine/) | [Design document (4 pages)](docs/FAULTLINE_Design_Document.pdf)

## The problem

A data platform turns millions of records into a few numbers that people act on. When a number drops, every job can still be green. Someone then reads logs by hand, and blames the change that looks suspicious.

That goes wrong when two changes are harmless alone and break the number only together. Neither team did anything wrong, so nobody finds it by reading.

## The proof

[Tadam](https://github.com/trsanjith07-ops/tadam) is a demo parcel company with its own website, staff pages and pipeline. One evening two of its stations become one, and the number stays at 97%. The next day an engineer simplifies a query. Every check is green, every step finishes, and on time falls to 88%. FAULTLINE runs the pipeline again on copies, with each change in place and undone:

| | New SQL undone | New SQL in place |
| --- | --- | --- |
| **Merge undone** | normal | normal |
| **Merge in place** | normal | **wrong** |

Only the two together break it. Verdict: **PROVEN**, both. Then it tests fixes, and rejects one that makes the number look better but hides late parcels.

## See it on Tadam

You need Docker Desktop, running, and about 3 GB of free disk space. The first start takes a few minutes.

```
git clone https://github.com/t-r-samiksha/FaultLine.git
cd FaultLine
docker compose up --build
```

This builds Tadam from one fixed commit of its own repository and starts FAULTLINE beside it. No file has to be edited.

| Page | What it is |
| --- | --- |
| <http://127.0.0.1:8030> | Tadam's website. Track the parcel `TDM000073177` |
| <http://127.0.0.1:8030/staff> | Tadam's staff pages. Operations: `meera@tadam.example`, password `local-demo-meera`. Engineer: `arun@tadam.example`, password `local-demo-arun` |
| <http://127.0.0.1:8000/live> | FAULTLINE, which watches every run of Tadam's pipeline by itself |

Then break it, as two teams that each do their normal work:

1. As **Meera**: **Stations**, **Merge two stations**, Guindy and Velachery, name `Guindy Velachery`, code `GVY`. Then **Close the day**. FAULTLINE says that the number is normal.
2. As **Arun**, in a private window: **Pipeline**, **Parcel promises**, **Open draft**, **Check**, **Deploy**. Then **Run now**.
3. Look at FAULTLINE. It has started by itself, and a few seconds later it says PROVEN and names both changes.
4. On its page: turn each change off and on with **Try it**, read the notebook, and open **Draft and review a fix**. Approve one, and FAULTLINE shows what to copy and where. It never changes Tadam.
5. As **Arun**, deploy the approved SQL on the same pipeline page and run again. FAULTLINE shows **Recovered**.

To stop: `Ctrl+C`, then `docker compose down`. Add `-v` to start again with fresh data.

Everything works without an LLM. To turn it on, put a free [Groq](https://console.groq.com) key in a file `.env` before you start: `LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-20b` and `LLM_API_KEY=...`

## Install

FAULTLINE is a Python package. It needs Python 3.12 or newer, Git, and Docker for the sandbox:

```
python -m pip install "git+https://github.com/t-r-samiksha/FaultLine"
```

Always use the full address: the short name on PyPI may belong to somebody else.

## Connect your company in 3 steps

1. **Give it a login that can only read.** FAULTLINE refuses to start with one that can write.
2. **Run `faultline new-connector`.** It looks at your tables and writes one file with marked guesses, which you correct. The file says what you have, in 30 to 60 lines, and FAULTLINE writes the queries. The page **Connect** does the same.
3. **Run `faultline check`, then `faultline start`.** The check says what is ready, what is missing, and which verdicts are possible. Then open <http://127.0.0.1:8000>.

The file stays in your own code. FAULTLINE knows no company: a test fails when a company's word appears in it. [Connect your first company in 30 minutes](docs/INTEGRATION.md#connect-your-first-company-in-30-minutes) has every step.

Your platform must keep the earlier versions of its SQL and settings, and its steps must be SQL that PostgreSQL or DuckDB can run. Without those, nothing can be undone. Changes can also come from MongoDB, MySQL, Git and dbt, and incidents from [folders, ZIP files or S3-compatible storage](docs/INTEGRATION.md#other-databases-and-systems).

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
3. **Suspects.** Lists every change of the last seven days, also new SQL that nobody logged when the connector lists the versions and the runs, as every short connector does, and older ones (up to 30 days) that touch the same steps.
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

Every incident here was made by us, so this shows what each part adds, and not how it would do at a real company. "Right" means the exact set of changes and no other, or "nothing is wrong" for a harmless day.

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

## Develop

Python 3.12 or newer, and Node 22 or newer for the page.

```
python -m venv .venv
.venv\Scripts\Activate.ps1                          (Windows)   or   source .venv/bin/activate
pip install -r requirements.txt -r requirements-connectors.txt
pip install -e .
docker compose up -d --wait sandbox-db
docker compose -f tests/docker-compose.yml --profile more up -d --wait
python -m pytest
npm --prefix web install && npm --prefix web test
```

The tests use an invented ferry company, with 22 incidents, in `tests/fleet.py` and `tests/fleet_faults.py`. After a change in `web/`, run `npm --prefix web run build:package`. It builds the page that is installed with the package.

| File | Holds |
| --- | --- |
| [docs/RESULTS.md](docs/RESULTS.md) | The benchmark, with every miss |
| [docs/traces/](docs/traces/README.md), [docs/packages/](docs/packages/README.md) | Real reasoning traces and approval packages, one for each kind of incident |
| [docs/INTEGRATION.md](docs/INTEGRATION.md) | How to connect a company or another system |
| [docs/INSIDE.md](docs/INSIDE.md) | How FAULTLINE works inside, and how to add a check or a database |
| [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) | The whole design |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | A five-minute live demo |
| [USAGE.md](USAGE.md) | Models, prompts, tokens, cost and outside services |
| [LICENSE](LICENSE), [LICENSES.md](LICENSES.md) | Our code is under the MIT licence. Every library and tool, with its licence |

The demo companies of the earlier versions, their website and the old video are in the version [`with-demo-companies`](https://github.com/t-r-samiksha/FaultLine/tree/with-demo-companies).

## Team and credits

A two-person student team, for the IITM FedEx SMART Center Hackathon. Claude Code helped to write the code and the documents; see [USAGE.md](USAGE.md).

All data is synthetic and the companies in it are invented. FedEx does not use, test or endorse this project.
