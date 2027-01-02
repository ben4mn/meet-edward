"use client";

// The icon at the head of a row: what a story is about (`StoryTile`, in its soft
// colour), or what kind of thing a record in no story is (`PlainTile`, grey).

import React from "react";
import { ListChecks, Lightbulb, MessageCircle, Mic, Moon, Phone, Users, Zap, type LucideIcon } from "lucide-react";

import { cn } from "@/components/ui/cn";
import type { FlowType, Story } from "@/lib/flow";
import { storyIcon } from "@/lib/storyIcons";

const ICON: Record<FlowType, LucideIcon> = { chat: MessageCircle, request: ListChecks, thought: Lightbulb, did: Zap, people: Users, quiet: Moon };

/** What a story is about. */
export function StoryTile({ story, size = 40 }: { story: Pick<Story, "icon" | "hue">; size?: number }) {
  const Icon = storyIcon(story.icon);
  return (
    <span aria-hidden data-story-icon={story.icon} className={cn("story-hue flex flex-none items-center justify-center", `story-hue-${story.hue % 5}`)}
      style={{ width: size, height: size, borderRadius: Math.round(size * 0.3) }}>
      <Icon style={{ width: size / 2, height: size / 2 }} />
    </span>
  );
}

/** Something in no story: what kind of thing it is, in the tile's place. */
export function PlainTile({ type, channel, size = 40 }: { type: FlowType; channel?: string | null; size?: number }) {
  const Icon = channel === "phone" ? Phone : channel === "voice" && type === "chat" ? Mic : ICON[type];
  return (
    <span aria-hidden data-mark={type} className="flex flex-none items-center justify-center bg-surface-3 text-text-secondary" style={{ width: size, height: size, borderRadius: Math.round(size * 0.3) }}>
      <Icon style={{ width: size / 2, height: size / 2 }} />
    </span>
  );
}
