// Edward's phone calls: the list and one call with its transcript.
// Only the Calls panel imports this (its own chunk, off Today's, /chat's and
// the Edward tab's first load). Read-only: calls are placed by his `call`
// tool, never from here.

import { API_URL } from "@/lib/api";
import { redirectToLogin } from "@/lib/authSession";
import { normaliseCall, type CallDetail, type CallRow } from "@/lib/calls";
import { normaliseUsage, type CallUsage } from "@/lib/callUsage";

export class CallNotFound extends Error {}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { credentials: "include", cache: "no-store" });
  if (response.status === 401) {
    redirectToLogin();
    throw new Error("Authentication required");
  }
  if (response.status === 404) throw new CallNotFound("not found");
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json() as Promise<T>;
}

export interface CallBook {
  calls: CallRow[];
  /** His own number, when people can ring it (2026-12-21). */
  number: string | null;
}

export async function getCalls(limit = 30): Promise<CallBook> {
  const body = await get<{ calls?: Partial<CallRow>[]; number?: unknown; answers?: unknown }>(`/api/calls?limit=${limit}`);
  return {
    calls: Array.isArray(body?.calls) ? body.calls.map((c) => normaliseCall(c)) : [],
    number: body?.answers === true && typeof body.number === "string" && body.number ? body.number : null,
  };
}

export async function getCall(id: string): Promise<CallDetail> {
  const raw = await get<Partial<CallDetail>>(`/api/calls/${encodeURIComponent(id)}`);
  const row = normaliseCall(raw);
  return {
    ...row,
    context: typeof raw.context === "string" ? raw.context : "",
    max_minutes: typeof raw.max_minutes === "number" ? raw.max_minutes : null,
    error: typeof raw.error === "string" ? raw.error : "",
    transcript: Array.isArray(raw.transcript) ? raw.transcript : [],
    lesson: typeof raw.lesson === "string" ? raw.lesson.trim() : "",
    reviewed_at: typeof raw.reviewed_at === "string" && raw.reviewed_at ? raw.reviewed_at : null,
  };
}

/** calling credits and this month so far; every field may be null. */
export async function getCallUsage(): Promise<CallUsage> {
  return normaliseUsage(await get<Partial<CallUsage>>("/api/calls/usage"));
}
