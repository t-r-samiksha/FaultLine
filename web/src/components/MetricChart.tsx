import { CartesianGrid, Line, LineChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { dayText, metricValue, NOT_AVAILABLE, titleOf } from "../format";
import type { Report } from "../types";
import { Tags } from "./Evidence";

export interface Day { day: string; value: number | null; first?: number }

/** Adds what each day was first published as, but only when some past day shows another number now. */
export function withFirst(report: Report, days: Day[]): Day[] {
  const changed = new Map((report.detection?.changed_days ?? []).map((d) => [d.day, d.first]));
  return changed.size ? days.map((d, i) => ({ ...d, first: changed.get(d.day) ?? (i < days.length - 1 ? d.value ?? undefined : undefined) })) : days;
}

/** Daily values are the first evidence cited by detection that is a list of days and values. */
export function dailyValues(report: Report): { id: string; days: Day[] } | null {
  for (const id of report.detection?.evidence_ids ?? []) {
    const rows = report.evidence.find((e) => e.evidence_id === id)?.result;
    if (Array.isArray(rows) && rows.length > 0 && rows.every((r) => r && typeof r === "object" && "day" in r && "value" in r))
      return { id, days: rows as Day[] };
  }
  return null;
}

export function MetricChart({ report }: { report: Report }) {
  const number = report.detection!, { expected } = number, name = titleOf(number.metric, report.names);
  const found = dailyValues(report);
  if (!found) return <section className="panel"><h2>By day</h2><p>Daily values: {NOT_AVAILABLE}</p></section>;
  const { id } = found, days = withFirst(report, found.days);
  const moved = report.detection!.changed_days?.length ?? 0;
  const last = days[days.length - 1];
  const bad = number.status === "incident" && number.actual !== null;
  return (
    <section className="panel">
      <h2>{name} by day <Tags ids={[id]} /></h2>
      <div className="chart" role="img"
        aria-label={`${name} from ${dayText(days[0].day)} to ${dayText(last.day)}. Last value ${metricValue(last.value, number)}, normally ${metricValue(expected, number)}.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={days} margin={{ top: 22, right: 30, bottom: 0, left: 0 }} accessibilityLayer={false}>
            <CartesianGrid vertical={false} stroke="var(--rule)" />
            <XAxis dataKey="day" tickFormatter={(d: string) => dayText(d).replace(/ \d{4}$/, "")} minTickGap={36}
              tick={{ fontSize: 14, fill: "var(--soft)" }} tickLine={false} />
            <YAxis domain={["auto", "auto"]} width={52} tick={{ fontSize: 14, fill: "var(--soft)" }} tickLine={false} axisLine={false} />
            <Tooltip isAnimationActive={false} labelFormatter={(d) => dayText(String(d))}
              formatter={(v, line) => [metricValue(Number(v), number), line === "first" ? "First published" : name]} />
            {expected !== null && <ReferenceLine y={expected} stroke="var(--soft)" strokeDasharray="5 4" />}
            <Line dataKey="value" stroke="var(--ink)" strokeWidth={2} dot={false} isAnimationActive={false} connectNulls={false} />
            {moved > 0 && <Line dataKey="first" stroke="var(--whole)" strokeWidth={2} strokeDasharray="2 3" dot={false} isAnimationActive={false} />}
            {last.value !== null && (
              <ReferenceDot x={last.day} y={last.value} r={5} fill={bad ? "var(--broken)" : "var(--ink)"} stroke="#fff" strokeWidth={2}
                label={{ value: metricValue(last.value, number), position: bad ? "left" : "top", fontSize: 14, fontWeight: 700, fill: bad ? "var(--broken)" : "var(--ink)" }} />
            )}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="quiet">Dashed line: normal, {metricValue(expected, number)}. The scale does not start at zero.{moved > 0 && ` Dotted green line: as first published. ${moved} past days show another number now.`}</p>
      <details>
        <summary>Show as a table</summary>
        <div className="scroll" tabIndex={0} role="region" aria-label="Daily values">
          <table>
            <thead><tr><th scope="col">Day</th><th scope="col">Value</th></tr></thead>
            <tbody>
              {[...days].reverse().map((d) => (
                <tr key={d.day}><td>{dayText(d.day)}</td><td>{metricValue(d.value, number)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
