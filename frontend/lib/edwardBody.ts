// The contract between Edward's surfaces and his body (lib/clay/pebble.js).
//
// His body takes the inputs in BODY_INPUTS. Every enum input is a number whose value is the index in its list below;
// 0 always means "nothing special".
//
// Nothing here decides *what* Edward is doing: lib/edwardMood.ts still derives the mood from real signals and
// schedules blinks, glances and beats. This module only translates the figure's attributes (data-mood, data-beat,
// data-blink, data-gaze, data-glance, data-hands, the live and locomotion classes) into input values, so the
// animation can only claim what the attributes already claim. The Mac and iPhone apps mirror these tables
// (desktop/Sources/EdwardCore/BodyContract.swift).

import type { Beat, Gaze, Mood } from "./edwardMood";
import { BEAT_MS } from "./edwardMood";

export const MOOD_INPUT: readonly Mood[] = [
  "idle", "think", "work", "listen", "speak", "attention", "sleepy", "resting", "offline",
];

export type Locomotion = "idle" | "walk" | "run" | "hop" | "climb" | "sit" | "fall" | "peek" | "push";
export const LOCOMOTION_INPUT: readonly Locomotion[] = [
  "idle", "walk", "run", "hop", "climb", "sit", "fall", "peek", "push",
];

export type { Prop } from "./edwardProp";
export { propForTool } from "./edwardProp";
import type { Prop } from "./edwardProp";
export const PROP_INPUT: readonly Prop[] = ["none", "magnifier", "wrench", "clipboard", "suitcase", "envelope", "broom"];

/** Beats come from lib/edwardMood (real events); fidgets are idle life the
 *  driver schedules only on a live, idle, standing Edward; `land` follows a
 *  fall. All play on the one beat layer. */
export type Fidget = "land" | "stretch" | "flick" | "tap" | "yawn" | "nodoff" | "tilt" | "wiggle" | "joyhop";
/** `shimmy` is a presence beat: the owner took the choice Edward
 *  would have (lib/questions.ts). Never idle play. */
export type BeatInput = "none" | Beat | Fidget;
export const BEAT_INPUT: readonly BeatInput[] = [
  "none", "nod", "wince", "wave", "acted", "perk", "land", "stretch", "flick", "tap", "yawn", "nodoff",
  "tilt", "wiggle", "joyhop", "shimmy",
];

/* ---- Timing ---- */

/** One stride pair (faster is too brisk for his head). */
export const WALK_CYCLE_S = 1.1;
/** Running, for urgent moves only (was 0.37 s). */
export const RUN_CYCLE_S = 0.7;
export const GAZE_INPUT: readonly ("none" | Gaze)[] = ["none", "left", "right", "up", "down"];

/** How long each beat-layer clip runs. Beats keep lib/edwardMood's BEAT_MS;
 *  the fidgets are 1.5× their 2026-10-25 lengths. */
export const BEAT_CLIP_MS: Readonly<Record<Exclude<BeatInput, "none">, number>> = {
  ...BEAT_MS,
  land: 420,
  stretch: 2250,
  flick: 1350,
  tap: 1950,
  yawn: 2850,
  nodoff: 3900,
  tilt: 2700,
  wiggle: 1950,
  joyhop: 1350,
};

export type BodyInputType = "number" | "boolean" | "trigger";

/** Every input his body takes, in the order the apps list them. */
export const BODY_INPUTS: readonly { name: string; type: BodyInputType }[] = [
  { name: "mood", type: "number" },
  { name: "beat", type: "number" },
  { name: "gaze", type: "number" },
  { name: "handsDown", type: "boolean" },
  { name: "mouth", type: "number" }, // 0…100, lip-sync
  { name: "live", type: "boolean" },
  { name: "left", type: "boolean" }, // facing left
  { name: "locomotion", type: "number" },
  { name: "prop", type: "number" },
  { name: "blink", type: "trigger" },
  { name: "level", type: "number" }, // 0…100, the mic level while listening
  { name: "hover", type: "boolean" }, // the pointer is on him: he livens up, and settles after
];

export interface BodyState {
  mood: number;
  gaze: number;
  handsDown: boolean;
  live: boolean;
  /** he faces left */
  left: boolean;
  locomotion: number;
  prop: number;
}

function indexOr0<T>(list: readonly T[], v: T | null | undefined): number {
  const i = v == null ? -1 : list.indexOf(v);
  return i < 0 ? 0 : i;
}

export const moodIndex = (m: Mood | string | null | undefined) => indexOr0(MOOD_INPUT as readonly string[], m);
export const locomotionIndex = (l: Locomotion | string | null | undefined) => indexOr0(LOCOMOTION_INPUT as readonly string[], l);
export const propIndex = (p: Prop | string | null | undefined) => indexOr0(PROP_INPUT as readonly string[], p);
export const beatIndex = (b: BeatInput | string | null | undefined) => indexOr0(BEAT_INPUT as readonly string[], b);
export const gazeIndex = (g: Gaze | string | null | undefined) => indexOr0(GAZE_INPUT as readonly string[], g);

/** The poster's attributes, as the driver reads them off the DOM. */
export interface PosterAttrs {
  mood: string | null; // data-mood
  gaze: string | null; // data-gaze (explicit) …
  glance: string | null; // … else data-glance (idle life)
  hands: string | null; // data-hands="down"
  live: boolean; // .is-live
  className: string; // locomotion classes (the hub companion)
  locomotion: string | null; // data-locomotion
  prop: string | null; // data-prop
}

/** Hub companion classes that used to drive CSS keyframes. */
export function locomotionFromClass(className: string): Locomotion {
  const c = ` ${className} `;
  if (c.includes(" hub-pushing ")) return "push";
  if (c.includes(" walking ")) return "walk";
  return "idle";
}

/** The steady inputs for what the poster says right now. */
export function bodyStateFor(a: PosterAttrs): BodyState {
  const loco = a.locomotion ?? locomotionFromClass(a.className);
  return {
    mood: moodIndex(a.mood),
    gaze: gazeIndex(a.gaze ?? a.glance),
    // The trust light: amber whenever his hands are down (offline keeps grey,
    // which his body decides from mood first).
    handsDown: a.hands === "down",
    live: a.live,
    left: ` ${a.className} `.includes(" face-left "),
    locomotion: locomotionIndex(loco),
    prop: propIndex(a.prop),
  };
}


/* ---- Idle fidgets: only for the one live Edward, standing idle ---- */

export function fidgetsAllowed(mood: Mood | string | null, locomotion: Locomotion, live: boolean): boolean {
  return live && locomotion === "idle" && (mood === "idle" || mood === "sleepy" || mood === "listen");
}

/** The next fidget and how long to wait for it (pure; rand in [0, 1)). */
export function pickFidget(mood: Mood | string | null, rand: () => number = Math.random): { fidget: Fidget; inMs: number } {
  // Idle, his body keeps its own quiet time (pebble.js ALONE), so these are only for a shape he wears, and rare.
  const pool: Fidget[] = mood === "sleepy" ? ["yawn", "nodoff"] : ["tilt", "wiggle", "stretch"];
  const fidget = pool[Math.min(pool.length - 1, Math.floor(rand() * pool.length))];
  return { fidget, inMs: Math.round((mood === "idle" ? 120000 : 30000) + rand() * (mood === "idle" ? 120000 : 40000)) };
}

/* ---- The trust light: the bead on his antenna ---- */

/** Amber when his hands are down, he wants something from the owner or he is resting (out of credit); grey when offline. */
export function lightFor(mood: Mood, handsDown: boolean): "light" | "amber" | "grey" {
  if (mood === "offline") return "grey";
  return handsDown || mood === "attention" || mood === "resting" ? "amber" : "light";
}
