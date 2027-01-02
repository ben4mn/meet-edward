"use client";

// The app shell (docs/design-system-2026-09-25.md §1, §5).
//
//   phone:   presence bar (live Edward + his line)  ·  page  ·  dock (Today · Chat · Edward)
//   desktop: one column (Edward · Home · Settings · the owner, then the flow of records)  ·  page
//
// Global overlays mount once here: the presence sheet (tap Edward anywhere),
// the ⌘K command palette, the sign-out confirm, the keyboard layer and the
// notification prompt. Only the layout owns the bottom inset: the dock takes
// the home indicator while it is shown, and the shell exposes
// `--shell-inset-bottom` (0 then; the inset while the dock is folded away,
// composing) for the composer to pad by — never both.

import React from "react";
import { usePathname } from "next/navigation";
import { ThemeProvider } from "@/lib/theme";
import { useSystemThemeSync } from "@/lib/themeMode";
import { cn } from "@/lib/utils";
import { lazyComponent } from "@/lib/lazyComponent";
import { useChatList } from "@/lib/ChatContext";
import { ThumbDock } from "@/components/chat/ThumbDock";
import { ServiceWorkerRegistration } from "@/components/ServiceWorkerRegistration";
import { usePresenceBeacon } from "@/lib/usePresenceBeacon";
import { useComposing } from "@/lib/useComposing";
import { shellBottomInset, shouldHideChrome } from "@/lib/chrome";
import { useIsDesktop, useMediaQuery } from "@/components/ui/motion";
import { useFoldState } from "@/lib/useFoldState";
import { isNavActive } from "./navItems";
import { PresenceBar } from "./PresenceBar";
import { DesktopSide } from "./DesktopSide";
import { KeyboardLayer } from "./KeyboardLayer";

// Off every page's first load (2026-09-26 perf pass; lib/lazyComponent):
// the overlays (./shellOverlays, one chunk) and the desktop chat sidebar,
// whose swipe rows carry framer-motion's animation engine. Each fetch starts
// as this module runs; each renders the moment its chunk is here.
const overlays = () => import("./shellOverlays");
const PresenceSheet = lazyComponent(() => overlays().then((mod) => mod.PresenceSheet));
const CommandPalette = lazyComponent(() => overlays().then((mod) => mod.CommandPalette));
const SignOutSheet = lazyComponent(() => overlays().then((mod) => mod.SignOutSheet));
const NotificationPrompt = lazyComponent(() => overlays().then((mod) => mod.NotificationPrompt));

const ChatSidebar = lazyComponent(() => import("@/components/chat/ChatSidebar").then((mod) => mod.ChatSidebar));

if (typeof window !== "undefined") {
  for (const part of [PresenceSheet, CommandPalette, SignOutSheet, NotificationPrompt, ChatSidebar]) {
    part.preload().catch(() => {
      /* retried when it mounts */
    });
  }
}

function ThemeModeSync() {
  useSystemThemeSync();
  return null;
}

interface ClientLayoutProps {
  children: React.ReactNode;
}

export function ClientLayout({ children }: ClientLayoutProps) {
  usePresenceBeacon();
  const pathname = usePathname() ?? "/today";
  // The column needs room beside the page: chat reads fine from md, the home
  // takes the flow into the page below lg, and settings has its own list of
  // panels, so there it stays a rail.
  const isLg = useMediaQuery("(min-width: 1024px)");
  const roomy = isNavActive(pathname, "/chat") || (isLg && !isNavActive(pathname, "/settings"));
  const { sidebarCollapsed } = useChatList();
  const composing = useComposing();
  const isDesktop = useIsDesktop();
  const dockShown = !isDesktop && !shouldHideChrome(pathname, composing);

  // The iPhone Duo's circular status indicator and side Dynamic Island sit
  // over the top-right / side of EVERY page, so detect the fold here in the
  // shell (not only on Today) and tag the document; CSS then clears the shell
  // headers on all pages. 0-cost on ordinary phones and desktop.
  const fold = useFoldState();
  React.useEffect(() => {
    if (typeof document === "undefined") return;
    if (fold !== "normal") document.documentElement.dataset.foldable = "1";
    else delete document.documentElement.dataset.foldable;
  }, [fold]);

  return (
    <ThemeProvider>
      <ThemeModeSync />
      {/* Register service worker for PWA */}
      <ServiceWorkerRegistration />
      <KeyboardLayer />
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-text-primary focus:px-3 focus:py-2 focus:text-primary-bg focus:outline-none"
      >
        Skip to main content
      </a>
      <div
        data-dock={dockShown ? "shown" : "hidden"}
        style={{ "--shell-inset-bottom": isDesktop ? "0px" : shellBottomInset(dockShown) } as React.CSSProperties}
        className={cn("group/shell flex h-dvh flex-col overflow-hidden bg-primary-bg")}
      >
        {/* Only the chrome for this size is mounted: hidden with CSS, the
            desktop column (30–50 rows) was reconciled on every streamed token on the phone. */}
        {/* The status strip: the top safe-area inset (on the iPhone Duo, the
            room the corner status circle needs) in plain canvas, so neither
            the bar's translucent material nor its blur reaches the status
            indicators. Height is 0 on desktop. */}
        <div aria-hidden className="app-top-inset flex-none bg-primary-bg" />
        {isDesktop ? null : <PresenceBar />}
        <div className="flex min-h-0 flex-1 overflow-hidden">
          {isDesktop ? (
            <DesktopSide rail={!roomy || sidebarCollapsed} canExpand={roomy}>
              <ChatSidebar />
            </DesktopSide>
          ) : null}
          {/* Left/right safe-area insets clear the iPhone Duo's side-mounted
              vertical Dynamic Island / nav column on every app page. They are
              0 on ordinary phones and desktop, so nothing else changes. */}
          <main
            id="main"
            className="flex min-h-0 flex-1 flex-col overflow-hidden"
            style={{
              paddingLeft: "env(safe-area-inset-left)",
              paddingRight: "env(safe-area-inset-right)",
            }}
          >
            {children}
          </main>
        </div>
        {/* Global mobile nav — one pattern on every authenticated page */}
        <ThumbDock />
        {/* Push notification prompt: never over the dock or the composer */}
        <NotificationPrompt />
      </div>
      <PresenceSheet />
      <CommandPalette />
      <SignOutSheet />
    </ThemeProvider>
  );
}
