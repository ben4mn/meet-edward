"use client";

// An interface Edward wrote in his answer (lib/answerUi.ts), drawn as he
// writes it: each piece of the ```ui block goes to a sandboxed frame
// (public/edward-ui.html, no allow-same-origin: an origin of its own, no
// session, no network), which keeps what is already on screen and adds the
// rest. Its scripts run once the block has closed.
//
// The frame may ask for two things, and only in the moment after the owner tapped
// (a tap inside a frame activates the page around it): to say something as
// him — his own bubble in the chat, like a typed message — and to open a
// link. When a script of his fails, a quiet line says so and offers to tell him.

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { MIN_HEIGHT, UI_PAGE, readUiMessage } from "@/lib/answerUi";
import { classifyLink } from "@/lib/answerText";

/** Says something as the owner in the chat the answer is in; null outside a chat. */
export const AnswerUiSend = createContext<((text: string) => void) | null>(null);

// A finished block's height, so a thread opened again doesn't jump.
const heights = new Map<string, number>();
function rememberHeight(html: string, h: number) {
  heights.delete(html);
  heights.set(html, h);
  if (heights.size > 50) heights.delete(heights.keys().next().value as string);
}

function isDark(): boolean {
  return document.documentElement.classList.contains("dark");
}

function justTapped(): boolean {
  const activation = (navigator as Navigator & { userActivation?: { isActive: boolean } }).userActivation;
  return activation ? activation.isActive : true;
}

export function AnswerUi({ html, closed }: { html: string; closed: boolean }) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [height, setHeight] = useState(() => heights.get(html) ?? MIN_HEIGHT);
  const [error, setError] = useState<string | null>(null);
  const send = useContext(AnswerUiSend);
  const router = useRouter();

  const ready = useRef(false);
  const loads = useRef(0);
  const latest = useRef({ html, closed, send });
  latest.current = { html, closed, send };

  const post = useCallback((message: object) => {
    // "*": the frame's origin is opaque, so there is no other name for it.
    if (ready.current) frameRef.current?.contentWindow?.postMessage(message, "*");
  }, []);

  // The theme is in the address, so the frame's first paint is already right.
  useEffect(() => setSrc(`${UI_PAGE}#${isDark() ? "dark" : "light"}`), []);

  useEffect(() => post({ type: "ui", html, done: closed }), [html, closed, post]);

  useEffect(() => {
    const observer = new MutationObserver(() => post({ type: "theme", dark: isDark() }));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, [post]);

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const frame = frameRef.current;
      // A second load is a page the frame went to by itself: not ours to hear.
      if (!frame || e.source !== frame.contentWindow || loads.current > 1) return;
      const m = readUiMessage(e.data);
      if (!m) return;
      const now = latest.current;
      switch (m.type) {
        case "ready":
          ready.current = true;
          post({ type: "theme", dark: isDark() });
          post({ type: "ui", html: now.html, done: now.closed });
          return;
        case "height":
          setHeight(m.h);
          if (now.closed) rememberHeight(now.html, m.h);
          return;
        case "send":
          if (justTapped()) now.send?.(m.text);
          return;
        case "open": {
          if (!justTapped()) return;
          const link = classifyLink(m.url, window.location.origin);
          if (link.kind === "internal") router.push(link.href);
          else if (link.kind !== "none") window.open(link.href, "_blank", "noopener,noreferrer");
          return;
        }
        case "error":
          setError((was) => was ?? m.message);
          return;
        case "scroll":
          // The transcript's own listeners (ChatWindow) hear the owner's hands.
          frame.dispatchEvent(new Event("wheel", { bubbles: true }));
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [post, router]);

  return (
    <div className="my-4" data-testid="answer-ui">
      {src ? (
        <iframe
          ref={frameRef}
          src={src}
          title="An interface Edward made"
          sandbox="allow-scripts allow-forms"
          referrerPolicy="no-referrer"
          onLoad={() => {
            loads.current += 1;
          }}
          style={{ height }}
          className="block w-full border-0 bg-transparent"
        />
      ) : (
        <div style={{ height }} />
      )}
      {error ? (
        <p className="mt-2 text-footnote text-text-muted" role="status">
          Something in this didn&rsquo;t work.{" "}
          {send ? (
            <button
              type="button"
              onClick={() => send(`Part of the interface you just made didn't work: ${error}`)}
              className="relative font-medium text-text-secondary underline underline-offset-[3px] after:absolute after:-inset-3 after:content-[''] hover:text-text-primary"
            >
              Ask me to fix it
            </button>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}
