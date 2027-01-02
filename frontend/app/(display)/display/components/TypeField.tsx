"use client";

// Type to Edward on /screen (lazy, see ScreenTalk). One quiet line at
// the foot of the stage, always there: any printable key starts it, Enter
// sends the words to POST /api/screen/ask — the owner's own turn, in a chat of its
// own (lib/screenThread.ts) — and Edward says the answer on the stage
// (say_on_screen; his thinking shows in his lane meanwhile). Esc lets go. No
// reply card: the answer is his to say, and the exchange is in Chat.
//
// The words leave the box the moment the owner sends them and stand above it
// with where they are, so a slow server never looks like a lost ask; words that
// did not arrive go back in the box. While a follow-up would join that chat, the
// line says which one, and "New chat" lets it go.

import React, { useCallback, useEffect, useRef, useState } from "react";

import { useBuildReloadHold } from "@/lib/buildReload";
import { keepScreenThread, leaveScreenThread, screenSitting, startsTyping, type Sitting } from "../lib/screenThread";

export interface TypeFieldProps {
  onTyping?: (typing: boolean) => void;
  /** A voice call is on: the field steps aside. */
  hidden?: boolean;
}

/** After a send the field says so for this long (his thinking takes over in the lane). */
const SENT_MS = 6_000;

/** How often the field looks whether the sitting is over. */
const SITTING_CHECK_MS = 30_000;

type Sent = { kind: "sent"; joined: boolean } | { kind: "failed"; message: string } | null;

/** One id per ask, so sending again what may have arrived starts nothing twice. */
const askId = () => `screen-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

export function TypeField({ onTyping, hidden = false }: TypeFieldProps) {
  const [text, setText] = useState("");
  const [focused, setFocused] = useState(false);
  const [sending, setSending] = useState(false);
  /** The words on their way, or just arrived. */
  const [words, setWords] = useState("");
  const [sitting, setSitting] = useState<Sitting | null>(null);
  const lastAsk = useRef<{ words: string; id: string } | null>(null);
  const [sent, setSent] = useState<Sent>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const typing = focused || text.length > 0 || sending || sent?.kind === "sent";
  const typingRef = useRef(onTyping);
  typingRef.current = onTyping;
  useEffect(() => {
    typingRef.current?.(typing);
  }, [typing]);

  // A new build waits while words are in the box (lib/buildReload.ts).
  useBuildReloadHold(text.length > 0 || sending);

  useEffect(() => {
    if (sent?.kind !== "sent") return;
    const id = window.setTimeout(() => setSent(null), SENT_MS);
    return () => window.clearTimeout(id);
  }, [sent]);

  // The chat a follow-up would join: read again after a call and as time passes.
  useEffect(() => {
    if (hidden) return;
    const look = () => setSitting(screenSitting());
    look();
    const id = window.setInterval(look, SITTING_CHECK_MS);
    return () => window.clearInterval(id);
  }, [hidden]);

  // Any printable key anywhere on the stage starts typing to him.
  useEffect(() => {
    if (hidden) return;
    const onKey = (e: KeyboardEvent) => {
      if (!startsTyping(e)) return;
      const input = inputRef.current;
      if (!input) return;
      e.preventDefault();
      setText((t) => t + e.key);
      setSent(null);
      input.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hidden]);

  // Blur, and say so: a blur in a tab without window focus fires no event.
  const letGo = () => {
    inputRef.current?.blur();
    setFocused(false);
  };

  const send = useCallback(async () => {
    const asked = text.trim();
    if (!asked || sending) return;
    const joins = screenSitting();
    const id = lastAsk.current?.words === asked ? lastAsk.current.id : askId();
    lastAsk.current = { words: asked, id };
    setSending(true);
    setSent(null);
    setWords(asked);
    setText("");
    try {
      const res = await fetch("/api/screen/ask", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: asked, conversation_id: joins?.id ?? null, client_message_id: id }),
      });
      if (!res.ok) throw new Error(res.status === 401 ? "I need you to sign in again." : "That didn't reach me. Try again?");
      const body = (await res.json().catch(() => null)) as { conversation_id?: string } | null;
      lastAsk.current = null;
      keepScreenThread(body?.conversation_id, asked);
      setSitting(screenSitting());
      setSent({ kind: "sent", joined: joins !== null && joins.id === body?.conversation_id });
      letGo();
    } catch (err) {
      // Back in the box, unless he is already typing something else.
      setText((now) => now || asked);
      setWords("");
      setSent({ kind: "failed", message: err instanceof Error && err.message.startsWith("I") ? err.message : "That didn't reach me. Try again?" });
    } finally {
      setSending(false);
    }
  }, [text, sending]);

  const newChat = () => {
    leaveScreenThread();
    setSitting(null);
    setSent(null);
    inputRef.current?.focus();
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      void send();
    } else if (e.key === "Escape") {
      e.preventDefault();
      setText("");
      setSent(null);
      letGo();
    }
  };

  const failed = sent?.kind === "failed" ? sent.message : null;
  const status = sending
    ? "Sending…"
    : sent?.kind === "sent"
      ? sent.joined ? "Got it. Same chat." : "Got it. It's a new chat in the app."
      : null;
  const invite = sitting ? "Follow up" : "Type to Edward";

  return (
    <div className="st-type" data-hidden={hidden ? "true" : undefined} data-active={typing ? "true" : undefined}>
      {status ? (
        <div className="st-type-note" role="status">
          <span className="st-type-words">{words}</span>
          <span className="st-type-status">{status}</span>
        </div>
      ) : failed ? (
        <div className="st-type-note" role="status" data-tone="warn">
          {failed}
        </div>
      ) : sitting ? (
        <div className="st-type-note">
          <span className="st-type-words">{sitting.about ?? "The chat we just had"}</span>
          <button type="button" className="st-type-new" onClick={newChat}>
            New chat
          </button>
        </div>
      ) : null}
      <input
        ref={inputRef}
        className="st-type-box"
        type="text"
        aria-label="Type to Edward"
        placeholder={invite}
        value={text}
        maxLength={4000}
        autoComplete="off"
        spellCheck={false}
        onChange={(e) => {
          setText(e.target.value);
          if (sent) setSent(null);
        }}
        onKeyDown={onKeyDown}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
      />
    </div>
  );
}
