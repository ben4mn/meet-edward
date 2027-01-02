"use client";

// A voice call on /screen (lazy, see ScreenTalk): the owner clicked Edward.
// The one voice client, useVoiceSession, over WS /api/voice/ws — the same
// path /chat?voice=1 and the hub take, not a fork — in the screen's thread.
// While it is on, a quiet line at the foot of the stage says what is
// happening (or the owner's words as he says them) and offers "Stop talking";
// what Edward says goes up in his lane as a line (not said aloud again:
// his voice is already playing).

import React, { useEffect, useRef } from "react";

import { useVoiceSession, type UseVoiceSessionReturn } from "@/hooks/useVoiceSession";
import type { VoicePhase } from "@/lib/voice/voiceMachine";
import type { SpokenLine } from "../lib/stageModel";
import { keepScreenThread, screenThread } from "../lib/screenThread";

export interface StageVoiceState {
  phase: VoicePhase;
  /** The owner's words while he speaks. */
  caption: string;
  /** What Edward is saying this turn, for the lane. */
  line: SpokenLine | null;
}

interface Props {
  onEnd: () => void;
  onState?: (state: StageVoiceState | null) => void;
  useSession?: (surface: "app") => UseVoiceSessionReturn;
}

const PHASE_WORDS: Record<VoicePhase, string> = {
  idle: "",
  connecting: "One moment…",
  listening: "I'm listening",
  thinking: "Thinking…",
  speaking: "",
  error: "",
};

export function StageVoice({ onEnd, onState, useSession }: Props) {
  const useSessionHook = useSession ?? useVoiceSession;
  const { state, connect, disconnect } = useSessionHook("app");

  // Connect once, in the screen's thread; hang up when the call goes.
  const connectRef = useRef(connect);
  const disconnectRef = useRef(disconnect);
  connectRef.current = connect;
  disconnectRef.current = disconnect;
  useEffect(() => {
    connectRef.current(screenThread() ?? undefined, "auto");
    return () => disconnectRef.current();
  }, []);

  // The call's thread is the screen's thread from now on, fresh with each
  // exchange, so words typed after a long call still follow it.
  const exchanges = state.exchanges?.length ?? 0;
  useEffect(() => {
    keepScreenThread(state.conversationId);
  }, [state.conversationId, exchanges]);

  // A call that started and then dropped to idle has ended.
  const started = useRef(false);
  const endRef = useRef(onEnd);
  endRef.current = onEnd;
  useEffect(() => {
    if (state.phase !== "idle") started.current = true;
    else if (started.current) endRef.current();
  }, [state.phase]);

  // His words this turn, as one line stamped when he began it.
  const said = (state.subtitles ?? []).join(" ").replace(/\s+/g, " ").trim();
  const turnAt = useRef<{ key: string; at: string } | null>(null);
  const turnKey = String(state.exchanges?.length ?? 0);
  if (said && turnAt.current?.key !== turnKey) turnAt.current = { key: turnKey, at: new Date().toISOString() };
  const line: SpokenLine | null = said && turnAt.current ? { id: `voice-${turnKey}`, text: said, at: turnAt.current.at, aloud: false } : null;

  const stateRef = useRef(onState);
  stateRef.current = onState;
  const lineKey = line ? `${line.id}|${line.text}` : "";
  useEffect(() => {
    stateRef.current?.({ phase: state.phase, caption: state.liveCaption ?? "", line });
  }, [state.phase, state.liveCaption, lineKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => stateRef.current?.(null), []);

  const words =
    state.phase === "error"
      ? state.errorMessage || "I can't hear you right now."
      : state.phase === "listening" && state.liveCaption
        ? state.liveCaption
        : PHASE_WORDS[state.phase];

  return (
    <div className="st-call" data-phase={state.phase} role="status" aria-live="polite">
      <span className="st-call-dot" aria-hidden />
      {words && <span className="st-call-words" data-owner={state.liveCaption && state.phase === "listening" ? "true" : undefined}>{words}</span>}
      <button type="button" className="st-call-end" onClick={onEnd}>
        Stop talking
      </button>
    </div>
  );
}
