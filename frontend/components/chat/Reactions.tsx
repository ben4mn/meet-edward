"use client";

// Reactions on a message: the chips under it, and the smiley that adds one.
// Emerald is Edward's, so his chip wears it and the owner's is neutral. A chip
// of the owner's own is a button: a tap takes it off.

import React, { useEffect, useRef, useState } from "react";
import { SmilePlus } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Message } from "@/lib/ChatContext";
import type { MessageReaction } from "@/lib/api";
import { emojiIn, hasReaction, QUICK_REACTIONS } from "@/lib/reactions";

const CHIP = "inline-flex h-7 min-w-[34px] items-center justify-center rounded-full border px-2 text-[15px] leading-none motion-safe:animate-scale-in";
const RING = "focus:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60";

export function ReactionChips({
  reactions,
  onTakeOff,
  className,
}: {
  reactions?: MessageReaction[];
  onTakeOff?: (emoji: string) => void;
  className?: string;
}) {
  if (!reactions?.length) return null;
  return (
    <div className={cn("flex flex-wrap gap-1.5", className)} data-testid="reactions">
      {reactions.map((r) =>
        r.by === "owner" && onTakeOff ? (
          <button
            key={`owner-${r.emoji}`}
            type="button"
            onClick={() => onTakeOff(r.emoji)}
            aria-label={`Take off your ${r.emoji}`}
            title="Take it off"
            className={cn(CHIP, RING, "relative border-border bg-surface-3 transition-transform duration-press after:absolute after:-inset-2 after:content-[''] active:scale-[.94]")}
          >
            {r.emoji}
          </button>
        ) : (
          <span
            key={`${r.by}-${r.emoji}`}
            role="img"
            aria-label={r.by === "edward" ? `Edward reacted ${r.emoji}` : `You reacted ${r.emoji}`}
            title={r.by === "edward" ? "Edward" : "You"}
            className={cn(CHIP, r.by === "edward" ? "border-terminal/40 bg-primary-bg [background-image:linear-gradient(rgb(var(--terminal-rgb)/0.14),rgb(var(--terminal-rgb)/0.14))]" : "border-border bg-surface-3")}
          >
            {r.emoji}
          </span>
        ),
      )}
    </div>
  );
}

/** The smiley in an answer's action row, and what it opens. */
export function ReactionPicker({ message, onReact }: { message: Message; onReact: (emoji: string) => void }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const pick = (emoji: string) => {
    setOpen(false);
    button.current?.focus({ preventScroll: true });
    onReact(emoji);
  };

  return (
    <div
      ref={root}
      className="relative"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !open) return;
        e.stopPropagation();
        setOpen(false);
        button.current?.focus({ preventScroll: true });
      }}
    >
      <button
        ref={button}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label="React"
        aria-haspopup="true"
        aria-expanded={open}
        title="React"
        className={cn(
          "relative flex h-8 w-8 items-center justify-center rounded-sm transition-[color,background-color,transform] duration-press",
          "after:absolute after:-inset-1.5 after:content-[''] active:scale-[.97] hover:bg-surface-3 hover:text-text-primary",
          RING,
          open ? "bg-surface-3 text-text-primary" : "text-text-muted",
        )}
      >
        <SmilePlus className="h-4 w-4" />
      </button>
      {open ? (
        <div
          role="group"
          aria-label="Reactions"
          className="absolute bottom-full left-0 z-20 mb-1.5 flex items-center rounded-full border border-border bg-surface-elevated p-1 shadow-e2 motion-safe:animate-scale-in"
        >
          {QUICK_REACTIONS.map((emoji) => {
            const on = hasReaction(message, "owner", emoji);
            return (
              <button
                key={emoji}
                type="button"
                onClick={() => pick(emoji)}
                aria-label={on ? `Take off ${emoji}` : `React ${emoji}`}
                aria-pressed={on}
                className={cn(
                  "flex h-11 w-10 items-center justify-center rounded-full text-[22px] leading-none transition-transform duration-press hover:bg-surface-3 active:scale-[.9] motion-safe:hover:scale-110",
                  RING,
                  on && "bg-surface-3",
                )}
              >
                {emoji}
              </button>
            );
          })}
          <input
            type="text"
            value=""
            onChange={(e) => {
              const emoji = emojiIn(e.target.value);
              if (emoji) pick(emoji);
            }}
            placeholder="+"
            aria-label="Any other emoji"
            title="Any other emoji"
            autoComplete="off"
            className={cn("h-11 w-10 rounded-full bg-transparent text-center text-title2 text-text-primary placeholder:text-text-muted hover:bg-surface-3", RING)}
          />
        </div>
      ) : null}
    </div>
  );
}
