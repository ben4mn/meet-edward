"use client";

// Idle screensaver: a photo album from ~/edward-photos, with an adaptive
// clock and Edward pottering about the frame. A tap returns to the hub; a
// swipe turns the page.
//
// The orbit/ambient view this replaced lives on at /display — that one is
// built for the Mac's always-on monitor.
//
// 2026-11-09, the counter rewrite. Kept: two stable layers, never mutating
// the visible one (lib/slideshow.ts). New: the album's own order, favourites
// and tags decide what plays (the server builds the playlist from the
// settings); "mix" picks how each photo arrives; captions and "on this day";
// a note Edward left and the next thing on the calendar ride along quietly;
// night mode dims or blacks the frame. Fixed: a re-list no longer jumps back
// to the first photo, the next photo is decoded before it is shown (the Pi
// used to flash a half-drawn JPEG), a new shuffle is dealt each time the
// album comes round, and every timer is cleared when the page leaves.

import "../hub.css";
import "../counter.css";
import "../os/os.css";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Heart } from "lucide-react";

import { formatClock } from "@/lib/time";

import { spendTap } from "../os/touch";
import { useWakeLock } from "../../display/hooks/useWakeLock";
import { HubCanvas } from "../components/HubCanvas";
import { PhotoCompanion, pushDirection } from "../components/PhotoCompanion";
import { TimerDock } from "../components/TimerDock";
import { isNight, isoDay } from "../lib/counter";
import { fetchHubSettings, fetchPhotos, photoUrl } from "../lib/hubApi";
import { inkForPhoto } from "../lib/sampleInk";
import {
  advance,
  initSlideshow,
  keepLap,
  lapAt,
  lapDone,
  newLap,
  queueUpcoming,
  readLap,
  retreat,
  startAt,
  transitionFor,
  visiblePhoto,
  type RealTransition,
  type SlideshowState,
} from "../lib/slideshow";
import { fmtLeft, nextTimer } from "../lib/counter";
import { useTick, useTimers } from "../lib/timerStore";
import { FrameDoodle } from "../os/apps/DoodleApp";
import { lastPhoto, rememberPhoto, timerName } from "../os/lib";
import type { HubCalEvent, HubLive, HubMessage, HubSettings, PhotoInfo, PhotosResponse } from "../lib/types";

// Must match the .hub-slide opacity transition in hub.css.
const FADE_MS = 1600;

// Re-read the folder and settings occasionally so changes land without a
// reload — the hub can sit idle for days.
const RELIST_MS = 5 * 60_000;
const SWIPE_PX = 60;

const DEFAULT_SETTINGS: HubSettings = {
  slide_seconds: 30,
  transition: "kenburns",
  edward_presents: true,
  show_clock: true,
  show_captions: false,
  night_mode: "off",
  night_start: 22,
  night_end: 7,
};

/** Decode a photo before it is shown; a failure (or 4 s) is not a reason to stall the album. */
function preload(name: string | null): Promise<void> {
  if (!name) return Promise.resolve();
  return new Promise((resolve) => {
    const img = new Image();
    const done = () => resolve();
    const t = window.setTimeout(done, 4000);
    img.onload = () => {
      window.clearTimeout(t);
      (img.decode ? img.decode().catch(() => {}) : Promise.resolve()).then(done);
    };
    img.onerror = () => {
      window.clearTimeout(t);
      done();
    };
    img.src = photoUrl(name);
  });
}

function captionFor(info: PhotoInfo | undefined, today: string, on: boolean): { text: string; memory: boolean } | null {
  if (!info) return null;
  const memory = !!info.taken && info.taken.slice(5) === today.slice(5) && info.taken.slice(0, 4) < today.slice(0, 4);
  // A memory is always named; the rest is the household's choice.
  if (!on && !memory) return null;
  const bits: string[] = [];
  if (memory) bits.push(`On this day, ${info.taken!.slice(0, 4)}`);
  if (info.caption) bits.push(info.caption);
  if (!memory && info.taken) {
    const [y, m] = info.taken.split("-").map(Number);
    bits.push(new Date(y, m - 1, 1).toLocaleDateString([], { month: "long", year: "numeric" }));
  }
  return bits.length ? { text: bits.join(" · "), memory } : null;
}

/** A timer that is running stays in sight while the photos are up. */
function FrameTimer() {
  const timers = useTimers();
  useTick(timers.length > 0, 1000);
  const next = nextTimer(timers, Date.now());
  return next ? <div className="os-frame-timer">{timerName(next.label)}{fmtLeft(next.endsAt - Date.now())}</div> : null;
}

export default function HubIdlePage() {
  const router = useRouter();

  const [data, setData] = useState<PhotosResponse | null>(null);
  const [settings, setSettings] = useState<HubSettings>(DEFAULT_SETTINGS);
  const [show, setShow] = useState<SlideshowState>(() => initSlideshow([]));
  const [now, setNow] = useState(() => new Date());
  const [ink, setInk] = useState<"light" | "dark">("light");
  // Rises just before a slide changes so Edward can push it across.
  const [presenting, setPresenting] = useState(false);
  // How the next photo arrives. Set while nothing is moving, never mid-flip.
  const [arrival, setArrival] = useState<RealTransition>("crossfade");
  const [note, setNote] = useState<HubMessage | null>(null);
  const [nextUp, setNextUp] = useState<HubCalEvent | null>(null);

  const lapRef = useRef(newLap());
  const photosRef = useRef<string[]>([]);
  const showRef = useRef(show);
  showRef.current = show;
  const timers = useRef<Set<number>>(new Set());
  const busy = useRef(false);

  const later = useCallback((fn: () => void, ms: number) => {
    const id = window.setTimeout(() => {
      timers.current.delete(id);
      fn();
    }, ms);
    timers.current.add(id);
  }, []);
  useEffect(() => {
    const pending = timers.current;
    return () => {
      pending.forEach((id) => window.clearTimeout(id));
      pending.clear();
    };
  }, []);

  const night = isNight(now.getHours(), settings.night_start ?? 22, settings.night_end ?? 7)
    ? settings.night_mode ?? "off"
    : "off";
  // A black frame gives the wake lock back so the panel can really sleep.
  useWakeLock(night !== "black");

  // ---- album + settings ----
  const load = useCallback(async () => {
    try {
      const [photos, cfg] = await Promise.all([
        fetchPhotos(lapRef.current.seed),
        fetchHubSettings().catch(() => DEFAULT_SETTINGS),
      ]);
      setSettings({ ...DEFAULT_SETTINGS, ...cfg });
      setData((prev) => {
        const changed = !prev || prev.photos.join("|") !== photos.photos.join("|");
        if (changed) {
          photosRef.current = photos.photos;
          // Keep the photo on screen where it is in the new list.
          setShow((s) => startAt(photos.photos, visiblePhoto(s)));
        }
        return photos;
      });
    } catch {
      /* keep what's on screen; a screensaver must never show an error */
    }
  }, []);

  useEffect(() => {
    // Go on from the last show. The photo home was over is already decoded:
    // open on it, not on black.
    lapRef.current = readLap();
    const url = lastPhoto()?.split("/").pop();
    const last = url ? decodeURIComponent(url) : lapRef.current.at;
    if (last) setShow((s) => (visiblePhoto(s) ? s : initSlideshow([last])));
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(load, RELIST_MS);
    return () => clearInterval(id);
  }, [load]);

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 10_000);
    return () => clearInterval(id);
  }, []);

  // ---- what rides along: a note on the counter, the next thing today ----
  // They arrive with the hub's one poll (HubCanvas, parts=glance),
  // every 30 s, every minute in the night hours — no clock of their own.
  const onLive = useCallback((live: HubLive) => {
    if (live.messages) setNote(live.messages[0] ?? null);
    if (live.calendar) {
      const t = Date.now();
      setNextUp(live.calendar.days?.[0]?.events.find((e) => !e.all_day && new Date(e.start).getTime() > t) ?? null);
    }
  }, []);
  const inNightHours = isNight(now.getHours(), settings.night_start ?? 22, settings.night_end ?? 7);
  const canvas = <HubCanvas view="idle" start={isoDay(now)} night={inNightHours} onLive={onLive} />;

  const photos = useMemo(() => data?.photos ?? [], [data]);
  photosRef.current = photos;

  // ---- one flip, forwards or back ----
  const flip = useCallback(
    (dir: 1 | -1, withEdward: boolean) => {
      const album = photosRef.current;
      if (album.length < 2 || busy.current) return;
      busy.current = true;
      const s = showRef.current;
      const target = album[(s.index + dir + album.length) % album.length];

      if (withEdward) {
        setPresenting(true);
        later(() => setPresenting(false), 1400);
      }

      const go = () => {
        setShow((cur) => (dir === 1 ? advance(cur, album) : retreat(cur, album)));
        // Only load the upcoming photo once the fade has finished — doing
        // it during the fade is exactly what used to glitch.
        later(() => {
          const list = photosRef.current;
          const parked = queueUpcoming(showRef.current, list);
          setShow(parked);
          const upcoming = list[(parked.index + 1) % list.length] ?? null;
          setArrival((last) =>
            transitionFor(settingsRef.current.transition, upcoming, last) === "slide" ? "slide" : "crossfade",
          );
          // The album came round: deal a new shuffle for the next lap.
          if (dir === 1 && lapDone(lapRef.current, list, parked.index) && (settingsRef.current.order ?? "shuffle") === "shuffle") {
            lapRef.current = newLap();
            keepLap(lapRef.current);
            later(() => void load(), 1000);
          }
          busy.current = false;
        }, FADE_MS + 200);
      };

      // A step back writes its photo into the hidden slot first; give the
      // browser the decoded image before either direction flips.
      const wait = Promise.all([preload(target), new Promise((r) => window.setTimeout(r, withEdward ? 700 : 0))]);
      void wait.then(go);
    },
    [later, load],
  );

  const settingsRef = useRef(settings);
  settingsRef.current = settings;

  // A fixed transition is its own arrival; "mix" re-picks after each flip.
  useEffect(() => {
    if (settings.transition !== "mix") setArrival(settings.transition === "slide" ? "slide" : "crossfade");
  }, [settings.transition]);

  // ---- the slide cycle ----
  const [cycle, setCycle] = useState(0);
  useEffect(() => {
    if (photos.length < 2 || night === "black") return;
    const period = Math.max(5, settings.slide_seconds) * 1000;
    const id = setInterval(() => flip(1, settings.edward_presents), period);
    return () => clearInterval(id);
    // `cycle` restarts the wait after a swipe, so a photo you chose stays its full time.
  }, [photos.length, settings.slide_seconds, settings.edward_presents, night, flip, cycle]);

  // ---- touch: a tap wakes the hub, a swipe turns the page ----
  useEffect(() => {
    router.prefetch("/hub");
    let startX: number | null = null;
    let startY = 0;
    const down = (e: PointerEvent) => {
      startX = e.clientX;
      startY = e.clientY;
    };
    const up = (e: PointerEvent) => {
      if (startX === null) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      startX = null;
      if (Math.abs(dx) > SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.5) {
        flip(dx < 0 ? 1 : -1, false);
        setCycle((c) => c + 1);
      } else {
        spendTap();
        router.replace("/hub");
      }
    };
    const key = () => router.replace("/hub");
    window.addEventListener("pointerdown", down, { passive: true });
    window.addEventListener("pointerup", up, { passive: true });
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("pointerdown", down);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("keydown", key);
    };
  }, [router, flip]);

  const current = visiblePhoto(show);

  // Home opens over the photo that was up when it was touched.
  useEffect(() => {
    if (current) rememberPhoto(photoUrl(current));
  }, [current]);
  useEffect(() => {
    if (!current || !photos.includes(current)) return;
    lapRef.current = lapAt(lapRef.current, current, photos);
    keepLap(lapRef.current);
  }, [current, photos]);

  // Pick the clock's ink from the patch of THIS photo behind it.
  useEffect(() => {
    if (!current) return;
    let stale = false;
    inkForPhoto(photoUrl(current))
      .then((v) => {
        if (!stale) setInk(v);
      })
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [current]);

  const hasPhotos = current !== null;
  const drift = settings.transition === "kenburns" || settings.transition === "mix";
  const info = current ? data?.items?.[current] : undefined;
  const caption = captionFor(info, isoDay(now), !!settings.show_captions);
  const showClock = settings.show_clock !== false;

  if (night === "black") {
    return (
      <div className="hub-screensaver hub-screensaver-black" aria-label="Screen resting. Tap to wake.">
        {canvas}
        <TimerDock />
      </div>
    );
  }

  return (
    <div
      className="hub-screensaver"
      data-transition={arrival}
      data-drift={drift || undefined}
      data-night={night === "dim" || undefined}
    >
      {hasPhotos && (
        <>
          {([0, 1] as const).map((slot) => {
            const name = show.slots[slot];
            if (!name) return null;
            return (
              <div
                key={slot}
                className="hub-slide"
                data-visible={show.active === slot}
                // Exiting slides leave to the left; a slot merely parked
                // with the upcoming photo waits off-screen to the right.
                data-exiting={show.exiting === slot || undefined}
                // Restarts the Ken Burns drift on each new photo rather
                // than letting it continue mid-zoom from the last one.
                data-photo={name}
              >
                <div
                  className="hub-slide-blur"
                  style={{ backgroundImage: `url(${photoUrl(name)})` }}
                />
                <div
                  className="hub-slide-photo"
                  style={{ backgroundImage: `url(${photoUrl(name)})` }}
                />
              </div>
            );
          })}
          <div className="hub-slide-scrim" />
        </>
      )}

      {settings.edward_presents && hasPhotos && night === "off" && (
        <PhotoCompanion presenting={presenting} pushToward={pushDirection(arrival)} />
      )}
      {!settings.edward_presents && hasPhotos && night === "off" && <PhotoCompanion />}

      {showClock && (
        <div className="hub-screensaver-clock" data-ink={ink}>
          <div className="hub-screensaver-time">
            {formatClock(now)}
          </div>
          <div className="hub-screensaver-date">
            {now.toLocaleDateString([], {
              weekday: "long",
              month: "long",
              day: "numeric",
            })}
          </div>
          {nextUp && (
            <div className="hub-screensaver-next">
              Next: {nextUp.title} · {formatClock(new Date(nextUp.start))}
            </div>
          )}
        </div>
      )}

      {note && (
        <div className="hub-screensaver-counter" data-from={note.sender === "edward" ? "edward" : "house"}>
          <span className="hub-screensaver-counter-who">
            {note.sender === "edward" ? "Edward" : note.sender.charAt(0).toUpperCase() + note.sender.slice(1)}
            {note.to !== "both" && note.to !== "everyone" ? ` · for ${note.to.charAt(0).toUpperCase() + note.to.slice(1)}` : ""}
          </span>
          <span className="hub-screensaver-counter-text">{note.body}</span>
        </div>
      )}

      {hasPhotos && (caption || info?.favorite) && (
        <div className="hub-screensaver-caption" data-memory={caption?.memory || undefined}>
          {info?.favorite && <Heart aria-hidden />}
          {caption?.text}
        </div>
      )}

      {data && photos.length === 0 && (
        <div className="hub-screensaver-empty">
          <div className="hub-screensaver-empty-title">No photos yet</div>
          <div className="hub-screensaver-empty-body">
            Add some from a phone: Hub photos, in Edward&apos;s settings.
            {data.skipped_unsupported > 0 && (
              <>
                <br />
                {data.skipped_unsupported} file
                {data.skipped_unsupported > 1 ? "s" : ""} in the album can&apos;t be shown on a screen.
              </>
            )}
          </div>
        </div>
      )}

      <FrameDoodle />
      <FrameTimer />
      <TimerDock />
      {canvas}
    </div>
  );
}
