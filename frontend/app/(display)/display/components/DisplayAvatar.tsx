"use client";

// Large-format Edward for /screen and the hub, through the one
// EdwardAvatar wrapper. The screen passes his real `mood` (lib/screenPresence.ts, from
// the display signals and /api/mind/now) and his status as `ariaLabel`;
// the legacy `state` is still read when no mood is given (its looking-*
// values become a gaze).

import React, { type MutableRefObject } from "react";

import { EdwardAvatar } from "@/components/EdwardAvatar";
import { stateToGaze, stateToMood } from "@/components/pane/paneActivity";
import type { Beat, Gaze, Mood } from "@/lib/edwardMood";
import type { PaneVariant } from "@/lib/edwardBox";
import type { Locomotion } from "@/lib/edwardBody";
import type { EdwardLife } from "@/lib/useEdwardLife";
import type { EdwardState } from "../lib/types";

interface Props {
  size?: number;
  /** Legacy: the old display state. Ignored for the mood when `mood` is set. */
  state?: EdwardState;
  /** What he is doing, from real signals. Wins over `state`. */
  mood?: Mood;
  /** Where he looks, held. Prefer a one-off glance through `lifeRef`. */
  gaze?: Gaze | null;
  accent?: string;
  className?: string;
  onClick?: () => void;
  /** His status, for screen readers and the tooltip. */
  ariaLabel?: string;
  /** A one-shot reaction (e.g. a nod when poked). */
  beat?: Beat | null;
  /** Change to replay the same beat. */
  beatKey?: string | number;
  /** He is the one Edward on /screen, so he breathes. Default true. */
  live?: boolean;
  /** Receives the life handle (glance / fire / blink). */
  lifeRef?: MutableRefObject<EdwardLife | null>;
  /** "full" (default) or "bust" (head and shoulders). The stage always draws him whole. */
  variant?: PaneVariant;
  /** His hands in Chrome are down: the trust light goes amber. */
  handsDown?: boolean;
  /** How he moves (a walk across the stage). */
  locomotion?: Locomotion;
}

export function DisplayAvatar({
  size = 340,
  state = "idle",
  mood,
  gaze,
  accent,
  className,
  onClick,
  ariaLabel,
  beat,
  beatKey,
  live = true,
  lifeRef,
  variant,
  handsDown,
  locomotion,
}: Props) {
  const resolvedMood = mood ?? stateToMood(state);
  void accent; // his light is always Edward's emerald
  return (
    <EdwardAvatar
      size={size}
      mood={resolvedMood}
      gaze={gaze !== undefined ? gaze : mood ? null : stateToGaze(state)}
      beat={beat}
      beatKey={beatKey}
      live={live}
      animated
      className={className}
      onClick={onClick}
      aria-label={ariaLabel}
      lifeRef={lifeRef}
      variant={variant ?? "full"}
      handsDown={handsDown}
      locomotion={locomotion}
    />
  );
}
