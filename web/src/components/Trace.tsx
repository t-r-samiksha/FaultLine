import { NOT_AVAILABLE } from "../format";
import type { Trace as TraceData } from "../types";
import { Tags } from "./Evidence";

const KINDS = { state: "State", tool_call: "Tool call", llm_call: "LLM call", rule: "Rule" };

function detailText(detail: Record<string, unknown>): string {
  return Object.entries(detail)
    .map(([key, value]) => `${key.replaceAll("_", " ")}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join("; ");
}

export function Trace({ trace }: { trace?: TraceData }) {
  if (!trace?.items.length) return <section className="panel"><h2>Reasoning trace</h2><p>{NOT_AVAILABLE}</p></section>;
  const { tool_calls, replay_runs, llm_calls } = trace.totals;
  return (
    <details className="panel log trace">
      <summary>
        Reasoning trace, {trace.items.length} steps: {tool_calls} tool calls ({replay_runs} replay runs), {llm_calls} LLM calls
      </summary>
      <ol>
        {trace.items.map((t) => (
          <li key={t.step_id}>
            <span className="quiet"><i id={`step-${t.step_id}`} tabIndex={-1}>{t.step_id}</i></span>
            <span>{KINDS[t.kind]}</span>
            <b>{t.name.replaceAll("_", " ")}</b>
            <span className="detail">{detailText(t.detail)} <Tags ids={t.saved_as ?? []} /></span>
            <span className="quiet">{t.duration_ms !== null && `${t.duration_ms} ms`}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
