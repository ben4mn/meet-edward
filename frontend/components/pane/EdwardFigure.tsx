"use client";

// Edward: the one character every surface draws (chat, Today, /screen, the hub, login). Since 2026-12-29 he is Pebble,
// a small round robot with a big helmet (the owner's pick), who can also become anything he likes.
//
// Two layers in one box:
//   * the still: a picture of him at rest in the current mood (lib/clay/poses.ts, drawn by the same engine). It is the
//     first paint, every small bust, the whole of reduced motion, and whatever shows until the live one is ready;
//   * the live Edward (./ClayEdward, loaded lazily after first paint). It reads its inputs from this element's
//     attributes, so it can only show what the still already claims.
//
//   * lib/edwardMood.ts    — pure: which mood/beat a signal means, status lines
//   * lib/useEdwardLife.ts — data-blink / data-glance / data-beat on the DOM
//   * lib/edwardBody.ts    — pure: those attributes as inputs
//
// The box keeps the old 36 × 38 units with his feet on y = 34 (hub/lib/walkEngine.ts depends on it).

import React, {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type MutableRefObject,
} from "react";

import {
  moodFromActivity,
  moodToActivity,
  type Beat,
  type Gaze,
  type Mood,
} from "@/lib/edwardMood";
import type { Locomotion } from "@/lib/edwardBody";
import type { Prop } from "@/lib/edwardProp";
import { prefersReducedMotion, useEdwardLife, type EdwardLife } from "@/lib/useEdwardLife";
import { POSES, type Pose } from "@/lib/clay/poses";
import { ARTBOARD, viewBoxOf, type PaneVariant } from "@/lib/edwardBox";
import type { PaneActivityClass } from "./paneActivity";


const ClayEdward = lazy(() => import("./ClayEdward"));

export type { PaneVariant };

export interface EdwardFigureProps {
  /** Box size in px (square). */
  size: number;
  /** What he is doing. Wins over `activity`. Default: from `activity`, else idle. */
  mood?: Mood;
  /** Legacy activity class (/screen, hub). Read as a mood when `mood` is absent. */
  activity?: PaneActivityClass;
  /** A one-shot reaction. Plays when it (or `beatKey`) changes. */
  beat?: Beat | null;
  /** Change this to replay the same beat. */
  beatKey?: string | number;
  /** Where he looks. Suppresses idle glances while set. */
  gaze?: Gaze | null;
  /** "full" (default) or "bust" — head and shoulders for 16–36px. */
  variant?: PaneVariant;
  /** The one Edward per screen who breathes and fidgets. The hub's legacy
   *  `className="pane-animated"` opt-in also means live. */
  live?: boolean;
  /** false = fully still (no blinks, glances, beats, no clay). Default true. */
  animated?: boolean;
  /** Perk on his own when the app comes back after a while away. */
  perkOnReturn?: boolean;
  /** Idle glances allowed (default true). */
  glances?: boolean;
  /** The mouth follows `--mouth` (0..1, e.g. TTS level). */
  lipsync?: boolean;
  /** Mirror him (walking left). */
  facingLeft?: boolean;
  /** His hands in the owner's Chrome are down: the antenna tip goes amber whatever
   *  the mood (offline keeps its grey). */
  handsDown?: boolean;
  /** How he moves (the hub's `walking` / `hub-pushing` classes still work). */
  locomotion?: Locomotion;
  /** What he holds: only from a tool that is really running. */
  prop?: Prop;
  className?: string;
  /** Kept for old call sites; his light is always Edward's emerald. */
  accent?: string;
  onClick?: () => void;
  /** Accessible name. Without one (and without onClick) he is decorative. */
  ariaLabel?: string;
  /** Tooltip; also the accessible name when `ariaLabel` is absent. */
  title?: string;
  /** Receives the life handle (fire / glance / blink) for imperative beats. */
  lifeRef?: MutableRefObject<EdwardLife | null>;
  /** Extra inline style, e.g. `{"--mouth": 0.4}`. */
  style?: CSSProperties;
}

function hasClass(className: string | undefined, name: string): boolean {
  return !!className && className.split(/\s+/).includes(name);
}

const url = (u: string) => `url(${u})`;
const BEAT_POSES = Object.fromEntries(
  (["nod", "wince", "wave", "acted", "perk", "shimmy"] as const).map((b) => [`--pose-${b}`, url(POSES[`beat-${b}`])]),
);

/** His still for a mood: the bead on his antenna is amber while his hands are down. */
export function stillFor(mood: Mood, handsDown: boolean): string {
  return POSES[handsDown && `${mood}-down` in POSES ? (`${mood}-down` as Pose) : mood];
}

/** Where the 72 × 76 picture (and the live canvas) sits in a square box showing `variant`, as CSS percentages. */
export function pictureBox(variant: PaneVariant): CSSProperties {
  const [vx, vy, vw, vh] = viewBoxOf(variant);
  const side = Math.max(vw, vh);
  const pc = (v: number) => `${+((100 * v) / side).toFixed(3)}%`;
  return {
    position: "absolute",
    left: pc((side - vw) / 2 + ARTBOARD.viewBoxX - vx),
    top: pc((side - vh) / 2 + ARTBOARD.viewBoxY - vy),
    width: pc(ARTBOARD.width),
    height: pc(ARTBOARD.height),
    pointerEvents: "none",
  };
}

/** The live Edward needs a real browser (never jsdom, never the server). One without WebGL 2 keeps the still. */
function canRunLive(): boolean {
  return typeof WebGL2RenderingContext === "function" && typeof matchMedia === "function";
}

export function EdwardFigure({
  size,
  mood,
  activity,
  beat = null,
  beatKey,
  gaze = null,
  variant = "full",
  live,
  animated = true,
  perkOnReturn,
  glances = true,
  lipsync = false,
  facingLeft = false,
  handsDown = false,
  locomotion,
  prop,
  className,
  onClick,
  ariaLabel,
  title,
  lifeRef,
  style: extraStyle,
}: EdwardFigureProps) {
  const rootRef = useRef<HTMLSpanElement>(null);

  const resolvedMood: Mood = mood ?? moodFromActivity(activity);
  const activityClass: PaneActivityClass = activity ?? moodToActivity(resolvedMood);
  const isLive = live ?? hasClass(className, "pane-animated");

  const life = useEdwardLife(rootRef, {
    enabled: animated,
    mood: resolvedMood,
    glances: glances && !gaze,
    perkOnReturn: perkOnReturn ?? isLive,
  });
  if (lifeRef) lifeRef.current = life;

  useEffect(() => {
    if (beat) life.fire(beat);
    // beatKey is a deliberate dependency: bump it to replay the same beat.
  }, [beat, beatKey, life]);

  // The live Edward joins after first paint, only where motion is welcome.
  const [alive, setAlive] = useState(false);
  useEffect(() => {
    if (!animated || prefersReducedMotion() || !canRunLive()) return;
    const t = setTimeout(() => setAlive(true), 400); // after first paint, off the critical path
    return () => clearTimeout(t);
  }, [animated]);

  const rootClass = [
    "pane-avatar",
    activityClass,
    isLive ? "is-live" : "",
    animated ? "" : "pane-static",
    facingLeft ? "face-left" : "",
    onClick ? "pane-clickable" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  const style: CSSProperties = {
    width: size,
    height: size,
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    position: "relative",
    cursor: onClick ? "pointer" : undefined,
    ...extraStyle,
  };

  const label = ariaLabel ?? title ?? (onClick ? "Edward" : undefined);
  const a11y = onClick
    ? { role: "button", tabIndex: 0, "aria-label": label }
    : label
      ? { role: "img", "aria-label": label }
      : { "aria-hidden": true as const };

  const picture = pictureBox(variant);

  return (
    <span
      ref={rootRef}
      className={rootClass}
      style={style}
      data-mood={resolvedMood}
      data-variant={variant}
      data-gaze={gaze ?? undefined}
      data-lipsync={lipsync ? "" : undefined}
      data-hands={handsDown ? "down" : undefined}
      data-locomotion={locomotion}
      data-prop={prop && prop !== "none" ? prop : undefined}
      title={title}
      onClick={onClick}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
      {...a11y}
    >
      <span
        className="pane-still"
        style={{ ...picture, "--pose": url(stillFor(resolvedMood, handsDown)), ...BEAT_POSES } as CSSProperties}
      />
      {alive && (
        <Suspense fallback={null}>
          <ClayEdward rootRef={rootRef} box={picture} />
        </Suspense>
      )}
    </span>
  );
}
