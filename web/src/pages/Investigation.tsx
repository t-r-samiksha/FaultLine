import { useEffect, useState } from "react";
import { EvidenceDialog, EvidenceLog, OpenEvidence, Tags } from "../components/Evidence";
import { MetricChart } from "../components/MetricChart";
import { Progress } from "../components/Progress";
import { Proof } from "../components/Proof";
import { Suspects } from "../components/Suspects";
import { Where } from "../components/Where";
import { Impact, OtherNumbers, Why } from "../components/Why";
import { loadInvestigation, NotFound, type Loaded } from "../data";
import { dayText, metricName, metricValue, VERDICT_WORDS } from "../format";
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
    return <main className="message"><h1>No investigation called {id}</h1><p>Check the ID in the address.</p></main>;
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

function verdictWords(report: Report): { text: string; look: string } {
  if (report.verdict) return { text: VERDICT_WORDS[report.verdict.verdict], look: report.verdict.verdict === "PROVEN" ? "proven" : "weak" };
  if (report.detection?.status === "normal") return { text: "No incident", look: "normal" };
  return { text: "Verdict not available", look: "weak" };
}

/** The page for one loaded report. It only shows what the report contains. */
export function Investigation({ report, isSample }: Loaded) {
  const [openId, setOpenId] = useState<string | null>(null);
  const d = report.detection;
  const verdict = verdictWords(report);
  return (
    <OpenEvidence.Provider value={setOpenId}>
      <header className="top">
        <span className="brand">FAULTLINE</span>
        {isSample && <span className="sample">Sample data</span>}
      </header>
      <main>
        <div className="title">
          <div>
            <p className="quiet">{report.incident_id}{d && <>, {dayText(d.day)}, <code>{d.metric}</code></>}</p>
            <h1>{headline(report)}</h1>
          </div>
          <p className="labels">
            {d?.status === "incident" && <span className="severity">Severity {d.severity ?? "not available"}</span>}
            <span className={`verdict ${verdict.look}`}>{verdict.text}</span>
          </p>
        </div>
        {!report.complete && <p className="panel">This investigation did not finish, so the report is incomplete.</p>}
        <Progress report={report} />
        {d && (d.status === "normal" ? (
          <div className="columns">
            <MetricChart report={report} />
            <section className="panel">
              <h2>No incident</h2>
              <p>The latest number is within its normal range, so nothing was investigated. <Tags ids={d.evidence_ids} /></p>
            </section>
          </div>
        ) : (
          <>
            <div className="columns"><MetricChart report={report} /><Where location={report.location} /></div>
            <div className="columns"><Suspects report={report} /><div className="stack"><Proof report={report} /><Why report={report} /><Impact report={report} /></div></div>
          </>
        ))}
        <OtherNumbers report={report} />
        <EvidenceLog items={report.evidence} />
      </main>
      {openId && (
        <EvidenceDialog key={openId} id={openId} item={report.evidence.find((e) => e.evidence_id === openId)} onClose={() => setOpenId(null)} />
      )}
    </OpenEvidence.Provider>
  );
}
