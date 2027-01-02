"use client";

// Talking to Edward on /screen. The stage stays the stage: no chat
// window, no reply card. Two ways in, both lazy (the route's budget):
//
//   * click him (Stage → onTalk): a live voice call through the one voice
//     client, useVoiceSession over WS /api/voice/ws, in the screen's thread;
//     what he says shows in his lane while his voice plays;
//   * type to him: a quiet "Type to Edward" field at the foot of the stage,
//     always there; any printable key starts it, Enter sends it to POST
//     /api/screen/ask (the owner's own turn, owner_asked) and Edward says the
//     answer on the stage.
//
// Both parts load in their own chunks; the field's stand-in looks the same.

import React from "react";

import { lazyComponent } from "@/lib/lazyComponent";
import type { UseVoiceSessionReturn } from "@/hooks/useVoiceSession";
import type { StageVoiceState } from "./StageVoice";
import type { TypeFieldProps } from "./TypeField";

export type { StageVoiceState };

const StageVoice = lazyComponent(() => import("./StageVoice").then((m) => m.StageVoice));

function FieldStandIn(_: TypeFieldProps) {
  return (
    <div className="st-type" aria-hidden>
      <div className="st-type-box st-type-standin">Type to Edward</div>
    </div>
  );
}
const TypeField = lazyComponent(() => import("./TypeField").then((m) => m.TypeField), FieldStandIn);

interface Props {
  /** A call is on (a click on Edward started it). */
  talking: boolean;
  onTalkChange: (talking: boolean) => void;
  /** The call's state for the stage: his mood, his line. Null when it ends. */
  onVoice?: (state: StageVoiceState | null) => void;
  /** The field is in use (focused, words in it, or a turn just sent): the stage keeps his lane clear of it. */
  onTyping?: (typing: boolean) => void;
  /** Tests only: a stand-in for useVoiceSession. */
  useSession?: (surface: "app") => UseVoiceSessionReturn;
}

export function ScreenTalk({ talking, onTalkChange, onVoice, onTyping, useSession }: Props) {
  return (
    <>
      <TypeField onTyping={onTyping} hidden={talking} />
      {talking && <StageVoice onEnd={() => onTalkChange(false)} onState={onVoice} useSession={useSession} />}
    </>
  );
}

/** Start fetching both chunks once the stage is up, so the first click or key finds them here. */
export function preloadScreenTalk(): void {
  void TypeField.preload().catch(() => {});
  void StageVoice.preload().catch(() => {});
}
