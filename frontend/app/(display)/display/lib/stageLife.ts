/** Edward's idle life on the stage (2026-09-28) — pure, tested in __tests__/stageLife.test.ts.
 *
 * The model decides what is on the stage and where he stands; the page
 * keeps him alive between scenes, at no quota: every 8–24 s a glance at a
 * piece or at the owner, while his body does its own small gentle things on the
 * spot (lib/clay/pebble.js PLAYS). A piece that just appeared or changed
 * always earns a glance. While he thinks or speaks he only looks at his lane.
 *
 * He walks when he chooses to (before,
 * the page took a step or a stroll for him every 45 s or so): to a place he
 * names (nearestSpot), or here and there while he strolls (pickWanderSpot) —
 * any free spot along the floor band, clear of pieces, with room for his lane
 * beside him and clear of the why receipt; the page lays his lane out again
 * from there. A clear floor is a walk; a piece in the way (or reduced motion)
 * is a fade across.
 *
 * This is motion, never a claim: his mood comes from real signals
 * (lib/screenPresence.ts), not from here. `rand` is injected for tests.
 */

import type { Gaze } from "@/lib/edwardMood";

import { laneFor, receiptLeft, type StageGrid, type StageMe, type StagePiece, type StageRect } from "./stageModel";

export type Rand = () => number;

export const LIFE_MIN_MS = 8_000;
export const LIFE_MAX_MS = 24_000;
/** How long a glance holds. */
export const GLANCE_HOLD_MS = 1_600;

export function nextLifeDelayMs(rand: Rand = Math.random): number {
  return Math.floor(LIFE_MIN_MS + rand() * (LIFE_MAX_MS - LIFE_MIN_MS));
}

/** Which way `to` is from `from` (the dominant axis; stage cells are about square). */
export function gazeBetween(from: StageRect, to: StageRect): Gaze | null {
  const dx = to.x + to.w / 2 - (from.x + from.w / 2);
  const dy = to.y + to.h / 2 - (from.y + from.h / 2);
  if (dx === 0 && dy === 0) return null;
  if (Math.abs(dx) >= Math.abs(dy)) return dx < 0 ? "left" : "right";
  return dy < 0 ? "up" : "down";
}

function overlaps(a: StageRect, b: StageRect): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

export type LifeAction = { kind: "glance"; gaze: Gaze | null; target: string };

export interface LifeInputs {
  me: StageMe;
  pieces: StagePiece[];
  /** A turn is running or he is speaking: he looks at his lane. */
  busy: boolean;
  laneSide: "left" | "right" | null;
}

export function pickLifeAction(inp: LifeInputs, rand: Rand = Math.random): LifeAction {
  if (inp.busy) return { kind: "glance", gaze: inp.laneSide, target: "lane" };
  const targets: (StagePiece | "owner")[] = [...inp.pieces, "owner"];
  const pick = targets[Math.min(targets.length - 1, Math.floor(rand() * targets.length))];
  if (pick === "owner") return { kind: "glance", gaze: null, target: "owner" };
  return { kind: "glance", gaze: gazeBetween(inp.me.rect, pick.rect), target: pick.id };
}

/** What makes a piece "changed": its content and its place, not its id. */
function signature(p: StagePiece): string {
  return JSON.stringify([
    p.kind, p.rect, p.title ?? null, p.text ?? null, p.body ?? null, p.items ?? null, p.value ?? null,
    p.detail ?? null, p.target ?? null, p.started_at ?? null, p.ends_at ?? null, p.source ?? null,
  ]);
}

/**
 * A piece that just appeared or changed since the last read earns a glance.
 * Never on the first read: arriving is not news.
 */
export function glanceForChange(
  me: StageRect,
  prev: StagePiece[] | null,
  next: StagePiece[],
): { gaze: Gaze | null; target: string } | null {
  if (!prev) return null;
  const before = new Map(prev.map((p) => [p.id, signature(p)]));
  const changed = next.find((p) => before.get(p.id) !== signature(p));
  if (!changed) return null;
  return { gaze: gazeBetween(me, changed.rect), target: changed.id };
}

// ---------------------------------------------------------------------------
// Walking somewhere else
// ---------------------------------------------------------------------------

/** While he strolls: this long in one place before the next. */
export const WANDER_MIN_MS = 25_000;
export const WANDER_MAX_MS = 75_000;
/** A wander is a real walk away, not another step. */
export const WANDER_MIN_CELLS = 3;
/** His lane needs this much room beside wherever he goes. */
const WANDER_LANE_CELLS = 5;
/** "Type to Edward" is always at the foot of the stage from here on: his line under him would be printed over it. */
const TYPE_FIELD_FROM = 18;

export function nextWanderDelayMs(rand: Rand): number {
  return Math.floor(WANDER_MIN_MS + rand() * (WANDER_MAX_MS - WANDER_MIN_MS));
}

interface SpotInputs {
  me: StageMe;
  /** Where he stands now. */
  x: number;
  pieces: Pick<StagePiece, "rect">[];
  stage: StageGrid;
  /** How long the why receipt runs from the left edge (0 when there is none). */
  receiptCells: number;
}

/** Every free spot along the floor band he could stand on, left to right; none off the floor. */
function freeSpots({ me, pieces, stage, receiptCells }: SpotInputs): number[] {
  if (me.at !== "floor") return [];
  const spots: number[] = [];
  for (let at = 0; at + me.rect.w <= Math.min(stage.cols, TYPE_FIELD_FROM); at++) {
    const box: StageRect = { ...me.rect, x: at };
    if (pieces.some((p) => overlaps(box, p.rect))) continue;
    if (laneFor(box, pieces, stage).rect.w < WANDER_LANE_CELLS) continue;
    // The receipt steps past him when he stands bottom-left; elsewhere it runs from the left edge.
    if (receiptCells > 0 && receiptLeft({ ...me, rect: box }) <= at && at < 1 + receiptCells + 1) continue;
    spots.push(at);
  }
  return spots;
}

/** A free spot to stroll to, at random, a real walk away; null when there is nowhere to go. */
export function pickWanderSpot(inp: SpotInputs, rand: Rand): number | null {
  const spots = freeSpots(inp).filter((at) => Math.abs(at - inp.x) >= WANDER_MIN_CELLS);
  if (!spots.length) return null;
  return spots[Math.min(spots.length - 1, Math.floor(rand() * spots.length))];
}

/** The free spot nearest to `part` of the way along the floor (0 left, 1 right); null when he is there, or can't. */
export function nearestSpot(inp: SpotInputs, part: number): number | null {
  const want = part * (inp.stage.cols - inp.me.rect.w);
  const spots = freeSpots(inp).sort((a, b) => Math.abs(a - want) - Math.abs(b - want));
  return spots.length && spots[0] !== inp.x ? spots[0] : null;
}

/** A clear floor between here and there is a walk; a piece in the way is a fade across. */
export function walkKind(me: StageMe, from: number, to: number, pieces: Pick<StagePiece, "rect">[]): "walk" | "fade" {
  const path: StageRect = { ...me.rect, x: Math.min(from, to), w: Math.abs(to - from) + me.rect.w };
  return pieces.some((p) => overlaps(path, p.rect)) ? "fade" : "walk";
}

/** How long the walk takes: 0.8 s a cell, 2.5 to 10 s (was a third of
 *  a second a cell, one to four seconds — faster read as rushed). */
export function walkMs(from: number, to: number): number {
  return Math.min(10_000, Math.max(2_500, Math.abs(to - from) * 800));
}

// Out of the compose bar's way
// ---------------------------------------------------------------------------

/** Nearest first: `from`, then one cell either side, two, … (left before right). */
function nearest(from: number, last: number): number[] {
  const out: number[] = [];
  for (let d = 0; d <= last; d++) {
    for (const x of d === 0 ? [from] : [from - d, from + d]) if (x >= 0 && x <= last) out.push(x);
  }
  return out;
}

/**
 * Where he stands while the compose bar (and a reply card on it) covers
 * `band`: null when it does not cover him. On the floor he steps aside along
 * it to the nearest spot clear of the bar and the pieces; with no room there
 * (or off the floor) he stands up on the bar — his feet on its top edge — at
 * the nearest spot clear of the pieces, else where he is. The owner at the desk
 * raises the bar whenever they move the mouse; it must never cover Edward.
 */
export function clearOfBand(
  me: StageMe,
  band: StageRect,
  pieces: Pick<StagePiece, "rect">[],
  stage: StageGrid,
): StageRect | null {
  if (!overlaps(me.rect, band)) return null;
  const last = Math.max(0, stage.cols - me.rect.w);
  const from = Math.min(Math.max(0, me.rect.x), last);
  const clear = (box: StageRect) => !overlaps(box, band) && !pieces.some((p) => overlaps(box, p.rect));
  if (me.at === "floor") {
    for (const x of nearest(from, last)) {
      const box = { ...me.rect, x };
      if (clear(box)) return box;
    }
  }
  const y = Math.max(0, band.y - me.rect.h);
  if (me.at === "floor") {
    for (const x of nearest(from, last)) {
      const box = { ...me.rect, x, y };
      if (clear(box)) return box;
    }
  }
  return { ...me.rect, x: from, y };
}
