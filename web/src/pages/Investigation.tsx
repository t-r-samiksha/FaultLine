import { useEffect, useState } from "react";
import { EvidenceDialog, EvidenceLog, OpenEvidence, Tags } from "../components/Evidence";
import { Impact } from "../components/Impact";
import { MetricChart } from "../components/MetricChart";
import { Progress } from "../components/Progress";
import { Proof } from "../components/Proof";
import { Suspects } from "../components/Suspects";
import { Top } from "../components/Top";
import { Trace } from "../components/Trace";
import { Where } from "../components/Where";
import { OtherNumbers, Why } from "../components/Why";
import { loadInvestigation, NotFound, type Loaded } from "../data";
import { dayText, metricName, metricValue, verdictWords } from "../format";
import type { Report } from "../types";

/** Loads one report, and shows loading, not found and failed states. */
export function InvestigationPage({ id }: { id: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    setLoaded(null);
    setError(null);
    loadInvestigation(id).then((l) => current && setLoaded(l), (e) => current && setError(e));
    return () => { current = false; };
  }, [id, attempt]);

  if (error instanceof NotFound)
    return <main className="message"><h1>No investigation called {id}</h1><p><a href="/">See all incidents</a></p></main>;
  if (error)
    return (
      <main className="message" role="alert">
        <h1>Could not load {id}</h1>
        <p>The connection may be lost.</p>
        <button type="button" onClick={() => setAttempt(attempt + 1)}>Retry</button>
      </main>
    );
  if (!loaded) return <main className="message" role="status">Loading {id}</main>;
  return <Investigation {...loaded} />;
}

function headline(report: Report): string {
  const d = report.detection;
  if (!d) return "Nothing was measured";
  const normally = `normally ${metricValue(d.expected, d.metric)}`;
  if (d.actual === null) return `${metricName(d.metric)} has no number, ${normally}`;
  return `${metricName(d.metric)} was ${metricValue(d.actual, d.metric)}, ${normally}`;
}

/** What was found, in one line. Every word after the label comes from the report. */
function ResultLine({ report }: { report: Report }) {
  const verdict = report.verdict;
  const causes = (report.suspects ?? []).filter((s) => verdict?.cause_ids.includes(s.suspect_id));
  const alsoWrong = (report.watched ?? []).filter((w) => w.status === "incident");
  return (
    <div className="result">
      {alsoWrong.map((w) => (
        <p key={w.metric}>Also wrong: <b>{metricName(w.metric)} {metricValue(w.actual, w.metric)}</b>, normally {metricValue(w.expected, w.metric)} <Tags ids={w.evidence_ids} /></p>
      ))}
      {causes.length > 0 && <p>{causes.length > 1 ? "Causes" : "Cause"}: <b>{causes.map((c) => c.summary).join(" + ")}</b></p>}
      {verdict?.finding && <p>Finding: <b>{verdict.finding}</b></p>}
      {verdict?.verdict === "INSUFFICIENT_EVIDENCE" && <p>No cause is named, because the evidence does not settle it.</p>}
    </div>
  );
}

/** The page for one loaded report. It only shows what the report contains. */
export function Investigation({ report, isSaved }: Loaded) {
  const [openId, setOpenId] = useState<string | null>(null);
  const d = report.detection;
  const verdict = verdictWords(report.verdict?.verdict, d?.status);
  return (
    <OpenEvidence.Provider value={setOpenId}>
      <Top isSaved={isSaved} />
      <main>
        <div className="title">
          <div>
            <p className="quiet"><a href="/">All incidents</a>, {report.incident_id}{d && <>, {dayText(d.day)}, <code>{d.metric}</code></>}</p>
            <h1>{headline(report)}</h1>
            <ResultLine report={report} />
          </div>
          <div className="right">
            <p className="labels">
              {d?.status === "incident" && <span className="severity">Severity {d.severity ?? "not available"}</span>}
              <span className={`verdict ${verdict.look}`}>{verdict.text}</span>
            </p>
            <Progress report={report} />
          </div>
        </div>
        {!report.complete && <p className="panel">This investigation did not finish, so the report is incomplete.</p>}
        {d && (d.status === "normal" ? (
          <div className="columns">
            <MetricChart report={report} />
            <div className="stack">
              <section className="panel">
                <h2>No incident</h2>
                <p>The latest number is within its normal range, so nothing was investigated. <Tags ids={d.evidence_ids} /></p>
              </section>
              <OtherNumbers report={report} />
            </div>
          </div>
        ) : (
          <>
            <div className="board">
              <div className="stack"><MetricChart report={report} /><Where location={report.location} /></div>
              <Suspects report={report} />
              <div className="stack"><Proof report={report} /><Impact impact={report.impact} /></div>
            </div>
            <div className="columns"><Why report={report} /><OtherNumbers report={report} /></div>
          </>
        ))}
        <Trace trace={report.trace} />
        <EvidenceLog items={report.evidence} />
      </main>
      {openId && (
        <EvidenceDialog key={openId} id={openId} item={report.evidence.find((e) => e.evidence_id === openId)} onClose={() => setOpenId(null)} />
      )}
    </OpenEvidence.Provider>
  );
}
