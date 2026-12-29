import { type ReactNode, useEffect, useState } from "react";
import { Assistant, Written } from "../components/Assistant";
import { Activity } from "../components/Activity";
import { EvidenceDialog, EvidenceLog, OpenEvidence, Tags } from "../components/Evidence";
import { Impact } from "../components/Impact";
import { Layers } from "../components/Layers";
import { NotebookLive } from "../components/Notebook";
import { MetricChart } from "../components/MetricChart";
import { Progress } from "../components/Progress";
import { NotChecked, Proof } from "../components/Proof";
import { Rounds } from "../components/Rounds";
import { SeenBefore } from "../components/SeenBefore";
import { SendBackForm, SentBack } from "../components/SentBack";
import { Suspects } from "../components/Suspects";
import { Top } from "../components/Top";
import { Trace } from "../components/Trace";
import { TryIt } from "../components/TryIt";
import { Where } from "../components/Where";
import { OtherNumbers, Why } from "../components/Why";
import { loadInvestigation, type Loaded } from "../data";
import { FIX_WORDS, howMany, inWords, metricValue, sentence, timeText, titleOf, verdictWords } from "../format";
import { retry } from "../decide";
import { isOver, useIncidents, useInvestigation } from "../live";
import { reportWith } from "../tryIt";
import type { Report, Tried } from "../types";

const none = (id: string, all: string) => (
  <>
    <Top isSaved={all === "/saved"} />
    <main className="message"><h1>No investigation called {id}</h1><p><a href={all}>See all incidents</a></p></main>
  </>
);

/** One investigation from the API. It updates from real events until the investigation is over. */
export function InvestigationPage({ id }: { id: string }) {
  const { report, missing, connected } = useInvestigation(id);
  if (missing) return none(id, "/");
  if (report) return <Investigation report={report} isSaved={false} connected={connected} />;
  return (
    <>
      <Top isSaved={false} connected={connected} />
      <main className="message" role="status">{connected ? `Loading ${id}` : <><h1>Connection lost</h1><p>Trying again. Is FAULTLINE running?</p></>}</main>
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
        <p>{!connected ? "Trying again. Is FAULTLINE running?" : "The next pipeline run opens here by itself."}</p>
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

function measured(report: Report): string {
  const d = report.detection;
  if (!d) return isOver(report.status ?? "failed") ? "Nothing was measured" : "Measuring the latest number";
  const name = titleOf(d.metric, report.names);
  const normally = d.expected === null ? "and what is normal is not known" : `normally ${metricValue(d.expected, d)}`;
  if (d.actual === null && typeof d.shown === "number") return `${name} has no new number. The platform still shows ${metricValue(d.shown, d)}, which may be from an earlier run, ${normally}`;
  if (d.actual === null) return `${name} ${name === "The number" ? "is missing" : "has no number"}, ${normally}`;
  return `${name} was ${metricValue(d.actual, d)}, ${normally}`;
}

const people = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

/** What happened, for a person who knows nothing about the system. Every sentence is from the report. */
function Lead({ report, isSaved, running, fromFiles }: { report: Report; isSaved: boolean; running: boolean; fromFiles: boolean }) {
  const d = report.detection, verdict = report.verdict, told = report.story?.headline;
  const look = running && !verdict ? { text: "Investigating", look: "running" } : verdictWords(verdict?.verdict, d?.status);
  const causes = (report.suspects ?? []).filter((s) => verdict?.cause_ids.includes(s.suspect_id));
  const separate = report.impact?.causes ?? [];
  const alsoWrong = (report.watched ?? []).filter((w) => w.status === "incident");
  const proven = verdict?.verdict === "PROVEN";
  return (
    <header className="lead">
      <div>
        <p className="quiet"><a href={isSaved ? "/saved" : "/"}>{isSaved ? "All saved runs" : "All incidents"}</a><span>{report.incident_id}</span>{report.platform_title && <span>{report.platform_title}</span>}{d && <span>{people(d.day)}</span>}</p>
        <h1>{told ?? measured(report)}</h1>
        {told && <p className="sub">{measured(report)}.</p>}
        {d?.looks_better && d.status === "incident" && <p className="sub"><b>{proven ? "The number looks better than it really is." : "The number is better than usual. That can be wrong too."}</b></p>}
        {d?.warning && <p><b>{d.warning}.</b></p>}
        {d?.why && <p>{d.why}.</p>}
        {alsoWrong.map((w) => <p key={w.metric}>Also wrong: <b>{titleOf(w.metric, report.names)} {w.actual === null ? "has no number" : metricValue(w.actual, w)}</b>, normally {metricValue(w.expected, w)} <Tags ids={w.evidence_ids} /></p>)}
        {causes.length > 0 && separate.length < 2 && <p className="cause">{verdict?.verdict === "SUPPORTED" ? (causes.length > 1 ? "Likely causes" : "Likely cause") : causes.length > 1 ? "Causes" : "Cause"}: <b>{causes.map((c) => c.summary).join(" + ")}</b></p>}
        {report.story?.causes && <p>{report.story.causes}</p>}
        {causes.length > 0 && separate.length > 1 && (
          <ul className="separate" aria-label="Separate causes">{separate.map((c) => (
            <li key={c.run_id}><b>{causes.filter((s) => c.cause_ids.includes(s.suspect_id)).map((s) => s.summary).join(" + ")}</b><span>{howMany(c.records, report.names?.records ?? "records")} wrong because of it</span></li>))}</ul>)}
        {separate.length > 1 && report.story?.counts && <p>{report.story.counts}</p>}
        {report.recovery && !isSaved && <p>{inWords(report.recovery.text, report)}. <span className="quiet">{timeText(report.recovery.at)}</span></p>}
        {(report.story?.also ?? []).map((harm) => <p key={harm} className="cause">Also did harm: <b>{harm}</b></p>)}
        {verdict?.finding && <p>Finding: <b>{verdict.finding}</b></p>}
        {verdict?.finding && (report.checks ?? []).filter((c) => c.finding === verdict.finding && c.result === "supports").map((c) => <p key={c.text}>{c.text}. <Tags ids={c.evidence_ids} /></p>)}
        {verdict?.verdict === "INSUFFICIENT_EVIDENCE" && <p>No cause is named, because the evidence does not settle it.</p>}
      </div>
      <div className="answer">
        <p className={`verdict ${look.look}`}>{look.text}</p>
        {verdict?.confidence && <p>{verdict.confidence} confidence</p>}
        {d?.status === "incident" && (d.severity || !running) && <p>Severity {d.severity ?? "not available"}</p>}
        {d?.status === "incident" && !!report.domains?.length && <p className="failed-part">What failed: {report.domains.map((x) => x.name).join(", ")}</p>}
        {!report.fix?.match(/^(approved|verifying|resolved|partly|not_recovered)$/) && report.recovery && <p className={report.recovery.result === "resolved" ? "ok-text" : "bad-text"}><b>{report.recovery.result === "resolved" ? "Recovered" : FIX_WORDS[report.recovery.result]}</b></p>}
        {report.fix === "resolved" && <p className="ok-text"><b>{FIX_WORDS.resolved}</b></p>}
        {!isSaved && !running && !fromFiles && proven && <a className="button" href={`/incidents/${report.incident_id}/approval`}>{report.fix ? "Open the fix" : "Draft and test a fix"}</a>}
        {!isSaved && report.fix && report.fix !== "resolved" && <p>{FIX_WORDS[report.fix] ?? report.fix}</p>}
      </div>
    </header>
  );
}

/** The page for one loaded report. It answers in this order: what happened, where, the proof, how we know, and then every detail. */
export function Investigation({ report, isSaved, connected }: Loaded & { connected?: boolean }) {
  const [openIds, setOpenIds] = useState<string[] | null>(null);
  const [tried, setTried] = useState<Tried | null>(null);
  const d = report.detection;
  const running = report.status !== undefined && !isOver(report.status);
  const fromFiles = report.platform === "files", proven = report.verdict?.verdict === "PROVEN", counted = !!report.impact?.available;
  const impact = <Impact impact={report.impact} running={running} words={(text) => inWords(text, report)} />;
  return (
    <OpenEvidence.Provider value={setOpenIds}>
      <Top isSaved={isSaved} connected={connected} />
      <main className="incident">
        <Lead {...{ report, isSaved, running, fromFiles }} />
        {running && <Progress report={report} />}
        {d && <div className="ground">
          {tried && <p className="yours"><b>With your choice, on the copy.</b> The company still shows {metricValue(d.actual, d)}.</p>}
          <Layers report={tried ? reportWith(report, tried) : report} />
          {!isSaved && !running && !fromFiles && d.status === "incident" && report.complete && <TryIt report={report} onResult={setTried} />}
        </div>}
        {running && <SeenBefore report={report} />}
        {running && !isSaved && <NotebookLive report={report} running />}
        {running && <Activity steps={report.trace?.items ?? []} />}
        {!report.complete && !running && <Failed report={report} isSaved={isSaved} fromFiles={fromFiles} />}
        {d && (d.status === "normal" ? (
          <section className="panel">
            <h2>No incident</h2>
            <p>The latest number is within its normal range, so nothing was investigated. <Tags ids={d.evidence_ids} /></p>
          </section>
        ) : (
          <>
            {!running && !proven && <Why report={report} />}
            {counted ? <div className="columns wide-left"><Proof report={report} />{impact}</div> : <Proof report={report} />}
            {!!report.next_steps?.length && <section className="panel"><h2>What a person can do now</h2><ol className="plain">{report.next_steps.map((s) => <li key={s}>{inWords(s, report)}</li>)}</ol></section>}
            <SentBack report={report} />
            {fromFiles && !running && <p className="panel">This incident came from files, so there is no system on which a fix could be tested. <a href="/files">Open files again</a> to add what is missing.</p>}
            {(running || proven) && <Why report={report} />}
            {!running && proven && <NotChecked report={report} />}
            {!running && <SeenBefore report={report} stopped={!report.complete} />}
            {!running && !isSaved && <NotebookLive report={report} />}
            {!isSaved && !running && !fromFiles && report.verdict && [null, undefined, "no_fix", "sent_back", "rejected", "partly", "not_recovered"].includes(report.fix) && <SendBackForm key={report.sent_back?.round ?? 0} report={report} />}
          </>
        ))}
        {d && <section className="details" aria-labelledby="details-title">
          <h2 id="details-title">Details</h2>
          {d.status !== "normal" && !counted && <Fold name="Impact">{impact}</Fold>}
          {(!!report.rounds?.length || !!report.rounds_stopped) && <Fold name="What was checked next">{<Rounds report={report} />}</Fold>}
          <Fold name="By day"><MetricChart report={report} /></Fold>
          {d.status !== "normal" && <Fold name="Every change that was looked at"><Suspects report={report} /></Fold>}
          {d.status !== "normal" && <Fold name="Each step of the pipeline"><Where location={report.location} names={report.names} detection={d} /></Fold>}
          <Fold name="Other numbers"><OtherNumbers report={report} /></Fold>
          {!!report.timeline?.length && <Fold name="Timeline"><Timeline report={report} /></Fold>}
          {d.status !== "normal" && <Fold name="The report as text"><Written report={report} /></Fold>}
          {d.status !== "normal" && <Fold name="What the AI added"><Assistant report={report} /></Fold>}
        </section>}
        <Trace trace={report.trace} />
        <EvidenceLog items={report.evidence} />
      </main>
      {openIds && <EvidenceDialog key={openIds.join()} ids={openIds} items={report.evidence} onClose={() => setOpenIds(null)} />}
    </OpenEvidence.Provider>
  );
}

/** Why it failed, and a way to start again. The watcher never repeats a failed one by itself. */
function Failed({ report, isSaved, fromFiles }: { report: Report; isSaved: boolean; fromFiles: boolean }) {
  const [busy, setBusy] = useState(false), [problem, setProblem] = useState("");
  const again = () => {
    setBusy(true); setProblem("");
    retry(report.incident_id).then((next) => window.location.assign(`/incidents/${next.incident_id}`), (error: Error) => { setProblem(error.message); setBusy(false); });
  };
  return (
    <section className="panel">
      <h2>This investigation failed</h2>
      <p>{report.failed_because ? sentence(report.failed_because) : "It did not finish, so the report is incomplete."}</p>
      {!isSaved && !fromFiles && <><p className="quiet">FAULTLINE does not repeat a failed one by itself. A new investigation looks at the newest pipeline run and gets its own number. This one stays as it is.</p>
        <button disabled={busy} onClick={again}>{busy ? "Starting" : "Investigate again"}</button></>}
      {problem && <p role="alert" className="bad-text">{problem}</p>}
    </section>
  );
}

const Fold = ({ name, children }: { name: string; children: ReactNode }) => <details className="fold"><summary>{name}</summary>{children}</details>;

function Timeline({ report }: { report: Report }) {
  return <ol className="timeline">{report.timeline!.map((e, i) => <li key={i} className={e.kind}><span className="quiet">{timeText(e.at)}</span> {e.text} <Tags ids={e.evidence_ids} /></li>)}</ol>;
}
