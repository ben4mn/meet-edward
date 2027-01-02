"use client";

// The panel's own settings: when the photos come back, how they play, night,
// whose weather. And the ways out a screen with no address bar needs: dark,
// reload, and leaving the hub. There is no "Restart Edward" here on purpose:
// the hub shares one password with every other screen in the house.

import { useEffect, useState } from "react";

import { LazyKeyboard } from "../../components/LazyKeyboard";
import { DEVICE_ACTIONS, NOTHING_ARMED, expire, isArmed, tap, type ConfirmState, type DeviceAction } from "../../lib/deviceActions";
import { fetchHubSettings, saveHubSettings } from "../../lib/hubApi";
import type { HubSettings } from "../../lib/types";
import { Segments } from "../Segments";
import { forgetWeather, useWeather } from "../weather";

const YES: [string, string][] = [["on", "On"], ["off", "Off"]];

export function SettingsApp({ onFrame, onDark }: { onFrame: () => void; onDark: () => void }) {
  const weather = useWeather();
  const [s, setS] = useState<HubSettings | null>(null);
  const [failed, setFailed] = useState(false);
  const [town, setTown] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(NOTHING_ARMED);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    fetchHubSettings().then(setS).catch(() => setFailed(true));
  }, []);
  // An armed button nobody follows through on disarms itself.
  useEffect(() => {
    if (!confirm.armed) return;
    const id = setInterval(() => {
      const t = Date.now();
      setNow(t);
      setConfirm((c) => expire(c, t));
    }, 500);
    return () => clearInterval(id);
  }, [confirm.armed]);

  const save = (patch: Partial<HubSettings>) => {
    const was = s;
    setS((p) => (p ? { ...p, ...patch } : p));
    setFailed(false);
    return saveHubSettings(patch).then(setS).catch(() => {
      setS(was);
      setFailed(true);
    });
  };

  const run = (a: DeviceAction) => {
    if (a.kind === "sleep") onFrame();
    if (a.kind === "screen-off") onDark();
    if (a.kind === "reload") window.location.reload();
    if (a.kind === "leave") {
      // Kiosk: this quits Chromium and drops to the desktop. A normal browser
      // refuses to close a window it did not open, so it goes to the app.
      window.close();
      setTimeout(() => {
        window.location.href = "/chat";
      }, 1200);
    }
  };
  const onTap = (a: DeviceAction) => {
    const t = Date.now();
    setNow(t);
    const next = tap(confirm, a.id, a.confirm, t);
    setConfirm(next.state);
    if (next.fire) run(a);
  };

  return (
    <div className="os-app os-settings">
      <header className="os-head"><h1>Settings</h1></header>
      {failed && <p className="os-dim" role="status">That didn&apos;t save. Try again in a minute.</p>}
      {s && (
        <dl>
          <dt>Photos come back after</dt>
          <dd><Segments label="Photos come back after" value={String(s.screensaver_minutes ?? 2)} options={[["1", "1 min"], ["2", "2 min"], ["5", "5 min"], ["15", "15 min"]]} onPick={(v) => save({ screensaver_minutes: Number(v) })} /></dd>
          <dt>Each photo stays</dt>
          <dd><Segments label="Each photo stays" value={String(s.slide_seconds)} options={[["15", "15 sec"], ["30", "30 sec"], ["60", "1 min"], ["300", "5 min"]]} onPick={(v) => save({ slide_seconds: Number(v) })} /></dd>
          <dt>Edward walks the frame</dt>
          <dd><Segments label="Edward walks the frame" value={s.edward_presents ? "on" : "off"} options={YES} onPick={(v) => save({ edward_presents: v === "on" })} /></dd>
          <dt>Captions</dt>
          <dd><Segments label="Captions" value={s.show_captions ? "on" : "off"} options={YES} onPick={(v) => save({ show_captions: v === "on" })} /></dd>
          <dt>At night</dt>
          <dd><Segments label="At night" value={s.night_mode ?? "off"} options={[["off", "As usual"], ["dim", "Dim"], ["black", "Dark"]]} onPick={(v) => save({ night_mode: v as HubSettings["night_mode"] })} /></dd>
          <dt>Weather for</dt>
          <dd><button className="os-pill" onClick={(e) => { e.currentTarget.blur(); setTown(""); }}>{s.weather_place || weather?.place || "Choose a town"}</button></dd>
        </dl>
      )}
      <div className="os-row">
        {DEVICE_ACTIONS.map((a) => (
          <button key={a.id} className="os-pill" data-armed={isArmed(confirm, a.id, now) || undefined} title={a.hint} onClick={() => onTap(a)}>
            {isArmed(confirm, a.id, now) ? a.confirmLabel : a.label}
          </button>
        ))}
      </div>
      {town !== null && (
        <LazyKeyboard title="Weather for which town?" value={town} onChange={setTown} submitLabel="Save" placeholder="chicago" onClose={() => setTown(null)}
          onSubmit={() => {
            const place = town.trim();
            setTown(null);
            if (place) void save({ weather_place: place }).then(forgetWeather);
          }} />
      )}
    </div>
  );
}
