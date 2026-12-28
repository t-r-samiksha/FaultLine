# How FAULTLINE works inside

For a person who wants to read or change the code. What each rule does and why is in [DOCUMENTATION.md](DOCUMENTATION.md), section 10. How to connect a company is in [INTEGRATION.md](INTEGRATION.md).

**One sentence:** the connector says what the company has, the engine finds and proves the cause with fixed rules, and everything else shows or keeps the result.

```mermaid
flowchart TB
    subgraph Company["The company, only read"]
        DB[("Its database")]
        O["Its other systems: Git, MySQL, ..."]
    end
    subgraph Connector["connectors/: the only part that knows a company or a kind of database"]
        S["company.py: the short way"] --> P["postgres.py, duck.py, dbt.py"]
        F["The company's own class"] --> P
        F --> S
    end
    DB --> P
    O --> P
    P -- "Fact: the answer and the exact request" --> I["investigate.py: the order of the steps"]
    I --> E["engine/: fixed rules, no SQL dialect, no company, no page"]
    E <-- "run the steps, with changes undone" --> B[("Sandbox: a separate copy")]
    I -- "after or beside the rules, never inside" --> L["llm/: suggests and explains"]
    I --> R["runs/: one report for each incident"]
    R --> A["api/: the local API and the watcher"] --> W["The page"]
    R --> M["memory.py, try_it.py, fixes.py, recovery.py, notebook.py"]
```

## An investigation, in the order of the code

`investigate.py` holds only the order. Each step is one file in `engine/`:

| Step | File | Question |
| --- | --- | --- |
| 1 | `detect.py`, `newest.py`, `measure.py` | Is the newest number unusual for this weekday? Is there a day without a number? |
| 2 | `locate.py` | At which step does it go wrong first, and what do the bad records share? |
| 3 | `suspects.py`, `chains.py` | Which changes could be the cause? Which cannot, and why? |
| 4 | `replay.py`, with `sandbox.py` | Is the number right again when some changes are undone? Which are the fewest? |
| 5 | `checks.py` | When a replay cannot tell: do the times and the errors of the jobs point to a change? |
| 6 | `verdict.py`, `domain.py` | Fixed rules choose the verdict and which part of the platform failed |
| 7 | `impact.py` | What happened to each record? |
| 8 | `story.py`, `timeline.py` | The same in plain sentences |

`evidence.py` gives every fact its ID before it is used, and `trace.py` writes down every step. `formats.py` has the types that the parts pass to each other. Read it first.

## Rules that keep it this way

- The engine asks a connector only the questions in `connectors/base.py`, and gets plain rows back.
- The engine imports no database library, no API, and nothing from `llm/`. `tests/test_inside.py` checks this.
- No name or word of one company or one trade is in `faultline/`. `tests/test_generic.py` checks this.
- Nothing is a claim without the ID of a saved fact. A claim with an unknown ID stops the investigation.
- Only `replay.py` can lead to PROVEN. The AI's words are kept apart, and never reach `verdict.py`.

## Add a new check

A check says whether something points to a change (`SUPPORTS`), away from it (`CONTRADICTS`), or neither (`UNKNOWN`). It is used only when the replay has not decided.

1. Write a test in `tests/test_verdict_rule.py` or a file of its own: one case for each of the three answers.
2. Write a small function in `engine/checks.py` that takes the suspect and rows that were read already, and returns the answer and one plain sentence. If it needs a new question to the company, add it to `connectors/base.py` and to `OPTIONAL` there, so that old connectors still work.
3. Add it to the list in `run_checks`, with the IDs of the facts that it used.
4. If it should change a verdict, change the rule in `verdict.py`, with a test for the old and the new result. Say in the pull request which verdicts change.
5. If the company must write something for it, add a hint to `hints.py`. `faultline check` and the page then show it.

A measurement of one step (`StepCheck`) or a question about the bad records (`Question`) belongs to one company. It goes in its connector, and needs no change here.

## Add a new kind of database

`connectors/duck.py` is the example. It is 240 lines long, and the engine did not change for it.

1. Make a class on top of `PostgresConnector` in a new file. Replace `_connect`, `_refuse_if_writable`, `_ask`, `_columns` and `_copy_rows`. A login that can write must be refused, by trying one harmless write.
2. Turn every value into plain JSON, as `plain()` does, and write the exact request into the `Fact`.
3. If the SQL of the company cannot run in PostgreSQL, write a sandbox with `load`, `load_needed`, `run` and `stop`, and return it from `open_sandbox`. It must be a separate place, reach no network and no file, and be deleted at the end. Otherwise the PostgreSQL sandbox is used.
4. For the short way to connect, add a class of three lines at the end of `connectors/company.py`, such as `DuckDbCompany`.
5. Test it with a real server or file: one proven incident, one normal day, and a login that can write. `tests/test_company.py` shows how to compare it with a connector that works already.
