// What each kind of thinking runs on (GET /api/settings/models), as the Model
// panel reads it. Pure; pinned in __tests__/modelCatalog.test.ts.

import { reasonPhrase } from "./edwardMood";

function str(v: unknown): string | null {
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

function effortsMap(v: unknown): Record<string, string> {
  if (!v || typeof v !== "object") return {};
  const out: Record<string, string> = {};
  for (const [k, e] of Object.entries(v as Record<string, unknown>)) {
    const s = str(e);
    if (s) out[k] = s;
  }
  return out;
}

export interface RoleRow {
  role: string;
  model: string;
  effort: string | null;
  /** Where the role departs from its usual effort, in words. */
  detail?: string;
}

function joinAnd(parts: string[]): string {
  return parts.length <= 1 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

/** "Answering a mention at medium · reflecting on the week at xhigh": the
 *  wake reasons whose effort differs from the mind's usual one, grouped by
 *  effort (lightest first). */
function mindEffortDetail(usual: string | null, efforts: Record<string, string>): string | undefined {
  const byEffort = new Map<string, string[]>();
  for (const [reason, effort] of Object.entries(efforts)) {
    if (effort === usual) continue;
    const words = reasonPhrase(reason);
    if (!words) continue;
    byEffort.set(effort, [...(byEffort.get(effort) ?? []), words]);
  }
  if (byEffort.size === 0) return undefined;
  const rank = (e: string) => {
    const i = EFFORT_ORDER.indexOf(e);
    return i < 0 ? EFFORT_ORDER.length : i;
  };
  const parts = Array.from(byEffort.entries())
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([effort, reasons]) => `${joinAnd(reasons.sort())} at ${effort}`);
  const text = parts.join(" · ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const EFFORT_ORDER = ["minimal", "low", "medium", "high", "xhigh"];

/** "Who thinks what": each role's model, only as far as the server says. A
 *  model the list does not name is shown by its id. */
export function whoThinksWhat(raw: unknown): RoleRow[] {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const names = new Map<unknown, string>();
  for (const m of Array.isArray(r.models) ? r.models : []) {
    const name = str(m?.name);
    if (name) names.set(m.id, name);
  }
  const mindEffort = str(r.mind_effort);
  const rows: RoleRow[] = [];
  const add = (role: string, id: unknown, effort: string | null, detail?: string) => {
    const model = str(id);
    if (model) rows.push({ role, model: names.get(model) ?? model, effort, ...(detail ? { detail } : {}) });
  };
  add("Chat", r.chat_model, str(r.chat_effort));
  add("Mind", r.mind_model, mindEffort, mindEffortDetail(mindEffort, effortsMap(r.mind_efforts)));
  add("Surfaces", r.pulse_model, str(r.pulse_effort));
  add("Voice", r.voice_model, null);
  add("Background", r.background_model, null);
  return rows;
}
