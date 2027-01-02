"use client";

// The flow: the owner's chats and Edward's own thinking in one list, newest
// first, every record the same shape (lib/flow.ts). The desktop sidebar and the
// phone's drawer share it. Until then "Yours" and "Edward's" were two lists, and
// a wake that only looked was a log line under Settings.
//
// Rows are links, so they are keyboard-reachable and cmd-click opens a tab.
// Deleting is never one always-visible trash can: a "⋯" menu on hover
// (desktop) and a swipe left (touch), both optimistic with a six-second Undo
// (lib/pendingDeletes.ts). Both offer Rename too — the swipe shows it beside
// Delete (2026-09-27: rename used to be desktop-only). Only conversations
// have them, and never Edward's journal entries (sidebarGroups.canDelete).
//
// The drawer opens from the shell (its isOpen prop) or from anywhere via
// openChatHistory() — the window event "edward:open-history".

import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { AnimatePresence, LazyMotion, animate, m, useMotionValue, useTransform } from "framer-motion";
import { MOTION_FEATURES } from "@/components/ui/motionFeatures";
import type { PanInfo } from "framer-motion";
import { ChevronDown, MessageCircle, Moon, MoreHorizontal, Pencil, Search, SquarePen, Trash2, X } from "lucide-react";

import { cn } from "@/lib/utils";
import { useChatList } from "@/lib/ChatContext";
import type { Conversation } from "@/lib/api";
import { EdwardAvatar } from "@/components/EdwardAvatar";
import { PlainTile, StoryTile } from "@/components/chat/FlowMarks";
import {
  FLOW_FILTERS,
  asConversation,
  flowHref,
  byTime,
  fetchStory,
  quietLabel,
  typeOf,
  underLine,
  type FlowItem,
  type FlowShow,
  type FlowType,
  type Story,
  type TimeEntry,
} from "@/lib/flow";
import { useFlow } from "@/lib/useFlow";
import { pendingDeletes, UNDO_WINDOW_MS } from "@/lib/pendingDeletes";
import { forgetDraftFiles } from "@/lib/draftFiles";
import { renameConversation } from "@/lib/conversationActions";
import { useUserTimezone } from "@/lib/useTimezone";
import { formatClock, formatDayHeader } from "@/lib/time";
import { useEdwardPresence } from "@/lib/presenceHooks";
import { useMarkThoughtsSeen } from "@/lib/thoughtsSeen";
import { isNavActive } from "@/components/layout/navItems";
import { Button, Skeleton, trapTab, useToast } from "@/components/ui";
import {
  DURATION,
  EASE_IN,
  EXIT_FACTOR,
  REDUCED_FADE,
  SPRING_SHEET,
  useIsClient,
  useMediaQuery,
  usePrefersReducedMotion,
} from "@/components/ui/motion";
import { canDelete, drawerDragCloses, matchParts, rowTime, swipeSettle } from "./sidebarGroups";

export const OPEN_HISTORY_EVENT = "edward:open-history";

/** Open the phone's conversation drawer from anywhere (the shell's presence bar). */
export function openChatHistory(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new window.Event(OPEN_HISTORY_EVENT));
}

// ---- deletes and renames --------------------------------------------------

function useHiddenIds(): ReadonlySet<string> {
  return useSyncExternalStore(pendingDeletes.subscribe, pendingDeletes.pending, pendingDeletes.pending);
}

/** Delete with a six-second Undo. Leaving the conversation on screen goes to a new chat. */
function useDeleteWithUndo(onGone: (id: string, gone: boolean) => void) {
  const { conversationId, deleteConversation } = useChatList();
  const router = useRouter();
  const { toast } = useToast();
  return useCallback(
    (c: Conversation) => {
      if (!canDelete(c)) return;
      const wasOpen = c.id === conversationId;
      // A refused DELETE rejects (ChatContext puts the row back): say so.
      // A committed one takes the thread's kept attachments with it; a
      // refused one leaves them, since the thread is back (lib/draftFiles).
      // The store stops hiding the id as the commit starts: from there the
      // list itself leaves it out, so it never flashes back mid-request.
      const commit = () => {
        onGone(c.id, true);
        return deleteConversation(c.id).then(() => forgetDraftFiles(c.id));
      };
      pendingDeletes.schedule(c.id, commit, {
        onError: () => {
          onGone(c.id, false);
          toast({ title: "I couldn't delete that conversation. It's back.", tone: "bad" });
        },
      });
      if (wasOpen) router.replace("/chat");
      toast({
        title: "Conversation deleted",
        body: c.title,
        duration: UNDO_WINDOW_MS,
        undo: () => {
          if (pendingDeletes.undo(c.id) && wasOpen) router.push(`/chat?c=${encodeURIComponent(c.id)}`);
        },
      });
    },
    [conversationId, deleteConversation, onGone, router, toast],
  );
}

// ---- one row --------------------------------------------------------------

const ACTION_W = 88;

interface RowProps {
  item: FlowItem;
  /** In the list; as a search found it (its own words, the hit standing out); or inside an opened row. */
  look: "row" | "found" | "inside";
  /** No day stands over it (inside a story): its time says the day. */
  dated?: boolean;
  active: boolean;
  touch: boolean;
  tz: string;
  onNavigate?: () => void;
  onDelete: (c: Conversation) => void;
  /** The row whose Delete is showing (one at a time). */
  swipedId: string | null;
  setSwipedId: (id: string | null) => void;
}

const ROW_MARK = 36;
const ROW =
  "relative flex min-h-[60px] w-full items-center gap-3 rounded-md px-2.5 py-2 text-left outline-none transition-colors duration-fast focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-terminal/60";

/** What every row says: what it is about, its name, when, and where it stands. */
function RowFace({
  mark,
  type,
  title,
  line,
  time,
  live,
  isNew,
  timeClass,
  end,
}: {
  mark: React.ReactNode;
  type?: FlowType;
  title: string;
  line: string | null;
  time: string;
  live: boolean;
  isNew: boolean;
  timeClass?: string;
  end?: React.ReactNode;
}) {
  return (
    <>
      {mark}
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="flex min-w-0 items-baseline gap-2">
          <span data-row-title="" className={cn("min-w-0 flex-1 truncate text-text-primary", mark ? "text-[15px] font-semibold leading-5" : "text-footnote font-normal")}>
            {type ? <span className="sr-only">{TYPE_WORDS[type]}: </span> : null}
            {title}
          </span>
          {isNew ? <span className="h-1.5 w-1.5 flex-none self-center rounded-full bg-terminal" aria-label="New" /> : null}
          <span data-row-time="" className={cn("flex-none text-caption font-normal tabular-nums", live ? "text-terminal-strong" : "text-text-muted", timeClass)}>
            {time}
          </span>
        </span>
        {line || end ? (
          <span className="flex min-w-0 items-center gap-2">
            <span data-row-sub="" className="min-w-0 flex-1 truncate text-footnote font-normal text-text-secondary">
              {matchParts(line ?? "").map((p, i) =>
                p.hit ? (
                  <mark key={i} className="bg-transparent font-medium text-text-primary">
                    {p.text}
                  </mark>
                ) : (
                  p.text
                ),
              )}
            </span>
            {end}
          </span>
        ) : null}
      </span>
    </>
  );
}

// Memoised: a row re-renders when its own props change — not on every
// list render, and never on a streamed token (it reads useChatList).
const FlowRow = React.memo(function FlowRow({ item, look, dated, active, touch, tz, onNavigate, onDelete, swipedId, setSwipedId }: RowProps) {
  const reduced = usePrefersReducedMotion();
  const c = useMemo(() => asConversation(item), [item]);
  const deletable = c !== null && canDelete(c);
  // The row says the story's name, not the chat's: renaming the chat would change nothing on it.
  const named = look === "row" && Boolean(item.story);
  // The swipe's buttons on touch: Rename, then Delete at the edge.
  const swipeActions = named ? 1 : 2;
  const swipeOpenW = ACTION_W * swipeActions;
  const [menuOpen, setMenuOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(item.title);
  const { toast } = useToast();
  const { refreshConversations } = useChatList();
  useEffect(() => setTitle(item.title), [item.title]);

  const rowRef = useRef<HTMLDivElement>(null);
  const x = useMotionValue(0);
  const actionOpacity = useTransform(x, [-ACTION_W, -24, 0], [1, 0.4, 0]);
  const renameOpacity = useTransform(x, [-2 * ACTION_W, -ACTION_W - 24, -ACTION_W], [1, 0.4, 0]);
  const settle = useCallback(
    (to: number) => {
      animate(x, to, reduced ? { duration: 0.12 } : { type: "spring", stiffness: 520, damping: 42 });
    },
    [x, reduced],
  );
  // Another row opened (or the list scrolled a row away): close this one.
  useEffect(() => {
    if (swipedId !== item.ref && x.get() !== 0) settle(0);
  }, [swipedId, item.ref, settle, x]);

  const saveRename = async (next: string) => {
    setRenaming(false);
    const prev = item.title;
    if (!c || !next.trim() || next.trim() === prev) {
      setTitle(prev);
      return;
    }
    setTitle(next.trim());
    try {
      await renameConversation(c.id, next);
      void refreshConversations();
    } catch {
      setTitle(prev);
      toast({ title: "I couldn't rename that", body: "Try again in a moment.", tone: "bad" });
    }
  };

  const time = item.live ? (item.kind === "mine" ? "Working on it" : "Now") : dated ? rowTime(item.at, undefined, tz) : formatClock(item.at, { tz });
  const type = typeOf(item);
  const line = underLine(item);

  const story = look === "row" ? item.story : null;
  const body = (
    <RowFace
      mark={look === "inside" ? null : item.story ? <StoryTile story={item.story} size={ROW_MARK} /> : <PlainTile type={type} channel={item.channel} size={ROW_MARK} />}
      type={type}
      title={story?.title ?? title}
      line={look === "inside" ? null : story?.line ?? line}
      time={time}
      live={item.live}
      isNew={item.is_new}
      timeClass={cn(
        deletable && !touch && "transition-opacity duration-fast md:group-hover/row:opacity-0 md:group-focus-within/row:opacity-0",
        menuOpen && "md:opacity-0",
      )}
    />
  );

  const rowClass = cn(ROW, look === "inside" && "min-h-[40px] py-1 pl-[58px] md:min-h-[32px]", active ? "bg-surface-3" : "hover:bg-surface-3/60");

  if (renaming) {
    return (
      <div className="px-1 py-0.5">
        <input
          autoFocus
          defaultValue={title}
          aria-label="Rename conversation"
          maxLength={120}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (e.key === "Enter") void saveRename((e.target as HTMLInputElement).value);
            if (e.key === "Escape") {
              e.stopPropagation();
              setRenaming(false);
            }
          }}
          onBlur={(e) => void saveRename(e.target.value)}
          className="h-10 w-full rounded-md border border-terminal/50 bg-surface px-2.5 text-[16px] text-text-primary outline-none md:text-[14px]"
        />
      </div>
    );
  }

  const link = (
    <Link
      href={flowHref(item)}
      className={rowClass}
      aria-current={active ? "page" : undefined}
      title={item.title}
      draggable={false}
      onClick={(e) => {
        if (swipedId === item.ref) {
          e.preventDefault(); // a tap on a swiped row closes it
          setSwipedId(null);
          return;
        }
        if (!e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) onNavigate?.();
      }}
    >
      {body}
    </Link>
  );

  return (
    <div ref={rowRef} className="group/row relative" data-flow-row={item.ref}>
      {touch && c && deletable ? (
        <>
          {named ? null : <m.button
            type="button"
            style={{ opacity: renameOpacity }}
            onClick={() => {
              setSwipedId(null);
              x.set(0);
              setRenaming(true);
            }}
            className="absolute inset-y-0 right-[88px] flex w-[88px] items-center justify-center gap-1.5 rounded-md bg-surface-3 text-footnote font-semibold text-text-primary"
            aria-label={`Rename ${title}`}
            tabIndex={swipedId === item.ref ? 0 : -1}
          >
            <Pencil className="h-4 w-4" aria-hidden /> Rename
          </m.button>}
          <m.button
            type="button"
            style={{ opacity: actionOpacity }}
            onClick={() => {
              setSwipedId(null);
              onDelete(c);
            }}
            className="absolute inset-y-0 right-0 flex w-[88px] items-center justify-center gap-1.5 rounded-md bg-bad text-footnote font-semibold text-primary-bg"
            aria-label={`Delete ${title}`}
            tabIndex={swipedId === item.ref ? 0 : -1}
          >
            <Trash2 className="h-4 w-4" aria-hidden /> Delete
          </m.button>
          <m.div
            className="relative rounded-md bg-primary-bg md:bg-transparent"
            style={{ x, touchAction: "pan-y" }}
            drag="x"
            dragDirectionLock
            dragConstraints={{ left: -(swipeOpenW + ACTION_W * 1.4), right: 0 }}
            dragElastic={{ left: 0.08, right: 0 }}
            dragMomentum={false}
            onDragStart={() => setSwipedId(item.ref)}
            onDragEnd={(_: unknown, info: PanInfo) => {
              // The row's own width sets how far a full swipe runs, so a
              // phone's narrow drawer can still delete in one gesture.
              const where = swipeSettle(x.get(), info.velocity.x, ACTION_W, swipeActions, rowRef.current?.offsetWidth);
              if (where === "delete") {
                setSwipedId(null);
                settle(0);
                onDelete(c);
              } else if (where === "open") {
                setSwipedId(item.ref);
                settle(-swipeOpenW);
              } else {
                if (swipedId === item.ref) setSwipedId(null);
                settle(0);
              }
            }}
          >
            {link}
          </m.div>
        </>
      ) : (
        link
      )}

      {!touch && c && deletable ? (
        <RowMenu
          open={menuOpen}
          setOpen={setMenuOpen}
          title={title}
          onRename={named ? undefined : () => setRenaming(true)}
          onDelete={() => onDelete(c)}
        />
      ) : null}
    </div>
  );
});

/** Desktop: "⋯" on hover or focus, with Rename and Delete. */
function RowMenu({
  open,
  setOpen,
  title,
  onRename,
  onDelete,
}: {
  open: boolean;
  setOpen: (v: boolean) => void;
  title: string;
  onRename?: () => void;
  onDelete: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, setOpen]);

  const item =
    "flex h-9 w-full items-center gap-2.5 rounded-sm px-2.5 text-left text-footnote outline-none transition-colors duration-fast focus-visible:bg-surface-3 hover:bg-surface-3";
  return (
    <div ref={ref} className="absolute inset-y-0 right-1 flex items-center">
      <button
        ref={buttonRef}
        type="button"
        aria-label={`More for ${title}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className={cn(
          "inline-flex h-7 w-7 items-center justify-center rounded-sm text-text-muted outline-none transition-[opacity,background-color,color] duration-fast",
          "hover:bg-surface-elevated hover:text-text-primary focus-visible:ring-2 focus-visible:ring-terminal/60",
          open ? "bg-surface-elevated text-text-primary opacity-100" : "opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100 group-focus-within/row:opacity-100",
        )}
      >
        <MoreHorizontal className="h-4 w-4" aria-hidden />
      </button>
      {open ? (
        <div
          role="menu"
          aria-label={`Actions for ${title}`}
          className="absolute right-0 top-full z-30 mt-1 w-44 origin-top-right animate-scale-in rounded-md border border-border bg-surface-elevated p-1 shadow-e2"
        >
          {onRename ? (
            <button
              type="button"
              role="menuitem"
              autoFocus
              className={cn(item, "text-text-primary")}
              onClick={() => {
                setOpen(false);
                onRename();
              }}
            >
              <Pencil className="h-3.5 w-3.5 text-text-muted" aria-hidden /> Rename
            </button>
          ) : null}
          <button
            type="button"
            role="menuitem"
            autoFocus={!onRename}
            className={cn(item, "text-bad")}
            onClick={() => {
              setOpen(false);
              onDelete();
            }}
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden /> Delete
          </button>
        </div>
      ) : null}
    </div>
  );
}

// ---- the list -------------------------------------------------------------

/** "I looked 3 times and left it": quiet looks, one tap from all of them. */
function QuietFold({ label, open, onToggle }: { label: string; open: boolean; onToggle: () => void }) {
  return (
    <button type="button" onClick={onToggle} aria-expanded={open} className={cn(ROW, "min-h-[44px] text-footnote text-text-muted hover:text-text-secondary")}>
      <span aria-hidden className="flex w-9 flex-none justify-center">
        <Moon className="h-4 w-4" />
      </span>
      <span className="flex-1">{label}</span>
      <ChevronDown className={cn("h-3.5 w-3.5 transition-transform duration-fast", open && "rotate-180")} aria-hidden />
    </button>
  );
}

/** Several records about one thing: a row like any other, that opens in place. */
function FoldRow({ story, items, count, open, tz, onToggle }: { story: Story; items: FlowItem[]; count: number; open: boolean; tz: string; onToggle: () => void }) {
  const live = items.some((i) => i.live);
  return (
    <button type="button" data-story={story.id} aria-expanded={open} onClick={onToggle} className={cn(ROW, "hover:bg-surface-3/60")}>
      <RowFace
        mark={<StoryTile story={story} size={ROW_MARK} />}
        title={story.title}
        line={story.line}
        time={live ? "Now" : formatClock(items[0].at, { tz })}
        live={live}
        isNew={items.some((i) => i.is_new)}
        end={
          <span className="flex flex-none items-center gap-0.5 text-caption font-normal tabular-nums text-text-muted">
            <span className="sr-only">Moments: </span>
            {count}
            <ChevronDown className={cn("h-3.5 w-3.5 transition-transform duration-fast", open && "rotate-180")} aria-hidden />
          </span>
        }
      />
    </button>
  );
}

const TYPE_WORDS: Record<FlowType, string> = {
  chat: "Chat",
  request: "Request",
  thought: "My thought",
  did: "I did",
  people: "With someone else",
  quiet: "Quiet look",
};

const EMPTY: Record<FlowShow, string> = {
  all: "Nothing here yet. Say hi, and everything we talk about and everything I think about will be here.",
  mine: "Nothing here yet. Say hi and I'll keep our conversations here.",
  own: "I haven't thought about anything on my own yet.",
  errands: "No errands yet. Ask me to track or find something and it will be here.",
  others: "I haven't talked with anyone else yet.",
  solo: "I haven't done anything on my own yet.",
};

const NO_IDS: readonly string[] = [];

/** All of an opened story when only its newest records are in the list, asked for again when it grows. */
function useWholeStories(entries: readonly TimeEntry[], unfolded: ReadonlySet<string>, on: boolean): ReadonlyMap<string, FlowItem[]> {
  const [whole, setWhole] = useState<ReadonlyMap<string, FlowItem[]>>(new Map());
  const asked = useRef(new Map<string, string>());
  useEffect(() => {
    if (!on) return;
    for (const e of entries) {
      if (e.kind !== "story" || !unfolded.has(e.key) || e.story.count <= e.items.length) continue;
      const { id, at, count } = e.story;
      const stamp = `${at} ${count}`;
      if (asked.current.get(id) === stamp) continue;
      asked.current.set(id, stamp);
      fetchStory(id)
        .then((s) => {
          if (s && asked.current.get(id) === stamp) setWhole((was) => new Map(was).set(id, s.items));
        })
        .catch(() => asked.current.delete(id)); // the list's next refresh asks again
    }
  }, [entries, unfolded, on]);
  return whole;
}

/** Search, filters and the records. `inPage`: on the phone's home, where the
 *  page scrolls and the bar above has the search. */
function FlowView({ onNavigate, inPage = false }: { onNavigate?: () => void; inPage?: boolean }) {
  const { conversationId } = useChatList();
  const [show, setShow] = useState<FlowShow>("all");
  const [query, setQuery] = useState("");
  const { items, q, failed, hasMore, loadingMore, refresh, loadMore } = useFlow(show, query);
  const hidden = useHiddenIds();
  const touch = useMediaQuery("(pointer: coarse)");
  const tz = useUserTimezone();
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const onDelete = useDeleteWithUndo(
    useCallback((id: string, isGone: boolean) => {
      setGone((was) => {
        const now = new Set(was);
        if (isGone) now.add(id);
        else now.delete(id);
        return now;
      });
    }, []),
  );
  const pathname = usePathname();
  const params = useSearchParams();
  const opened = params.get("r");
  const [swipedId, setSwipedId] = useState<string | null>(null);
  const [unfolded, setUnfolded] = useState<ReadonlySet<string>>(new Set());

  const stands = useCallback((i: FlowItem) => !(i.conversation_id && (hidden.has(i.conversation_id) || gone.has(i.conversation_id))), [hidden, gone]);
  const entries = useMemo(() => byTime((items ?? []).filter(stands), show, Boolean(q)), [items, stands, show, q]);
  const whole = useWholeStories(entries, unfolded, show === "all");
  const activeRef = pathname === "/chat" ? (conversationId ? `chat:${conversationId}` : null) : opened;
  // On screen for a moment = seen (lib/thoughtsSeen.ts).
  const presence = useEdwardPresence();
  const unread = presence.mindNow?.unread_thought_ids ?? NO_IDS;
  useMarkThoughtsSeen(
    inPage ? unread.filter((id) => (items ?? []).some((i) => i.conversation_id === id)) : NO_IDS,
    presence.refresh,
  );

  const now = new Date();
  let lastDay = "";
  /** "Today" / "Yesterday" / "Mon Apr 14" above the first record of each day. */
  const heading = (at: string, key: string) => {
    const label = formatDayHeader(at, { now, tz });
    if (!label || label === lastDay) return null;
    lastDay = label;
    return (
      <h3 key={`day:${key}`} className="relative z-[1] px-2.5 pb-1 pt-3 text-footnote font-semibold text-text-primary">
        {label}
      </h3>
    );
  };
  const flip = (key: string) =>
    setUnfolded((was) => {
      const next = new Set(was);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  const drawn = (look: RowProps["look"], item: FlowItem, dated = false) => (
    <FlowRow key={item.ref} item={item} look={look} dated={dated} active={item.ref === activeRef} {...{ touch, tz, onNavigate, onDelete, swipedId, setSwipedId }} />
  );

  let list: React.ReactNode;
  if (items === null && !failed) {
    list = (
      <div className="space-y-3 px-2.5 pt-4" aria-busy="true" aria-label="Loading">
        <Skeleton lines={5} lineClassName="h-4" />
      </div>
    );
  } else if (items === null) {
    list = (
      <div className="px-4 py-10 text-center text-footnote text-text-muted">
        <p>I couldn&apos;t load this just now.</p>
        <Button variant="ghost" size="sm" className="mt-2" onClick={() => void refresh()}>
          Try again
        </Button>
      </div>
    );
  } else if (entries.length === 0 && !hasMore) {
    list = (
      <p className="px-4 py-10 text-center text-footnote text-text-muted">
        {q ? <>I couldn&apos;t find anything matching &ldquo;{q}&rdquo;.</> : EMPTY[show]}
      </p>
    );
  } else {
    list = (
      <>
        {entries.map((e) => (
          <React.Fragment key={e.key}>
            {heading(e.items[0].at, e.key)}
            {e.kind === "quiet" ? (
              <>
                <QuietFold label={quietLabel(e.items.length)} open={unfolded.has(e.key)} onToggle={() => flip(e.key)} />
                {unfolded.has(e.key) ? e.items.map((i) => drawn("inside", i, true)) : null}
              </>
            ) : e.kind === "story" ? (
              <>
                <FoldRow story={e.story} items={e.items} count={show === "all" ? Math.max(e.story.count, e.items.length) : e.items.length} open={unfolded.has(e.key)} tz={tz} onToggle={() => flip(e.key)} />
                {unfolded.has(e.key) ? <div className="mb-1">{((show === "all" && whole.get(e.story.id)) || e.items).filter(stands).map((i) => drawn("inside", i, true))}</div> : null}
              </>
            ) : (
              drawn(q ? "found" : "row", e.items[0])
            )}
          </React.Fragment>
        ))}
        {hasMore ? (
          <div className="px-1 pb-2 pt-3">
            <Button variant="ghost" size="sm" className="w-full" loading={loadingMore} onClick={() => void loadMore()}>
              {loadingMore ? "Loading…" : "Show older"}
            </Button>
          </div>
        ) : null}
      </>
    );
  }

  return (
    <>
      <div className="space-y-2 pb-2">
        {inPage ? null : (
          <div className="px-3">
            <SearchField value={query} onChange={setQuery} />
          </div>
        )}
        <WhoseSegment value={show} onChange={setShow} />
      </div>
      <nav aria-label="Conversations and thoughts" className={inPage ? "px-2" : "min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-4"}>
        {list}
      </nav>
    </>
  );
}

function SearchField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <div className="relative">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" aria-hidden />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Find a thought or a chat"
        aria-label="Search conversations and thoughts"
        enterKeyHint="search"
        className="h-10 w-full rounded-md border border-border bg-surface-3/60 pl-9 pr-9 text-[16px] text-text-primary outline-none transition-[border-color,background-color] duration-fast placeholder:text-text-muted focus:border-text-muted/40 focus:bg-surface md:h-9 md:text-[14px] [&::-webkit-search-cancel-button]:hidden"
      />
      {value ? (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className="absolute right-0 top-1/2 inline-flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-sm text-text-muted hover:text-text-primary"
        >
          <X className="h-4 w-4" aria-hidden />
        </button>
      ) : null}
    </div>
  );
}

/** Whose records to show. */
function WhoseSegment({ value, onChange }: { value: FlowShow; onChange: (v: FlowShow) => void }) {
  return (
    <div role="group" aria-label="Show" className="mx-3 flex gap-0.5 rounded-md border border-border bg-surface p-0.5">
      {FLOW_FILTERS.map((f) => (
        <button
          key={f.value}
          type="button"
          aria-pressed={f.value === value}
          onClick={() => onChange(f.value)}
          className={cn(
            "relative inline-flex h-9 min-w-0 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-sm px-1 text-caption outline-none transition-colors duration-fast md:h-8",
            "after:absolute after:-inset-y-1 after:inset-x-0 after:content-[''] focus-visible:ring-2 focus-visible:ring-terminal/60",
            f.value === value ? "bg-surface-3 text-text-primary shadow-e1" : "text-text-secondary hover:text-text-primary",
          )}
        >
          {f.value === "mine" ? <MessageCircle className="h-3.5 w-3.5 flex-none" aria-hidden /> : null}
          {f.value === "solo" ? <EdwardAvatar size={18} animated={false} /> : null}
          {f.label}
        </button>
      ))}
    </div>
  );
}

function useNewChat(after?: () => void) {
  const { startNewChat } = useChatList();
  const router = useRouter();
  return useCallback(() => {
    startNewChat();
    router.push("/chat");
    after?.();
  }, [startNewChat, router, after]);
}

// ---- desktop sidebar ------------------------------------------------------

/** The desktop list, under DesktopSide's head (which owns the column). */
export function ChatSidebar() {
  const fresh = useNewChat();
  // The home's own composer starts a new chat: no second way in beside it.
  const onHome = usePathname() === "/today";
  return (
    <LazyMotion features={MOTION_FEATURES} strict>
      <div role="region" aria-label="Conversations" className="flex min-h-0 flex-1 flex-col">
        {onHome ? null : (
          <div className="px-3 pb-2">
            <Button variant="secondary" size="sm" className="w-full justify-start" icon={<SquarePen aria-hidden />} onClick={fresh} title="New chat (⌘⇧O)">
              New chat
            </Button>
          </div>
        )}
        <FlowView />
      </div>
    </LazyMotion>
  );
}

/** The records on the phone's home, under the card. */
export function HomeFlow() {
  return (
    <LazyMotion features={MOTION_FEATURES} strict>
      <div className="-mx-2">
        <FlowView inPage />
      </div>
    </LazyMotion>
  );
}

// ---- phone drawer ---------------------------------------------------------

let drawerLocks = 0;
let savedOverflow = "";

export function MobileChatDrawer({ isOpen = false, onClose }: { isOpen?: boolean; onClose?: () => void }) {
  const [summoned, setSummoned] = useState(false);
  const pathname = usePathname();
  const isClient = useIsClient();
  const open = (isOpen || summoned) && isNavActive(pathname ?? "", "/chat");

  useEffect(() => {
    const on = () => setSummoned(true);
    window.addEventListener(OPEN_HISTORY_EVENT, on);
    return () => window.removeEventListener(OPEN_HISTORY_EVENT, on);
  }, []);

  const close = useCallback(() => {
    setSummoned(false);
    onClose?.();
  }, [onClose]);

  if (!isClient) return null;
  return createPortal(
    <LazyMotion features={MOTION_FEATURES} strict>
      <AnimatePresence>{open ? <DrawerPanel key="drawer" onClose={close} /> : null}</AnimatePresence>
    </LazyMotion>,
    document.body,
  );
}

function DrawerPanel({ onClose }: { onClose: () => void }) {
  const panelRef = useRef<HTMLDivElement>(null);
  const reduced = usePrefersReducedMotion();
  const fresh = useNewChat(onClose);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  // Esc, Tab trap, focus in and back, body scroll lock.
  useEffect(() => {
    const returnTo = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (drawerLocks++ === 0) {
      savedOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    panelRef.current?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing) return;
      if (e.key === "Escape") {
        e.stopPropagation();
        onCloseRef.current();
      } else if (e.key === "Tab" && panelRef.current) {
        trapTab(e, panelRef.current);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      if (drawerLocks > 0 && --drawerLocks === 0) document.body.style.overflow = savedOverflow;
      if (returnTo?.isConnected) returnTo.focus({ preventScroll: true });
    };
  }, []);

  const exit = { duration: DURATION.base * EXIT_FACTOR, ease: EASE_IN };
  const panelMotion = reduced
    ? { initial: { opacity: 0 }, animate: { opacity: 1 }, exit: { opacity: 0, transition: REDUCED_FADE }, transition: REDUCED_FADE }
    : { initial: { x: "-100%" }, animate: { x: 0 }, exit: { x: "-100%", transition: exit }, transition: SPRING_SHEET };

  return (
    <div className="fixed inset-0 z-50 md:hidden">
      <m.div
        aria-hidden
        data-drawer-scrim=""
        className="absolute inset-0 bg-primary-bg/70 backdrop-blur-[3px]"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0, transition: { duration: DURATION.base * EXIT_FACTOR } }}
        transition={reduced ? REDUCED_FADE : { duration: DURATION.base }}
        onClick={onClose}
      />
      <m.div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label="Conversations"
        tabIndex={-1}
        className="absolute inset-y-0 left-0 flex w-[86vw] max-w-[380px] flex-col border-r border-border bg-primary-bg shadow-e2 outline-none"
        style={{
          paddingTop: "max(env(safe-area-inset-top), 8px)",
          paddingBottom: "max(env(safe-area-inset-bottom), 8px)",
          paddingLeft: "env(safe-area-inset-left)",
        }}
        {...panelMotion}
        drag={reduced ? false : "x"}
        dragDirectionLock
        dragConstraints={{ left: -400, right: 0 }}
        dragElastic={{ left: 0.25, right: 0 }}
        dragMomentum={false}
        onDragEnd={(_: unknown, info: PanInfo) => {
          const w = panelRef.current?.offsetWidth ?? 320;
          if (drawerDragCloses(info.offset.x, info.velocity.x, w)) onClose();
        }}
      >
        <div className="flex items-center gap-1.5 px-3 pb-2 pt-1">
          <h2 className="flex-1 pl-1 text-title3 text-text-primary">Conversations</h2>
          <Button variant="ghost" size="icon" onClick={fresh} aria-label="New chat">
            <SquarePen className="h-5 w-5" aria-hidden />
          </Button>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close conversations">
            <X className="h-5 w-5" aria-hidden />
          </Button>
        </div>
        <FlowView onNavigate={onClose} />
      </m.div>
    </div>
  );
}
