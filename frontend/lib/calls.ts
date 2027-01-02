// Edward's phone calls in plain words: the Work room's Calls panel reads `GET
// /api/calls` and `GET /api/calls/{id}`. The owner asked to see what Edward
// thinks and why he acts, and the transcript of any call — so each call says
// who, when ("7:34 pm"), how it went, why he called (his own words), what
// started it, and the conversation as two speakers. Pure — no React — so it runs
// under node --test (__tests__/calls.test.ts). Since 2026-12-21 people can ring
// him too (`direction: "inbound"`): those rows say who rang and what they said,
// never why he called.

import { formatClock, formatDateTime, parseIso, type TimeOpts } from "./time";
import type { Tone } from "@/components/ui/primitives";

export type CallResult = "answered" | "voicemail" | "no_answer" | "failed";

export interface CallRow {
  id: string;
  created_at: string;
  ended_at: string | null;
  /** "ringing" | "done" | "failed" — anything else is read gracefully. */
  status: string;
  /** Somebody rang him (2026-12-21); false: he placed it. */
  inbound: boolean;
  /** The other person's number, both ways; "" when they withheld it. */
  to_number: string;
  /** What Contacts calls them; "" when it doesn't. */
  who: string;
  goal: string;
  /** Edward's own one or two sentences on why he called; may be empty. */
  reason: string;
  /** What started it: "chat", "ping", "wake:free"… */
  source: string;
  call_result: CallResult | null;
  summary: string;
  duration_s: number | null;
  cost_usd: number | null;
  conversation_id: string | null;
  /** his review — did the call get what he wanted; null when not reviewed. */
  goal_met: boolean | null;
}

export interface RawTranscriptLine {
  role?: string;
  /** "checked": what he looked up while they were on the line (2026-12-21). */
  kind?: string;
  text?: string;
  t_s?: number | null;
}

export interface CallDetail extends CallRow {
  context: string;
  max_minutes: number | null;
  error: string;
  transcript?: RawTranscriptLine[] | null;
  /** "What I learned"; empty when he learned nothing worth keeping. */
  lesson: string;
  reviewed_at: string | null;
}

export interface TranscriptLine {
  /** "checked": nobody said it; its text begins "Checked: ". */
  who: "edward" | "them" | "checked";
  text: string;
  t_s: number | null;
}

const str = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : String(v));
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const RESULTS: ReadonlySet<string> = new Set(["answered", "voicemail", "no_answer", "failed"]);

/** A row from the API with every field present, so the view never reads undefined. */
export function normaliseCall<T extends Partial<CallRow>>(raw: T): CallRow & Omit<T, keyof CallRow> {
  const r = (raw ?? {}) as Record<string, unknown>;
  const result = str(r.call_result);
  return {
    ...(raw as object),
    id: str(r.id),
    created_at: str(r.created_at),
    ended_at: r.ended_at ? str(r.ended_at) : null,
    status: str(r.status),
    inbound: r.direction === "inbound",
    to_number: str(r.to_number),
    who: str(r.who).trim(),
    goal: str(r.goal).trim(),
    reason: str(r.reason).trim(),
    source: str(r.source),
    call_result: RESULTS.has(result) ? (result as CallResult) : null,
    summary: str(r.summary).trim(),
    duration_s: num(r.duration_s),
    cost_usd: num(r.cost_usd),
    conversation_id: r.conversation_id ? str(r.conversation_id) : null,
    goal_met: typeof r.goal_met === "boolean" ? r.goal_met : null,
  } as CallRow & Omit<T, keyof CallRow>;
}

/** "42 seconds", "1 second", "3 min 12 sec", "2 min"; null when unknown. */
export function durationWords(s: number | null | undefined): string | null {
  if (typeof s !== "number" || !Number.isFinite(s) || s < 0) return null;
  const total = Math.round(s);
  if (total < 60) return `${total} ${total === 1 ? "second" : "seconds"}`;
  const m = Math.floor(total / 60);
  const sec = total % 60;
  return sec ? `${m} min ${sec} sec` : `${m} min`;
}

type Outcome = "ringing" | "answered" | "voicemail" | "no_answer" | "failed" | "ended";

function outcomeOf(call: Pick<CallRow, "status" | "call_result"> & { inbound?: boolean }): Outcome {
  if (call.status === "ringing") return "ringing";
  // He picked up, or it never reached him.
  if (call.inbound) return call.status === "done" ? "answered" : call.status === "failed" ? "failed" : "ended";
  const r = call.call_result as string | null;
  if (r === "answered" || r === "voicemail" || r === "no_answer" || r === "failed") return r;
  if (call.status === "failed") return "failed";
  return "ended";
}

/** How the call went: "Answered, 42 seconds", "Left a voicemail", "Ringing now". */
export function outcomeWords(call: Pick<CallRow, "status" | "call_result" | "duration_s"> & { inbound?: boolean }): string {
  switch (outcomeOf(call)) {
    case "ringing":
      return call.inbound ? "On the phone now" : "Ringing now";
    case "answered": {
      const d = durationWords(call.duration_s);
      return d ? `Answered, ${d}` : "Answered";
    }
    case "voicemail":
      return "Left a voicemail";
    case "no_answer":
      return "No answer";
    case "failed":
      return "Didn't go through";
    default:
      return "Ended";
  }
}

/** The outcome's chip colour: status tones only, never Edward's emerald. */
export function outcomeTone(call: Pick<CallRow, "status" | "call_result"> & { inbound?: boolean }): Tone {
  switch (outcomeOf(call)) {
    case "ringing":
      return "info";
    case "answered":
      return "ok";
    case "no_answer":
      return "warn";
    case "failed":
      return "bad";
    default:
      return "neutral";
  }
}

/** What started the call, from the owner's side; null when it would only be an internal word. */
export function sourceWords(source: string | null | undefined): string | null {
  const s = (source ?? "").trim().toLowerCase();
  if (!s) return null;
  if (s === "chat" || s === "chat_detached" || s === "widget" || s === "push_reply") return "You asked in chat";
  if (s === "voice" || s === "hub_voice" || s === "alexa") return "You asked out loud";
  if (s === "phone:owner") return "You rang me";
  if (s === "ping" || s === "ping_owner" || s.startsWith("ping:")) return "Asked in a text";
  if (s.startsWith("wake") || s === "mind" || s === "pulse" || s === "pursuit" || s.startsWith("mind:")) return "My own idea";
  if (s === "scheduled_event" || s === "event" || s.startsWith("event:")) return "Something I'd scheduled";
  return null;
}

/** "(201) 555-0123" for a US number; anything else as it came. */
export function numberWords(n: string | null | undefined): string {
  const raw = (n ?? "").trim();
  if (!raw) return "an unknown number";
  const digits = raw.replace(/\D/g, "");
  const us = digits.length === 11 && digits.startsWith("1") && (raw.startsWith("+1") || raw.startsWith("1"))
    ? digits.slice(1)
    : digits.length === 10 && !raw.startsWith("+")
      ? digits
      : null;
  if (!us) return raw;
  return `(${us.slice(0, 3)}) ${us.slice(3, 6)}-${us.slice(6)}`;
}

/** Who was on the other end: their name, else their number. */
export function personWords(call: Pick<CallRow, "who" | "to_number" | "inbound">): string {
  if (call.who) return call.who;
  return call.inbound && !call.to_number ? "Withheld number" : numberWords(call.to_number);
}

/** "$0.06"; "under a cent"; null when unknown. */
export function costWords(usd: number | null | undefined): string | null {
  if (typeof usd !== "number" || !Number.isFinite(usd) || usd < 0) return null;
  if (usd < 0.005) return "under a cent";
  return `$${usd.toFixed(2)}`;
}

/** Today: "7:34 pm"; another day: "Dec 17, 7:05 pm". "" for a bad stamp. */
export function whenWords(iso: string | null | undefined, opts: TimeOpts = {}): string {
  if (!iso) return "";
  const at = parseIso(iso);
  if (Number.isNaN(at.getTime())) return "";
  const now = opts.now ?? new Date();
  let tz = opts.tz;
  if (!tz) {
    try {
      tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    } catch {
      tz = "UTC";
    }
  }
  const day = new Intl.DateTimeFormat("en-US", { timeZone: tz, year: "numeric", month: "numeric", day: "numeric" });
  return day.format(at) === day.format(now) ? formatClock(iso, opts) : formatDateTime(iso, opts);
}

function speaker(role: unknown): "edward" | "them" {
  const r = str(role).toLowerCase();
  return r === "edward" || r === "agent" || r === "assistant" || r === "ai" ? "edward" : "them";
}

/** The transcript as turns: Edward or them, a speaker's back-to-back lines folded together;
 *  what he looked up in between stands by itself. */
export function normaliseTranscript(raw: unknown): TranscriptLine[] {
  if (!Array.isArray(raw)) return [];
  const out: TranscriptLine[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const line = item as RawTranscriptLine;
    const text = str(line.text).replace(/\s+/g, " ").trim();
    if (!text) continue;
    const who = line.kind === "checked" ? "checked" : speaker(line.role);
    const prev = out[out.length - 1];
    if (prev && prev.who === who && who !== "checked") {
      prev.text = `${prev.text} ${text}`;
      continue;
    }
    out.push({ who, text, t_s: num(line.t_s) });
  }
  return out;
}

/** "1:05" into the call; null when unknown. */
export function stampWords(t: number | null | undefined): string | null {
  if (typeof t !== "number" || !Number.isFinite(t) || t < 0) return null;
  const s = Math.floor(t);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** The Calls panel opened on one call: for pushes, Today and chat. */
export function callHref(id: string): string {
  return `/settings/calls?call=${encodeURIComponent(id)}`;
}

/** The conversation that asked for the call, if one did. */
export function chatHref(conversationId: string | null | undefined): string | null {
  return conversationId ? `/chat?c=${encodeURIComponent(conversationId)}` : null;
}

/** "tel:+1…" to ring a number; null for none. */
export function telHref(n: string | null | undefined): string | null {
  const digits = (n ?? "").replace(/[^\d+]/g, "");
  return digits.replace(/\D/g, "").length >= 7 ? `tel:${digits}` : null;
}

/** "Did it work?" — null while the call is still ringing. */
export function goalWords(goalMet: boolean | null, status: string): { text: string; tone: Tone } | null {
  if (status === "ringing") return null;
  if (goalMet === true) return { text: "Yes, it worked", tone: "ok" };
  if (goalMet === false) return { text: "No, it didn't work", tone: "warn" };
  return { text: "Not reviewed yet", tone: "neutral" };
}

/** A list row's quiet mark; nothing until he has reviewed the call. */
export function goalMark(goalMet: boolean | null): string | null {
  return goalMet === true ? "Worked" : goalMet === false ? "Didn't work" : null;
}
