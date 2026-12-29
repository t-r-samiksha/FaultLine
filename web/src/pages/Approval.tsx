import { useEffect, useState } from "react";
import { Layers } from "../components/Layers";
import { Top } from "../components/Top";
import { NotFound, readReport } from "../data";
import { checkRecovery, chosenFix, decide, draftPackage, patchLink, readPackage, reportApplied } from "../decide";
import { FIX_WORDS, inWords, metricValue, timeText, titleOf } from "../format";
import { exampleText, reportWith } from "../tryIt";
import type { AgainAnswer, Fix, FixTest, Package, Report } from "../types";

/** The five tests, in this order. */
const TESTS = ["recovered", "repaired", "honest", "contained", "reversible"];
const CHECK_MS = 5000;
const WRITTEN_BY = { faultline: "Fixed rules", ai: "AI", person: "Engineer" };

/** Only true when every one of the five tests was run and passed. */
const passedAll = (fix: Fix) => TESTS.every((name) => fix.tests[name]?.passed);
const recommended = (fix: Fix) => `Recommended${passedAll(fix) ? `: passed all ${TESTS.length} tests` : ""}`;

/** What the AI did for these fixes. Its drafts pass the same tests as the others, or they are rejected. */
export function aiText(pack: Package): string {
  if (!pack.ai || pack.ai.status === "off") return "The AI wrote no draft, because it is turned off.";
  if (pack.ai.status === "unavailable") return `The AI wrote ${pack.ai.drafts ? "its drafts, but then stopped" : "no draft"}: ${pack.ai.reason}.`;
  return `The AI wrote ${pack.ai.drafts} draft${pack.ai.drafts === 1 ? "" : "s"}, tested like every other fix.${pack.ai.asked_again ? " A failed draft and its reason went back to it once." : ""}`;
}

/** Review the tested fixes, decide, and see whether the number recovered. FAULTLINE applies nothing. */
export function ApprovalPage({ id }: { id: string }) {
  const [pack, setPack] = useState<Package | null | undefined>();     // null: nothing was drafted yet
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const [answer, setAnswer] = useState("");
  const [report, setReport] = useState<Report | null>(null);     // only for the number now and the plain names
  useEffect(() => { readReport(id).then(setReport, () => {}); }, [id]);
  const read = () => readPackage(id).then(setPack, (error) => (error instanceof NotFound ? setPack(null) : setProblem(String(error.message))));
  useEffect(() => { void read(); }, [id]);

  /** Do one thing, then read the package again, so the page always shows what is saved. */
  const act = async (work: () => Promise<unknown>) => {
    setBusy(true); setProblem(""); setAnswer("");
    try { setAnswer(againText(await work() as AgainAnswer | null)); setNote(""); } catch (error) { setProblem((error as Error).message); }
    await read(); setBusy(false);
  };
  // After the approval FAULTLINE looks at every new pipeline run by itself, so this page only reads what it found.
  const approved = pack?.status === "approved";
  useEffect(() => {
    if (!approved) return;
    const timer = setInterval(() => void read(), CHECK_MS);
    return () => clearInterval(timer);
  }, [approved, id]);
  const waiting = pack?.status === "verifying";
  useEffect(() => {
    if (!waiting) return;
    const look = () => checkRecovery(id).then(read, (error) => setProblem(error.message));
    void look();
    const timer = setInterval(look, CHECK_MS);
    return () => clearInterval(timer);
  }, [waiting, id]);

  return <Approval {...{ id, pack, problem, busy, note, setNote, name, setName, answer, act, report }} />;
}

interface Shown {
  id: string; pack: Package | null | undefined; problem: string; busy: boolean; note: string;
  setNote: (note: string) => void; name: string; setName: (name: string) => void; answer: string; act: (work: () => Promise<unknown>) => void; report?: Report | null;
}

/** A rejected fix is final, until a person has the incident investigated again. */
const roundAfterReject = (pack: Package, report: Report | null) =>
  pack.status === "rejected" && !!report?.sent_back && Date.parse(report.sent_back.at) > Date.parse(pack.decisions.at(-1)?.at ?? "");

/** What became of a note that was sent back. */
export function againText(answer: AgainAnswer | null): string {
  if (!answer?.again) return "";
  return answer.again.started ? `Round ${answer.again.round} has started. FAULTLINE tests what your note points to.` : `Your note is saved, but no new investigation started. ${answer.again.why}`;
}

export function Approval({ id, pack, problem, busy, note, setNote, name, setName, answer, act, report = null }: Shown) {
  const nobody = busy || !name.trim();
  const draft = <button disabled={busy} onClick={() => act(() => draftPackage(id))}>{busy ? "Testing fixes in the sandbox" : "Draft and test fixes"}</button>;
  const chosen = pack && chosenFix(pack);
  const say = (text: string) => (report ? inWords(text, report) : text);
  return (
    <>
      <Top isSaved={false} connected />
      <main>
        <header className="page-head">
          <p className="quiet"><a href={`/incidents/${id}`}>Back to {id}</a>{pack && <>, package version {pack.version}</>}</p>
          <h1>{pack ? headOf(pack) : "Fixes for this incident"}</h1>
          {pack && <p>{report?.story?.headline ? `${report.story.headline}.` : say(pack.summary)}</p>}
        </header>
        {pack?.status === "resolved" && <p className="panel recovered" role="status">Recovered. The number and the records are right again.</p>}
        {pack?.left && <p className="panel"><b>Still wrong after this fix:</b> {say(pack.left)}.</p>}
        {answer && <p role="status" className="panel">{answer} <a href={`/incidents/${id}`}>Open the investigation</a></p>}
        {problem && <p role="alert" className="panel bad-text">{problem}</p>}
        {pack === null && <section className="panel"><p>FAULTLINE can draft fixes and test each one in its sandbox. It never applies one.</p>{draft}</section>}
        {pack && (
          <>
            {chosen?.healed && report?.detection && <Healed fix={chosen} report={report} />}
            <div className="columns wide-left">
              <Compared pack={pack} chosen={chosen} report={report} />
            <section className="panel" aria-live="polite">
                <h2>Your decision</h2>
                {(pack.status === "awaiting_approval" || pack.status === "no_fix") && (
                  <>
                    <p>{chosen ? "Approving changes nothing on the platform. You apply the patch yourself." : "No fix passed, so there is nothing to approve. If you know more, send it back with a note."}</p>
                    <label>Your name<input value={name} maxLength={100} autoComplete="name" onChange={(e) => setName(e.target.value)} /></label>
                    <p className="quiet">The name is saved with your decision. FAULTLINE does not verify it.</p>
                    <label>Note, needed to send back or reject. To send back, name a change ID, a step, a table or a setting to test<textarea value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} /></label>
                    <p className="buttons">
                      {chosen && <button disabled={nobody} onClick={() => act(() => decide(id, pack, "approve", note, name))}>Approve this patch</button>}
                      <button disabled={nobody || !note.trim()} onClick={() => act(() => decide(id, pack, "send_back", note, name))}>Send back</button>
                      {chosen && <button disabled={nobody || !note.trim()} onClick={() => act(() => decide(id, pack, "reject", note, name))}>Reject</button>}
                    </p>
                  </>
                )}
                {pack.status === "approved" && (
                  <>
                    <p>Now apply it with your own system and run your pipeline. FAULTLINE cannot do that. It looks at every new run and shows here whether the number recovered.</p>
                    <p className="buttons"><a className="button" href={`/incidents/${id}/apply`}>Apply it in your own system</a>
                      <button disabled={busy} onClick={() => act(() => reportApplied(id))}>I have applied this</button></p>
                  </>
                )}
                {(["no_fix", "sent_back", "partly", "not_recovered"].includes(pack.status) || roundAfterReject(pack, report)) && draft}
                {pack.recovery && (
                  <>
                    <p>{pack.recovery.text}</p>
                    <ul className="plain">{Object.entries(pack.recovery.checks).map(([name, check]) => (
                      <li key={name}><b className={check.passed ? "ok-text" : "bad-text"}>{check.passed ? "Passed" : "Failed"}, {name.replace("_", " ")}:</b> {check.text}</li>))}</ul>
                  </>
                )}
                {pack.decisions.map((d) => <p key={d.at} className="quiet">Version {d.package_version}: {d.decision.replace("_", " ")}{d.name && ` by ${d.name}, ${timeText(d.at)}`}{d.note && `, "${d.note}"`}</p>)}
              </section>
            </div>
            <section className="panel">
              <h2>Every fix and its five tests</h2>
              <ul className="fixes">{[...pack.fixes].sort((a, b) => Number(b === chosen) - Number(a === chosen)).map((fix) => (
                <li key={fix.fix_id} className={fix === chosen ? "chosen" : ""}>
                  <h3>{say(fix.title)}</h3>
                  <p className="quiet">{fix.fix_id}. Written by {WRITTEN_BY[fix.drafted_by]}{fix.changed_lines ? `, ${fix.changed_lines} changed lines` : ""}. The number with it: {fix.value === null ? "none" : report?.detection ? metricValue(fix.value, report.detection) : fix.value}</p>
                  <dl>{TESTS.map((name) => <Tested key={name} name={name} test={fix.tests[name]} text={say(fix.tests[name]?.text ?? "")} />)}</dl>
                  <p className="result">{fix === chosen ? recommended(fix) : fix.result === "pass" ? "Passed" : "Rejected"}</p>
                </li>))}</ul>
              <p className="quiet">{aiText(pack)} When several pass, the one with the fewest changed lines is recommended.</p>
              {pack.not_drafted.map((text) => <p key={text} className="quiet">No patch for {text}</p>)}
            </section>
            {chosen && (
              <section className="panel">
                <h2>Patch of {chosen.fix_id}</h2>
                {chosen.kind === "setting" && <p>This file changes one setting, not SQL. A person applies it on the place where the company keeps its settings.</p>}
                <pre className="patch">{chosen.patch.split("\n").map((line, n) => (
                  <span key={n} className={/^(\+\+\+|---) /.test(line) ? "" : line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : ""}>{line + "\n"}</span>))}</pre>
                <p className="quiet">SHA-256 {chosen.patch_sha256}. <a href={patchLink(id)}>Download the patch</a></p>
              </section>
            )}
            <section className="panel">
              <h2>Before you decide</h2>
              <ul className="plain">
                {chosen?.risks.map((text) => <li key={text}><b>Risk:</b> {text}</li>)}
                <li><b>Past data:</b> {pack.past_data}</li>
                {pack.rollback.length > 0 && <li><b>To take it back:</b><ol className="plain">{pack.rollback.map((text) => <li key={text}>{say(text)}</li>)}</ol></li>}
                {pack.unknowns.map((text) => <li key={text}><b>Unknown:</b> {text}</li>)}
              </ul>
            </section>
          </>
        )}
      </main>
    </>
  );
}

const HEADS: Record<string, string> = { awaiting_approval: "A tested fix is waiting for your decision", no_fix: "No fix passed every test", approved: "Approved. Now it must be applied", resolved: "The number is right again",
  partly: "The number is normal, but not every record is right", not_recovered: "The number did not recover", verifying: "Checking whether the number recovered", rejected: "The fix was rejected", sent_back: "Sent back for another look" };
const headOf = (pack: Package) => HEADS[pack.status] ?? FIX_WORDS[pack.status] ?? pack.status;

/** The number and the records now and with the fix, and why the other fixes were rejected. Every value is from the tests. */
function Compared({ pack, chosen, report }: { pack: Package; chosen?: Fix | null; report: Report | null }) {
  const d = report?.detection, wrong = report?.impact?.groups.filter((g) => ["wrongly_bad", "wrongly_good", "missing", "wrong_value", "only_in_bad_run"].includes(g.name)).reduce((sum, g) => sum + g.records, 0);
  const others = pack.fixes.filter((fix) => fix !== chosen), left = chosen?.tests.repaired?.records;
  return (
    <section className="panel">
      {chosen && <p className="recommended">{recommended(chosen)}</p>}
      <h2>{chosen ? (report ? inWords(chosen.title, report) : chosen.title) : "What was tried"}</h2>
      {chosen && d && (
        <table className="compared">
          <thead><tr><td /><th scope="col">Now</th><th scope="col">With the fix, on the copy</th></tr></thead>
          <tbody>
            <tr><th scope="row">{titleOf(d.metric, report?.names)}</th><td className="bad-text">{metricValue(d.actual, d)}</td><td className="ok-text">{metricValue(chosen.value, d)}</td></tr>
            {chosen.healed && <tr><th scope="row">Repaired</th><td /><td className="ok-text">{chosen.healed.repaired}</td></tr>}
            {chosen.healed && <tr><th scope="row">Really {report?.names?.bad ?? "bad"}, and still shown</th><td /><td>{chosen.healed.stay_bad}</td></tr>}
            {!!wrong && typeof left === "number" && <tr><th scope="row">{titleOf(report?.names?.records ?? "records")} with a wrong result</th><td className="bad-text">{wrong}</td><td className={left ? "bad-text" : "ok-text"}>{left}</td></tr>}
          </tbody>
        </table>)}
      {chosen?.healed?.example && <p>{exampleText(chosen.healed.example, report?.names, "with the fix")}</p>}
      {others.length > 0 && <ul className="others">{others.map((fix) => (
        <li key={fix.fix_id}><b>{report ? inWords(fix.title, report) : fix.title}</b> <b className={fix.result === "pass" ? "" : "bad-text"}>{fix.result === "pass" ? "Also passed" : "Did not pass"}</b>
          {fix.result !== "pass" && <p>{fix.would ?? Object.values(fix.tests).filter((test) => !test.passed).map((test) => test.text).join(". ")}</p>}</li>))}</ul>}
    </section>
  );
}

/** The layers as they are today and with the fix. Both are results of the sandbox. */
function Healed({ fix, report }: { fix: Fix; report: Report }) {
  const [healed, setHealed] = useState(true);
  return (
    <div className="ground">
      <p className="either" role="group" aria-label="Show the pipeline"><button aria-pressed={!healed} onClick={() => setHealed(false)}>Today</button><button aria-pressed={healed} onClick={() => setHealed(true)}>With the fix, on the copy</button></p>
      <Layers report={healed ? reportWith(report, { value: fix.value, is_bad: fix.tests.recovered?.passed ? false : true, wrong: fix.tests.repaired?.records ?? 0, broken_step: null, stopped_step: null }) : report} />
    </div>
  );
}

function Tested({ name, test, text }: { name: string; test?: FixTest; text: string }) {
  return <><dt>{name}</dt><dd><b className={!test ? "quiet" : test.passed ? "ok-text" : "bad-text"}>{!test ? "Not run" : test.passed ? "Pass" : "Fail"}</b> <span>{text}</span></dd></>;
}
