// Emoji reactions both ways: Edward's on the owner's messages (his `react`
// tool), the owner's on Edward's answers (a tap; it starts no turn, he sees it
// as context). Pure: ChatContext holds the state.

import type { Message } from "./ChatContext";
import type { MessageReaction, StreamEvent } from "./api";

/** One tap away; the picker's field takes any other. */
export const QUICK_REACTIONS = ["👍", "❤️", "😂", "🎉", "😮", "👎"] as const;

export function hasReaction(m: Pick<Message, "reactions">, by: MessageReaction["by"], emoji: string): boolean {
  return Boolean(m.reactions?.some((r) => r.by === by && r.emoji === emoji));
}

/** Put one on, or take it off. Twice is once; the same list when nothing changes. */
export function setReaction(messages: Message[], serverId: string, reaction: MessageReaction, on: boolean): Message[] {
  const i = messages.findIndex((m) => m.serverId === serverId);
  if (i < 0 || hasReaction(messages[i], reaction.by, reaction.emoji) === on) return messages;
  const m = messages[i];
  const kept = (m.reactions ?? []).filter((r) => r.by !== reaction.by || r.emoji !== reaction.emoji);
  const out = messages.slice();
  out[i] = { ...m, reactions: on ? [...kept, reaction] : kept };
  return out;
}

/** The stream's `reaction` event. */
export function applyReactionEvent(messages: Message[], event: StreamEvent): Message[] {
  if (!event.message_id || !event.emoji) return messages;
  return setReaction(messages, event.message_id, { emoji: event.emoji, by: event.by === "owner" ? "owner" : "edward" }, event.on !== false);
}

// Built from a string: the flag needs a newer compile target as a literal.
const EMOJI = new RegExp(
  "\\p{Regional_Indicator}{2}|[0-9#*]\\uFE0F?\\u20E3|\\p{Extended_Pictographic}(?:\\uFE0F|\\p{Emoji_Modifier})?[\\u{E0020}-\\u{E007F}]*" +
    "(?:\\u200D\\p{Extended_Pictographic}(?:\\uFE0F|\\p{Emoji_Modifier})?)*",
  "u",
);

/** The emoji in what was typed or picked into the field, or null. The server has the last word. */
export function emojiIn(text: string): string | null {
  return text.match(EMOJI)?.[0] ?? null;
}
