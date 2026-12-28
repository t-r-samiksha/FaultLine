import { NOT_AVAILABLE, range } from "../format";
import type { Impact as ImpactData, ImpactGroup } from "../types";
import { Tags } from "./Evidence";

const ALWAYS_SHOWN = ["wrongly_bad", "missing", "truly_bad"];
const WRONG = ["wrongly_bad", "wrongly_good", "missing", "wrong_value", "only_in_bad_run"];
const ONLY_WHEN_FOUND = ["wrongly_good", "wrong_value", "missing_in_both", "only_in_bad_run"];

/** One set of groups when every comparison agrees. Otherwise all of them, to show a range. */
function comparisons(impact: ImpactData): ImpactGroup[][] {
  return impact.groups.length ? [impact.groups] : (impact.results ?? []).map((r) => r.groups);
}

function PastDays({ impact }: { impact: ImpactData }) {
  return impact.past_days?.length ? <><h3>Past days changed too</h3><p>{impact.past_summary}.</p></> : null;
}

export function Impact({ impact, running, words = (text) => text }: { impact?: ImpactData | null; running?: boolean; words?: (text: string) => string }) {
  if (!impact) return <section className="panel"><h2>Impact</h2><p>{running ? "Counted after the verdict" : NOT_AVAILABLE}</p></section>;
  if (!impact.available)
    return (
      <section className="panel">
        <h2>Impact <Tags ids={impact.evidence_ids} /></h2>
        {impact.reasons.length ? impact.reasons.map((r) => <p key={r}>{words(r)}</p>) : <p>{NOT_AVAILABLE}</p>}
        <PastDays impact={impact} />
      </section>
    );

  const sets = comparisons(impact);
  const priorities = Object.keys(impact.due_by_priority);
  const rows = [...ALWAYS_SHOWN, ...ONLY_WHEN_FOUND]
    .map((name) => ({ name, found: sets.map((groups) => groups.find((g) => g.name === name)).filter((g) => g !== undefined) }))
    .filter(({ name, found }) => found.length > 0 && (ALWAYS_SHOWN.includes(name) || found.some((g) => g.records > 0)));
  // When records are wrong in several ways, the reader should not have to add them up.
  const kinds = rows.filter(({ name, found }) => WRONG.includes(name) && found.some((g) => g.records > 0));
  const inAll = (count: (g: ImpactGroup) => number) => range(sets.map((groups) => groups.filter((g) => WRONG.includes(g.name)).reduce((sum, g) => sum + count(g), 0)));
  const line = ({ name, found }: (typeof rows)[number]) => (
    <tr key={name}>
      <th scope="row">{found.every((g) => g.label === found[0].label) ? found[0].label : found[0].label.split(",")[0]}</th>
      <td><b>{range(found.map((g) => g.records))}</b></td>
      {priorities.map((p) => <td key={p}>{range(found.map((g) => g.by_priority[p] ?? 0))}</td>)}
    </tr>
  );
  return (
    <section className="panel">
      <h2>Impact <Tags ids={impact.evidence_ids} /></h2>
      <table className="impact">
        <thead>
          <tr><td />{["total", ...priorities].map((p) => <th key={p} scope="col">{p}</th>)}</tr>
        </thead>
        <tbody>
          {rows.filter((r) => WRONG.includes(r.name)).map(line)}
          {kinds.length > 1 && <tr><th scope="row"><b>wrong in total</b></th><td><b>{inAll((g) => g.records)}</b></td>{priorities.map((p) => <td key={p}>{inAll((g) => g.by_priority[p] ?? 0)}</td>)}</tr>}
          {rows.filter((r) => !WRONG.includes(r.name)).map(line)}
          <tr className="quiet">
            <th scope="row">all due that day</th>
            <td>{impact.due ?? NOT_AVAILABLE}</td>
            {priorities.map((p) => <td key={p}>{impact.due_by_priority[p]}</td>)}
          </tr>
        </tbody>
      </table>
      {impact.difference_text && <p><b>{impact.difference_text}.</b></p>}
      {impact.summary && <p className="quiet">{words(impact.summary)}.</p>}
      {(impact.not_compared ?? []).map((n) => <p key={n} className="quiet">{n}</p>)}
      <PastDays impact={impact} />
    </section>
  );
}
