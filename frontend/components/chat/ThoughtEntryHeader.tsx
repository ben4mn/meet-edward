"use client";

// The bar above a thought entry — a conversation one wake of Edward's mind left
// because it took an action. It makes the action obvious ("I acted · reading
// your messages · 2h ago" since "reached out" when a message went out or a push
// reached the owner — thought.reached, not every outward act). Nothing here asks
// the owner to grade it (the "Right call?" tap went 2026-12-21: he learns from
// what the owner does with his work); the reply box below stays, so the owner
// can ask "why?". Wording: lib/thoughtEntry.ts.

import React from "react";
import { Zap } from "lucide-react";
import { describeThought, type ThoughtMeta } from "@/lib/thoughtEntry";
import { Pill } from "@/components/ui";
import { reachedOut } from "./sidebarGroups";

export function ThoughtEntryHeader({ thought }: { thought: ThoughtMeta }) {
  return (
    <div className="border-b border-border bg-terminal-soft px-4 py-2.5 md:px-6">
      <div className="mx-auto flex w-full max-w-3xl min-w-0 items-center gap-2">
        <Zap className="h-4 w-4 flex-none text-terminal-strong" aria-hidden />
        <span className="min-w-0 text-footnote font-medium text-text-primary">{describeThought(thought)}</span>
        {reachedOut(thought) ? <Pill tone="edward">reached out</Pill> : null}
      </div>
    </div>
  );
}
