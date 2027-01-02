export const WALK_CYCLE_S: number;
export const RUN_CYCLE_S: number;
export const GROUND: { walk: number; run: number };
export const MOODS: readonly string[];
export const LOCOMOTIONS: readonly string[];
export const BEATS: readonly string[];
export const PROPS: readonly string[];
export const GAZES: readonly string[];
export const BEAT_MS: Readonly<Record<string, number>>;
export interface ClayPart {
  id: string;
  kind: string;
  at?: number[];
  from?: number[];
  to?: number[];
  color?: string;
}
export interface PebbleShape {
  parts: ClayPart[];
  face: { at: number[] };
  view: { turn: number; tilt: number };
  rig: { at(t: number, dt: number): PebbleShape; look: number[]; busy: boolean; whole: number[]; carry: string; ink: string };
}
export function pebble(state: Record<string, unknown>): PebbleShape;
