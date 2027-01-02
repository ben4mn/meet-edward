// Coding sessions: the listing, a session's log, and the owner's taps.
// Only the Sessions view imports this (its own chunk, off Today's and the
// Edward tab's first load). Stop and message answer 202: the backend runs
// them as tasks and the result comes back on the session's `last_op`.

import { API_URL } from "@/lib/api";
import { redirectToLogin } from "@/lib/authSession";
import type { SessionsListing } from "@/components/settings/sessionsModel";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { credentials: "include", cache: "no-store", ...init });
  if (response.status === 401) {
    redirectToLogin();
    throw new Error("Authentication required");
  }
  if (!response.ok) {
    let detail = "";
    try {
      detail = ((await response.json()) as { detail?: string }).detail ?? "";
    } catch {
      /* not JSON */
    }
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

const ref = (r: string) => encodeURIComponent(r);

export function getSessions(): Promise<SessionsListing> {
  return call<SessionsListing>("/api/agents/sessions");
}

export function getSessionLog(r: string): Promise<{ log: string; source: string }> {
  return call(`/api/agents/sessions/${ref(r)}/log`);
}

export function stopSession(r: string): Promise<{ ok: boolean }> {
  return call(`/api/agents/sessions/${ref(r)}/stop`, { method: "POST" });
}

export function messageSession(r: string, text: string): Promise<{ ok: boolean }> {
  return call(`/api/agents/sessions/${ref(r)}/message`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
}
