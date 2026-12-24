import type { TraceStep } from "../types";

const WORDS: Record<string, string> = {
  metric_history: "Read the daily numbers", published_history: "Read what was first published", job_runs: "Read the job runs",
  lineage: "Read which table feeds which", step_checks: "Measure a pipeline step", affected_groups: "Look for what the bad records share",
  components: "Read the system inventory", changes: "List recent changes", first_bad_at: "Find the first bad record",
  undo: "Work out how to undo a change", copy_table: "Copy a table to the sandbox", sandbox_load: "Copy the inputs to the sandbox",
  replay_run: "Re-run the pipeline", domain_checks: "Check the records themselves", records_due: "Count the records due",
  priority_bad: "Count bad priority records", code_that_ran: "Read the SQL that ran", compare_with_past: "Compare with the past",
  compare_past_days: "Check past days", check_step: "Judge a pipeline step", find_shared_value: "Find a shared value",
  could_alter_data: "Could this change alter the data?", drop_suspect: "Can this change be ruled out?",
  sandbox_matches_live: "Does the sandbox match live?", confirm_causes: "Confirm the causes", decide_verdict: "Choose the verdict",
  notes: "Read the team notes", extract_changes: "AI: look for changes in the notes", confirm_lead: "Look for that change in the records",
  suggest_next_check: "AI: pick a further check", further_check: "Run the check it picked", write_report: "AI: explain the verdict",
  measure_impact: "Count the impact", severity: "Set the severity",
};

function about(step: TraceStep): string {
  const d = step.detail as Record<string, unknown>;
  if (step.name === "replay_run") return `${d.run_id}: ${d.purpose}, ${d.value ?? "no number"}`;
  const found = d.step ?? d.suspect_id ?? d.metric ?? (Array.isArray(d.arguments) && typeof d.arguments[0] === "string" ? d.arguments[0] : "");
  return typeof found === "string" ? found : "";
}

/** The newest real steps, shown only while the investigation runs. */
export function Activity({ steps }: { steps: TraceStep[] }) {
  const newest = steps.filter((s) => s.kind !== "state").slice(-6).reverse();
  return (
    <section className="panel activity" aria-label="Happening now">
      <h2>Happening now <span className="quiet">{steps.length} steps so far</span></h2>
      <ol>
        {newest.map((s) => (
          <li key={s.step_id}><span className="quiet">{s.step_id}</span> <b>{WORDS[s.name] ?? s.name.replaceAll("_", " ")}</b> <span>{about(s)}</span></li>
        ))}
      </ol>
    </section>
  );
}
