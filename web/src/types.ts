// The shape of one saved report. It mirrors faultline/formats.py.
// Fields marked "?" were added to the engine later, so older reports do not have them.

export interface Evidence {
  evidence_id: string;
  source: string;
  request: string;
  result: unknown;
  result_sha256: string;
  retrieved_at: string;
}

export interface Commit {
  found: boolean; why: string | null; commit: string | null; author: string | null; at: string | null; message: string | null;
  file: string | null; diff: string | null; link: string | null; evidence_id: string;
}

export interface Suspect {
  suspect_id: string;
  change_ref: string;
  summary: string;
  layer: string;
  target: string;
  effective_at: string;
  replayable: boolean;
  older?: boolean; // made more than a week before the number went wrong
  system?: string | null; // the company's other system that listed it
  commit?: Commit | null;
  could_alter_reason?: string | null;
  would_settle?: string | null;
  status: "open" | "dropped" | "cleared" | "cause" | "also_harm";
  reason: string | null;
  evidence_ids: string[];
}

export interface Claim {
  text: string;
  evidence_ids: string[];
}

export interface Check {
  kind: string;
  suspect_id: string | null;
  result: "supports" | "contradicts" | "unknown";
  text: string;
  finding: string | null;
  evidence_ids: string[];
}

export type VerdictType = "PROVEN" | "SUPPORTED" | "NOT_CAUSED_BY_KNOWN_CHANGE" | "INSUFFICIENT_EVIDENCE";

export interface Verdict {
  verdict: VerdictType;
  confidence?: "High" | "Medium" | "Low" | null;
  finding: string | null;
  cause_ids: string[];
  causal_chain: Claim[];
  missing: string[];
  would_settle?: string[];
}

export interface Detection {
  job_error?: { job: string; text: string } | null; // why a job stopped, when the number is missing
  status: "incident" | "normal" | "uncertain";
  metric: string;
  day: string;
  actual: number | null;
  expected: number | null;
  severity: string | null;
  evidence_ids: string[];
  change?: number | null;
  changed_days?: ChangedDay[];
  past_check?: string | null;
  measure?: Measure;
  looks_better?: boolean | null; // it moved in the good direction, and can still be wrong
  why?: string | null; // why it cannot be judged
  shown?: number | null; // without a new number: what the platform still shows from an earlier run
  stopped_step?: string | null; // the first job that failed, when the number is missing
  warning?: string | null; // a slow change, or a problem that has lasted for weeks
}

export interface Measure { kind: "percent" | "rate" | "count" | "amount" | "duration"; unit: string | null; digits: number }

/** What the LLM added. The AI can choose what to check next. It never decides the verdict. */
export interface Assistant {
  status: "ok" | "partly" | "unavailable" | "off";
  reason: string | null;
  model: string | null;
  prompt_version: string | null;
  notes: string | null;
  leads: { summary: string; quote: string; note: string; status: "confirmed" | "unconfirmed"; suspect_id: string | null; why: string; evidence_ids: string[] }[];
  instructions_found: { quote: string; evidence_ids: string[]; found_by: "scan" | "llm" }[];
  ideas: Claim[];
  checks: { check_id: string; question: string; why: string; rows: number; evidence_ids: string[] }[];
}

/** One further check of an open case. */
export interface Round {
  number: number; unknown: string; check_id: string; question: string; chosen_by: "ai" | "fixed order"; why: string;
  rows: number; came_back: string; changed: string; evidence_ids: string[];
}

/** A past day that no longer shows the number it was first published with. */
export interface ChangedDay {
  day: string;
  first: number;
  now: number | null;
  undone?: number | null;
}

export interface Step {
  name: string;
  ok: boolean | null;
  has_checks?: boolean; // false when the company has no check for this step
  finding: string | null;
  notes: string[];
  evidence_ids: string[];
}

export interface SharedValue {
  field: string;
  value: string;
  records: number;
  bad: number;
  explains_pct: number;
  evidence_ids: string[];
}

export interface Location {
  first_bad_step: string | null;
  steps: Step[];
  shared_by_affected: SharedValue[];
  priority_bad: number | null;
  few_records?: string | null;
  missing: string[];
}

export interface ReplayRun {
  run_id: string;
  purpose: string;
  changes_on: string[];
  older_on?: string[]; // older changes that were left in place in this run
  metric_value: number | null;
  is_bad: boolean | null;
  failed_step?: string | null; // the step that the sandbox could not run
  error?: string | null; // what its database said
  duration_ms: number;
  evidence_id: string | null; // null for a moment while the investigation runs
}

export interface Replay {
  ran: boolean;
  also_harm?: string[][]; // smaller mistakes next to the causes, because of which records are wrong too
  runs: ReplayRun[];
}

/** Records with the same result in the bad run, and the same result once the causes are undone. */
export interface ImpactGroup {
  name: string;
  label: string;
  records: number;
  by_priority: Record<string, number>;
}

export interface ImpactResult {
  label: string;
  run_id: string;
  groups: ImpactGroup[];
}

export interface Impact {
  available: boolean;
  due: number | null;
  due_by_priority: Record<string, number>;
  summary?: string | null;
  difference_text?: string | null; // when records have a value
  groups: ImpactGroup[]; // empty when the results differ
  results?: ImpactResult[]; // one for each comparison, when there is more than one
  causes?: { cause_ids: string[]; records: number; run_id: string; alone: { suspect_id: string; records: number | null }[] }[]; // one for each separate cause
  not_compared?: string[];
  reasons: string[];
  past_days?: ChangedDay[];
  past_summary?: string | null;
  evidence_ids: string[];
}

export interface TraceStep {
  step_id: number;
  kind: "state" | "tool_call" | "llm_call" | "rule";
  name: string;
  detail: Record<string, unknown>;
  saved_as?: string[]; // not in the event stream
  duration_ms: number | null;
}

export interface Trace {
  items: TraceStep[];
  totals: { tool_calls: number; replay_runs: number; llm_calls: number; tokens_in: number; tokens_out: number };
}

export interface Names { records: string; good: string; bad: string; titles: Record<string, string> }

/** One row of the Incidents page. */
export interface IncidentRow {
  incident_id: string;
  status: string;
  failed_because?: string | null;
  recovery?: "resolved" | "partly" | "not_recovered" | null;
  metric: string | null;
  measure?: Measure;
  day: string | null;
  result: Detection["status"] | null;
  actual: number | null;
  expected: number | null;
  severity: string | null;
  stopped_at?: string | null; // the step that stopped, in the company's words
  breaks?: boolean; // a first wrong step was found
  also_wrong: { metric: string; title?: string | null; measure?: Measure; actual: number | null; expected: number | null }[];
  verdict: VerdictType | null;
  finding: string | null;
  headline?: string | null;
  causes: string[];
  fix?: string | null; // the state of its fix, only from the API
}

export interface Report {
  progress?: { again_problem?: string } | null; // only from the API
  not_looked_at?: string[]; // what no check covered, such as changes from long ago
  names?: Names | null; // the connector's own words
  story?: { headline?: string | null; causes: string | null; counts?: string | null; also?: string[] } | null; // plain sentences from fixed templates
  domains?: { name: string; why: string; evidence_ids: string[] }[];
  timeline?: { at: string; kind: string; text: string; suspect_id: string | null; evidence_ids: string[] }[];
  next_steps?: string[]; // for a job that a permission, a limit or a service stopped
  sent_back?: SentBack | null; earlier?: EarlierResult[]; // only after an engineer sent it back
  incident_id: string;
  platform?: string | null; // absent in older saved runs
  platform_title?: string | null;
  status?: string; // only from the API
  fix?: string | null; // the state of its fix, only from the API
  failed_because?: string | null; // only from the API
  recovery?: RecoveryState | null; // only from the API
  report?: { written_by: "llm" | "template"; sentences: Claim[] } | null;
  assistant?: Assistant | null;
  seen_before?: SeenBefore | null;
  complete: boolean;
  detection: Detection | null;
  watched?: Detection[];
  location: Location | null;
  suspects?: Suspect[];
  replay?: Replay | null;
  checks?: Check[];
  rounds?: Round[]; // further checks for an open case, before the verdict
  rounds_stopped?: string | null;
  verdict?: Verdict | null;
  impact?: Impact | null;
  trace?: Trace;
  evidence: Evidence[];
}

// What FAULTLINE can read of a platform, from GET /connection.
/** Why an incident was investigated again, and what each change that the note points to turned out to be. */
export interface SentBack { round: number; note: string; name: string; at: string; points_to: { change_ref: string; summary: string; result: string }[] }
export interface EarlierResult { round: number; verdict: VerdictType | null; causes: string[]; file: string }
export interface MissingRun { last_run: string; expected: string; text: string }
export interface AgainAnswer { again?: { started: boolean; why?: string; round?: number } | null }

/** Files that a person opened, and which file is what. */
export interface FileRole { file: string; role: string; columns: Record<string, string>; name: string | null; version: string | null }
export interface FoundInLog { file: string; line: number; quote: string; layer: string; target: string; at: string; found_by: "rules" | "ai" }
export interface Plan { about: Record<string, unknown>; files: FileRole[]; found: FoundInLog[]; confirmed_by: string | null }
export interface Opened {
  file_id: string; standard: boolean; unknown: string[]; said: string[]; plan: Plan; looks: Record<string, string>; columns: Record<string, string[]>;
  roles: Record<string, { needed: string[]; optional: string[] }>;
}

export interface Connection {
  platform: string; platform_title: string; can_start: boolean; best: string[];
  items: { name: string; state: "ready" | "missing" | "not possible"; text: string; hint?: { good_for: string; write: string; example: string } | null }[];
  /** Every connector that exists, used now or not. */
  systems: { name: string; kind: string; state: "connected" | "not connected" | "cannot be read"; text: string; tested: string; best: string }[];
}

// Level 2: a tested fix that waits for a person.
export interface FixTest { passed: boolean; text: string; records: number | null }
/** A solved incident that looked like this one. Only a hint. */
export interface SeenBefore { incident_id: string; title: string; step: string | null; groups: string[]; suspect_ids: string[]; causes: string[] }

export interface StepSql { step: string; title: string; sql: string }
/** What new SQL does on one copy: today's data (incident_id is null) or one solved incident. */
export interface CheckPart {
  incident_id: string | null; title: string; text: string; records: number; of: number; repeats: number;
  result: "same" | "changes" | "brings_back" | "already" | "not_tested" | "failed";
  number_before: string | null; number_after: string | null; examples: { priority: string | null; before: string; after: string }[];
}
export interface CheckAnswer { step: string; step_title: string; result: "no_known_problem" | "changes" | "brings_back" | "does_not_run"; headline: string; text: string; same_sql: boolean; parts: CheckPart[]; at: string }
/** A solved incident that is kept as a test. */
export interface Memory {
  incident_id: string; title: string; day: string; causes: string[]; saved_at: string; usable: boolean; why_not: string | null; records: number; record_word: string; wrong: number;
  catches: string[]; bytes: number; active: boolean; last_used: string | null; decisions: { active: boolean; name: string; reason: string; at: string }[];
}

/** One line of the agent's notebook. step_id is the step of the trace that it comes from. */
export interface NotebookLine { step_id: number; by: "AI" | "code"; kind: "noticed" | "suspects" | "tested" | "wrong" | "next" | "stopped" | "wrote"; text: string; evidence_ids: string[] }

/** Try it: a change that can be switched, and what the sandbox gave for one choice. */
export interface Switch { suspect_id: string; change_ref: string; summary: string; is_cause: boolean; also_harm?: boolean; older: boolean; built_on: string | null; carries: string | null }
export interface TryOverview { available: boolean; why?: string | null; switches: Switch[]; made?: string }
export interface Example { priority: string | null; today: string; now: string; right: string; today_value?: string | null; now_value?: string | null }
export interface Tried {
  on: string[]; value: number | null; shown: string; is_bad: boolean | null; error: string | null; broken_step: string | null; stopped_step: string | null;
  wrong: number | null; example: Example | null; seconds: number; at: string; earlier: boolean;
}
export interface Handover {
  title: string; kind: string; check: string[]; take_back: string[]; not_tested: string[];
  by_hand: { text: string; where: string; steps: string[] } | null;
  with_git: { path: string; path_from: "repository" | "typed" | "guess"; patch: string; branch: string; message: string; commands: string[] } | null;
}
/** What the newest pipeline run showed for an incident. */
export interface RecoveryState { result: "resolved" | "partly" | "not_recovered"; text: string; at: string }

export interface Fix {
  fix_id: string; title: string; drafted_by: "faultline" | "ai" | "person"; kind?: "sql" | "setting"; changed_lines?: number; file: string; patch: string; patch_sha256: string;
  risks: string[]; value: number | null; tests: Record<string, FixTest>; result: "pass" | "reject"; evidence_id: string | null;
  healed?: { shown: string; today: string; repaired: number; stay_bad: number; example: Example | null } | null; would?: string | null; // absent in older packages
}
export interface Recovery { result?: string; status?: string; text: string; checks: Record<string, FixTest> }
export interface Package {
  incident_id: string; version: number; status: string; summary: string; causes: string[]; fixes: Fix[]; recommended: string | null;
  left?: string | null; // what stays wrong after this fix
  not_drafted: string[]; rollback: string[]; past_data: string; unknowns: string[]; recovery: Recovery | null;
  ai?: { status: "ok" | "off" | "unavailable"; reason: string | null; drafts: number; asked_again: boolean } | null;
  decisions: { decision: string; name?: string | null; note: string | null; at: string; package_version: number }[];
}
