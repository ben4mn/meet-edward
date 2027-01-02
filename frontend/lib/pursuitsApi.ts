// What Edward is working on over days: the list, one, and the owner's four taps
// — look now (202: the sweep picks it up within five minutes), pause / resume,
// stop, and pass on a find. What waits on him he answers on its card
// (lib/answerQuestion.ts). Only the "Working on" panel imports this (its own
// chunk, off Today's, /chat's and the Edward tab's first load).

import { API_URL } from "@/lib/api";
import { redirectToLogin } from "@/lib/authSession";
import { normalisePursuit, type FindState, type Pursuit } from "@/lib/pursuits";

export class PursuitNotFound extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: "include",
    cache: "no-store",
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
  if (response.status === 401) {
    redirectToLogin();
    throw new Error("Authentication required");
  }
  if (response.status === 404) throw new PursuitNotFound("not found");
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json() as Promise<T>;
}

const one = (id: string) => `/api/pursuits/${encodeURIComponent(id)}`;

export async function getPursuits(): Promise<Pursuit[]> {
  const body = await call<{ pursuits?: unknown[] }>("/api/pursuits?include_closed=true&limit=50");
  return Array.isArray(body?.pursuits) ? body.pursuits.map(normalisePursuit) : [];
}

export async function getPursuit(id: string): Promise<Pursuit> {
  return normalisePursuit(await call<unknown>(one(id)));
}

/** "Look now": 202, never a synchronous run (the tunnel gives up at 100 s). */
export async function lookNow(id: string): Promise<void> {
  await call<unknown>(`${one(id)}/check`, { method: "POST" });
}

export type OwnerStatus = "active" | "paused" | "given_up";

export async function setPursuitStatus(id: string, status: OwnerStatus): Promise<Pursuit> {
  const body: Record<string, string> = { status };
  if (status === "given_up") body.result = "Stopped from the app.";
  return normalisePursuit(await call<unknown>(one(id), { method: "PATCH", body: JSON.stringify(body) }));
}

export async function setFindState(id: string, key: string, state: Extract<FindState, "dismissed" | "new">): Promise<Pursuit> {
  return normalisePursuit(await call<unknown>(one(id), { method: "PATCH", body: JSON.stringify({ find: { key, state } }) }));
}
