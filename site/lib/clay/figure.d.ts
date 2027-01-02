export const UNIT: number;
export class ClayFigure {
  constructor(canvas: HTMLCanvasElement, options?: { detail?: number; scale?: number; fps?: number; calm?: number; noShadow?: boolean; ground?: { walk?: number; run?: number } });
  onError: ((error: unknown) => void) | null;
  scale: number | undefined;
  readonly playing: boolean;
  /** What he is up to: `play` is a story he was asked for and has not begun, `doing` the one he is in, `free` when he stands there
   * with nothing on. */
  readonly state: { mood: string; locomotion: string; play?: string | null; doing?: string | null; free?: boolean };
  /** The shape he has on; null: himself. */
  readonly shape: unknown;
  setInput(name: string, value: number | string | boolean): void;
  fire(name: string): void;
  wear(shape: Record<string, unknown> | null): string[];
  /** A face of his own ("proud + shy", or numbers: faces.js), over whatever he does; null: it follows him again. */
  setFace(face: string | Record<string, unknown> | null | undefined): void;
  outline(): { headTop: number; halfWidth: number; below: number } | null;
  step(dt: number): void;
  draw(): void;
  settle(seconds?: number): void;
  play(): void;
  pause(): void;
  destroy(): void;
}
/** His bare skin, pressed; plain arrays, so it crosses from a worker. */
export type Skin = Record<string, unknown>;
export function pressSkin(detail: number): Skin;
export function giveSkin(detail: number, skin: Skin): void;
