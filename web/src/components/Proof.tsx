import { inWords, metricValue, type Named, NOT_AVAILABLE, runWith } from "../format";
import { isOver } from "../live";
import type { ReplayRun, Report, Suspect } from "../types";
import { Tags } from "./Evidence";

function resultWord(bad: boolean | null) {
  return bad === null ? "Run failed" : bad ? "Wrong" : "Normal";
}

function Cell({ run, metric, running }: { run?: ReplayRun; metric: Named; running?: boolean }) {
  if (!run) return <td>{running ? "Not run yet" : NOT_AVAILABLE}</td>;
  return (
    <td className={run.is_bad === null ? "" : run.is_bad ? "bad" : "ok"}>
      <b>{metricValue(run.metric_value, metric)}</b> <span>{resultWord(run.is_bad)}</span> <Tags ids={run.evidence_id ? [run.evidence_id] : []} />
    </td>
  );
}

/** What else was in place in the runs of the grid. Every cell needs a run with the same other changes, or the cause is not the only difference.
 *  No other change is the clearest. If those runs were not made, the most changes are best, because then the number is the one at the top. */
function alsoInPlace(causes: string[], runs: ReplayRun[], harmless: string[]): string[] {
  const cells = causes.length === 2 ? [[], [causes[0]], [causes[1]], causes] : [[], causes];
  const full = (others: string[]) => cells.every((on) => runWith([...on, ...others], runs, harmless));
  const tried = runs.map((r) => r.changes_on.filter((c) => !causes.includes(c))).sort((a, b) => b.length - a.length);
  return full([]) ? [] : tried.find(full) ?? [];
}

/** One cause gives one row. Two causes give two rows, so all four combinations are visible. */
function Grid({ causes, runs, harmless, others = [], metric, running }: { causes: Suspect[]; runs: ReplayRun[]; harmless: string[]; others?: string[]; metric: Named; running?: boolean }) {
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
            <Cell run={runWith([...on, ...others], runs, harmless)} metric={metric} running={running} />
            <Cell run={runWith([...on, across.suspect_id, ...others], runs, harmless)} metric={metric} running={running} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RunList({ runs, metric, anyReplayable, name = (id) => id }: { runs: ReplayRun[]; metric: Named; anyReplayable: boolean; name?: (id: string) => string }) {
  return (
    <ul className="runs">
      {runs.map((r) => (
        <li key={r.run_id}>
          <b>{metricValue(r.metric_value, metric)}</b> {resultWord(r.is_bad)}. {name(r.purpose)}.
          {" "}{anyReplayable ? `In place: ${r.changes_on.map(name).join(", ") || "none of the replayable changes"}` : "No change could be replayed"}. {r.duration_ms} ms <Tags ids={r.evidence_id ? [r.evidence_id] : []} />
          {r.error && <div className="bad-text">{r.failed_step ? name(r.failed_step) : "A question about the result"} stopped with: {r.error}</div>}
        </li>
      ))}
    </ul>
  );
}

/** The number at the top has every change in place. The grid can have more undone than the cause, so that the cause alone makes the difference. */
function OtherNumber({ report, causes, runs, harmless, inPlace }: { report: Report; causes: Suspect[]; runs: ReplayRun[]; harmless: string[]; inPlace: string[] }) {
  const d = report.detection!, broken = runWith([...causes.map((c) => c.suspect_id), ...inPlace], runs, harmless), small = (report.replay?.also_harm ?? []).flat();
  if (!broken || d.actual === null) return null;
  const undone = (report.suspects ?? []).filter((s) => s.replayable && !broken.changes_on.concat(broken.older_on ?? []).includes(s.suspect_id));
  const named = undone.filter((s) => small.includes(s.suspect_id)), others = named.length ? named : metricValue(broken.metric_value, d) === metricValue(d.actual, d) ? [] : undone;
  return others.length === 0 ? (inPlace.length === 0 ? null : <p>The other changes were in place in all of these runs, so only the cause differs between them.</p>)
    : <p>{metricValue(d.actual, d)} at the top is with every change in place. The runs below were made without {others.map((s) => `“${s.summary}”`).join(" and ")} too, so that only the cause differs between them.</p>;
}

/** While replay runs: the same grid, filled by each run as it finishes. */
function ProofSoFar({ report, runs, metric }: { report: Report; runs: ReplayRun[]; metric: Named }) {
  const older = (report.suspects ?? []).filter((s) => s.older).map((s) => s.suspect_id);        // tested last, on their own
  const tested = (report.suspects ?? []).filter((s) => s.replayable && !s.older);
  const small = tested.length === 1 || tested.length === 2;
  return (
    <section className="panel">
      <h2>Proof, still running</h2>
      {!report.suspects?.length ? <p>Waiting for the list of suspects.</p>
        : tested.length === 0 ? <p>No change can be undone in the sandbox.</p>
        : <p>Re-running the pipeline in a sandbox, with and without {tested.length === 1 ? "the 1 change" : `the ${tested.length} changes`} that can be undone.</p>}
      {small && <Grid causes={tested} runs={runs} harmless={older} metric={metric} running />}
      {runs.length > 0 && !small && <RunList runs={runs} metric={metric} anyReplayable={tested.length > 0} />}
    </section>
  );
}

/** What was missing for the verdict, and what no check covered. */
const notChecked = (report: Report) => [...(report.verdict?.missing ?? []), ...(report.not_looked_at ?? [])];

/** A proof has limits too. */
export function NotChecked({ report }: { report: Report }) {
  const missing = notChecked(report);
  return missing.length === 0 ? null : <section className="panel"><h2>What we could not check</h2><ul className="missing">{missing.map((m) => <li key={m}>{inWords(m, report)}</li>)}</ul></section>;
}

export function Proof({ report }: { report: Report }) {
  const metric: Named = report.detection!;
  const runs = report.replay?.runs ?? [];
  const verdict = report.verdict;
  const anyReplayable = (report.suspects ?? []).some((s) => s.replayable);

  if (!verdict && report.status && !isOver(report.status)) return <ProofSoFar report={report} runs={runs} metric={metric} />;
  if (verdict?.verdict === "PROVEN") {
    const causes = (report.suspects ?? []).filter((s) => verdict.cause_ids.includes(s.suspect_id));
    const small = causes.length === 1 || causes.length === 2;
    const harmless = (report.suspects ?? []).filter((s) => s.older && !causes.includes(s)).map((s) => s.suspect_id);
    const inPlace = small ? alsoInPlace(causes.map((c) => c.suspect_id), runs, harmless) : [];
    return (
      <section className="panel">
        <h2>Proof</h2>
        <p>We ran the pipeline again on a private copy, with and without each change. The company's own system was never touched.</p>
        {small && <OtherNumber report={report} causes={causes} runs={runs} harmless={harmless} inPlace={inPlace} />}
        {small && <Grid causes={causes} runs={runs} harmless={harmless} others={inPlace} metric={metric} />}
        {small ? <details><summary>All {runs.length} runs</summary><RunList runs={runs} metric={metric} anyReplayable={anyReplayable} name={(id) => inWords(id, report)} /></details>
          : <RunList runs={runs} metric={metric} anyReplayable={anyReplayable} name={(id) => inWords(id, report)} />}
      </section>
    );
  }

  const missing = notChecked(report);
  const useful = (report.checks ?? []).filter((c) => c.result !== "unknown");
  const unsure = (report.checks ?? []).length - useful.length;
  return (
    <section className="panel">
      <h2>What we could not check</h2>
      {missing.length
        ? <ul className="missing">{missing.map((m) => <li key={m}>{inWords(m, report)}</li>)}</ul>
        : <p>{NOT_AVAILABLE}</p>}
      {verdict?.verdict === "INSUFFICIENT_EVIDENCE" && (
        <>
          <h3>What would settle it</h3>
          {verdict.would_settle?.length
            ? <ul className="settle">{verdict.would_settle.map((w) => <li key={w}>{inWords(w, report)}</li>)}</ul>
            : <p>{NOT_AVAILABLE}</p>}
        </>
      )}
      <h3>Replay runs</h3>
      {runs.length ? <RunList runs={runs} metric={metric} anyReplayable={anyReplayable} name={(id) => inWords(id, report)} /> : <p>None</p>}
      {report.checks && report.checks.length > 0 && (
        <details>
          <summary>Evidence checks: {useful.length} gave an answer, {unsure} could not tell</summary>
          <ul className="runs">
            {useful.map((c, i) => (
              <li key={i}>
                <b>{c.result === "supports" ? "Supports" : "Contradicts"}</b> {c.suspect_id ? inWords(c.suspect_id, report) : "the records"}, {c.kind}: {inWords(c.text, report)} <Tags ids={c.evidence_ids} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
