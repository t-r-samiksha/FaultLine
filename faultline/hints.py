"""What to do about a part of the connection that is missing: what it is good for, what to write, and an example.

The examples are for the short way to connect (connectors/company.py). A full connector has a function for the same thing, and it is named too."""
from pydantic import BaseModel


class Hint(BaseModel):
    good_for: str
    write: str
    example: str


# When the platform does not answer at all. It is no part of the connector, so it is not in the list below.
ADDRESS = Hint(good_for="Nothing can be read before the platform answers",
               write="Correct the server, the port, the name or the password in PLATFORM_DB_URL in .env, and check that the database runs. If a table or a schema is missing, correct its name in the connector",
               example="PLATFORM_DB_URL=postgresql://reader:password@127.0.0.1:5432/warehouse")

HINTS = {
    "Read-only login": Hint(good_for="FAULTLINE must not be able to change anything, so it refuses to start with a login that can write",
                            write="Make a login of its own that can only read, and put its address in .env as PLATFORM_DB_URL",
                            example="CREATE ROLE reader LOGIN PASSWORD '...'; GRANT USAGE ON SCHEMA build TO reader; GRANT SELECT ON ALL TABLES IN SCHEMA build TO reader;"),
    "The parts of the connector": Hint(good_for="Every other answer needs them, so correct these first",
                                       write="Run each query yourself with the read-only login. It must give the columns that the guide lists for this part",
                                       example='runs = Runs("SELECT build_id AS run, model AS step, rev AS version, state AS status, begun_at AS started_at, ended_at AS finished_at FROM builds")'),
    "The number": Hint(good_for="Everything starts with it: is the newest value normal for this weekday? Four earlier values of the same weekday are needed",
                       write="`number`: a query for day and value. In a full connector: metric_history and metric_sql",
                       example='number = TheNumber("revenue", "Revenue", step="daily", kind="amount", unit="EUR", sql="SELECT day, revenue AS value FROM daily")'),
    "Days without a number": Hint(good_for="A day that is left out looks as if nothing was missing, so a stopped pipeline would not be noticed",
                                  write="Every day that has `records` must be there, also when it has no number. In a full connector: metric_history gives such a day with null",
                                  example="SELECT due.day, daily.value FROM (SELECT DISTINCT day FROM orders) due LEFT JOIN daily ON daily.day = due.day"),
    "The number as first published": Hint(good_for="A change that also rewrites earlier days is found only by comparing with what was published first",
                                          write="`published`: day, run and value. In a full connector: published_history. Leave it out if nobody keeps this",
                                          example='published = Published("SELECT day, run_no AS run, revenue AS value FROM published_numbers")'),
    "Pipeline runs": Hint(good_for="They say which step failed and with which words, and which version of the SQL ran",
                          write="`runs`: one row for each step of each run. In a full connector: job_runs and newest_run_sql",
                          example='runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at, message FROM runs")'),
    "Steps and what they read": Hint(good_for="FAULTLINE follows the steps from the source tables to the number, and runs them again in the sandbox",
                                     write="`steps`: the SQL of every step, and the right name of the last step in `number`. In a full connector: lineage, metric_step and code_that_ran",
                                     example='steps = Steps("SELECT step, version, body AS sql FROM sql_versions")'),
    "Earlier versions of SQL": Hint(good_for="A change of SQL is proven by running the version from before it",
                                    write="Keep every version of the SQL, and give all of them in `steps`. In a full connector: kept_versions and undo",
                                    example='steps = Steps("SELECT step, version, body AS sql FROM sql_versions")'),
    "Earlier versions of settings": Hint(good_for="A changed setting is proven by putting the earlier value back in the sandbox",
                                         write="`undo` with a Setting: the table, the column with the value and the columns that say which row it is. In a full connector: kept_versions and undo",
                                         example='undo = [Setting("limits", "closes_at", keys={"place": "place"})]'),
    "Change log": Hint(good_for="Without it there is nobody to suspect: only the changes that are listed can be tested",
                       write="`changes`: what was changed, when, and the value before and after. In a full connector: changes",
                       example='changes = Changes("SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at FROM releases")'),
    "Team notes": Hint(good_for="A note can point to an older change. It is never evidence, and no verdict needs it",
                       write="`notes`: ref, at, author and text. In a full connector: notes. Leave it out if there are none",
                       example='notes = Notes("SELECT id AS ref, written_at AS at, author, text FROM notes")'),
    "Sandbox": Hint(good_for="Only a run in the sandbox can prove a cause. It must be a server of its own, so that nothing can reach the company",
                    write="Start the sandbox that `faultline new-connector` has made, and put its address in .env as SANDBOX_DB_URL",
                    example="docker compose -f faultline_sandbox/docker-compose.yml up -d --wait"),
    "Test run in the sandbox": Hint(good_for="If the sandbox cannot repeat the number of today, it cannot prove anything",
                                    write="`copies`: every source table that the steps read, with its private columns. In a full connector: copy_table and record_results_sql",
                                    example='copies = {"orders": Copy(private=["order_no"], day="ordered_on"), "limits": Copy()}'),
}
