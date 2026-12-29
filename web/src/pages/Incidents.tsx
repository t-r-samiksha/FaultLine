import { useEffect, useState } from "react";
import { LayersSmall } from "../components/Layers";
import { Top } from "../components/Top";
import { HAS_SAVED, listIncidents } from "../data";
import { dayText, FIX_WORDS, metricValue, orNoNumber, titleOf, verdictWords, sentence } from "../format";
import { isOver, useIncidents } from "../live";
import type { IncidentRow } from "../types";

/** The live list. A new investigation appears by itself. */
export function IncidentsPage() {
  const { rows, connected } = useIncidents();
  if (rows) return <Incidents rows={rows} isSaved={false} connected={connected} />;
  return (
    <>
      <Top isSaved={false} connected={connected} />
      <main className="message" role="status">
        {connected ? "Loading incidents" : <><h1>Connection lost</h1><p>Trying again. Is FAULTLINE running?{HAS_SAVED && <> You can also look at the <a href="/saved">saved runs</a>.</>}</p></>}
      </main>
    </>
  );
}

export function SavedIncidentsPage() {
  const [rows, setRows] = useState<IncidentRow[] | null>(null);
  useEffect(() => { listIncidents().then((found) => setRows(found.rows)); }, []);
  return rows ? <Incidents rows={rows} isSaved /> : <main className="message" role="status">Loading saved runs</main>;
}

function whatWasFound(row: IncidentRow): string {
  if (!isOver(row.status)) return "Investigating now";
  if (row.status === "failed") return "The investigation did not finish";
  if (row.causes.length) return row.causes.join(" + ");
  if (row.finding) return `Finding: ${row.finding}`;
  return row.result === "normal" ? "The number is within its normal range" : "No cause named";
}

/** How the company is doing now, in one sentence, from the newest investigation that is over. */
function now(rows: IncidentRow[]): string {
  const newest = rows[0];
  if (!isOver(newest.status)) return "A new pipeline run is being investigated";
  if (newest.fix === "resolved" || newest.recovery === "resolved") return "The last problem is repaired";
  if (newest.result === "normal") return "The newest number is normal";
  if (newest.result === "incident" && newest.actual === null) return "The newest number is missing";
  return newest.result === "incident" ? "The newest number is wrong" : "The newest number could not be judged";
}

export function Incidents({ rows, isSaved, connected }: { rows: IncidentRow[]; isSaved: boolean; connected?: boolean }) {
  return (
    <>
      <Top isSaved={isSaved} connected={connected} />
      <main>
        <header className="page-head"><h1>{isSaved ? "Saved runs" : rows.length ? now(rows) : "All quiet"}</h1>
          <p>{isSaved ? "Real investigations of our demo company, kept so that you can read them without a running system." : "Every pipeline run is checked by itself. The newest is on top."}</p></header>
        {rows.length === 0 ? <p className="panel">No incidents yet. The platform is being watched, and every new pipeline run appears here by itself.</p> : (
          <table className="incidents">
            <thead><tr><th scope="col">What happened</th><th scope="col">Number</th><th scope="col">Verdict</th></tr></thead>
            <tbody>
              {rows.map((row) => {
                const running = !isOver(row.status), wrong = row.result === "incident", stopped = wrong && row.actual === null && row.stopped_at;
                const verdict = running ? { text: "Investigating", look: "running" } : verdictWords(row.verdict, row.result ?? undefined);
                const numbers = row.metric ? [{ metric: row.metric, measure: row.measure, actual: row.actual, expected: row.expected, wrong, title: null }, ...row.also_wrong.map((n) => ({ ...n, wrong: true }))] : [];
                return (
                  <tr key={row.incident_id}>
                    <td><div className="what">
                      <LayersSmall change={row.actual === null || row.expected === null ? null : row.actual - row.expected} expected={row.expected} stopped={!!stopped} wrong={wrong && row.breaks !== false && row.verdict !== "NOT_CAUSED_BY_KNOWN_CHANGE"} />
                      <div><a href={`${isSaved ? "/saved/incidents" : "/incidents"}/${row.incident_id}`}>{row.headline ?? whatWasFound(row)}</a>
                        {row.failed_because && <p>{sentence(row.failed_because)}</p>}
                        {stopped && <p><span className="word weak">Stopped here:</span> {titleOf(stopped)}</p>}
                        {row.headline && row.causes.length > 0 && <p>{row.causes.join(" + ")}</p>}
                        <p className="quiet">{row.incident_id}{row.day && `, ${dayText(row.day)}`}{wrong && `, severity: ${row.severity ?? (running ? "not set yet" : "not available")}`}</p></div>
                    </div></td>
                    <td>
                      {numbers.length ? numbers.map((n) => (
                        <div key={n.metric}>{n.title && <span className="quiet">{n.title}</span>}<b className={!n.wrong ? "" : n.actual === null && stopped ? "warn-text" : "bad-text"}>{orNoNumber(metricValue(n.actual, n))}</b> <span className="quiet">normally {metricValue(n.expected, n)}</span></div>
                      )) : running ? "being measured" : "not available"}
                    </td>
                    <td><span className={`word ${verdict.look}`}>{verdict.text}</span>{row.fix && <p className="quiet">{FIX_WORDS[row.fix] ?? row.fix}</p>}{row.recovery && !["resolved", "partly", "not_recovered"].includes(row.fix ?? "") && <p className={row.recovery === "resolved" ? "ok-text" : "quiet"}>{row.recovery === "resolved" ? "Recovered" : "Not recovered"}</p>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </main>
    </>
  );
}
