# Connecting a new system

We tested this with **Demo Courier**, a second invented company. It was built apart from FAULTLINE, with other table names, other words, SQL builds named by a hash instead of a number, and another main number: the share of parcels delivered on the first visit. It is only here to prove that the engine is not tied to one company; the demo does not use it.

## How it went

| Measured | Result |
| --- | --- |
| Lines of the engine (`faultline/engine/`) changed for it | **0** |
| Lines of Demo Courier changed for it | **0** |
| Its connector, `faultline/connectors/demo_courier.py` | 266 lines, with comments and empty lines |
| Code it shares with the Mini FedEx connector, `postgres.py` | 197 lines. Most of it was moved out of the Mini FedEx connector, which became shorter |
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
2. **Copy `faultline/connectors/demo_courier.py`** and give the class a `name`. For PostgreSQL, start from `PostgresConnector`: it brings the login check, one consistent snapshot, the exact text of every request, the watcher's look at the newest run, and the table names inside SQL.
3. **Name the number.** Write a query for `day, value`, and say which step makes it. Add a second number for "how many records were counted", so that records that disappear are noticed.
4. **Point to the history.** Where are the numbers as first published? Without such a record a change that also rewrites the past looks normal, and the report says that this was not checked.
5. **Describe the steps.** Give each step a few measurements for each day, such as rows for each 100 inputs.
6. **Translate the changes.** Turn releases, commits or tickets into rows with a layer, a target, a time, and a before and after. Also look for changes that nobody logged, such as a new row in a settings table.
7. **Say how to undo them.** Return the earlier SQL, or a statement that puts an earlier setting back. For anything else, say that it cannot be undone. Never guess.
8. **Protect the IDs.** `copy_table` must replace customer or parcel numbers, or refuse to copy.
9. **Add the class to `CONNECTORS`** in `faultline/connectors/__init__.py`.
10. **Test it with a known fault and with a harmless change.** Copy `tests/test_demo_connector.py`. Also check that the platform's data is the same before and after.

Every function, with what it must return, is in [`faultline/connectors/base.py`](../faultline/connectors/base.py).

## What the platform must have

- Steps that are SQL, and that PostgreSQL can run in the sandbox.
- The earlier versions of its SQL and settings.
- A log of its pipeline runs, and a time for each change.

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
