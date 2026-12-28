import { useEffect, useState } from "react";
import { Assistant, Written } from "../components/Assistant";
import { Activity } from "../components/Activity";
import { EvidenceDialog, EvidenceLog, OpenEvidence, Tags } from "../components/Evidence";
import { Impact } from "../components/Impact";
import { MetricChart } from "../components/MetricChart";
import { Progress } from "../components/Progress";
import { Proof } from "../components/Proof";
import { Rounds } from "../components/Rounds";
import { SendBackForm, SentBack } from "../components/SentBack";
import { Suspects } from "../components/Suspects";
import { Top } from "../components/Top";
import { Trace } from "../components/Trace";
import { Where } from "../components/Where";
import { OtherNumbers, Why } from "../components/Why";
import { loadInvestigation, type Loaded } from "../data";
import { dayText, FIX_WORDS, metricName, metricValue, verdictWords } from "../format";
import { isOver, useIncidents, useInvestigation } from "../live";
import type { Report } from "../types";

const none = (id: string, all: string) => <main className="message"><h1>No investigation called {id}</h1><p><a href={all}>See all incidents</a></p></main>;

/** One investigation from the API. It updates from real events until the investigation is over. */
export function InvestigationPage({ id }: { id: string }) {
  const { report, missing, connected } = useInvestigation(id);
  if (missing) return none(id, "/");
  if (report) return <Investigation report={report} isSaved={false} connected={connected} />;
  return (
    <>
      <Top isSaved={false} connected={connected} />
      <main className="message" role="status">{connected ? `Loading ${id}` : <><h1>Connection lost</h1><p>Trying again.</p></>}</main>
    </>
  );
}

/** Always shows the newest investigation, and changes to a new one when the watcher starts it. */
export function NewestPage() {
  const { rows, connected } = useIncidents();
  if (rows?.length) return <InvestigationPage key={rows[0].incident_id} id={rows[0].incident_id} />;
  return (
    <>
      <Top isSaved={false} connected={connected} />
      <main className="message" role="status">
        <h1>{!connected ? "Connection lost" : rows ? "Watching the platform" : "Loading"}</h1>
        <p>{!connected ? "Trying again." : "The next pipeline run opens here by itself."}</p>
      </main>
    </>
  );
}

export function SavedInvestigationPage({ id }: { id: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => { loadInvestigation(id).then(setLoaded, () => setMissing(true)); }, [id]);
  if (missing) return none(id, "/saved");
  return loaded ? <Investigation {...loaded} /> : <main className="message" role="status">Loading {id}</main>;
}

function headline(report: Report): string {
  const d = report.detection;
  if (!d) return isOver(report.status ?? "failed") ? "Nothing was measured" : "Measuring the latest number";
  const normally = d.expected === null ? "and what is normal is not known" : `normally ${metricValue(d.expected, d)}`;
  if (d.actual === null) return `${metricName(d.metric)} ${metricName(d.metric) === "The number" ? "is missing" : "has no number"}, ${normally}`;
  return `${metricName(d.metric)} was ${metricValue(d.actual, d)}, ${normally}`;
}

/** What was found, in one line. Every word after the label comes from the report. */
function ResultLine({ report }: { report: Report }) {
  const verdict = report.verdict;
  const causes = (report.suspects ?? []).filter((s) => verdict?.cause_ids.includes(s.suspect_id));
  const alsoWrong = (report.watched ?? []).filter((w) => w.status === "incident");
  return (
    <div className="result">
      {alsoWrong.map((w) => (
        <p key={w.metric}>Also wrong: <b>{metricName(w.metric)} {metricValue(w.actual, w)}</b>, normally {metricValue(w.expected, w)} <Tags ids={w.evidence_ids} /></p>
      ))}
      {causes.length > 0 && <p>{causes.length > 1 ? "Causes" : "Cause"}: <b>{causes.map((c) => c.summary).join(" + ")}</b></p>}
      {report.story?.causes && <p>{report.story.causes}</p>}
      {causes.length > 0 && (report.impact?.causes?.length ?? 0) > 1 && report.impact!.causes!.map((c) => (
        <p key={c.run_id}><b>{causes.filter((s) => c.cause_ids.includes(s.suspect_id)).map((s) => s.summary).join(" + ")}</b>: {c.records} records with a wrong result</p>
      ))}
      {verdict?.finding && <p>Finding: <b>{verdict.finding}</b></p>}
      {verdict?.verdict === "INSUFFICIENT_EVIDENCE" && <p>No cause is named, because the evidence does not settle it.</p>}
    </div>
  );
}

/** The page for one loaded report. It only shows what the report contains. */
export function Investigation({ report, isSaved, connected }: Loaded & { connected?: boolean }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const d = report.detection;
  const running = report.status !== undefined && !isOver(report.status);
  const fromFiles = report.platform === "files";
  const verdict = running && !report.verdict ? { text: "Investigating", look: "running" } : verdictWords(report.verdict?.verdict, d?.status);
  return (
    <OpenEvidence.Provider value={setOpenId}>
      <Top isSaved={isSaved} connected={connected} />
      <main>
        <div className="title">
          <div>
            <p className="quiet"><a href={isSaved ? "/saved" : "/"}>{isSaved ? "All saved runs" : "All incidents"}</a>, {report.incident_id}{d && <>, {dayText(d.day)}, <code>{d.metric}</code></>}{report.platform_title && <>, {report.platform_title}</>}</p>
            <h1>{headline(report)}</h1>
            {d?.looks_better && d.status === "incident" && <p><b>{report.verdict?.verdict === "PROVEN" ? "The number looks better than it really is." : "The number is better than usual. That can be wrong too."}</b></p>}
            {d?.warning && <p><b>{d.warning}.</b></p>}
            {d?.why && <p>{d.why}.</p>}
            {report.location?.few_records && <p>{report.location.few_records}.</p>}
            <ResultLine report={report} />
          </div>
          <div className="right">
            <p className="labels">
              {d?.status === "incident" && (d.severity || !running) && <span className="severity">Severity {d.severity ?? "not available"}</span>}
              <span className={`verdict ${verdict.look}`}>{verdict.text}{report.verdict?.confidence && `, ${report.verdict.confidence.toLowerCase()} confidence`}</span>
              {report.fix === "resolved" && <span className="verdict normal">{FIX_WORDS.resolved}</span>}
            </p>
            <Progress report={report} />
          </div>
        </div>
        {running && <Activity steps={report.trace?.items ?? []} />}
        {!report.complete && !running && <p className="panel">This investigation did not finish, so the report is incomplete.</p>}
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
              <div className="stack"><Proof report={report} />{!isSaved && !running && !fromFiles && report.verdict?.verdict === "PROVEN" && <p className="panel"><a href={`/incidents/${report.incident_id}/approval`}>{report.fix ? "Open the fix" : "Draft and review a fix"}</a>{report.fix && <>. {FIX_WORDS[report.fix] ?? report.fix}</>}</p>}<Impact impact={report.impact} running={running} /></div>
            </div>
            {!!report.next_steps?.length && <section className="panel"><h2>What a person can do now</h2><ol className="plain">{report.next_steps.map((s) => <li key={s}>{s}</li>)}</ol></section>}
            <SentBack report={report} />
            {fromFiles && !running && <p className="panel">This incident came from files, so there is no system on which a fix could be tested. <a href="/files">Open files again</a> to add what is missing.</p>}
            {!isSaved && !running && !fromFiles && report.verdict && [null, undefined, "no_fix", "sent_back", "rejected", "not_recovered"].includes(report.fix) && <SendBackForm key={report.sent_back?.round ?? 0} report={report} />}
            <Rounds report={report} />
            <div className="columns"><Why report={report} /><OtherNumbers report={report} /></div>
            <div className="columns"><Written report={report} /><Assistant report={report} /></div>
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
