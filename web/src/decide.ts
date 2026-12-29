// The only file that sends anything: the decisions of a person about a fix (Level 2), and files that a person opens.
// They stay with FAULTLINE. Nothing here can change the platform.
import { API, get } from "./data";
import type { AgainAnswer, CheckAnswer, Handover, Memory, Opened, Package, Plan, Recovery } from "./types";

export async function post<T>(path: string, body?: unknown): Promise<T> {
  const answer = await fetch(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (!answer.ok) throw new Error((await answer.json().catch(() => null))?.error?.message ?? `The API answered ${answer.status}`);
  return answer.json();
}

const incident = (id: string) => `/incidents/${encodeURIComponent(id)}`;
export const readPackage = (id: string) => get<Package>(`${incident(id)}/package`);
export const draftPackage = (id: string) => post<Package>(`${incident(id)}/package`);
export const decide = (id: string, p: Package, decision: string, note: string, name: string) => post<AgainAnswer>(`${incident(id)}/decision`,
  { decision, name, package_version: p.version, patch_sha256: chosenFix(p)?.patch_sha256, note: note || null });
export const sendBack = (id: string, note: string, name: string) => post(`${incident(id)}/again`, { note, name });
export const retry = (id: string) => post<{ incident_id: string; started: boolean }>(`${incident(id)}/retry`);
export const reportApplied = (id: string) => post(`${incident(id)}/applied`);
export const checkRecovery = (id: string) => get<Recovery>(`${incident(id)}/verification`);
const withPath = (path?: string) => (path ? `?path=${encodeURIComponent(path)}` : "");
export const handoverPatch = (id: string, path?: string) => `${API}${incident(id)}/handover/patch${withPath(path)}`;
/** The answer says why when the path cannot be used, so the text of the API is kept. */
export async function readHandover(id: string, path?: string): Promise<Handover> {
  const answer = await fetch(`${API}${incident(id)}/handover${withPath(path)}`, { cache: "no-store" });
  if (!answer.ok) throw new Error((await answer.json().catch(() => null))?.error?.message ?? `The API answered ${answer.status}`);
  return answer.json();
}
export const patchLink = (id: string) => `${API}${incident(id)}/package/patch`;
export const chosenFix = (p: Package) => p.fixes.find((fix) => fix.fix_id === p.recommended);

export const checkChange = (step: string, sql: string) => post<CheckAnswer>(`/check-change`, { step, sql });
export const decideMemory = (id: string, active: boolean, name: string, reason: string) => post<Memory>(`/memory/${encodeURIComponent(id)}/decision`, { active, name, reason });

export const openExample = (name: string) => post<Opened>(`/files/open`, { name });
export const investigateFiles = (id: string, plan: Plan, name: string) => post<{ incident_id: string }>(`/files/${id}/investigate`, { plan, name });
export async function openZip(file: File): Promise<Opened> {
  const answer = await fetch(`${API}/files`, { method: "POST", headers: { "Content-Type": "application/zip" }, body: file });
  if (!answer.ok) throw new Error((await answer.json().catch(() => null))?.error?.message ?? `The API answered ${answer.status}`);
  return answer.json();
}
