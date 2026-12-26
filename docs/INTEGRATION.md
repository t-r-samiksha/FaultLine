# Connecting a new system

**What works today:** pipelines whose steps are SQL, in PostgreSQL, dbt on PostgreSQL, or DuckDB. Another database needs its own connector and a sandbox that can run its SQL. **Every system needs one connector file, so a developer has to write some code.**

## Check a connection first

```
python -m faultline.connect --platform mini_fedex
```

It asks the platform and the sandbox real questions, and prints *ready*, *missing* or *not possible* for each part, and then the best verdict that is possible. It only reads. The page <http://127.0.0.1:8000/connect> shows the same result, and a list of every connector with how it was tested. "Not connected" is no problem: an investigation works without the others.

| Part | If it is missing |
| --- | --- |
| Read-only login | FAULTLINE does not start. It refuses a login that can write to any table |
| The number, with at least four earlier values for the same weekday | No verdict |
| The number as first published | A change that also rewrites past days can look normal |
| Pipeline runs | A failed job cannot be explained |
| Steps and what they read | No verdict |
| Earlier versions of SQL and settings | Changes of that kind cannot be proven |
| Change log | Only changes that the platform's own tables show can be named |
| Team notes | No verdict changes |
| Sandbox, on another server | Nothing can be proven. SUPPORTED at best |

## Three steps

1. **Give a read-only login.** Put its address in `.env`, for example `PLATFORM_DB_URL=...`. No page asks for a password.
2. **Add one connector file.** Copy `faultline/connectors/starter.py` and `tests/test_starter_connector.py`. Both work as they are, for a tiny shop. Change the queries, and add the class to `faultline/connectors/__init__.py`.
3. **Start** `python -m faultline.api --platform your_name`. The watcher sees every new run by itself. Your system can also tell FAULTLINE that a run has ended:

```
curl -X POST http://127.0.0.1:8000/api/v1/signals -H "Authorization: Bearer $MONITOR_TOKEN" -H "Content-Type: application/json" -d '{"signal_id": "run-1", "metric": "same_day_pct", "observed_at": "2030-03-11T22:05:00Z", "source": "your_name"}'
```

`MONITOR_TOKEN` comes from `.env`. FAULTLINE measures the number itself, so it trusts nothing else in the signal.

# The company's other systems

The connector of the main platform reads the number and its steps. Other systems only answer "what changed here?" and, where possible, how to undo it in the sandbox. Each answer is saved as its own evidence, with its own source, request and time. If one system is down, the investigation goes on without it, and the report names it.

| System | Address in `.env` | How it stays read-only |
| --- | --- | --- |
| MongoDB, the scanner platform | `CONNECT_SCANNERS=mongodb://USER:PASSWORD@HOST:PORT/DATABASE` | Asks for the rights of the login, tries a harmless write, and refuses if one is allowed |
| MySQL, the booking system | `CONNECT_BOOKINGS=mysql://USER:PASSWORD@HOST:PORT/DATABASE` | The same |
| Git or GitHub | `CONNECT_CODE=` a folder, or `https://github.com/OWNER/REPOSITORY` | Only commands and requests that read. No key |
| S3-compatible storage | `CONNECT_STORAGE=s3://KEY:SECRET@HOST:PORT/BUCKET` | Tries a harmless write, and refuses if it is allowed |

`connectors.env` holds these for the local demo, and the example incidents are put in the storage at the start. In Docker, `docker compose --env-file connectors.env up --build` starts the servers too. They need about 1.4 GB of memory at most, and every port is open to this computer only.

**What each one can and cannot do**

- **MongoDB.** Undoes the setting that decides when scanners send their events. For other settings it says that they cannot be replayed. It reads at most 200,000 events.
- **MySQL.** Undoes a changed service code. Other changes end as SUPPORTED at best.
- **Git and GitHub.** Finds the commit whose file is exactly the SQL that ran, with author, time, message and diff. If no commit fits, it says so. GitHub without a key allows about 60 questions an hour.
- **Storage.** Lists incident folders on the page "Open files", and takes missing input tables from the archive.

## The same pipeline in dbt and DuckDB

These two are main platforms, so they are chosen with `--platform`.

```
python manage_dbt.py setup                          (needs Docker: dbt runs in its own small image)
python manage_dbt.py break station_merge
python -m faultline.investigate --platform mini_fedex_dbt

pip install -r requirements-connectors.txt
python manage.py break station_merge
python manage_duckdb.py
python -m faultline.investigate --platform mini_fedex_duckdb
```

- **dbt.** Versions, lineage, runs and errors come only from `manifest.json` and `run_results.json`. The company must keep both files of every run. The replay runs the compiled SQL in PostgreSQL, not dbt itself.
- **DuckDB.** The file is opened read-only, and the replay runs in a second, temporary file. The engine does not know which database is used. DuckDB rounds a half to another side than PostgreSQL, so one of our days shows 96.0 and not 96.1.

Not built: BigQuery and Airflow. A first BigQuery connector is on the branch `bigquery-wip`. No investigation has finished on it, so it is not listed as working.

# How the second company went

We tested this with **Demo Courier**, a second invented company. It was built apart from FAULTLINE, with other table names, other words, SQL builds named by a hash instead of a number, and another main number: the share of parcels delivered on the first visit. It is only here to prove that the engine is not tied to one company; the demo does not use it.

## How it went

| Measured | Result |
| --- | --- |
| Lines of the engine (`faultline/engine/`) changed for it | **0** |
| Lines of Demo Courier changed for it | **0** |
| Its connector, `faultline/connectors/demo_courier.py` | 281 lines, with comments and empty lines |
| Code it shares with the Mini FedEx connector, `postgres.py` | 229 lines. Most of it was moved out of the Mini FedEx connector, which became shorter |
| Other files changed | The command, API and watcher now take the platform as a setting. The report and the page name it |
| Faults with the right answer | See [RESULTS.md](RESULTS.md) |

Check the first two yourself. The commit that added the connector is found by the first command, and the second must print nothing:

```
git log --oneline -- faultline/connectors/demo_courier.py
git diff COMMIT~1 COMMIT -- faultline/engine demo_courier
```

**What this does not show:** Demo Courier runs on PostgreSQL, like Mini FedEx, and the same people made both. A real platform, or one on another database, will be harder.

## Try it

```
docker compose -f demo_courier/docker-compose.yml up -d --wait
docker compose up -d --wait sandbox-db
python manage_demo_courier.py break double_tap
python -m faultline.investigate --platform demo_courier
```

The reset takes about a minute, because it runs its pipeline once for each of the 57 days. For the live page, start `python -m faultline.api --platform demo_courier`, or set `PLATFORM=demo_courier`.

## Step by step

1. **Ask for a read-only login.** FAULTLINE tries one harmless write at the start and refuses to run if it is allowed.
2. **Copy `faultline/connectors/starter.py`** and give the class a `name`, for commands, and a `title`, the company's name on the pages. `demo_courier.py` is a larger example, with settings and changes that nobody logged. For PostgreSQL, start from `PostgresConnector`: it brings the login check, one consistent snapshot, the exact text of every request, the watcher's look at the newest run, and the table names inside SQL.
3. **Name the number.** Write a query for `day, value`, and say which step makes it. Add a second number for "how many records were counted", so that records that disappear are noticed.
4. **Point to the history.** Where are the numbers as first published? Without such a record a change that also rewrites the past looks normal, and the report says that this was not checked.
5. **Describe the steps.** Give each step a few measurements for each day, such as rows for each 100 inputs.
6. **Translate the changes.** Turn releases, commits or tickets into rows with a layer, a target, a time, and a before and after. Also look for changes that nobody logged, such as a new row in a settings table.
7. **Say when a logged time is late.** If records from before the logged time already show a change of source data, set `rewrites`. Otherwise a change that somebody logged hours too late would be dropped, although it is the cause.
8. **Say how to undo them.** Return the earlier SQL, or a statement that puts an earlier setting back. For anything else, say that it cannot be undone. Never guess.
9. **Protect the IDs.** `copy_table` must replace customer or parcel numbers, or refuse to copy.
10. **Add the class to `CONNECTORS`** in `faultline/connectors/__init__.py`.
11. **Test it with a known fault and with a harmless change.** Copy `tests/test_starter_connector.py`. Also check that the platform's data is the same before and after.

Every function, with what it must return, is in [`faultline/connectors/base.py`](../faultline/connectors/base.py).

## What the platform must have

- Steps that are SQL, and that PostgreSQL can run in the sandbox.
- The earlier versions of its SQL and settings.
- A log of its pipeline runs, and a time for each change. A time that was logged too late is recognised only where the records themselves show it.

Without the first two, FAULTLINE cannot prove anything. It can then only compare other evidence and answer SUPPORTED at best.

## What was hard

- **Build names have no order.** The engine undoes the newest edit first, so the connector numbers the builds by the time they went live.
- **Only the main number is published.** For the other measurements of past days the connector must use the rebuilt tables. A change that rewrites the past in the same way in every step is therefore located by the main number and not by an earlier step.
- **Second visits.** A tap on the next day belongs to the same parcel, so counting taps by date alone would have mixed two days.
- **Two records of one change.** A setting appears in the release list and in the settings table. The connector joins them if the name, the new value and the time agree.

## What this connector cannot do

- Undo anything except SQL and business rules. Changes to access and servers end as SUPPORTED at best.
- Explain a real delay or a wrong clock, because we wrote no domain checks for Demo Courier. In such a case it answers INSUFFICIENT_EVIDENCE.
- Find source data that breaks a rule, such as an unknown tap result. The Mini FedEx connector can.
- Read team notes. Demo Courier has none.
- Follow a renamed column. It says that the rows are not safe to copy, and does not replay.
