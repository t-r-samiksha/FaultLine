import { metricValue, NOT_AVAILABLE, runWith } from "../format";
import type { ReplayRun, Report, Suspect } from "../types";
import { Tags } from "./Evidence";

function resultWord(bad: boolean | null) {
  return bad === null ? "Run failed" : bad ? "Wrong" : "Normal";
}

function Cell({ run, metric }: { run?: ReplayRun; metric: string }) {
  if (!run) return <td>{NOT_AVAILABLE}</td>;
  return (
    <td className={run.is_bad === null ? "" : run.is_bad ? "bad" : "ok"}>
      <b>{metricValue(run.metric_value, metric)}</b> <span>{resultWord(run.is_bad)}</span> <Tags ids={[run.evidence_id]} />
    </td>
  );
}

/** One cause gives one row. Two causes give two rows, so all four combinations are visible. */
function Grid({ causes, runs, metric }: { causes: Suspect[]; runs: ReplayRun[]; metric: string }) {
  const across = causes[causes.length - 1];
  const down = causes.length === 2 ? causes[0] : null;
  const rows = down ? [[], [down.suspect_id]] : [[]];
  return (
    <table className="grid">
      <thead>
        <tr>
          {down && <td />}
          <th scope="col">Undone:<br />{across.summary}</th>
          <th scope="col">In place:<br />{across.summary}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((on) => (
          <tr key={on.length}>
            {down && <th scope="row">{on.length ? "In place:" : "Undone:"}<br />{down.summary}</th>}
            <Cell run={runWith(on, runs)} metric={metric} />
            <Cell run={runWith([...on, across.suspect_id], runs)} metric={metric} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RunList({ runs, metric, anyReplayable }: { runs: ReplayRun[]; metric: string; anyReplayable: boolean }) {
  return (
    <ul className="runs">
      {runs.map((r) => (
        <li key={r.run_id}>
          <b>{metricValue(r.metric_value, metric)}</b> {resultWord(r.is_bad)}. {r.purpose}.
          {" "}{anyReplayable ? `In place: ${r.changes_on.join(", ") || "none of the replayable changes"}` : "No change could be replayed"}. {r.duration_ms} ms <Tags ids={[r.evidence_id]} />
        </li>
      ))}
    </ul>
  );
}

export function Proof({ report }: { report: Report }) {
  const metric = report.detection!.metric;
  const runs = report.replay?.runs ?? [];
  const verdict = report.verdict;
  const anyReplayable = (report.suspects ?? []).some((s) => s.replayable);

  if (verdict?.verdict === "PROVEN") {
    const causes = (report.suspects ?? []).filter((s) => verdict.cause_ids.includes(s.suspect_id));
    const small = causes.length === 1 || causes.length === 2;
    return (
      <section className="panel">
        <h2>Proof</h2>
        <p>We re-ran the pipeline in a sandbox with changes undone.</p>
        {small && <Grid causes={causes} runs={runs} metric={metric} />}
        {small ? <details><summary>All {runs.length} runs</summary><RunList runs={runs} metric={metric} anyReplayable={anyReplayable} /></details>
          : <RunList runs={runs} metric={metric} anyReplayable={anyReplayable} />}
      </section>
    );
  }

  const useful = (report.checks ?? []).filter((c) => c.result !== "unknown");
  const unsure = (report.checks ?? []).length - useful.length;
  return (
    <section className="panel">
      <h2>What we could not check</h2>
      {verdict?.missing.length
        ? <ul className="missing">{verdict.missing.map((m) => <li key={m}>{m}</li>)}</ul>
        : <p>{NOT_AVAILABLE}</p>}
      {verdict?.verdict === "INSUFFICIENT_EVIDENCE" && (
        <>
          <h3>What would settle it</h3>
          {verdict.would_settle?.length
            ? <ul className="settle">{verdict.would_settle.map((w) => <li key={w}>{w}</li>)}</ul>
            : <p>{NOT_AVAILABLE}</p>}
        </>
      )}
      <h3>Replay runs</h3>
      {runs.length ? <RunList runs={runs} metric={metric} anyReplayable={anyReplayable} /> : <p>None</p>}
      {report.checks && report.checks.length > 0 && (
        <details>
          <summary>Evidence checks: {useful.length} gave an answer, {unsure} could not tell</summary>
          <ul className="runs">
            {useful.map((c, i) => (
              <li key={i}>
                <b>{c.result === "supports" ? "Supports" : "Contradicts"}</b> {c.suspect_id ?? "records"}, {c.kind}: {c.text} <Tags ids={c.evidence_ids} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
