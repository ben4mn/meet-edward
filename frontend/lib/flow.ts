// The flow: the owner's chats and Edward's own thinking as one list of records,
// newest first (GET /api/flow, backend/services/flow_service.py). Everything but
// the fetches at the bottom is pure; pinned in __tests__/flow.test.ts.

import { API_URL, authFetch, type Conversation, type ConversationChannel, type ConversationSource } from "./api";

export type FlowKind = "mine" | "own" | "rest" | "errand" | "other";
export type FlowShow = "all" | "mine" | "own" | "errands" | "others" | "solo";
/** What kind of thing a record is (backend: flow_service.TYPES). */
export type FlowType = "chat" | "request" | "thought" | "did" | "people" | "quiet";

/** What several records are about, named by Edward (backend: story_service). */
export interface Story {
  id: string;
  title: string;
  /** A name of lib/storyIcons.ts. */
  icon: string;
  /** 0 to 4: one of the soft colours. */
  hue: number;
  /** Where it stands, in his words. */
  line: string | null;
  at: string;
  /** Every record in it, loaded or not. */
  count: number;
}

export interface FlowItem {
  /** "chat:<id>" | "wake:<id>" | "errand:<id>" | "call:<id>" */
  ref: string;
  kind: FlowKind;
  /** "You and me", "On my own", "Parker and me" … */
  who: string;
  title: string;
  line: string | null;
  at: string;
  conversation_id: string | null;
  source: string | null;
  channel: string | null;
  is_new: boolean;
  /** A message went out to somebody, or a push reached the owner. */
  reached: boolean | null;
  /** The wake running now, or a chat he is answering now. */
  live: boolean;
  /** An entry of the thought journal: never deleted. */
  journal: boolean;
  type?: FlowType;
  /** Null until he has filed it, and for one that stands on its own. */
  story?: Story | null;
  /** He has yet to say what it belongs to. */
  sorting?: boolean;
}

export type FlowBlock =
  | { type: "thought"; heading: string | null; text: string }
  | { type: "said"; me: boolean; who: string; text: string }
  | { type: "did"; text: string; at?: string | null }
  | { type: "goal"; text: string }
  | { type: "decided"; text: string };

export interface FlowRecord extends FlowItem {
  started: string | null;
  blocks: FlowBlock[];
  can_ask: boolean;
  connected: { ref: string; title: string }[];
  meta: {
    model: string | null;
    seconds: number | null;
    cost_usd: number | null;
    tools: { name: string; times: number; failed: number }[];
  };
}

/** Whose records to show. */
export const FLOW_FILTERS: readonly { value: FlowShow; label: string }[] = [
  { value: "all", label: "Everything" },
  { value: "mine", label: "You and me" },
  { value: "solo", label: "On my own" },
];

const TYPE_OF_KIND: Record<FlowKind, FlowType> = { mine: "chat", own: "thought", rest: "quiet", errand: "request", other: "people" };

/** A record from a server that does not say is read from its kind. */
export function typeOf(i: FlowItem): FlowType {
  return i.type ?? TYPE_OF_KIND[i.kind] ?? "thought";
}

/** Where a record opens: a conversation in the chat, the rest on its own page. */
export function flowHref(r: { ref: string }): string {
  if (r.ref.startsWith("chat:")) return `/chat?c=${encodeURIComponent(r.ref.slice(5))}`;
  return `/chat/record?r=${encodeURIComponent(r.ref)}`;
}

/** The part of a conversation that a row's rename and delete need. */
export function asConversation(i: FlowItem): Conversation | null {
  if (!i.ref.startsWith("chat:")) return null;
  return {
    id: i.ref.slice(5),
    title: i.title,
    source: (i.source || "user") as ConversationSource,
    channel: (i.channel || "text") as ConversationChannel,
    notified_user: i.is_new,
    created_at: i.at,
    updated_at: i.at,
    message_count: 0,
    thought: i.journal
      ? { kind: "mind_action", ledger_id: 0, reason: "", acted_at: i.at, outward: false, reached: i.reached }
      : null,
  };
}

/** "I looked 3 times and left it". */
export function quietLabel(n: number): string {
  return n === 1 ? "I looked once and left it" : n === 2 ? "I looked twice and left it" : `I looked ${n} times and left it`;
}

export type TimeEntry =
  | { kind: "item"; key: string; items: [FlowItem] }
  | { kind: "story"; key: string; story: Story; items: FlowItem[] }
  | { kind: "quiet"; key: string; items: FlowItem[] };

/** The one list (2026-12-29): newest first, what is about one thing folded into one
 *  row at its newest record. Quiet looks are only under On my own. Under
 *  Everything a story folds as soon as it has more, loaded or not; a filter
 *  counts only what it shows. A search folds nothing (`flat`). */
export function byTime(items: readonly FlowItem[], show: FlowShow = "all", flat = false): TimeEntry[] {
  const out: TimeEntry[] = [];
  const open = new Map<string, FlowItem[]>();
  for (const item of items) {
    const last = out[out.length - 1];
    if (!flat && item.kind === "rest") {
      if (show === "all") continue;
      // The oldest names it, so an opened one stays open as new ones join.
      if (last?.kind === "quiet") {
        last.items.push(item);
        last.key = `quiet:${item.ref}`;
      } else out.push({ kind: "quiet", key: `quiet:${item.ref}`, items: [item] });
      continue;
    }
    const story = flat ? null : item.story;
    const had = story && open.get(story.id);
    if (had) had.push(item);
    else if (story) {
      const own = [item];
      open.set(story.id, own);
      out.push({ kind: "story", key: `story:${story.id}`, story, items: own });
    } else out.push({ kind: "item", key: item.ref, items: [item] });
  }
  return out.map((e) =>
    e.kind === "story" && e.items.length < 2 && !(show === "all" && e.story.count > 1)
      ? { kind: "item", key: e.items[0].ref, items: [e.items[0]] }
      : e,
  );
}

/** The line under a record's own name. Somebody else's says whose it is, unless its name just did. */
export function underLine(i: FlowItem): string | null {
  if (i.kind !== "other" || !i.who.endsWith(" and me")) return i.line;
  const name = i.who.slice(0, -7);
  if (name === "Someone else" || i.title.includes(name)) return i.line;
  return [name, i.line].filter(Boolean).join(" · ");
}

/** A fresh first page over what is loaded: the new page wins, and the older
 *  pages the owner scrolled to stay. */
export function mergeFresh(fresh: readonly FlowItem[], loaded: readonly FlowItem[]): FlowItem[] {
  if (fresh.length === 0) return [];
  const oldest = fresh[fresh.length - 1].at;
  const have = new Set(fresh.map((i) => i.ref));
  return [...fresh, ...loaded.filter((i) => !(i.live && i.ref.startsWith("wake:")) && i.at <= oldest && !have.has(i.ref))];
}

export function appendPage(loaded: readonly FlowItem[], older: readonly FlowItem[]): FlowItem[] {
  const have = new Set(loaded.map((i) => i.ref));
  return [...loaded, ...older.filter((i) => !have.has(i.ref))];
}

/** "Sonnet 5.6 · 40 s · 3 cents": what the record took, in plain words. */
export function metaLine(m: FlowRecord["meta"]): string {
  const parts: string[] = [];
  const model = /^claude-([a-z]+)-(\d+)(?:-(\d+))?/.exec(m.model || "");
  if (model) {
    parts.push(`${model[1][0].toUpperCase()}${model[1].slice(1)} ${model[2]}${model[3] ? `.${model[3]}` : ""}`);
  } else if (m.model) {
    parts.push(m.model.split("/").pop() as string);
  }
  if (m.seconds) parts.push(m.seconds < 90 ? `${m.seconds} s` : `${Math.round(m.seconds / 60)} min`);
  if (m.cost_usd) {
    const cents = Math.round(m.cost_usd * 100);
    if (cents >= 100) parts.push(`$${m.cost_usd.toFixed(2)}`);
    else if (cents < 1) parts.push("under a cent");
    else parts.push(cents === 1 ? "1 cent" : `${cents} cents`);
  }
  return parts.join(" · ");
}

/** The question worth asking first about this record. */
export function whyQuestion(kind: FlowKind): string {
  return kind === "rest" ? "Why did you leave it?" : "Why did you do that?";
}

export interface FlowPage {
  items: FlowItem[];
  next: string | null;
}

/** Everything but the quiet looks, which would fill a page and show nothing. */
const LOUD: readonly FlowType[] = ["chat", "request", "thought", "did", "people"];

export async function fetchFlow(opts: {
  show: FlowShow;
  q?: string;
  before?: string | null;
}): Promise<FlowPage> {
  const params = new URLSearchParams({ show: opts.show });
  if (opts.q?.trim()) params.set("q", opts.q.trim());
  if (opts.before) params.set("before", opts.before);
  if (opts.show === "all" && !opts.q?.trim()) params.set("types", LOUD.join(","));
  const res = await authFetch(`${API_URL}/api/flow?${params}`);
  if (!res.ok) throw new Error(`flow ${res.status}`);
  const body = await res.json();
  return { items: Array.isArray(body.items) ? body.items : [], next: body.next ?? null };
}

/** null: there is no such story (any more). */
export async function fetchStory(id: string): Promise<(Story & { items: FlowItem[] }) | null> {
  const res = await authFetch(`${API_URL}/api/flow/story/${encodeURIComponent(id)}`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`story ${res.status}`);
  return res.json();
}

function recordUrl(ref: string): string {
  const at = ref.indexOf(":");
  return `${API_URL}/api/flow/${encodeURIComponent(ref.slice(0, at))}/${encodeURIComponent(ref.slice(at + 1))}`;
}

/** null: there is no such record (any more). */
export async function fetchRecord(ref: string): Promise<FlowRecord | null> {
  const res = await authFetch(recordUrl(ref));
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`record ${res.status}`);
  return res.json();
}

/** The conversation to talk to him about a wake in. */
export async function askAbout(ref: string): Promise<string> {
  const res = await authFetch(`${recordUrl(ref)}/ask`, { method: "POST" });
  if (!res.ok) throw new Error(`ask ${res.status}`);
  return (await res.json()).conversation_id;
}
