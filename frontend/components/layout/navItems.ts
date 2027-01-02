// Pure config + helper for the global mobile ThumbDock and the desktop
// header nav. Listed here (rather than inlined) so the set and active-state
// logic are testable under node --test without JSX.
//
// Three tabs, three questions (redesign, Sep 2026):
//   Today   — what does Edward need from me, and what happened?
//   Chat    — talk to him.
//   Edward  — what does he know, watch and do? (route stays /settings so
//             every old /settings/<slug> link keeps working)

export type NavItem = {
  label: "Today" | "Chat" | "Edward";
  href: "/today" | "/chat" | "/settings";
};

export const NAV_ITEMS: readonly NavItem[] = [
  { label: "Today", href: "/today" },
  { label: "Chat", href: "/chat" },
  { label: "Edward", href: "/settings" },
] as const;

/** A nav item is active when the current pathname equals its href, or
 *  — for hub routes like /settings — starts with `${href}/`. Query
 *  strings and hashes are stripped before matching. */
export function isNavActive(pathname: string, href: string): boolean {
  const path = pathname.split("?")[0].split("#")[0];
  if (path === href) return true;
  return path.startsWith(`${href}/`);
}

/** The Chat tab does double duty: from anywhere else it opens the chat;
 *  tapped again while you're already there it starts a fresh one. (The
 *  dock used to carry a separate "New" button for that — two buttons that
 *  both landed you in a chat.) */
export function chatTabAction(pathname: string): "open" | "new" {
  return isNavActive(pathname, "/chat") ? "new" : "open";
}

/** Window event: "scroll this page back to the top" (the active tab, tapped). */
export { SCROLL_TOP_EVENT } from "./scrollTopEvent";

export type DockTap = "navigate" | "scroll-top" | "new-chat";

function pathOnly(pathname: string): string {
  return pathname.split("?")[0].split("#")[0];
}

/** What tapping the dock tab `href` does from `pathname`, the iOS way: a tab
 *  you are not on navigates; Chat tapped on chat starts a new one; a tab you
 *  are on scrolls back to the top at its root and pops back to the root from
 *  a sub-page (Edward → /settings/room/mind → Edward). */
export function dockTapAction(pathname: string, href: string): DockTap {
  if (!isNavActive(pathname, href)) return "navigate";
  if (href === "/chat") return "new-chat";
  return pathOnly(pathname) === href ? "scroll-top" : "navigate";
}

export type BarAction = "history" | "new-chat" | "search";

/** The phone presence bar's contextual slot: chat gets its history drawer
 *  and a new chat; every other page gets search (the command palette). */
export function barActions(pathname: string): BarAction[] {
  return isNavActive(pathname, "/chat") ? ["history", "new-chat"] : ["search"];
}

/** The Today tab's emerald pip: shown only while something truly waits on
 *  the owner — a held send or an approval, a need on Today — with an accessible
 *  name that says what. An unread receipt is not a demand (the owner's
 *  phone showed 68 for them while nothing waited on him). A held send is a
 *  Today need too, so it is counted once. It was on the Edward tab until
 *  2026-12-21, pointing at a page where none of it was: a mark sits where
 *  its things are, and no other tab carries one. */
export function todayTabBadge(s: {
  unreadThoughts?: number;
  approvalsWaiting: number;
  needsWaiting?: number | null;
}): { show: boolean; label: string } {
  const approvals = Math.max(0, s.approvalsWaiting || 0);
  const total = Math.max(approvals, s.needsWaiting ?? 0);
  if (total <= 0) return { show: false, label: "Today" };
  const things = `${total} thing${total === 1 ? "" : "s"}`;
  if (approvals === total) return { show: true, label: `Today, ${things} waiting for your approval` };
  const held = approvals > 0 ? `, ${approvals} for your approval` : "";
  return { show: true, label: `Today, ${things} waiting on you${held}` };
}

/** The dock's Edward tab breathes (a slow emerald ring) while a wake runs
 *  — from Chat, it is the only sign he is working. Never where
 *  the page already shows him live (Today's hero, the Edward tab's): one
 *  loop per screen. Offline, nothing about now is known. */
export function edwardTabBreathes(s: { pathname: string; waking: boolean; online: boolean }): boolean {
  if (!s.waking || !s.online) return false;
  return !(isNavActive(s.pathname, "/today") || isNavActive(s.pathname, "/settings"));
}

/** The chat tab is called "Chat" wherever the owner is (F10: "New chat"
 *  read as an action label in the nav). On /chat its tap still starts a new
 *  conversation, which its accessible name says. */
export function dockChatLabel(pathname: string): { label: string; aria: string } {
  return { label: "Chat", aria: chatTabAction(pathname) === "new" ? "New chat" : "Chat" };
}
