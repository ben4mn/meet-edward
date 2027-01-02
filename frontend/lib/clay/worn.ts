// The shape Edward has on right now, the same one on every surface (services/shapes_service.py). GET /api/mind/now
// carries it, and lib/mindNowApi.ts puts it here; a screen that never asks mind/now (the kitchen's) asks for the shape
// alone. The live Edward puts it on (components/pane/ClayEdward.tsx). null: he is himself.

import { API_URL } from "../api";
import { setMoving } from "./moves";

export type Shape = Record<string, unknown>;

/** How often to ask when nobody else does. */
export const ASK_MS = 20_000;

let worn: Shape | null = null;
let key = "null";
let heardAt = 0;
let timer: ReturnType<typeof setInterval> | null = null;
const listeners = new Set<() => void>();

export function setWorn(shape: unknown): void {
  heardAt = Date.now();
  const next = shape && typeof shape === "object" && !Array.isArray(shape) ? (shape as Shape) : null;
  const nextKey = JSON.stringify(next);
  if (nextKey === key) return;
  worn = next;
  key = nextKey;
  listeners.forEach((f) => f());
}

export const getWorn = (): Shape | null => worn;

async function ask(): Promise<void> {
  if (document.hidden || Date.now() - heardAt < ASK_MS * 1.5) return;
  try {
    const response = await fetch(`${API_URL}/api/mind/shape`, { credentials: "include", cache: "no-store" });
    if (!response.ok) return;
    const body = (await response.json()) as { wearing?: { shape?: unknown } | null; moving?: unknown };
    setWorn(body.wearing?.shape);
    setMoving(body.moving);
  } catch {
    // unreachable says nothing about him: he stays as he is
  }
}

export function onWorn(f: () => void): () => void {
  listeners.add(f);
  if (!timer) {
    timer = setInterval(ask, ASK_MS);
    void ask();
  }
  return () => {
    listeners.delete(f);
    if (!listeners.size && timer) {
      clearInterval(timer);
      timer = null;
    }
  };
}
