"use client";

// The slim bar above the transcript (2026-09-26 chat chrome): the title —
// provisional from the owner's first line until the conversation has a row, so
// nothing jumps when the real one lands — where it came from (a neutral
// dot and a word; emerald only for what Edward started) and how long ago.
// Desktop only (#1): on the phone and the Duo the title rides in the
// presence bar's first line instead (lib/chatTitle.ts), so the transcript
// gets the 44 px back; the thought-entry bar still shows everywhere.
//
// A thought entry (a wake that acted) adds the "I acted · …" bar under it.

import React from "react";

import type { Conversation } from "@/lib/api";
import { useChat } from "@/lib/ChatContext";
import { isMindAction, withThought } from "@/lib/thoughtEntry";
import { headerSource, headerTitle, type HeaderSource } from "@/lib/conversationHeader";
import { usePublishChatTitle } from "@/lib/chatTitle";
import { READING_COLUMN } from "@/lib/chatColumn";
import { formatRelative } from "@/lib/time";
import { cn } from "@/lib/utils";
import { ThoughtEntryHeader } from "./ThoughtEntryHeader";

/** The desktop title row: the title, where it came from, how long ago. */
export function TitleRow({
  title,
  source,
  when,
}: {
  title: string;
  source: HeaderSource | null;
  when: string | null;
}) {
  return (
    <div className="relative hidden h-12 items-center border-b border-border/70 bg-primary-bg/95 backdrop-blur md:flex">
      <div data-reading-column="" className={cn(READING_COLUMN, "flex items-center gap-2")}>
        <h1 className="min-w-0 flex-1 truncate text-[15px] font-semibold leading-5 text-text-primary" title={title}>
          {title}
        </h1>
        {source || when ? (
          <p className="flex flex-none items-center gap-1.5 text-caption font-normal text-text-muted">
            {source ? (
              <>
                <span aria-hidden className={cn("h-1.5 w-1.5 rounded-full", source.edward ? "bg-terminal/80" : "bg-text-muted")} />
                <span className={cn(source.edward && "text-terminal-strong")}>{source.label}</span>
              </>
            ) : null}
            {source && when ? <span aria-hidden>·</span> : null}
            {when ? <span className="tabular-nums">{when}</span> : null}
          </p>
        ) : null}
      </div>
    </div>
  );
}

export function ConversationHeader({ conversation }: { conversation: Conversation | null }) {
  const { activeConversation, conversationId, messages } = useChat();
  const conv = withThought(conversation, activeConversation, conversationId);
  const hasTurns = messages.length > 0;
  const titled = hasTurns || Boolean(conv);
  const title = titled ? headerTitle(conv, messages) : null;
  const source = titled ? headerSource(conv) : null;
  usePublishChatTitle(title ? { title, source } : null);

  // An empty new chat: nothing to title.
  if (!titled || title == null) return null;

  const stamp = conv ? conv.last_activity_at || conv.updated_at : null;
  const when = stamp ? formatRelative(stamp) : null;

  return (
    <div className="flex-none">
      <TitleRow title={title} source={source} when={when} />
      {isMindAction(conv) && conv?.thought ? <ThoughtEntryHeader thought={conv.thought} /> : null}
    </div>
  );
}
