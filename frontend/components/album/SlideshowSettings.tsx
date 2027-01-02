"use client";

// How the kitchen screen plays the album: one card, the same for the photo door
// and the owner's Settings panel (GET/PATCH {apiBase}/settings). Every change
// saves at once and shows at once; the sliders save on release, not on
// every pixel.
//
// Leaf imports only (the photo door must not pull framer-motion — which is
// why the switches here are a few lines of CSS and not components/ui/Switch).

import React, { useEffect, useId, useRef, useState } from "react";
import { Card, SectionLabel, Segment } from "@/components/ui/primitives";
import { cn } from "@/components/ui/cn";
import {
  hourLabel,
  sortedTags,
  type AlbumSettings,
  type NightMode,
  type SlideOrder,
  type SlideTransition,
} from "@/lib/album";
import type { AlbumApi } from "./albumApi";

const SLIDER_SAVE_MS = 600;
const HOURS = Array.from({ length: 24 }, (_, h) => h);
const SELECT =
  "h-11 w-full rounded-md border border-border bg-surface-3 px-3 text-[16px] text-text-primary outline-none focus:border-text-muted";

type SliderKey = "slide_seconds" | "screensaver_minutes";

export function SlideshowSettings({
  api,
  tags,
  say,
}: {
  api: AlbumApi;
  tags: Record<string, number>;
  /** A change that did not save is said, not only put back. */
  say: (text: string) => void;
}) {
  const [settings, setSettings] = useState<AlbumSettings | null>(null);
  const onlyId = useId();
  const [sliding, setSliding] = useState<Partial<Record<SliderKey, number>>>({});
  const timers = useRef<Partial<Record<SliderKey, ReturnType<typeof setTimeout>>>>({});

  useEffect(() => {
    let live = true;
    api
      .call("/settings")
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => live && s && setSettings(s))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [api]);

  useEffect(
    () => () => {
      for (const t of Object.values(timers.current)) if (t) clearTimeout(t);
    },
    [],
  );

  const save = async (patch: Partial<AlbumSettings>) => {
    const was = settings;
    setSettings((s) => (s ? { ...s, ...patch } : s));
    const r = await api.send("/settings", "PATCH", patch).catch(() => null);
    if (r?.ok) return setSettings(await r.json());
    if (was) setSettings((s) => (s ? { ...s, ...Object.fromEntries(Object.keys(patch).map((k) => [k, was[k as keyof AlbumSettings]])) } : s));
    say("That didn't save. Try again");
  };

  const slide = (key: SliderKey, value: number) => {
    setSliding((s) => ({ ...s, [key]: value }));
    const pending = timers.current[key];
    if (pending) clearTimeout(pending);
    timers.current[key] = setTimeout(() => {
      setSliding((s) => {
        const rest = { ...s };
        delete rest[key];
        return rest;
      });
      void save({ [key]: value });
    }, SLIDER_SAVE_MS);
  };

  if (!settings) return null;

  const seconds = sliding.slide_seconds ?? settings.slide_seconds;
  const idle = sliding.screensaver_minutes ?? settings.screensaver_minutes ?? 15;
  const only = settings.only ?? "all";
  const tagNames = sortedTags(tags).map(([t]) => t);
  // A chosen tag that no photo carries any more still shows as the choice.
  if (only !== "all" && only !== "favorites" && !tagNames.includes(only)) tagNames.unshift(only);
  const night = settings.night_mode ?? "off";

  return (
    <section aria-label="Slideshow" className="space-y-2">
      <SectionLabel>Slideshow</SectionLabel>
      <Card className="divide-y divide-border p-0">
        <Group>
          <Slider
            label="Seconds per photo"
            shown={`${seconds}s`}
            min={5}
            max={180}
            step={5}
            value={seconds}
            onChange={(v) => slide("slide_seconds", v)}
          />
          <Choice label="Transition">
            <Segment<SlideTransition>
              label="Transition"
              className="[&>button]:whitespace-nowrap [&>button]:px-0.5"
              value={settings.transition}
              onChange={(transition) => save({ transition })}
              options={[
                { value: "crossfade", label: "Crossfade" },
                { value: "kenburns", label: "Ken Burns" },
                { value: "slide", label: "Slide" },
                { value: "mix", label: "Mix" },
              ]}
            />
          </Choice>
        </Group>

        <Group>
          <Choice label="Order">
            <Segment<SlideOrder>
              label="Order"
              value={settings.order ?? "shuffle"}
              onChange={(order) => save({ order })}
              options={[
                { value: "shuffle", label: "Shuffle" },
                { value: "album", label: "Our order" },
                { value: "newest", label: "Newest first" },
              ]}
            />
          </Choice>
          <div className="space-y-2">
            <label htmlFor={onlyId} className="block text-body text-text-primary">
              What to show
            </label>
            <select id={onlyId} value={only} onChange={(e) => save({ only: e.target.value })} className={SELECT}>
              <option value="all">All photos</option>
              <option value="favorites">Favourites only</option>
              {tagNames.length > 0 ? (
                <optgroup label="Only photos tagged">
                  {tagNames.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </optgroup>
              ) : null}
            </select>
          </div>
          <Toggle
            label="“On this day” memories first"
            name="On this day memories first"
            hint="Photos taken on today’s date in other years lead the show."
            on={Boolean(settings.memories)}
            onChange={(memories) => save({ memories })}
          />
        </Group>

        <Group>
          <Toggle label="Clock on photos" on={Boolean(settings.show_clock)} onChange={(show_clock) => save({ show_clock })} />
          <Toggle
            label="Captions on photos"
            on={Boolean(settings.show_captions)}
            onChange={(show_captions) => save({ show_captions })}
          />
          <Toggle
            label="Edward pushes the slides"
            hint="He walks on and nudges each photo along."
            on={Boolean(settings.edward_presents)}
            onChange={(edward_presents) => save({ edward_presents })}
          />
        </Group>

        <Group>
          {/* The counter home is the hub's default; the photos are its screensaver. */}
          <Slider
            label="Photos after nobody touches the screen for"
            shown={idle === 0 ? "Never" : `${idle} min`}
            min={0}
            max={60}
            step={5}
            value={idle}
            onChange={(v) => slide("screensaver_minutes", v)}
          />
          <Choice label="At night">
            <Segment<NightMode>
              label="At night"
              value={night}
              onChange={(night_mode) => save({ night_mode })}
              options={[
                { value: "off", label: "Off" },
                { value: "dim", label: "Dim" },
                { value: "black", label: "Black screen" },
              ]}
            />
          </Choice>
          {night !== "off" ? (
            <div className="grid grid-cols-2 gap-3">
              <HourSelect label="From" value={settings.night_start ?? 22} onChange={(night_start) => save({ night_start })} />
              <HourSelect label="Until" value={settings.night_end ?? 7} onChange={(night_end) => save({ night_end })} />
            </div>
          ) : null}
        </Group>
      </Card>
    </section>
  );
}

function Group({ children }: { children: React.ReactNode }) {
  return <div className="space-y-4 p-4">{children}</div>;
}

function Choice({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2">
      <span className="block text-body text-text-primary">{label}</span>
      {children}
    </div>
  );
}

function Slider({
  label,
  shown,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  shown: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="block space-y-1">
      <span className="flex items-center justify-between gap-3 text-body text-text-primary">
        {label}
        <span className="flex-none tabular-nums text-text-muted">{shown}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={shown}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-11 w-full accent-text-primary"
      />
    </label>
  );
}

function HourSelect({ label, value, onChange }: { label: string; value: number; onChange: (h: number) => void }) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-footnote text-text-muted">
        {label}
      </label>
      <select id={id} value={value} onChange={(e) => onChange(Number(e.target.value))} className={SELECT}>
        {HOURS.map((h) => (
          <option key={h} value={h}>
            {hourLabel(h)}
          </option>
        ))}
      </select>
    </div>
  );
}

/** A whole-row switch: 44px, the row is the target. */
function Toggle({
  label,
  name,
  hint,
  on,
  onChange,
}: {
  label: string;
  /** The accessible name when the label carries typographic quotes. */
  name?: string;
  hint?: string;
  on: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={name ?? label}
      onClick={() => onChange(!on)}
      className="flex min-h-[44px] w-full items-center justify-between gap-4 text-left"
    >
      <span className="min-w-0">
        <span className="block text-body text-text-primary">{label}</span>
        {hint ? <span className="mt-0.5 block text-footnote text-text-muted">{hint}</span> : null}
      </span>
      <span
        aria-hidden
        className={cn(
          "relative h-7 w-12 flex-none rounded-full border transition-colors duration-fast",
          on ? "border-transparent bg-text-primary" : "border-border bg-surface-3",
        )}
      >
        <span
          className={cn(
            "absolute left-0.5 top-1/2 h-[22px] w-[22px] -translate-y-1/2 rounded-full shadow-e1 transition-transform duration-fast ease-out",
            on ? "translate-x-5 bg-primary-bg" : "translate-x-0 bg-text-muted",
          )}
        />
      </span>
    </button>
  );
}
