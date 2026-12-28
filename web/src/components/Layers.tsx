import { useEffect, useRef, useState } from "react";
import { dayText, metricValue, orNoNumber, titleOf } from "../format";
import type { Report, Step } from "../types";
import { dailyValues } from "./MetricChart";

const COLORS = ["#C9D6DE", "#B7C7E3", "#E3C98F", "#9FC3B4", "#E5B7A6"];
const MOST = 6;             // more layers than this do not fit on the first screen
const BACK_DAYS = 28;

export interface Layer { title: string; steps: Step[]; broken: boolean }

/** The steps as layers, in order. When there are many, healthy neighbours become one layer. The first wrong step always has its own. */
export function layersOf(steps: Step[], firstBad: string | null, title: (name: string) => string): Layer[] {
  const at = steps.findIndex((s) => s.name === firstBad);
  const one = (list: Step[], broken: boolean): Layer => ({ title: list.length === 1 ? title(list[0].name) : `${list.length} ${broken ? "later" : "healthy"} steps`, steps: list, broken });
  if (steps.length <= MOST) return steps.map((s, i) => one([s], at >= 0 && i >= at));
  if (at < 0) return [one([steps[0]], false), { ...one(steps.slice(1, -1), false), title: `${steps.length - 2} steps between` }, one([steps[steps.length - 1]], false)];
  const before = steps.slice(0, at), after = steps.slice(at + 1);
  const group = (list: Step[], broken: boolean, near: "start" | "end"): Layer[] => {
    if (list.length <= 2) return list.map((s) => one([s], broken));
    return near === "end" ? [one(list.slice(0, -1), broken), one(list.slice(-1), broken)] : [one(list.slice(0, -1), broken), one(list.slice(-1), broken)];
  };
  return [...group(before, false, "end"), one([steps[at]], true), ...group(after, true, "start")];
}

/** How far the layers slip: with the size of the change, but always visible and never off the picture. */
export function slipOf(change: number | null | undefined, expected: number | null | undefined): number {
  if (change === null || change === undefined || !expected) return 34;
  return Math.round(Math.min(52, Math.max(18, (Math.abs(change) / Math.abs(expected)) * 260)));
}

/** A line that waves a little, the same way every time. The outer edges are straight. */
const wave = (i: number, x: number) => 4 * Math.sin(x / 170 + i * 0.9) + 2.2 * Math.sin(x / 61 + i * 2.1);

function band(i: number, last: number, top: (i: number) => number, from: (y: number) => number, to: (y: number) => number): string {
  const y = (n: number, x: number) => top(n) + (n > 0 && n < last ? wave(n, x) : 0), points: string[] = [];
  for (const [n, order] of [[i, 1], [i + 1, -1]] as const) {
    const a = from(top(n)), b = to(top(n));
    for (let k = 0; k <= 24; k++) { const x = order > 0 ? a + ((b - a) * k) / 24 : b - ((b - a) * k) / 24; points.push(`${x.toFixed(1)} ${y(n, x).toFixed(1)}`); }
  }
  return `M${points.join("L")}Z`;
}

/**
 * The pipeline as layers of rock. Time runs from left to right, and the company's number is drawn in the lowest layer.
 * From the first wrong step on, the layers have slipped. Every value is from the report.
 */
export function Layers({ report }: { report: Report }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1176);
  useEffect(() => {
    if (!box.current) return;
    const seen = new ResizeObserver(([entry]) => setWidth(Math.max(280, Math.round(entry.contentRect.width))));
    seen.observe(box.current);
    return () => seen.disconnect();
  }, []);

  const d = report.detection, location = report.location;
  if (!d) return null;
  const known = location?.steps.length ? location.steps : [];
  const wrong = d.status === "incident", happened = report.verdict?.verdict === "NOT_CAUSED_BY_KNOWN_CHANGE";     // then the pipeline is not to blame
  const layers = layersOf(known, wrong && !happened ? location?.first_bad_step ?? null : null, (name) => titleOf(name, report.names));
  const breakAt = layers.findIndex((l) => l.broken), broken = breakAt >= 0;
  const metric = titleOf(d.metric, report.names);

  const small = width < 700, rows = layers.length + 1, step = small ? 44 : 50, number = small ? 74 : 92;
  const slip = broken ? slipOf(d.change, d.expected) : 0;
  const top = (i: number) => 8 + Math.min(i, layers.length) * step + (i > layers.length ? number : 0);
  const height = top(rows) + slip + 30, bottom = top(rows);
  const lean = small ? 14 : 22, middle = width * (small ? 0.47 : 0.66);
  const cut = (y: number) => middle + lean - (y / bottom) * lean * 2;
  const left = () => 0, right = () => width;

  const days = (dailyValues(report)?.days ?? []).slice(-BACK_DAYS - 1), past = days.slice(0, -1).filter((p) => p.value !== null) as { day: string; value: number }[];
  const values = [...past.map((p) => p.value), ...(d.expected === null ? [] : [d.expected])];
  const low = Math.min(...values), high = Math.max(...values), span = high - low || 1;
  const lineTop = top(layers.length) + (small ? 34 : 38), lineEnd = bottom - 16;
  const yOf = (v: number) => (high === low ? (lineTop + lineEnd) / 2 : lineEnd - ((v - low) / span) * (lineEnd - lineTop));
  const x0 = 16, x1 = cut(bottom) - 18, xOf = (i: number) => (past.length < 2 ? x1 : x0 + ((x1 - x0) * i) / (past.length - 1));
  const beside = cut(0) + (small ? 6 : 20);
  const state = d.actual === null || wrong ? "var(--broken)" : d.status === "normal" ? "var(--whole)" : "var(--unsure)";

  // A long amount gets smaller letters, so that it is never cut off.
  const now = orNoNumber(metricValue(d.actual, d)), normally = `normally ${metricValue(d.expected, d)}`, room = width - beside - 6;
  const fit = (text: string, size: number, wide: number) => Math.min(size, room / (text.length * wide));
  const moved = layers.map((l, i) => ({ l, i })).filter(({ l }) => l.broken);
  const says = broken ? `They break at ${layers[breakAt].title}.` : happened ? "No layer is broken: the pipeline did its work, and the number shows what came in." : wrong && d.job_error ? `“${titleOf(d.job_error.job, report.names)}” stopped before it finished, so there is no new number.` : wrong ? "The step where it goes wrong was not found, so no break is drawn." : "No layer is broken.";
  return (
    <figure className="layers" ref={box}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img"
        aria-label={`The steps of the pipeline as layers: ${layers.map((l) => l.title).join(", ")}. ${says} ${metric}: ${metricValue(d.actual, d)}, normally ${metricValue(d.expected, d)}.`}>
        <defs><pattern id="gap" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(-32)"><rect width="8" height="8" fill="#F7DCD6" /><rect width="2.2" height="8" fill="var(--broken)" /></pattern></defs>
        {broken && <path className="gap" fill="url(#gap)" d={`M${cut(top(breakAt))} ${top(breakAt) - 6}H${width}V${top(breakAt) + slip + 8}H${cut(top(breakAt)) - 8}Z`} />}
        {[...layers.map((l, i) => ({ color: COLORS[i % COLORS.length], i, broken: l.broken })), { color: "#FFFFFF", i: layers.length, broken }].map(({ color, i, broken: b }) => (
          <path key={i} d={band(i, rows, top, left, b ? cut : right)} fill={color} stroke="#fff" strokeWidth="1.5" />))}
        <g className={broken ? "slip" : undefined} style={{ transform: `translateY(${slip}px)`, ["--slip" as string]: `${-slip}px` }}>
          {moved.map(({ i }) => <path key={i} d={band(i, rows, top, cut, right)} fill={COLORS[i % COLORS.length]} stroke="#fff" strokeWidth="1.5" />)}
          {broken && <path d={band(layers.length, rows, top, cut, right)} fill="#FFFFFF" stroke="#fff" />}
          {broken && <text x={beside} y={top(breakAt) + step / 2 + 6} className="here">{small ? "Breaks here" : "It goes wrong here"}</text>}
          <text x={beside} y={top(layers.length) + number / 2 + (small ? 6 : 10)} className="value" style={{ fill: state, fontSize: fit(now, small ? 23 : 32, 0.6) }}>{now}</text>
          {d.expected !== null && <text x={beside} y={top(layers.length) + number / 2 + (small ? 25 : 34)} className="note" style={{ fontSize: fit(normally, small ? 14 : 15, 0.52) }}>{normally}</text>}
        </g>
        <path d={past.map((p, i) => `${i ? "L" : "M"}${xOf(i).toFixed(1)} ${yOf(p.value).toFixed(1)}`).join("")} fill="none" stroke="var(--ink)" strokeWidth="2" strokeLinejoin="round" />
        {past.map((p, i) => <circle key={p.day} cx={xOf(i)} cy={yOf(p.value)} r="9" fill="transparent"><title>{`${dayText(p.day)}: ${metricValue(p.value, d)}`}</title></circle>)}
        {broken && <line className="cut" x1={cut(0)} y1="0" x2={cut(bottom + slip)} y2={bottom + slip} stroke="var(--broken)" strokeWidth="2.5" />}
        {layers.map((l, i) => <text key={i} x="14" y={top(i) + step / 2 + 6} className="name">{l.title}</text>)}
        <text x="14" y={top(layers.length) + 24} className="name">{metric}</text>
        <text x="14" y={height - 6} className="note">{past.length > 1 ? [past[0], past[past.length - 1]].map((p) => (small ? dayText(p.day).replace(/ \d{4}$/, "") : dayText(p.day))).join(" to ") : ""}</text>
        <text x={beside} y={height - 6} className="note">{dayText(d.day)}</text>
      </svg>
      {!broken && wrong && known.length > 0 && <figcaption>{says}</figcaption>}
    </figure>
  );
}

/** The same picture, very small, for the list. It only shows that the number slipped and by how much. */
export function LayersSmall({ change, expected, wrong }: { change: number | null; expected: number | null; wrong: boolean }) {
  const slip = wrong ? Math.max(4, Math.round(slipOf(change, expected) / 4.5)) : 0;
  return (
    <svg className="small-layers" width="92" height="44" viewBox="0 0 92 44" aria-hidden="true">
      {[0, 1, 2].map((i) => {
        const y = 2 + i * 9, moves = wrong && i > 0;
        return <g key={i} fill={COLORS[i]}><path d={`M0 ${y}H${moves ? 58 - i * 2 : 92}V${y + 8}H0Z`} />{moves && <path d={`M${60 - i * 2} ${y + slip}H92V${y + slip + 8}H${58 - i * 2}Z`} />}</g>;
      })}
      {wrong && <path d="M62 0L52 44" stroke="var(--broken)" strokeWidth="2" />}
    </svg>
  );
}
