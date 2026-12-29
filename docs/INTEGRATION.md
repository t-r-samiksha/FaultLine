# Connect your own system

FAULTLINE is a Python package. You install it, write **one connector file in your own code**, and change nothing inside FAULTLINE.

**What works today:** pipelines whose steps are SQL, in PostgreSQL, dbt on PostgreSQL, or DuckDB. A developer has to write some Python and SQL. [What does not work yet](#what-does-not-work-yet) is at the end.

- [Connect your first company in 30 minutes](#connect-your-first-company-in-30-minutes)
- [Install and start](#install-and-start)
- [What your platform must have](#what-your-platform-must-have)
- [The short connector](#the-short-connector)
- [The full connector](#write-the-connector)
- [Undo a change](#undo-a-change)
- [From cause to recovery](#from-cause-to-recovery)
- [Other databases and systems](#other-databases-and-systems)
- [How it went for other companies](#how-it-went-for-other-companies)
- [What does not work yet](#what-does-not-work-yet)

## Connect your first company in 30 minutes

You need Python 3.12 or newer, Docker, and a login to your PostgreSQL database that **can only read** ([how to make one](#install-and-start), step 3). A DuckDB file works too. Your pipeline's steps must be SQL that is kept in a table, with a table of its runs.

**1. Install** (3 minutes), in an empty folder.

```
python -m venv .venv
.venv\Scripts\Activate.ps1                          (Windows)   or   source .venv/bin/activate
python -m pip install "git+https://github.com/t-r-samiksha/FaultLine"
```

For a DuckDB file, install `"faultline[duckdb] @ git+https://github.com/t-r-samiksha/FaultLine"` instead.

**2. Let FAULTLINE look at your tables** (2 minutes).

```
faultline new-connector
```

It asks for the address with the read-only login. It reads the names of your tables and columns and a few rows, and writes `company_connector.py`. No value from your records goes into the file. It also says what it found and what it did not find.

**3. Read the file** (15 minutes). It has seven parts, and [the short connector](#the-short-connector) explains each one.

- `GUESS`: we think this is right. Check it, correct it, and delete the mark.
- `CHANGE`: we did not find it. Write it. The mark says what it is good for.

Look at three things with care: that a **good** and a **bad** record are the right way round, that `records` leaves out what your number does not count, and that **every private column is in `copies`**.

**4. Start the sandbox** (3 minutes, the first time it downloads PostgreSQL). For a DuckDB file you can skip this.

```
docker compose -f faultline_sandbox/docker-compose.yml up -d --wait
```

**5. Check** (5 minutes). Repeat it until you are satisfied. For each part that is missing it says what it is good for, what to write, and an example.

```
faultline check
```

The most important line is **Test run in the sandbox**. When it is ready, FAULTLINE has run your own SQL on a copy and got exactly your number.

**6. Start**, and open <http://127.0.0.1:8000/>.

```
faultline start
```

**What to add next:** `undo` for your settings, so that a changed setting can be proven, and `checks`, which show the first step that goes wrong.

## Install and start

You need Python 3.12 or newer, Git, and Docker for the sandbox. You do not need Node.

**1. Install, in your own folder.** Always use the full address. The short name `faultline` on PyPI may belong to somebody else.

```
python -m venv .venv
.venv\Scripts\Activate.ps1                          (Windows)   or   source .venv/bin/activate
python -m pip install "git+https://github.com/t-r-samiksha/FaultLine"
```

This installs only the framework and its web page: no demo company, no test data. Libraries for other systems are extras, for example `"faultline[mongodb,mysql] @ git+https://github.com/t-r-samiksha/FaultLine"`. The extras are `mongodb`, `mysql`, `duckdb` and `s3`.

**2. Make the starter files.**

```
faultline new-connector
```

| File | What it is |
| --- | --- |
| `company_connector.py` | A first [short connector](#the-short-connector), with guesses from your tables. `--full` writes the long example with every function instead |
| `test_company_connector.py` | Tests that only read. Run them with `python -m pytest` |
| `faultline_sandbox/` | A second, empty PostgreSQL in Docker, where the replay runs |
| `.env` | The settings. Never put it in Git |

Nothing that is already there is replaced. `faultline new-connector other_name` uses another file name. The command asks for the read-only login, so make it first (step 3). Without one, press Enter, and every part is left for you to write. `--look` takes the login from `.env` instead of asking.

**3. Give a read-only login**, in `.env`. FAULTLINE tries one harmless write at every start, and refuses a login that can write to any table in your schemas. `faultline check` looks at every table of the database. For PostgreSQL:

```sql
CREATE ROLE faultline_reader LOGIN PASSWORD 'choose one';
-- with several schemas, repeat this for each one
GRANT USAGE ON SCHEMA your_schema TO faultline_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA your_schema TO faultline_reader;
-- if the pipeline drops and creates its tables, so that the new ones can be read too:
ALTER DEFAULT PRIVILEGES FOR ROLE your_pipeline_login IN SCHEMA your_schema GRANT SELECT ON TABLES TO faultline_reader;
```

| Setting | Holds |
| --- | --- |
| `FAULTLINE_CONNECTOR` | `module:Class`, such as `company_connector:Connector`. The module is looked for in the current folder and in the installed packages. There is no default |
| `PLATFORM_DB_URL` | `postgresql://faultline_reader:PASSWORD@HOST:PORT/DATABASE` |
| `SANDBOX_DB_URL` | The sandbox. `new-connector` fills it in |
| `MONITOR_TOKEN` | Optional. A secret of your choice, so that your own monitoring may send a signal |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Optional. Without them everything runs without AI |

FAULTLINE reads `.env` from **the folder where you start it**, and writes its reports to `runs/` there. A value that is already in the environment wins.

**4. Start the sandbox.**

```
docker compose -f faultline_sandbox/docker-compose.yml up -d --wait
```

If port 5435 is taken, set `SANDBOX_PORT` before this command, and use the same port in `SANDBOX_DB_URL`.

**5. Read and correct** `company_connector.py`, at every place marked GUESS or CHANGE. The next sections explain them.

**6. Check, and start.**

```
faultline check        asks real questions and prints ready, missing or not possible, and the best verdict that is possible
faultline start        runs the watcher and the page, http://127.0.0.1:8000/
```

**The test run.** The line "Test run in the sandbox" runs the SQL that your pipeline used last, once, on copies, and compares every watched number with your platform. Only if they are the same does the check say that PROVEN is possible. If not, the line names the step and what the database said, for example:

```
MISSING       Test run in the sandbox: The sandbox could not run the pipeline. punctual stopped with: ERROR: schema "ops" does not exist
```

The usual reasons are something that the sandbox does not have (your own functions, types and extensions, or a table that the SQL reads in a way we do not see) or a `copy_table` that leaves rows or columns out. The check shows that the current SQL can be replayed. It does not test your `undo`. An investigation that cannot run a step says the same in its report, and never says PROVEN.

If the connector is missing or incomplete, both say exactly what is wrong: no setting, no such module, no such class, or the names of the missing functions. `faultline start` still shows the page then, with the next step.

> **The page has no login, and neither has the approval of a fix.** `faultline start` listens on 127.0.0.1, so only this computer can open it. Do not open it to a network, and do not put a public proxy in front of it. Names are typed and not verified.

The watcher sees every new pipeline run by itself. Your system can also say that a run has ended:

```
curl -X POST http://127.0.0.1:8000/api/v1/signals -H "Authorization: Bearer $MONITOR_TOKEN" -H "Content-Type: application/json" -d '{"signal_id": "run-1", "metric": "same_day_pct", "observed_at": "2030-03-11T22:05:00Z", "source": "your_company"}'
```

`metric` and `source` are the connector's `main_metric` and `name`. FAULTLINE measures the number itself, so it trusts nothing else in the signal.

| More commands | |
| --- | --- |
| `faultline investigate` | Look at the newest number once, in the terminal |
| `faultline fix INC-0001` | Draft and test fixes for a proven incident |
| `faultline check-change STEP FILE.sql` | Before a change goes live: run it on today's data and on every solved incident |
| `faultline again INC-0001 --name NAME --note TEXT` | Investigate again with what an engineer knows |
| `faultline open-files FOLDER_OR_ZIP` | An incident given as files. This needs no connector |

## What your platform must have

| Part | If it is missing |
| --- | --- |
| Read-only login | FAULTLINE does not start |
| The number for each day, with at least four earlier values for the same weekday | No verdict |
| Steps that are SQL, and what each step reads | No verdict |
| Earlier versions of the SQL and of the settings | Changes of that kind cannot be PROVEN |
| A record of the pipeline's runs, with the version that each step used | A failed job cannot be explained, and the watcher sees no new run |
| A list of changes with their times | Only changes that you can find in other tables can be named |
| The numbers as first published | A change that also rewrites past days can look normal |
| Sandbox, on another server | Nothing can be proven. SUPPORTED at best |

**The number can be** a percentage, a rate from 0 to 1, a count, an amount such as money, or a duration. It is compared with the same weekday in the past eight weeks. A percentage is unusual when it moved by at least 2 points, and the other kinds when they moved by at least 2% of what is normal, and in each case by more than four times the normal variation. The records behind the number must be good or bad.

## The short connector

You say **what you have**, and FAULTLINE writes all other queries: the bad records, the groups, the first bad one, the impact and the history. This is a complete one:

```python
import os

from faultline.connectors.company import Changes, Copy, Records, Runs, SqlCompany, Setting, Steps, TheNumber

class Connector(SqlCompany):                    # DuckDbCompany for a DuckDB file
    name, title, schemas = "shop", "Example Shop", ["shop"]
    default_url = os.getenv("PLATFORM_DB_URL", "")
    number = TheNumber("revenue", "Revenue", step="daily", kind="amount", unit="EUR", bad="lower",
                       sql="SELECT ordered_on AS day, revenue AS value FROM daily")
    records = Records("orders", good="paid", bad="unpaid", groups=["country"], priority="tier", important="business", step="order_payment", sql="""
SELECT o.ordered_on AS day, o.order_no AS record, o.ordered_at AS happened_at, o.tier, o.country,
       CASE WHEN r.order_no IS NULL THEN 'missing' WHEN r.paid THEN 'good' ELSE 'bad' END AS result
FROM orders o LEFT JOIN order_payment r ON r.order_no = o.order_no""")
    steps = Steps("SELECT step, version, body AS sql FROM sql_versions")
    runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at, message FROM runs")
    changes = Changes("SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at, country FROM releases")
    copies = {"orders": Copy(private=["order_no"], day="ordered_on"), "tax_rates": Copy()}
    undo = [Setting("tax_rates", "rate", keys={"country": "country"})]
```

| Part | What to write |
| --- | --- |
| `number` | `day, value`, one row for each day. `step` is the pipeline step that makes it. `kind`: percent, rate, count, amount or duration |
| `records` | One row for **each record that is due**, also one without a result: `day, record, result, happened_at`, and every column that `groups`, `priority` and `value` name. `result` is `good`, `bad` or `missing`. `step` is the one that gives each record its result. This query also runs in the sandbox |
| `steps` | `step, version, sql`: **every** version that you kept, not only the newest. A version that ran and that nobody logged is found by comparing them with `runs`, and becomes a suspect by itself. The name of a step is the name of the table that it makes |
| `runs` | One row for each step of each run: `run, step, version, status, started_at, finished_at`. Better with `message` (the error), `account` and `day` (the newest day that the run counted). If your words for a state are not success, failed and skipped, add `success="done", failed="broken", ended=("done", "broken")` |
| `changes` | `ref, layer, target, summary, before_ref, after_ref, effective_at`, and any column that `undo` needs. For SQL the layer is `code`, the target is the step, and before and after are its versions. [All layers and targets](#the-changes) |
| `copies` | **Every source table that a step reads.** `private=[...]` are the columns to replace. `day="..."` copies only the days that are needed, `where="..."` does the same with a condition in which `%s` is the list of days, and `Copy()` copies a whole table, which is right for settings. The first table is used for the harmless write at the start |

Everything below is optional:

| Part | What it gives |
| --- | --- |
| `undo` | `Setting(table, column, keys={column of the table: column of changes})` puts an earlier value back. If the table keeps every value with its time, add `since="valid_from"`. `ChangedColumn()` gives a source column its old name or type back, when the change log says both (`seen_at` and `noted_at`, or `price numeric` and `price text`). `ReplaceValue(layer, table, column, old="...", new="...")` puts an old value back in a whole column, for example after a code got a new name. An earlier version of SQL needs nothing here |
| `checks` | `StepCheck(step, name, sql)` with `day, number`: shows the first step that goes wrong |
| `published` | `Published(sql)` with `day, run, value`: finds changes that also rewrite earlier days. Without it, FAULTLINE keeps the numbers itself as it first saw them |
| `notes` | `Notes(sql)` with `ref, at, author, text` |
| `questions` | `Question(name, sql, text, finding, real)`: something only you can ask about the bad records of a day |
| `value="..."` in `records` | What each record adds to the number, such as its price. The report then also shows the difference in your unit |
| `does_not_touch` | Targets of changes that no step can notice, such as `["web server"]` |
| `titles`, `history`, `priority_limit`, `run_every` | Plain words for steps and columns, tables that only grow, how many important records make an incident severe, and how often a run should start |

Write each SQL text as it runs in your database, with a single `%`. The class can also replace any function of the full connector, if one case is special.

## Write the connector

This is the full way, for a platform that does not fit the short one. `faultline new-connector --full` writes it as a working example with one number and SQL changes only. Settings, a second number and unlogged changes are explained here. For PostgreSQL it builds on `PostgresConnector`, which brings the login check, one consistent snapshot, the exact text of every request as evidence, the watcher's look at the newest run, and the table names inside your SQL.

Helpers that you get from it:

| Helper | Gives |
| --- | --- |
| `self._ask(query, params)` | A `Fact`: the source, the exact request, and the rows as a list of dicts. Dates and times become ISO text, decimals become floats. Use `%s` for parameters, and `= ANY(%s)` for a list of days. In a query **with** parameters write a real percent sign as `%%`. If a table or column does not exist, the rows are empty and the request says so |
| `self.conn.execute(query, params)` | The plain psycopg connection, for reads that are not evidence |
| `self._lineage(query)` | The pairs [input, step], read from your SQL. The query gives (step, SQL) |
| `self._columns(table)` | The names and types of a table's columns |
| `self._table(table)` | The table with its schema, safely quoted, for the query in `copy_table` |
| `self._copy_rows(query)` | The rows for `copy_table` |
| `self.uses_current_time(sql)` | True for SQL that uses `now()` or `current_date`. It gives another answer on another day, so it is not replayed |
| `describe_error(text, account)` | The `error` of a failed job. `account` is the login that the job ran with, or None |
| `Fact(source, request, rows)` | An answer that you make yourself, for example `Fact(self.title, "We keep no such record", [])` |

### The facts about your platform

| Attribute | Meaning |
| --- | --- |
| `name`, `title` | A short ID that is saved in reports, and the company's name on the pages |
| `schema`, `raw_table` | The schema to read, or [a list of schemas](#several-schemas), and one source table for the harmless write |
| `default_url` | From `os.getenv("PLATFORM_DB_URL", "")` |
| `newest_run_sql` | One row for each step of the newest run, with its state in a column called `status` and, if possible, its start in `started_at`. **Anything in these rows that is new makes the watcher look again**, so include the run's number |
| `ended` | The states that mean a step is over, such as `{"success", "failed", "skipped"}` |
| `run_every`, `run_grace` | How often a run should start, and how late it may be. `run_every = None` turns the warning off |
| `time_now_sql` | Only for test data whose date stands still. A query for one time |
| `main_metric`, `metrics` | The number to watch, and all numbers |
| `numbers` | Optional. What kind each number is: `{"revenue": Number("amount", "EUR", "lower")}`. Kinds: percent (the default), rate (0 to 1), count, amount, duration. The last value says in which direction it gets worse |
| `result_counts(day)` | Optional, and `PostgresConnector` has it. How many records have each result now, as `priority, result, records`. With it, "Recovered" looks at the records and not only at the number |
| `rows_to_copy(table, days)` | Optional. About how many rows would be copied, so that FAULTLINE can refuse a copy that is too big before it starts |
| `plain_names` | Optional. Plain words for steps, metrics, and the fields that `affected_groups` lists: `{"fct_orders": "Paid or unpaid", "site_code": "Shop"}`. Without them the page shows the technical names |
| `record_words` | What to call the records, and a good and a bad one: `{"records", "good", "bad"}` |
| `priority_limit` | This many bad priority records make an incident the most severe |
| `history_tables` | Optional. Tables that only grow and keep earlier results. Writing to them makes nothing suspicious |

### The functions

`day` is a date, `days` a list of dates, and `metric` a name from `metrics`. "Rows" are the rows of a `Fact`.

| Function | Must return |
| --- | --- |
| `watched_metrics(metric)` | This metric first, and any others that must also be normal. A second number such as "how many records were counted" notices records that disappear |
| `metric_step(metric)` | The pipeline step that makes it |
| `metric_history(metric, days)` | Rows `day, value` of the last `days` days, oldest first. A day whose run is over but that has no number has the value null, **and that is an incident if it is the newest day**. If you leave such a day out, the day before looks like the newest one. FAULTLINE then looks at the runs to notice the missing day, and `faultline check` warns you, but only null is certain. Leave out a day whose run has not ended yet |
| `metric_sql(metric)` | A query for exactly two columns, day and value. **It also runs in the sandbox**, so it may read only steps and copied tables |
| `lineage(all_versions)` | Pairs [input, step]. With `all_versions` also those of older SQL |
| `components()` | Rows `name, can_alter` (a list of tables): your other systems, and what each one can write to. Something that is not listed counts as able to change anything, so it is never dropped wrongly. Example: `{"name": "price-importer", "can_alter": ["prices"]}` |
| `step_checks(step, days)` | A list of `(Fact, [Check])` for one step. A `Check` is `Check(name, {day: number}, min_change, floor)`: smaller changes than `min_change` are ignored, and `floor` is the smallest normal variation. They show where it goes wrong first. An empty list means none. **If every run builds past days again, keep each step's earlier measurements and use them here.** Otherwise a change to all days leaves every step "ok" and the first wrong step unknown. The cause can still be proven |
| `affected_groups(metric, days)` | Rows `day, field, value, records, bad, priority_bad`: for each descriptive field, such as a product or a machine, how many records are bad |
| `priority_bad(metrics, day, field, value)` | One row `priority_bad`: priority records that are bad for any of these metrics, each counted once. A group, if given, limits only the first metric |
| `first_bad_at(metric, day, field, value)` | One row `first_bad_at`: the earliest time among the bad records, at which the event itself happened. A time without a time zone is read as UTC. A change of kind `source` or `network` that began more than an hour later is dropped. Code and settings are never dropped for this |
| `records_due(day)` | Rows `priority, records`: how many records the number should cover. The priorities are your own words |
| `record_results_sql()` | A query with the day as its only parameter, for exactly three columns: record, priority, result, with the same priorities as `records_due`. The result is `good`, `bad` or `missing`. It also runs in the sandbox |
| `domain_checks(metric, days, field, value)` | `(None, [])` when you have none. Otherwise a `Fact` and a list of `DomainCheck`: questions that only you can ask, such as "was there really a delay?" A `DomainCheck` is `DomainCheck(kind, found, text, finding)`: `found` is true, false, or None when there was nothing to check, and `finding` is what a yes means, such as `"bad source data"`. Add `real=True` if a yes means that the records really are bad, or `real=False` if the source data is wrong |
| `changes(since, until)` | See below |
| `undo(change, days)` | See [Undo a change](#undo-a-change) |
| `code_that_ran()` | `{step: SELECT}`: the SQL that each step used in its last run |
| `job_runs(since, until)` | Rows `job, status, started_at, finished_at, error`. `status` is success, failed or skipped. A step that never started needs a time too: use the start of its run. `error` is null, or what `describe_error` gives |
| `copy_table(table, days)` | The columns, and the rows of those days, for the sandbox. **Replace private numbers, or raise `NotAvailable`.** The same number must get the same replacement in every table, so that records still match. Every source table that a step reads is asked for, also settings tables: copy those whole |
| `last_run`, `newest_run`, `holding`, `time_now` | Come with `PostgresConnector` |

Optional, and better with them:

| Function | Must return |
| --- | --- |
| `published_history(metric, days)` | Rows `day, first, now, runs`: the number as first published, the number now, and how many runs have published it. For a number that you do not publish, return a `Fact` without rows |
| `kept_versions()` | Rows `kind, things, versions` for the connection check. `kind` is `code` or `config` |
| `notes(since, until)` | Rows `ref, at, author, text`: what the team wrote down |
| `setting_now(file)` | The value in force now, as plain text or None, not as a `Fact`. `file` is the name that you gave to `SettingFix` |

### Several schemas

Write a list, in the same order as your pipeline's `search_path`:

```python
schema, raw_table = ["ops", "pipeline"], "ops.scans"
```

The read-only check, the locks during an investigation, the lineage and the copies then cover all of them. Your SQL may name its schemas, as in `FROM ops.scans JOIN pipeline.clean_scans`, also with one schema. **FAULTLINE never changes your SQL.** What is saved, shown, compared and put into a patch is your text. Only the copy that is sent to the sandbox gets the sandbox's own schema names, and nothing inside quotes or comments is touched.

**One rule for names,** in everything that your functions return and receive (steps, lineage, targets, `copy_table`, `Undo`):

- A table has its plain name, such as `clean_scans`.
- If two of your schemas have a table with that name, use the schema too: `ops.scans` and `pipeline.scans`. A step that is called only `scans` is then refused, with a message that says so.

In your SQL, a name without a schema means the first schema in your list that has it, as in PostgreSQL. An `Undo` for a table whose name is in two schemas must name the schema in its statement, or the run is refused.

### The changes

This is the list of suspects. Each row of `changes` has:

| Column | Holds |
| --- | --- |
| `ref` | Its ID, such as a ticket or commit. It must be the same each time |
| `layer` | One of `code`, `config`, `schema`, `permission`, `infra`, `source`, `network` |
| `target` | What was changed: a step for `code`, and for `config` the table first, then the key and the name of the setting, such as `price_rules.standard.value`. **The names are compared with your tables and steps**, split at `.` and `/`. A setting whose table no step reads cannot matter, and one that is read must name that table |
| `summary` | One line, for people |
| `before_ref`, `after_ref` | The old and new version or value, as text |
| `effective_at` | When it went live, with a time zone. If the log and the settings table disagree, use the time from which the platform used it |
| `logged` | Did somebody write it down? |
| `ran` | For `code`: true when the last run used this version or a later one, false when it was released but no run has used it. Otherwise null |

Look for changes that nobody logged as well, such as a new row in a settings table or a new version without a release, and add them with `logged` false. Join each new version to its log entry, so that one change is listed once. For a settings table that keeps its old rows:

```sql
WITH versions AS (
    SELECT rule, value, valid_from, lag(value) OVER (PARTITION BY rule ORDER BY valid_from) AS before FROM price_rules)
SELECT coalesce(l.ref, 'price_rules/' || v.rule || '/' || v.valid_from) AS ref, 'config' AS layer, 'price_rules.' || v.rule || '.value' AS target,
       coalesce(l.summary, 'New value of ' || v.rule || ', not in the log') AS summary, v.before::text AS before_ref, v.value::text AS after_ref,
       v.valid_from AS effective_at, l.ref IS NOT NULL AS logged, NULL::boolean AS ran, v.rule, v.valid_from::text AS valid_from
FROM versions v LEFT JOIN change_log l ON l.subject = v.rule AND l.new_value = v.value::text
WHERE v.valid_from >= %s AND v.valid_from < %s
```

Two optional columns: `rewrites` is true for source data that changes earlier records, or that was logged too late; `clean` is true for new source data that breaks no rule of yours.

You may add columns of your own, such as the key of a setting. `undo` receives the same row.

## Undo a change

FAULTLINE proves a cause by running the pipeline again without it. `undo` returns three things: an `Undo` or `None`, the reason if it is `None`, and a `Fact` if one was needed to decide. **Never guess.** If the earlier version is gone, return `None` and say so.

**SQL.** Give the step's earlier SELECT, and a number that grows with each version, because the newest edit is undone first:

```python
return Undo(f"Run version {before} of {step}", step, earlier_sql, version=after), "", None
```

**A setting or data.** Give a statement that puts the earlier value back in the sandbox's copy of the table, and no version. The table must be one that a step reads:

```python
from faultline.connectors.base import SettingFix, Undo

return Undo(f"Use {change['before_ref']} instead of {change['after_ref']}", "price_rules",
            "UPDATE price_rules SET value = %s WHERE rule = %s AND valid_from = %s", params=(change["before_ref"], rule, valid_from),
            setting=SettingFix(f"settings/price_rules/{rule}", change["after_ref"], change["before_ref"], valid_from)), "", None
```

The parts are `SettingFix(file, value_now, earlier_value, valid_from)`, all text. It is optional. With it, and with `setting_now`, FAULTLINE can also draft a fix for the setting: a small file with the value. 

This works only if the platform **keeps the earlier value**, for example with a new row for each value and the time from which it is valid.

**Test it with a known fault and a harmless change**, on a copy of your data. Check that the verdict names exactly the changes that you made, and that your data is the same before and after.

## From cause to recovery

1. On a PROVEN incident, the page offers **Draft and review a fix**. FAULTLINE tests each draft in the sandbox.
2. A person approves one exact patch and downloads it. FAULTLINE never applies it.
3. You apply it in your own way. A patch is a normal diff for `git apply`. The file for a step is always called `models/STEP.sql`. If your SQL is elsewhere, take the text after the change from the patch, and **deploy exactly that text**: FAULTLINE compares it character by character.
4. Run your pipeline. After the next run, FAULTLINE reads whether the approved SQL ran, and whether the number and the records are right again.

## Other databases and systems

Each of these is a base class without any company's tables in it. Import it, and add your own queries.

| System | Build on | Setting | Tested with |
| --- | --- | --- | --- |
| PostgreSQL | `faultline.connectors.postgres.PostgresConnector` | `PLATFORM_DB_URL` | PostgreSQL 16 in Docker |
| dbt on PostgreSQL | `faultline.connectors.dbt.DbtConnector` | `CONNECT_DBT`, a folder with one folder for each run, and in it `manifest.json` and `run_results.json` | dbt 1.10 |
| DuckDB | `faultline.connectors.duck.DuckDbConnector` | `CONNECT_DUCKDB`, the file | DuckDB 2.0 |
| MongoDB | `faultline.connectors.mongo.MongoSystem` | Your own name, `CONNECT_...` | MongoDB 7 in Docker |
| MySQL | `faultline.connectors.mysql.MySqlSystem` | Your own name, `CONNECT_...` | MySQL 8.4 in Docker |
| Git and GitHub | `faultline.connectors.code_history.CodeHistory`, used as it is | `CONNECT_CODE`, a folder or `https://github.com/OWNER/REPOSITORY` | Real repositories |
| S3-compatible storage | Nothing to write | `CONNECT_STORAGE=s3://KEY:SECRET@HOST:PORT/BUCKET` | SeaweedFS in Docker, not Amazon S3 |
| Files | Nothing to write | None. Use `faultline open-files` or the page | Exports and logs of our own |

**dbt.** Versions, lineage, runs and errors come only from dbt's two files, so you do not write `lineage`, `code_that_ran`, `job_runs`, or the undo of SQL. With several schemas, dbt's files say in which one each model is, so a model may have the same name as a source. This was tested only with files that we wrote ourselves. The company must keep both files of every run. The names of the folders must sort by time. `sql_changes(logged, since, until)` joins your change log with the SQL changes that the files show. The replay runs the compiled SQL in PostgreSQL, not dbt itself.

**DuckDB.** The file is opened read-only, and the replay runs in a second, temporary file, so no sandbox server is needed for it. `faultline check` still asks for one. DuckDB lets a program write only when nobody else has the file open, so your pipeline should try again for a moment when the file is in use. Or give FAULTLINE a copy that your pipeline makes after each run. `_copy_rows(query, params)` takes text here.

**A second system beside the main one.** MongoDB, MySQL and Git answer "what changed here?" and, where possible, how to undo it. Put `WithOtherSystems` before your base class and list them. Each answer is its own evidence. If one system is down, the investigation goes on without it, and the report names it.

```python
from faultline.connectors.code_history import CodeHistory
from faultline.connectors.mysql import MySqlSystem
from faultline.connectors.others import WithOtherSystems

class PriceSystem(MySqlSystem):
    name, title, address, checked_table = "prices", "Price system", "CONNECT_PRICES", "prices"
    can_prove = "PROVEN for a price"
    # add changes(since, until), undo(change, days) and about()

class Connector(WithOtherSystems, PostgresConnector):
    other_systems = (PriceSystem, CodeHistory)
```

`changes` returns the same rows as above, and also `fills`: the source tables of your pipeline that the change reaches. If your undo needs rows of the other system, return them in `Undo.needs` as `NeededRows`, with private numbers replaced by `self.disguise`. The short connector already uses the same replacement in its own copies, and gives Git the text of each version. A full connector must do both itself: use `self.disguise`, or the same text in SQL, `'P' || md5(salt || number)`, in `copy_table`, and add `sql_of(step, version)`.

[`base.py`](https://github.com/t-r-samiksha/FaultLine/blob/main/faultline/connectors/base.py) and [`others.py`](https://github.com/t-r-samiksha/FaultLine/blob/main/faultline/connectors/others.py) hold the same list with every detail. They are also in the installed package. Larger examples: [`tests/fleet.py`](https://github.com/t-r-samiksha/FaultLine/blob/main/tests/fleet.py) is a short connector with every kind of change, and [Tadam's](https://github.com/trsanjith07-ops/tadam/blob/main/monitoring/tadam_connector.py) is a full one.

## How it went for other companies

All of them are invented, and we know FAULTLINE well. So a real company will be harder.

**Waterlab, a laboratory that tests drinking water, is the test of this guide.** Its number is the share of bottles below the legal limit. FAULTLINE was installed from GitHub into an empty folder with a clean Python and no Node. An AI agent wrote the connector from this guide, the starter file and the company's table list, and was told not to read FAULTLINE's code. It reported that it kept to this, but it had seen a short summary of this project. It found 20 gaps in the guide. The ones that matter are corrected above, but nobody has written a connector from the corrected text yet. The results:

| Case | Number | Verdict |
| --- | --- | --- |
| The limit for lead is written in mg and not in ug. The same limit | 95.3% | NORMAL |
| New SQL keeps a safety margin | 59.3% | PROVEN, that change |
| The limit is written in mg, and new SQL no longer reads the unit | 71.5% | PROVEN, both changes |

For the second case a person approved the fix on the page, the company applied the patch with `git apply` and ran its pipeline, and FAULTLINE showed "Recovered": 95.3%.

**The short connector was tested in three ways**, on 28 December 2026:

| Company | What we did | Result |
| --- | --- | --- |
| Our test shop (DuckDB) | The same company with a full and a short connector, in six cases | The same number, verdict, causes, counts, groups and headline in all six. 30 lines instead of about 80 |
| Tadam, a delivery company with its own repository and two schemas | Its full connector and a short one on the same database, in six cases. The repository was not changed | The same verdicts, causes, suspects, counts and fixes in all six. 48 lines instead of 167. The short one is in [`docs/examples/tadam_short.py`](examples/tadam_short.py), and `python -m bench.tadam_short` repeats the comparison |
| A new repair workshop (PostgreSQL, average hours, higher is worse) | The 30-minute guide, in an empty folder with an installed FAULTLINE | The first connector, not edited, gave PROVEN with the right change. On the way we found and corrected five faults in the command, the check and the guide |

We invented all three and know FAULTLINE well. The guesses will be worse for a company whose tables are less tidy.

### Three companies with nothing in common

These invented companies are small tests, in [`tests/three_companies.py`](../tests/three_companies.py). Each works with a connector alone, written with the short connector of this guide. All three connectors together are [56 lines](../tests/three_connectors.py), and each is an example to copy from.

| Company | Number | Where its data is | The mistakes |
| --- | --- | --- | --- |
| Tea Shop | Revenue for each day, in EUR | PostgreSQL, one schema, SQL in Git | A SQL step that leaves out orders in pounds. A new word of the bank together with a SQL step that knows one word only |
| City Laboratory | Average wait in minutes, lower is better | PostgreSQL, two schemas, settings with a history | A wrong setting. Another spelling of a setting together with a SQL step that compares it exactly |
| Hill School | Rate of present pupils, from 0 to 1 | One DuckDB file | A SQL step that counts only one mark. An earlier closing time together with a SQL step that uses one time for all |

For each one, `python -m pytest tests/test_three_companies.py` checks the whole way through the API that the page uses: a harmless change is normal, one mistake and two changes together are `PROVEN`, "Try it" works, the texts use the company's own words, a fix is approved and then applied by hand or with Git, and the next run gives "Recovered".

They found three faults in FAULTLINE, which are repaired for every company: a setting with a space in its name got no hand-over page, Git refused the patch when the file in the repository ended with a line break, and two parts of FAULTLINE could not read the same DuckDB file at the same time.

**What this does not show:** we wrote the companies, the mistakes and the connectors ourselves, and they are small. A real company will have surprises.

## What does not work yet

- **No login on the page or the approval.** Use it only on one computer.
- **You must write Python and SQL.** There is no form or wizard, and no connector without code.
- **One value for each day.** Hourly numbers do not work directly. The limits follow from the kind of number and cannot be set.
- **Only SQL steps that PostgreSQL or DuckDB can run.** No Python or Spark steps, no BigQuery, Snowflake or Airflow, no streaming. A first BigQuery connector is unfinished on the branch `bigquery-wip`.
- **The sandbox has only tables.** SQL that needs your own functions, types or extensions cannot be replayed. `faultline check` names the step. A schema in front of a table is understood, but not a table in another database.
- **Nothing is proven without earlier versions.** If your platform overwrites its SQL or settings, FAULTLINE cannot undo a change.
- **Permissions, servers and networks cannot be undone.** They end as SUPPORTED at best. SQL that uses the current time is not replayed.
- **One company for each running FAULTLINE**, and one investigation at a time.
- **A patch always names `models/STEP.sql`.** With other file names you copy the text yourself.
- **Never tested** with a real company's data, large tables, a paid cloud service, or on macOS. The clean install was tested on Windows only, and the demo also in Linux containers.
- **Not on PyPI**, and no promise yet that a later version keeps the same functions. Install a fixed commit if you depend on it: put `@COMMIT` after the address.
