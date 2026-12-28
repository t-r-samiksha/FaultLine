# The layout for incident files

Copy this folder, replace the examples with your own data, and leave out what you do not have. Then open the folder or a ZIP of it:

`faultline open-files my_incident.zip`, or the page "Open files".

| File | What it holds | Without it |
| --- | --- | --- |
| `incident.json` | The name of the number, its `kind` (percent, rate, count, amount or duration), `unit` and `bad_when` (lower or higher), the step and columns that hold it, the time zone, and where the result of each record is | Default names, times in UTC, no replay |
| `metric.csv` | `day, value`, eight weeks back. `first` is the number as it was first published | We cannot say how wrong the number is |
| `runs.csv` | `job, version, status, started_at, finished_at, message` | Runs are read from the logs, if they are there |
| `changes.csv` | `ref, layer, target, summary, before_ref, after_ref, effective_at`. A layer is code, config, schema, permission, infra, source or network | Only changes that a log describes |
| `settings.csv` | `ref, table, column, row`: for a changed setting, which table, column and row holds it. `row` looks like `key=north; name=limit` | A setting cannot be undone in the replay |
| `steps.csv` | `day, step, measure, value`: checks of each step | We cannot say where it goes wrong |
| `records.csv` | `day, record, result` (good, bad or missing), `priority, at`, and any other column that describes the record | No impact by group |
| `notes.csv` | `at, author, text` | |
| `logs/` | Any text log, or JSON lines as Google Cloud exports them. A line counts when it has a time | |
| `sql/<step>/<version>.sql` | One SELECT for each version of each step | **No replay, so no proof** |
| `tables/<table>.csv` | The input tables, for the day and the same weekday of the 8 weeks before | **No replay, so no proof** |
| `tables/types.json` | The type of each column, if a guess is not good enough | Types are guessed |

- Write times as `2027-01-12 01:00:00+00:00`. A date such as 01/02/2027 is refused, because it can be read in two ways.
- Other names are fine. FAULTLINE then suggests which file is what, and a person confirms it.
- At most 300 files, 30 MB for one file and 100 MB together. Links, locked ZIP files and paths outside the folder are refused.
- Leave out names, addresses and passwords. FAULTLINE masks what it recognises, but no mask finds everything.
