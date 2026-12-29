import { useEffect, useMemo, useState } from "react";
import { howMany, inWords, timeText } from "../format";
import { exampleText, newestOnly, readTry, runTry, whyNot } from "../tryIt";
import type { Report, Switch, Tried, TryOverview } from "../types";

/** A person switches changes on and off, and the sandbox runs the pipeline again each time. onResult gives the result to the drawing above. */
export function TryIt({ report, onResult }: { report: Report; onResult: (tried: Tried | null) => void }) {
  const [about, setAbout] = useState<TryOverview | null>(null);
  const [on, setOn] = useState<string[]>([]);
  const [tried, setTried] = useState<Tried | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const id = report.incident_id;
  useEffect(() => { readTry(id).then((found) => { setAbout(found); setOn(found.switches.map((s) => s.suspect_id)); }, () => {}); }, [id]);
  const ask = useMemo(() => newestOnly((wish: string[]) => runTry(id, wish), (result, error) => {
    setBusy(false);
    setProblem(error ?? "");
    if (result && !result.replaced) { setTried(result); onResult(result); }
  }), [id]);
  if (!about) return null;
  const choose = (next: string[]) => { setOn(next); setBusy(true); setProblem(""); ask(next); };
  const back = () => { setOn(about.switches.map((s) => s.suspect_id)); setTried(null); setProblem(""); onResult(null); };
  return <TryView {...{ report, about, on, tried, busy, problem, choose, back }} />;
}

interface View { report: Report; about: TryOverview; on: string[]; tried: Tried | null; busy: boolean; problem: string; choose: (on: string[]) => void; back: () => void }

export function TryView({ report, about, on, tried, busy, problem, choose, back }: View) {
  if (!about.available) return <section className="try"><h2>Try it yourself</h2><p className="quiet">Not possible for this incident. {about.why}.</p></section>;
  const causes = about.switches.filter((s) => s.is_cause || s.also_harm), others = about.switches.filter((s) => !causes.includes(s));
  const line = (change: Switch) => <Line key={change.suspect_id} {...{ change, on, all: about.switches, choose }} />;
  const first = causes.length ? causes : others;
  return (
    <section className="try" aria-labelledby="try-title">
      <div>
        <h2 id="try-title">Try it yourself</h2>
        <p>Turn a change off. The pipeline then really runs again without it, on a private copy.</p>
        <ul>{first.map(line)}</ul>
        {causes.length > 0 && others.length > 0 && <details><summary>{others.length === 1 ? "1 other change" : `${others.length} other changes`} that can be turned off</summary><ul>{others.map(line)}</ul></details>}
      </div>
      <div className="result" role="status" aria-busy={busy}>
        {busy ? <p><b>Running the pipeline on the copy</b></p> : problem ? <p className="bad-text">{problem}</p> : tried ? <Result report={report} tried={tried} /> : <p className="quiet">The picture shows today. It changes with your choice. The verdict of the investigation stays as it is.</p>}
        {(tried || problem) && !busy && <button onClick={back}>Back to today</button>}
      </div>
    </section>
  );
}

function Line({ change, on, all, choose }: { change: Switch; on: string[]; all: Switch[]; choose: (on: string[]) => void }) {
  const isOn = on.includes(change.suspect_id), why = whyNot(change, all, on), note = `why-${change.suspect_id}`;
  const flip = () => { if (!why) choose(isOn ? on.filter((i) => i !== change.suspect_id) : [...on, change.suspect_id]); };
  return (
    <li>
      <button className="switch" role="switch" aria-checked={isOn} aria-disabled={!!why} aria-describedby={why ? note : undefined} onClick={flip}>
        <i aria-hidden="true" /><span>{change.summary}</span><b>{isOn ? "In place" : "Turned off"}</b>
      </button>
      {why && <p className="quiet" id={note}>{why}.</p>}
    </li>
  );
}

function Result({ report, tried }: { report: Report; tried: Tried }) {
  const records = report.names?.records ?? "records", clean = tried.is_bad === false && !tried.wrong;
  const state = tried.is_bad === null ? "It cannot be judged" : tried.is_bad ? "Still wrong" : tried.wrong ? "The number looks normal, but records are wrong" : "Normal";
  return (
    <>
      <p className={`big ${clean ? "ok-text" : tried.is_bad === null ? "warn-text" : "bad-text"}`}>{tried.shown}</p>
      <p><b>{state}.</b>{typeof tried.wrong === "number" && ` ${howMany(tried.wrong, records)} with a wrong result.`}</p>
      {tried.error && <p>{tried.stopped_step ? `${inWords(tried.stopped_step, report)} stopped: ` : ""}{tried.error}</p>}
      {tried.example && <p>{exampleText(tried.example, report.names, "with your choice")}</p>}
      <p className="quiet">{tried.earlier ? `From an earlier identical run, ${timeText(tried.at)}` : `The pipeline ran just now, in ${tried.seconds} seconds`}. Tested by a person, so it is not part of the evidence.</p>
    </>
  );
}
