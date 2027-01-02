// What Edward asked his body to do (services/moves_service.py, screen="body"): moves in order (each with a face of its own if he likes: "wave:delighted"), once or over and over for
// a while, and whether he strolls. It is his choice and the same on every screen. Left alone he stays where he stands
// and does small gentle things (PLAYS in pebble.js); nothing here decides anything for him.
//
// GET /api/screen/live, /api/mind/now and /api/mind/shape carry it. The live Edward plays it (ClayEdward.tsx, MoveRunner);
// a page he can cross registers how he walks (onWalk: /screen's Stage, the photo screensaver).

export type Place = "left" | "middle" | "right";
export const PLACES: readonly Place[] = ["left", "middle", "right"];
/** Where a place is, as a part of the floor he has. */
export const PLACE_AT: Readonly<Record<Place, number>> = { left: 0, middle: 0.5, right: 1 };

/** Moves that are a whole little story (pebble.js PLAYS), and those that are one gesture (its beats). */
export const STORIES = ["look", "hips", "behind", "clasp", "tune", "toss", "scuff", "bead", "dance", "sit", "flex", "moth", "sneeze"] as const;
export const GESTURES = ["wave", "nod", "tilt", "stretch", "yawn", "wiggle", "joyhop", "shimmy", "tap", "flick"] as const;

export interface Moving {
  id: string;
  moves: string[];
  /** Over and over while `left_s` lasts; else once. */
  loop: boolean;
  roam: boolean;
  /** Seconds since he asked, and seconds it still holds, by the server's clock. */
  age_s: number;
  left_s: number;
  /** The face he put on (faces.js faceOf): words he can say, or his own numbers. null: it follows what he does. */
  face?: { id: string; show: string | Record<string, unknown>; left_s: number } | null;
}

/** Asked longer ago than this, a page that has just opened doesn't play it. */
export const FRESH_S = 90;

let now: Moving | null = null;
const listeners = new Set<() => void>();
const walkers = new Set<(to: Place) => number>();

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const faceIn = (v: unknown): Moving["face"] =>
  isObj(v) && typeof v.id === "string" && (typeof v.show === "string" || isObj(v.show)) ? { id: v.id, show: v.show, left_s: num(v.left_s) } : null;
const list = (v: unknown) => (Array.isArray(v) ? v.filter((m): m is string => typeof m === "string") : []);
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? Math.max(0, v) : 0);

export function setMoving(raw: unknown): void {
  const r = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : null;
  const next: Moving | null = r && typeof r.id === "string"
    ? { id: r.id, moves: list(r.moves), loop: r.loop === true, roam: r.roam === true, age_s: num(r.age_s), left_s: num(r.left_s), face: faceIn(r.face) }
    : null;
  const same = next?.id === now?.id && next?.face?.id === now?.face?.id;
  now = next;
  if (!same) listeners.forEach((f) => f());
}
export const getMoving = (): Moving | null => now;
export const roaming = (): boolean => !!now?.roam;
export function onMoving(f: () => void): () => void {
  listeners.add(f);
  return () => void listeners.delete(f);
}

/** How he crosses this page: called with a place, it says how many ms the walk takes (0: he can't, or is there). */
export function onWalk(f: (to: Place) => number): () => void {
  walkers.add(f);
  return () => void walkers.delete(f);
}
export function walkTo(to: Place): number {
  let ms = 0;
  walkers.forEach((f) => (ms = Math.max(ms, f(to))));
  return ms;
}

export interface MoveBody {
  /** Standing with nothing on: the next move may start. */
  free(): boolean;
  /** A story, by name. */
  play(name: string): void;
  /** A gesture, by name; how long it takes. */
  fire(name: string): number;
  walk(to: Place): number;
  /** The face that goes with the move he is on; null: none of its own. */
  face?(show: string | null): void;
}

/** Plays what he asked for, one move after the other. `tick` it a few times a second; false: nothing left to do. */
export class MoveRunner {
  private id: string | null = null;
  private queue: string[] = [];
  private until = 0;

  tick(m: Moving | null, body: MoveBody, ms: number, rand: () => number = Math.random): boolean {
    if (!m) {
      if (this.id !== null) body.face?.(null);
      this.id = null;
      this.queue = [];
      return false;
    }
    if (m.id !== this.id) {
      this.id = m.id;
      this.queue = m.loop || m.age_s < FRESH_S ? m.moves.slice() : [];
      this.until = 0;
    }
    if (!m.moves.length) return false;
    if (ms < this.until || !body.free()) return true; // also after the last one: its face stays on to its end
    body.face?.(null);
    if (!this.queue.length && !m.loop) return false;
    if (!this.queue.length) {
      this.queue = m.moves.slice();
      this.until = ms + 3000 + 4000 * rand(); // a breath between rounds
      return true;
    }
    const [move, face] = this.queue.shift()!.split(":");
    if (face) body.face?.(face);
    if ((PLACES as readonly string[]).includes(move)) this.until = ms + body.walk(move as Place) + 300;
    else if ((GESTURES as readonly string[]).includes(move)) this.until = ms + body.fire(move) + 250;
    else {
      body.play(move);
      this.until = ms + 700; // until he is seen doing it
    }
    return true;
  }
}
