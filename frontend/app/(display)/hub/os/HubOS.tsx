"use client";

// The kitchen screen as a small home OS: photos at rest, a big calendar at a
// tap, and the other apps behind it.
//
// Three layers and one rule. Photos rest on the frame (/hub/idle, as it
// was); a touch brings home, a big calendar over that same photo; an app
// grows out of its icon. The button at the top left (nav.tsx) always goes one
// step back toward the photos and says where; the bar at the bottom does the
// same with a push up.
//
// One page, not a route per app: opening one is a transform on the
// compositor, with no page load for the Pi.

import "../hub.css";
import "../counter.css";
import "./os.css";

import { useRouter } from "next/navigation";
import { memo, useCallback, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";

import { useBuildReloadHold } from "@/lib/buildReload";
import { lazyComponent } from "@/lib/lazyComponent";
import { formatClock } from "@/lib/time";
import { usePresenceBeacon } from "@/lib/usePresenceBeacon";

import { useWakeLock } from "../../display/hooks/useWakeLock";
import { HubCanvas } from "../components/HubCanvas";
import { TimerDock } from "../components/TimerDock";
import { doneTimers, fmtLeft, isoDay, nextTimer } from "../lib/counter";
import { setIdleHold } from "../lib/hold";
import { useTick, useTimers } from "../lib/timerStore";
import type { HubLive } from "../lib/types";
import { useIdleRedirect } from "../lib/useIdleRedirect";
import { useKioskReport } from "../lib/useKioskReport";
import { Home } from "./Home";
import { CalendarIcon, ClockIcon, DoodleIcon, GroceriesIcon, PhotosIcon, SettingsIcon, TimersIcon, WeatherIcon, YouTubeIcon } from "./icons";
import { appFrom, lastPhoto, softened, timerName } from "./lib";
import { NavBack, StepContext, type Step } from "./nav";

export type AppId = "calendar" | "clock" | "timers" | "youtube" | "weather" | "photos" | "groceries" | "draw" | "edward" | "settings";

const NAMES: Record<AppId, string> = {
  calendar: "Calendar", clock: "Clock", timers: "Timers", youtube: "YouTube", weather: "Weather",
  photos: "Photos", draw: "Draw", groceries: "Groceries", settings: "Settings", edward: "Edward",
};
const DOCK = Object.keys(NAMES) as AppId[];
const CLOSE_MS = 300;
const LEAVE_MS = 320;
// He starts moving once someone stays: getting his body ready takes the Pi a
// whole second, and a tap in that second would wait for it.
const HOME_CALM_MS = 3500;
const [Calendar, Clock, Timers, YouTube, Weather, Photos, Doodle, Groceries, Settings] =
  [memo(CalendarIcon), memo(ClockIcon), memo(TimersIcon), memo(YouTubeIcon), memo(WeatherIcon), memo(PhotosIcon), memo(DoodleIcon), memo(GroceriesIcon), memo(SettingsIcon)];

const Apps = lazyComponent(() => import("./Apps").then((mod) => mod.Apps));
const HubEdward = lazyComponent(() => import("../components/HubEdward").then((mod) => mod.HubEdward));
if (typeof window !== "undefined") {
  for (const part of [Apps, HubEdward]) part.preload().catch(() => { /* retried when it is mounted */ });
}

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    // The screen says minutes; a new Date in between would only draw it all again.
    const id = setInterval(() => setNow((was) => {
      const at = new Date();
      return at.getMinutes() === was.getMinutes() && at.getTime() - was.getTime() < 60_000 ? was : at;
    }), 1000);
    return () => clearInterval(id);
  }, []);
  return now;
}

/** The bar. Tapped or pushed up, it goes one step back toward the photos. */
function HomeBar({ onUp, moves, label }: { onUp: () => void; moves: React.RefObject<HTMLDivElement>; label: string }) {
  const from = useRef<number | null>(null);
  const pull = (dy: number | null) => {
    const el = moves.current;
    if (!el) return;
    el.style.transition = dy === null ? "" : "none";
    el.style.transform = dy === null ? "" : `translateY(${dy * 0.35}px) scale(${Math.max(0.82, 1 + dy / 1600)})`;
  };
  return (
    <button
      className="os-bar"
      aria-label={label}
      onClick={(e) => e.detail === 0 && onUp()}
      onPointerDown={(e) => {
        from.current = e.clientY;
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => from.current !== null && pull(Math.min(0, e.clientY - from.current))}
      onPointerCancel={() => {
        from.current = null;
        pull(null);
      }}
      onPointerUp={(e) => {
        if (from.current === null) return;
        const dy = e.clientY - from.current;
        from.current = null;
        pull(null);
        // A tap, or a push up. A nudge that came back is a change of mind.
        if (Math.abs(dy) < 8 || dy < -36) onUp();
      }}
    >
      <span />
    </button>
  );
}

/**
 * Black, with the wake lock given back so the panel can really sleep. A
 * deploy's reload waits, and so does the screensaver: either would light it
 * back up for the night (2026-09-27). Waking goes home. A finished timer
 * still rings.
 */
function Dark({ onWake }: { onWake: () => void }) {
  useBuildReloadHold(true);
  useEffect(() => {
    setIdleHold("dark", true);
    return () => setIdleHold("dark", false);
  }, []);
  return (
    <>
      <div className="hub-blackout" role="button" tabIndex={0} aria-label="Screen off — tap to wake" onClick={onWake} onKeyDown={onWake} />
      <TimerDock />
    </>
  );
}

export function HubOS({ initialApp = null }: { initialApp?: AppId | null }) {
  const [dark, setDark] = useState(false);
  useWakeLock(!dark);
  useIdleRedirect();
  usePresenceBeacon({ kind: "pi-hub" });
  useKioskReport();
  const router = useRouter();
  const now = useNow();
  const today = isoDay(now);

  const [app, setApp] = useState<AppId | null>(initialApp);
  const [closing, setClosing] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [step, setStep] = useState<Step | null>(null);
  // The icon an app just closed into; it takes the landing with a small bounce.
  const [landed, setLanded] = useState<AppId | null>(null);
  const [origin, setOrigin] = useState("50% 90%");
  const icons = useRef<Partial<Record<AppId, HTMLButtonElement | null>>>({});
  const appRef = useRef<HTMLDivElement>(null);
  const homeRef = useRef<HTMLDivElement>(null);
  const waiting = useRef<number | null>(null);
  const later = useCallback((fn: () => void, ms: number) => {
    if (waiting.current !== null) window.clearTimeout(waiting.current);
    waiting.current = window.setTimeout(fn, ms);
  }, []);
  useEffect(() => () => {
    if (waiting.current !== null) window.clearTimeout(waiting.current);
  }, []);

  const open = useCallback((id: AppId) => {
    if (waiting.current !== null) window.clearTimeout(waiting.current);
    const r = icons.current[id]?.getBoundingClientRect();
    if (r) setOrigin(`${r.left + r.width / 2}px ${r.top + r.height / 2}px`);
    setClosing(false);
    setLeaving(false);
    setLanded(null);
    setApp(id);
  }, []);

  const goHome = useCallback(() => {
    if (app === null) return;
    // It shrinks into its own icon, whichever way it was opened.
    const r = icons.current[app]?.getBoundingClientRect();
    if (r) setOrigin(`${r.left + r.width / 2}px ${r.top + r.height / 2}px`);
    setClosing(true);
    setLanded(app);
    later(() => {
      setApp(null);
      setClosing(false);
    }, CLOSE_MS);
  }, [app, later]);

  const toPhotos = useCallback(() => {
    setLeaving(true);
    later(() => router.replace("/hub/idle"), LEAVE_MS);
  }, [later, router]);

  const back = step ? step.back : app ? goHome : toPhotos;

  // `?app=` opened this app; the address forgets it, so a reload comes home.
  useEffect(() => {
    if (initialApp) window.history.replaceState(window.history.state, "", "/hub");
  }, [initialApp]);

  // Edward turning the screen while it is already on home: no page load.
  const onGo = useCallback((path: string) => {
    const [page, query = ""] = path.split("?");
    if (page !== "/hub") return false;
    const next = appFrom(new URLSearchParams(query).get("app"));
    if (next) open(next);
    else goHome();
    return true;
  }, [open, goHome]);

  // ---- the photo behind home ----
  const [photo, setPhoto] = useState<string | null>(null);
  const [soft, setSoft] = useState<string | null>(null);
  useEffect(() => {
    const url = lastPhoto();
    setPhoto(url);
    let alive = true;
    if (url) void softened(url).then((s) => alive && setSoft(s));
    return () => {
      alive = false;
    };
  }, []);

  const [live, setLive] = useState<HubLive | null>(null);
  const onLive = useCallback((l: HubLive) => {
    // A part that failed this beat keeps its last good copy.
    setLive((p) => ({ ...l, messages: l.messages ?? p?.messages, lists: l.lists ?? p?.lists, settings: l.settings ?? p?.settings }));
  }, []);

  const timers = useTimers();
  useTick(timers.length > 0, 1000);
  const next = nextTimer(timers, Date.now());
  const left = next ? next.endsAt - Date.now() : null;
  const part = next && left !== null ? Math.min(1, left / 1000 / (next.total || left / 1000)) : 0;

  const ringing = doneTimers(timers, Date.now()).length > 0;

  const icon: Record<Exclude<AppId, "edward">, ReactNode> = {
    calendar: <Calendar now={now} />,
    clock: <Clock now={now} />,
    timers: <Timers leftMs={left} part={part} ringing={ringing} />,
    youtube: <YouTube />,
    weather: <Weather />,
    photos: <Photos url={photo} />,
    draw: <Doodle />,
    groceries: <Groceries />,
    settings: <Settings />,
  };

  if (dark) return <Dark onWake={() => { setDark(false); setApp(null); }} />;

  const covered = app !== null && !closing;
  return (
    <div className="hub-root os" data-app={app ?? undefined} data-leaving={leaving || undefined}>
      <div className="os-ground" style={soft ? { backgroundImage: `url(${soft})` } : undefined} />
      {/* The photo that was touched, going out of focus; it comes back into focus on the way out. */}
      {photo && <div className="os-sharp" style={{ backgroundImage: `url("${photo}")` }} />}

      <div ref={homeRef} className="os-home" data-covered={covered || undefined} aria-hidden={covered || undefined}>
        <StepContext.Provider value={setStep}>
          <Home now={now} today={today} live={live} onOpen={open} />
        </StepContext.Provider>
        <nav className="os-dock" aria-label="Apps">
          {DOCK.map((id, i) => (
            <button key={id} ref={(el) => { icons.current[id] = el; }} className="os-icon" data-app={id} data-landed={landed === id || undefined} style={{ "--i": i } as CSSProperties} onClick={() => open(id)} tabIndex={covered ? -1 : 0}>
              {id === "edward" ? (
                <span className="os-tile os-tile-edward">
                  <HubEdward size={96} live={app === null} waveKey={0} wakeMs={HOME_CALM_MS} />
                </span>
              ) : (
                icon[id]
              )}
              <span className="os-icon-name">{NAMES[id]}</span>
            </button>
          ))}
        </nav>
      </div>

      {app && (
        <div className="os-window" data-app={app} data-closing={closing || undefined} data-step={step ? "" : undefined} style={{ transformOrigin: origin }} role="dialog" aria-label={NAMES[app]}>
          <div ref={appRef} className="os-window-in">
            <div className="os-status">
              {next && app !== "timers" && (
                <button className="os-status-timer" onClick={() => open("timers")} aria-label={`${next.label}, open timers`}>
                  {timerName(next.label)}<b>{fmtLeft(left ?? 0)}</b>
                </button>
              )}
              {app !== "clock" && <span>{formatClock(now)}</span>}
            </div>
            <StepContext.Provider value={setStep}>
              <Apps app={app} today={today} onFrame={toPhotos} onDark={() => setDark(true)} />
            </StepContext.Provider>
          </div>
        </div>
      )}

      <NavBack label={step?.label ?? (app ? "Home" : "Photos")} onBack={back} onHome={step && app ? goHome : undefined} />

      <HomeBar onUp={back} moves={app ? appRef : homeRef} label={step?.label ?? (app ? "Home" : "Photos")} />
      <TimerDock />
      <HubCanvas view="home" start={today} days={1} onLive={onLive} onGo={onGo} />
    </div>
  );
}
