// Coding sessions in plain words: the Work room's Sessions view reads `GET
// /api/agents/sessions` (backend services/agents/sessions_view.py) — Claude Code
// on the Mac, yours and Edward's. Pure, so the words are pinned
// (__tests__/sessionsView.test.tsx). First person: "Mine" is Edward's.

import type { Tone } from "@/components/ui/primitives";
import { formatClock, formatDateTime, parseIso, type TimeOpts } from "@/lib/time";

export type SessionState = "working" | "blocked" | "done" | "failed" | "stopped" | "over_budget" | string;

export interface SessionOp {
  action: "stop" | "message";
  /** null while it runs. */
  ok: boolean | null;
  message: string;
  at: string;
}

export interface AgentSession {
  ref: string;
  name: string;
  owner: "edward" | "owner";
  host: string;
  /** "the Mac", or the other machine's name. */
  where: string;
  backend: string | null;
  provider: string | null;
  state: SessionState;
  waiting_for: string | null;
  last_line: string | null;
  task: string;
  cwd: string;
  branch: string | null;
  started_at: string | null;
  finished_at: string | null;
  cost_usd: number | null;
  budget_usd: number | null;
  /** Its host did not answer: this is the last listing it gave. */
  stale: boolean;
  as_of: string | null;
  as_of_age: string | null;
  conversation_id: string | null;
  reports: Array<{ state: string; at: string; via: string }>;
  can_stop: boolean;
  can_message: boolean;
  last_op?: SessionOp | null;
}

export interface SessionsListing {
  sessions: AgentSession[];
  errors: Array<{ host: string; backend: string; error: string }>;
  as_of: string | null;
  age_s: number | null;
  refreshing: boolean;
}

export function ownerWords(s: AgentSession): string {
  return s.owner === "owner" ? "Yours" : "Mine";
}

const PROVIDERS: Record<string, string> = { claude: "Claude" };

export function whereWords(s: AgentSession): string {
  if (s.stale) return `${s.where} asleep — as of ${s.as_of_age ?? "a while ago"}`;
  const provider = s.provider ? PROVIDERS[s.provider.split("/")[0]] ?? s.provider : null;
  return provider ? `${s.where} · ${provider}` : s.where;
}

export function stateWords(s: AgentSession): string {
  switch (s.state) {
    case "working":
      return "Working";
    case "blocked":
      return s.waiting_for ? `Waiting on a question: \u201c${s.waiting_for}\u201d` : "Waiting on a question";
    case "done":
      return "Done";
    case "failed":
      return "Failed";
    case "over_budget":
      return "Over budget";
    case "stopped":
      return "Stopped";
    default:
      return "I'm not sure";
  }
}

/** Status colours are fixed; emerald only for his own work going on. */
export function stateTone(s: AgentSession): Tone {
  switch (s.state) {
    case "working":
      return s.owner === "edward" ? "edward" : "info";
    case "blocked":
      return "warn";
    case "done":
      return "ok";
    case "failed":
    case "over_budget":
      return "bad";
    default:
      return "neutral";
  }
}

const usd = (n: number) => `$${n.toFixed(2)}`;

export function costWords(s: AgentSession): string | null {
  if (s.cost_usd == null) return s.budget_usd != null ? `budget ${usd(s.budget_usd)}` : null;
  return s.budget_usd != null ? `${usd(s.cost_usd)} of ${usd(s.budget_usd)}` : usd(s.cost_usd);
}

export function startedWords(s: AgentSession, opts: TimeOpts = {}): string | null {
  if (!s.started_at) return null;
  const at = parseIso(s.started_at);
  if (Number.isNaN(at.getTime())) return null;
  const now = opts.now ?? new Date();
  const recent = now.getTime() - at.getTime() < 20 * 3600_000;
  return `started ${recent ? formatClock(s.started_at, opts) : formatDateTime(s.started_at, opts)}`;
}

/** What it is doing: its last line, else its task — null when that would
 *  only repeat its name. */
export function doingLine(s: AgentSession): string | null {
  const line = s.last_line || s.task;
  return line && line !== s.name ? line : null;
}

const ORDER: Record<string, number> = { blocked: 0, working: 1 };

export function orderSessions(rows: readonly AgentSession[]): AgentSession[] {
  return [...rows].sort((a, b) => {
    const d = (ORDER[a.state] ?? 2) - (ORDER[b.state] ?? 2);
    if (d) return d;
    return (b.started_at ?? "").localeCompare(a.started_at ?? "");
  });
}

export function sessionsHeadline(rows: readonly AgentSession[]): string {
  const working = rows.filter((r) => r.state === "working" && !r.stale).length;
  const waiting = rows.filter((r) => r.state === "blocked" && !r.stale).length;
  const parts: string[] = [];
  if (working) parts.push(`${working} working`);
  if (waiting) parts.push(`${waiting} waiting`);
  return parts.length ? parts.join(" · ") : "Nothing running";
}

/** A tap's result, in his voice. */
export function opWords(op: SessionOp | null | undefined): string | null {
  if (!op) return null;
  if (op.ok === null) return op.action === "stop" ? "Stopping it…" : "Sending…";
  if (op.ok) return op.action === "stop" ? "Stopped." : "Sent.";
  return `That didn't work: ${op.message}`;
}

/** A host that did not answer and left nothing to show. */
export function unreachableWords(listing: Pick<SessionsListing, "errors" | "sessions">): string | null {
  const stale = new Set(listing.sessions.filter((s) => s.stale).map((s) => s.host));
  const gone = listing.errors.filter((e) => !stale.has(e.host));
  if (!gone.length) return null;
  const names = gone.map((e) => (e.host === "mini" || e.host === "mac" ? "the Mac" : e.host));
  return `I can't reach ${names.join(" or ")} right now — it may be asleep.`;
}
