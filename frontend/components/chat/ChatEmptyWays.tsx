"use client";

// The ways in from Today and "Resume" on an empty chat (each fills the
// composer through ?prompt=, never sends). Its own chunk, loaded lazily
// (/chat's first-load budget): it waits on Today's feed anyway.

import React, { useMemo } from "react";
import Link from "next/link";
import { ArrowRight, Bell, Calendar, CornerDownRight, MessageSquareText, PawPrint, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import type { TodayFeed } from "@/components/today/todayModel";
import { chatSuggestions, resumeTarget, type ChatSuggestion } from "@/lib/chatSuggestions";
import { useChatFeed } from "@/lib/chatEmptyFeed";

const NEED_ICONS: Record<string, LucideIcon> = {
  dose: PawPrint,
  calendar: Calendar,
  heartbeat: MessageSquareText,
  note: Bell,
  approval: Bell,
};

function iconFor(s: ChatSuggestion): LucideIcon {
  return NEED_ICONS[s.needKind ?? ""] ?? ArrowRight;
}

function SuggestionChip({ s }: { s: ChatSuggestion }) {
  const Icon = iconFor(s);
  return (
    <Link
      href={`/chat?prompt=${encodeURIComponent(s.prompt)}`}
      replace
      scroll={false}
      className={cn(
        "inline-flex h-11 max-w-full items-center gap-2 rounded-full border border-border bg-surface px-4 text-footnote text-text-secondary shadow-e1 md:h-9",
        "transition-[transform,background-color,color] duration-press active:scale-[.97] hover:bg-surface-3 hover:text-text-primary",
        "focus:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60 focus-visible:ring-offset-2 focus-visible:ring-offset-primary-bg",
      )}
    >
      <Icon className="h-3.5 w-3.5 flex-none text-text-muted" aria-hidden />
      <span className="truncate">{s.label}</span>
    </Link>
  );
}

/** The ways in and "Resume", for under the composer on an empty chat. */
export function ChatEmptyWays({ feed: given, bare = false }: { feed?: TodayFeed | null; bare?: boolean }) {
  const shared = useChatFeed();
  const feed = given ?? shared;
  const suggestions = useMemo(() => chatSuggestions(feed), [feed]);
  const resume = useMemo(() => resumeTarget(feed), [feed]);
  if (!suggestions.length && !resume) return null;
  if (bare) return <Ways suggestions={suggestions} resume={resume} />;
  return (
    <div className="mx-auto flex w-full max-w-xl flex-col items-center px-6 pb-6 text-center" data-empty-ways="">
      <Ways suggestions={suggestions} resume={resume} />
    </div>
  );
}

function Ways({ suggestions, resume }: { suggestions: ChatSuggestion[]; resume: ReturnType<typeof resumeTarget> }) {
  return (
    <>
      {suggestions.length > 0 ? (
        <nav aria-label="Ways to start" className="mt-4 flex w-full flex-wrap justify-center gap-2 motion-safe:animate-fade-rise">
          {suggestions.map((s) => (
            <SuggestionChip key={s.id} s={s} />
          ))}
        </nav>
      ) : null}

      {resume ? (
        <Link
          href={resume.href}
          className="relative mt-5 inline-flex max-w-full items-center gap-1.5 rounded-xs text-footnote text-text-muted transition-colors duration-fast after:absolute after:-inset-3 after:content-[''] hover:text-text-primary focus:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60 motion-safe:animate-fade-in"
        >
          <CornerDownRight className="h-3.5 w-3.5 flex-none" aria-hidden />
          <span className="truncate">Resume: {resume.title}</span>
        </Link>
      ) : null}
    </>
  );
}

