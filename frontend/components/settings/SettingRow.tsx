"use client";

// One row of the settings page: a switch, a choice that opens in place, the
// way to a panel, or a control of this device's. Each shows its value, so
// most visits end at a glance. A row that others belong to (a model, and how
// hard it works) opens to all of them.

import React, { useEffect, useId, useState } from "react";
import Link from "next/link";
import { Check, ChevronRight } from "lucide-react";
import { Button, CONTROL, Segment, Switch } from "@/components/ui";
import { signOutStore } from "@/components/layout/shellStores";
import { useThemeMode, type ThemeMode } from "@/lib/themeMode";
import { cn } from "@/lib/utils";
import { HoldButton, NightBar, Stops, type SetValue } from "./SettingControls";
import type { BoardRow } from "./settingsBoard";

export type SetRow = (row: BoardRow, value: string | boolean | null) => Promise<void>;

const LINE = "flex min-h-[56px] w-full items-center gap-3 px-4 py-2.5 text-left";
const TAP = "transition-colors duration-fast hover:bg-surface-3/40 active:bg-surface-3/70";

function Words({ row, open = false }: { row: BoardRow; open?: boolean }) {
  return (
    <span className="min-w-0 flex-1">
      <span className="block text-callout font-medium text-text-primary">{row.title}</span>
      {row.detail ? <span className={cn("mt-0.5 block text-footnote text-text-muted", !open && "line-clamp-2")}>{row.detail}</span> : null}
    </span>
  );
}

function Value({ children }: { children: React.ReactNode }) {
  return <span className="max-w-[44%] flex-none text-right text-footnote text-text-secondary">{children}</span>;
}

/** How hard a model works, as dots beside its name. */
function Dots({ row }: { row: BoardRow }) {
  const at = row.options.findIndex((o) => o.value === row.value);
  return (
    <span className="mt-1 flex justify-end gap-[3px]" role="img" aria-label={row.shown}>
      {row.options.map((o, i) => (
        <i key={o.value} className={cn("h-[5px] w-3 rounded-full", i <= at ? "bg-text-primary" : "bg-surface-3")} />
      ))}
    </span>
  );
}

/** A value beyond the options, in the words the server takes. */
export function OwnValue({ row, set, busy }: { row: BoardRow; set: SetValue; busy: boolean }) {
  const [own, setOwn] = useState("");
  return (
    <form
      className="mt-2 flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (own.trim()) set(own.trim());
        setOwn("");
      }}
    >
      <input
        value={own}
        onChange={(e) => setOwn(e.target.value)}
        placeholder={`Or your own, like ${row.custom_hint}`}
        aria-label={`${row.title}: your own value`}
        autoCapitalize="none"
        autoComplete="off"
        className={cn(CONTROL, "min-h-[44px] min-w-0 flex-1")}
      />
      <Button type="submit" variant="secondary" disabled={busy || !own.trim()}>
        Set
      </Button>
    </form>
  );
}

export function Choices({ row, set, busy, side = false }: { row: BoardRow; set: SetValue; busy: boolean; side?: boolean }) {
  return (
    <div>
      <div role="radiogroup" aria-label={row.title} className={side ? "flex gap-1 rounded-md bg-surface-3 p-1" : "space-y-1.5"}>
        {row.options.map((o) => {
          const on = o.value === row.value;
          return (
            <button
              key={o.value}
              type="button"
              role="radio"
              aria-checked={on}
              disabled={busy}
              onClick={() => !on && set(o.value)}
              className={cn(
                "min-h-[44px] rounded-md text-footnote transition-colors duration-fast",
                side
                  ? cn("min-w-0 flex-1 break-words px-1 text-center font-medium", on ? "bg-surface text-text-primary shadow-e1" : "text-text-secondary")
                  : cn("flex w-full items-center gap-3 px-3.5 py-2 text-left", on ? "bg-text-primary text-primary-bg" : "bg-surface-3/60 text-text-primary hover:bg-surface-3"),
              )}
            >
              {side ? (
                o.label
              ) : (
                <>
                  <span className="min-w-0 flex-1">
                    <span className="block text-callout font-medium">{o.label}</span>
                    {o.detail ? <span className={cn("block", on ? "opacity-75" : "text-text-muted")}>{o.detail}</span> : null}
                  </span>
                  <Check className={cn("h-4 w-4 flex-none", !on && "invisible")} aria-hidden />
                </>
              )}
            </button>
          );
        })}
      </div>
      {row.custom_hint ? <OwnValue row={row} set={set} busy={busy} /> : null}
    </div>
  );
}

export function BackToUsual({ row, set, busy }: { row: BoardRow; set: SetValue; busy: boolean }) {
  if (!row.changed || row.kind === "toggle" || !row.default_shown) return null;
  return (
    <Button variant="ghost" size="sm" disabled={busy} className="-ml-3 mt-1" onClick={() => set(null)}>
      Back to usual: {row.default_shown}
    </Button>
  );
}

const MODES: { value: ThemeMode; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "System" },
];

function Appearance({ row }: { row: BoardRow }) {
  const { mode, setMode } = useThemeMode();
  return (
    <div data-setting={row.id} className="flex flex-col gap-2.5 px-4 py-3 sm:flex-row sm:items-center">
      <Words row={{ ...row, detail: mode === "system" ? "Follows your device" : mode === "light" ? "Light, always" : "Dark, always" }} />
      <Segment<ThemeMode> label={row.title} value={mode} onChange={setMode} options={MODES} className="w-full sm:w-[240px]" />
    </div>
  );
}

/** The control a row opens to. */
export function Control({ row, set, busy }: { row: BoardRow; set: SetValue; busy: boolean }) {
  if (row.kind === "hours") return <NightBar row={row} set={set} busy={busy} />;
  if (row.ends)
    return (
      <>
        <Stops row={row} set={set} busy={busy} />
        {row.custom_hint ? <OwnValue row={row} set={set} busy={busy} /> : null}
      </>
    );
  return <Choices row={row} set={set} busy={busy} />;
}

export function useSet(row: BoardRow, onSet: SetRow): { set: SetValue; busy: boolean; pending: boolean | null } {
  const [busy, setBusy] = useState(false);
  // The switch moves under the finger and goes back if the Mac says no.
  const [pending, setPending] = useState<boolean | null>(null);
  useEffect(() => setPending(null), [row]);
  const set: SetValue = (value) => {
    setBusy(true);
    if (typeof value === "boolean") setPending(value);
    void onSet(row, value).finally(() => {
      setBusy(false);
      setPending(null);
    });
  };
  return { set, busy, pending };
}

/** A row that opens inside another: its control, under its own small name. */
function Under({ row, onSet }: { row: BoardRow; onSet: SetRow }) {
  const { set, busy } = useSet(row, onSet);
  return (
    <div className="mt-4">
      <Control row={row} set={set} busy={busy} />
      <BackToUsual row={row} set={set} busy={busy} />
    </div>
  );
}

export function SettingRow({ row, within = [], onSet, startOpen = false }: { row: BoardRow; within?: BoardRow[]; onSet: SetRow; startOpen?: boolean }) {
  const [open, setOpen] = useState(startOpen);
  const { set, busy, pending } = useSet(row, onSet);
  const body = useId();

  if (row.id === "look") return <Appearance row={row} />;
  if (row.id === "signout")
    return (
      <button type="button" data-setting={row.id} onClick={signOutStore.open} className={cn(LINE, TAP)}>
        <Words row={row} />
      </button>
    );
  if (row.kind === "action" && !row.hold)
    return (
      <div data-setting={row.id} className={LINE}>
        <Words row={row} open />
        <Button variant="secondary" size="sm" disabled={busy || row.on === false} onClick={() => set(true)}>
          {row.shown}
        </Button>
      </div>
    );
  if (row.kind === "link")
    return (
      <Link href={row.link ?? "/settings"} data-setting={row.id} className={cn(LINE, TAP)}>
        <Words row={row} />
        {row.shown ? <Value>{row.shown}</Value> : null}
        <ChevronRight className="h-4 w-4 flex-none text-text-muted" aria-hidden />
      </Link>
    );
  if (row.kind === "toggle" && !row.hold)
    return (
      <div data-setting={row.id} className={LINE}>
        <Words row={row} open />
        <Switch checked={pending ?? row.on === true} disabled={busy} label={row.title} onChange={(next) => set(next)} />
      </div>
    );
  const effort = within.find((r) => r.ends);
  return (
    <div data-setting={row.id}>
      <button type="button" aria-expanded={open} aria-controls={body} onClick={() => setOpen(!open)} className={cn(LINE, TAP)}>
        <Words row={row} open={open} />
        <Value>
          <span key={row.shown} className="set-roll block">
            {row.shown}
          </span>
          {effort ? <Dots row={effort} /> : null}
        </Value>
        <ChevronRight className={cn("h-4 w-4 flex-none text-text-muted transition-transform duration-fast", open && "rotate-90")} aria-hidden />
      </button>
      {open ? (
        <div id={body} className="set-drop px-4 pb-4 pt-1">
          {row.hold ? (
            <HoldButton words={row.hold[row.on ? 1 : 0]} busy={busy} onDone={() => set(!row.on)} />
          ) : (
            <>
              {within.length ? <Choices row={row} set={set} busy={busy} side /> : <Control row={row} set={set} busy={busy} />}
              <BackToUsual row={row} set={set} busy={busy} />
            </>
          )}
          {within.map((r) => (
            <Under key={r.id} row={r} onSet={onSet} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
