"use client";

// The desktop's one column of chrome (md+; the calm home, 2026-12-26: it
// replaced the top bar, its three tabs and the search box):
//
//   [ Edward · his line ]            [ Home ] [ Settings ] [ B ]
//   New chat, find, filters and the flow of records (ChatSidebar)
//
// Folded away (⌘\, or on a window too narrow for it) it is a slim rail with
// the same ways in. Tapping Edward opens the presence sheet. While a page's
// hero Edward is the live one the head keeps his name and a still bust; the
// hero says the line. The avatar menu holds appearance, Edward's screen and
// sign out.

import React, { useRef } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Home as House, PanelLeftClose, PanelLeftOpen, Search, SlidersHorizontal, SquarePen } from "lucide-react";
import { EdwardAvatar } from "@/components/EdwardAvatar";
import { useChatList } from "@/lib/ChatContext";
import { useEdwardPresence, useFreshBeat } from "@/lib/presence";
import { presenceAnnouncement } from "@/lib/presenceModel";
import { useHeroOnScreen, usePresenceSheet } from "@/lib/presenceHero";
import { isMacPlatform, shortcutLabel } from "@/lib/hotkeys";
import { useIsDesktop } from "@/components/ui/motion";
import { cn } from "@/lib/utils";
import { AvatarMenu } from "./AvatarMenu";
import { isNavActive, todayTabBadge } from "./navItems";
import { paletteStore } from "./shellStores";

const ACTIVE_MOODS = new Set(["think", "work", "listen", "speak"]);

const ICON =
  "relative inline-flex h-10 w-10 flex-none items-center justify-center rounded-md text-text-muted " +
  "transition-colors duration-fast hover:bg-surface-3/70 hover:text-text-primary " +
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60";

export function DesktopSide({
  rail = false,
  canExpand = true,
  children,
}: {
  /** Folded to the slim rail. */
  rail?: boolean;
  /** False when the window is too narrow for the whole column. */
  canExpand?: boolean;
  /** The flow of records, under the head. */
  children?: React.ReactNode;
}) {
  const pathname = usePathname() ?? "/today";
  const router = useRouter();
  const { startNewChat, toggleSidebar } = useChatList();
  const presence = useEdwardPresence();
  const heroOn = useHeroOnScreen();
  const sheet = usePresenceSheet();
  const isDesktop = useIsDesktop();
  const mac = typeof navigator !== "undefined" && isMacPlatform(navigator.platform);

  const showEdward = !heroOn;
  // On chat the hero stands right beside him: one Edward per screen (#7).
  const bustAway = heroOn && pathname === "/chat";
  const live = isDesktop && showEdward && !sheet.isOpen;
  const busy = ACTIVE_MOODS.has(presence.mood);
  const beat = useFreshBeat(presence.beat, live);
  const badge = todayTabBadge(presence.signals);
  // The polite live region (the phone bar's is not mounted on md+): his
  // mood, never a running-tool count, held through a chat turn on chat —
  // the chat view announces the turn itself.
  const spoken = presenceAnnouncement(presence.signals);
  const heldLine = useRef(spoken);
  const chatTurn = pathname === "/chat" && presence.signals.turn != null;
  if (!chatTurn) heldLine.current = spoken;

  const onHome = isNavActive(pathname, "/today");
  const onSettings = isNavActive(pathname, "/settings");
  const foldLabel = rail ? "Show conversations" : "Hide conversations";
  const Fold = rail ? PanelLeftOpen : PanelLeftClose;

  const nav = (
    <nav aria-label="Primary" className={cn("flex flex-none items-center", rail && "flex-col gap-1")}>
      <Link
        href="/today"
        aria-label={badge.show ? badge.label.replace(/^Today/, "Home") : "Home"}
        title="Home"
        aria-current={onHome ? "page" : undefined}
        className={cn(ICON, onHome && "text-text-primary")}
      >
        <House className="h-[18px] w-[18px]" aria-hidden />
        {badge.show ? <span aria-hidden className="absolute right-2 top-2 h-1.5 w-1.5 rounded-full bg-terminal" /> : null}
      </Link>
      {rail ? (
        <>
          <button
            type="button"
            aria-label="New chat"
            title={`New chat (${shortcutLabel("new-chat", mac)})`}
            onClick={() => {
              startNewChat();
              router.push("/chat");
            }}
            className={ICON}
          >
            <SquarePen className="h-[18px] w-[18px]" aria-hidden />
          </button>
          <button
            type="button"
            aria-label="Search"
            title={`Search (${shortcutLabel("palette", mac)})`}
            onClick={paletteStore.open}
            className={ICON}
          >
            <Search className="h-[18px] w-[18px]" aria-hidden />
          </button>
        </>
      ) : null}
      <Link
        href="/settings"
        aria-label="Settings"
        title="Settings"
        aria-current={onSettings ? "page" : undefined}
        className={cn(ICON, onSettings && "text-text-primary")}
      >
        <SlidersHorizontal className="h-[18px] w-[18px]" aria-hidden />
      </Link>
      {canExpand ? (
        <button type="button" aria-label={foldLabel} title={`${foldLabel} (${mac ? "⌘" : "Ctrl+"}\\)`} onClick={toggleSidebar} className={ICON}>
          <Fold className="h-[18px] w-[18px]" aria-hidden />
        </button>
      ) : null}
    </nav>
  );

  return (
    <aside
      aria-label="Edward"
      data-desktop-side={rail ? "rail" : "open"}
      className={cn(
        "relative z-30 hidden flex-none flex-col border-r border-border bg-primary-bg md:flex",
        rail ? "w-14 items-center" : "w-[23.5rem]",
      )}
    >
      <span className="sr-only" aria-live="polite">
        {heldLine.current}
      </span>
      <div className={cn("flex flex-none items-center", rail ? "flex-col gap-2 py-3" : "gap-1 py-3 pl-2 pr-3")}>
        <button
          type="button"
          data-presence-desktop=""
          onClick={sheet.open}
          aria-label={`${presence.label}. What he's doing`}
          title={rail ? presence.label : undefined}
          className={cn(
            "flex h-11 min-w-0 items-center gap-2.5 rounded-md text-left",
            "transition-[background-color] duration-base ease-out hover:bg-surface-3/70",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60",
            rail ? "w-11 justify-center" : "flex-1 px-2",
          )}
        >
          <span
            data-side-bust=""
            aria-hidden={bustAway || undefined}
            className={cn(
              "flex flex-none transition-opacity duration-base ease-out motion-reduce:duration-[120ms]",
              bustAway ? "opacity-0" : "opacity-100",
            )}
          >
            <EdwardAvatar
              size={32}
              variant="bust"
              live={live}
              animated={live}
              mood={presence.mood}
              beat={beat}
              beatKey={presence.beat?.key}
              className="flex-none"
            />
          </span>
          {rail ? null : (
            <span className="min-w-0">
              <span className="block text-callout font-semibold text-text-primary">Edward</span>
              <span className={cn("block truncate text-caption", busy ? "text-terminal-strong" : "text-text-muted")}>
                {presence.status}
              </span>
            </span>
          )}
        </button>
        {nav}
        {rail ? null : <AvatarMenu />}
      </div>
      {rail ? null : children}
    </aside>
  );
}
