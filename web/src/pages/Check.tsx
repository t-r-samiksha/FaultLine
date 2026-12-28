import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Top } from "../components/Top";
import { get } from "../data";
import { checkChange, decideMemory } from "../decide";
import { dayText, sentence, sizeText } from "../format";
import type { CheckAnswer, CheckPart, Memory, StepSql } from "../types";

const TONE: Record<CheckAnswer["result"], string> = { no_known_problem: "ok-text", changes: "warn-text", brings_back: "bad-text", does_not_run: "bad-text" };
const WORDS: Record<CheckPart["result"], [string, string]> = {
  same: ["ok-text", "Same results"], changes: ["warn-text", "Other results"], brings_back: ["bad-text", "Comes back"],
  already: ["quiet", "Already so today"], not_tested: ["warn-text", "Not tested"], failed: ["bad-text", "Does not run"],
};

/** A person gives the new SQL of one step. It runs only in the sandbox, on today's data and on every solved incident. */
export function CheckPage() {
  const [steps, setSteps] = useState<StepSql[] | null>(null);
  const [tests, setTests] = useState<Memory[] | null>(null);
  const [answer, setAnswer] = useState<CheckAnswer | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const readTests = useCallback(() => void get<{ items: Memory[] }>("/memory").then((found) => setTests(found.items), (error: Error) => setProblem(error.message)), []);
  useEffect(() => { get<{ items: StepSql[] }>("/steps").then((found) => setSteps(found.items), (error: Error) => setProblem(error.message)); readTests(); }, [readTests]);
  const check = (step: string, sql: string) => {
    setBusy(true); setProblem(""); setAnswer(null);
    checkChange(step, sql).then((found) => { setAnswer(found); readTests(); }, (error: Error) => setProblem(error.message)).finally(() => setBusy(false));
  };
  const decide = (test: Memory, name: string, reason: string) => decideMemory(test.incident_id, !test.active, name, reason).then(readTests);
  return <><Top isSaved={false} connected /><Check {...{ steps, tests, answer, problem, busy, check, decide }} /></>;
}

interface Props { steps: StepSql[] | null; tests: Memory[] | null; answer: CheckAnswer | null; problem: string; busy: boolean; check: (step: string, sql: string) => void; decide: (test: Memory, name: string, reason: string) => Promise<unknown> }

export function Check({ steps, tests, answer, problem, busy, check, decide }: Props) {
  const [chosen, setChosen] = useState("");
  const step = steps?.find((s) => s.step === chosen) ?? steps?.[0];
  const send = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); if (step) check(step.step, String(new FormData(e.currentTarget).get("sql"))); };
  return (
    <main className="check">
      <header className="page-head">
        <h1>Check a change before it goes live</h1>
        <p>FAULTLINE runs your new SQL in its sandbox, on today&apos;s data and on every incident that was solved. Nothing changes in your system.</p>
      </header>
      <section className="panel" aria-labelledby="new-sql">
        <h2 id="new-sql">The new SQL</h2>
        {step ? (
          <form onSubmit={send}>
            <label>Step<select value={step.step} onChange={(e) => setChosen(e.target.value)}>{steps!.map((s) => <option key={s.step} value={s.step}>{s.title}</option>)}</select></label>
            <label>SQL of this step. It starts with what runs today<textarea key={step.step} name="sql" className="sql" defaultValue={step.sql} rows={12} maxLength={100000} spellCheck={false} required /></label>
            <p className="buttons"><button disabled={busy}>{busy ? "Running it in the sandbox" : "Check this SQL"}</button></p>
          </form>
        ) : !problem && <p role="status">Reading the steps</p>}
        {problem && <p role="alert" className="bad-text">{problem}</p>}
      </section>
      <div aria-live="polite">{answer && <Result answer={answer} />}</div>
      <SavedTests tests={tests} decide={decide} />
    </main>
  );
}

export function Result({ answer }: { answer: CheckAnswer }) {
  return (
    <section className="panel checked" aria-labelledby="answer">
      <h2 id="answer" className={TONE[answer.result]}>{answer.headline}</h2>
      <p>{sentence(answer.text)}{answer.same_sql && " This is the same SQL as today."}</p>
      <ul className="plain parts">
        {answer.parts.map((p) => (
          <li key={p.incident_id ?? "today"}>
            <b className={WORDS[p.result][0]}>{WORDS[p.result][1]}</b>
            <div>
              <h3>{p.incident_id ? <><a href={`/incidents/${p.incident_id}`}>{p.incident_id}</a> {p.title}</> : p.title}</h3>
              <p>{sentence(p.text)}</p>
              {!!p.examples.length && (
                <table className="examples"><caption>{p.examples.length === 1 ? "One example" : `${p.examples.length} examples`}</caption>
                  <thead><tr><th scope="col">Priority</th><th scope="col">{p.incident_id ? "Right" : "Today"}</th><th scope="col">With the new SQL</th></tr></thead>
                  <tbody>{p.examples.map((e, i) => <tr key={i}><td>{e.priority ?? "None"}</td><td>{e.before}</td><td>{e.after}</td></tr>)}</tbody>
                </table>)}
            </div>
          </li>))}
      </ul>
    </section>
  );
}

function SavedTests({ tests, decide }: { tests: Memory[] | null; decide: Props["decide"] }) {
  return (
    <section className="panel" aria-labelledby="saved-tests">
      <h2 id="saved-tests">Tests from solved incidents</h2>
      <p>When a cause was proven and the repair worked, FAULTLINE keeps that day as a test. Record numbers are replaced, and nothing private is kept.</p>
      {tests && !tests.length && <p>There is no test yet. The first one appears after the first proven incident has recovered.</p>}
      {!!tests?.length && <ul className="plain tests">{tests.map((t) => <Test key={t.incident_id} test={t} decide={decide} />)}</ul>}
    </section>
  );
}

function Test({ test, decide }: { test: Memory; decide: Props["decide"] }) {
  const [problem, setProblem] = useState("");
  const last = test.decisions[test.decisions.length - 1];
  const send = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget, data = new FormData(form);
    decide(test, String(data.get("name")), String(data.get("reason"))).then(() => { form.reset(); form.closest("details")!.open = false; setProblem(""); }, (error: Error) => setProblem(error.message));
  };
  return (
    <li>
      <b className={!test.usable ? "quiet" : test.active ? "ok-text" : "quiet"}>{!test.usable ? "Not a test" : test.active ? "Active" : "Retired"}</b>
      <div>
        <h3><a href={`/incidents/${test.incident_id}`}>{test.incident_id}</a> {test.title}</h3>
        <p className="quiet">{test.usable ? `${dayText(test.day)}. ${test.records.toLocaleString("en")} ${test.record_word}, ${sizeText(test.bytes)}. ${test.last_used ? `Last used ${dayText(test.last_used.slice(0, 10))}` : "Not used yet"}.` : `It is only used to notice a similar incident. ${sentence(test.why_not ?? "")}`}</p>
        {test.usable && !test.catches.length && <p className="quiet">No SQL caused this incident. The test only shows whether a new SQL still gives the right results for that day.</p>}
        {last && <p>{last.active ? "Used again" : "Retired"} by {last.name}, {dayText(last.at.slice(0, 10))}: {sentence(last.reason)}</p>}
        {test.usable && (
          <details><summary>{test.active ? "Retire this test" : "Use this test again"}</summary>
            <form onSubmit={send}>
              <p>{test.active ? "Do this when the rule was changed on purpose. Nothing is deleted." : "It is then run for every new check."}</p>
              <label>Your name<input name="name" maxLength={100} required /></label>
              <label>Reason<textarea name="reason" maxLength={2000} rows={2} required /></label>
              <p className="buttons"><button>{test.active ? "Retire it" : "Use it again"}</button></p>
              {problem && <p role="alert" className="bad-text">{problem}</p>}
            </form>
          </details>)}
      </div>
    </li>
  );
}
