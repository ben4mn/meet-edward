"use client";

// Settings (2026-12-31, the third page). A short list of
// closed sections, each with its icon and its value; a tap opens one where it
// stands, and the others close. On top, a field that finds a row to change on
// the spot, or hands the ask to Edward (`edward set` changes the same
// switches). Edward's own line holds what changed lately, with Undo.
//
// The rows, their words and the sections are the server's (settingsBoard.ts).
// In the Mac app this is the only settings page: the app's own rows stand
// among them (lib/macSettings.ts).

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowUp, AudioLines, Bell, BookOpen, ChevronRight, Clock, CreditCard, Laptop, List, MapPin, Moon, Search, Smartphone, Sparkles, Wrench,
  type LucideIcon,
} from "lucide-react";
import { EdwardFigure } from "@/components/pane/EdwardFigure";
import { Button, CONTROL, Row, useToast } from "@/components/ui";
import { Pulse } from "@/components/ui/Pulse";
import { handOver } from "@/lib/homeHandoff";
import { useMacSettings } from "@/lib/macSettings";
import { formatRelative } from "@/lib/time";
import { cn } from "@/lib/utils";
import { HealthStrip } from "./HealthStrip";
import { CreditBar, DayOfWakes, NightBar, Stops } from "./SettingControls";
import { BackToUsual, Choices, OwnValue, SettingRow, useSet, type SetRow } from "./SettingRow";
import { SettingsColumn } from "./SettingsPageFrame";
import { waitingOnOwner } from "./edwardHomeModel";
import {
  askWords, changeSetting, fetchBoard, inside, matchRows, onThisDevice, opened, panelsOnly, withChange, withRow,
  type Board, type BoardChange, type BoardCredit, type BoardRow, type BoardSection,
} from "./settingsBoard";
import { SETTINGS_INDEX } from "./settingsIndex";
import { useEdwardTabStatus } from "./useEdwardTabStatus";

const CARD = "overflow-hidden rounded-xl border border-border bg-surface shadow-e1";
const ROWS = "divide-y divide-border";

/** Each section's tile: its picture, its colour, and what it does once as it opens. */
const LOOKS: Record<string, [LucideIcon, string, string]> = {
  moon: [Moon, "#4a55a8", "rock"],
  bell: [Bell, "#c2553f", "ring"],
  wave: [AudioLines, "#2f7fb8", "hop"],
  pin: [MapPin, "#3477d1", "hop"],
  spark: [Sparkles, "#7b5bb5", "turn"],
  book: [BookOpen, "#a8703a", "rock"],
  clock: [Clock, "#4c6b7f", "turn"],
  wrench: [Wrench, "#5f6b7a", "rock"],
  card: [CreditCard, "#1f7a6d", "flip"],
  phone: [Smartphone, "#6b7280", "rock"],
  laptop: [Laptop, "#6b7280", "hop"],
};

/** What Edward does beside the list: nods at a change, dozes while the night is dragged. */
interface Him {
  nods: number;
  asleep: boolean;
  doze: (on: boolean) => void;
}

function useBoard() {
  const [board, setBoard] = useState<Board | null>(null);
  const [failed, setFailed] = useState(false);
  const [nods, setNods] = useState(0);
  const [news, setNews] = useState("");
  const mac = useMacSettings();
  const { toast } = useToast();
  const load = useCallback(() => {
    fetchBoard()
      .then((b) => {
        setBoard(b);
        setFailed(false);
      })
      .catch(() => setFailed(true));
  }, []);
  useEffect(load, [load]);
  const macRows = mac.rows;
  const macChange = mac.change;
  const change = useCallback<SetRow>(
    async (row, value) => {
      try {
        if (macRows?.some((r) => r.id === row.id)) {
          await macChange(row.id, value);
          setNods((n) => n + 1);
          return;
        }
        const now = await changeSetting(row.id, value);
        setBoard((b) => (b ? withChange(b, now) : b));
        setNews(`${now.title}: ${now.shown}`);
        setNods((n) => n + 1);
      } catch (e) {
        toast({ title: `I couldn't change ${row.title.charAt(0).toLowerCase()}${row.title.slice(1)}`, body: e instanceof Error ? e.message : undefined, tone: "bad" });
      }
    },
    [macChange, macRows, toast],
  );
  return { board, failed, load, change, mac: macRows, nods, news };
}

// ---------------------------------------------------------------- a section

/** The control a section opens with. Its row is not listed again below. */
function Lead({ row, credit, change, him }: { row: BoardRow; credit: BoardCredit | null; change: SetRow; him: Him }) {
  const { set, busy } = useSet(row, change);
  const [more, setMore] = useState(false);
  let control: React.ReactNode;
  let other: React.ReactNode = null;
  if (row.kind === "hours") control = <NightBar row={row} set={set} busy={busy} onDrag={him.doze} />;
  else if (row.id === "credit_warn" && credit) {
    control = <CreditBar row={row} credit={credit} set={set} busy={busy} />;
    other = <Choices row={row} set={set} busy={busy} />;
  } else if (row.ends) {
    const sample = (value: string) => {
      if (row.id === "free_time") return <DayOfWakes hours={Number(value)} />;
      const words = row.options.find((o) => o.value === value)?.sample;
      return words ? <p className="mb-3.5 rounded-xl rounded-bl-sm bg-surface-3 px-3.5 py-3 text-body text-text-primary">{words}</p> : null;
    };
    control = <Stops row={row} set={set} busy={busy} under={sample} />;
    if (row.custom_hint) other = <OwnValue row={row} set={set} busy={busy} />;
  } else return <SettingRow row={row} onSet={change} />;
  return (
    <div data-setting={row.id} className="px-4 py-4">
      {row.kind === "hours" ? null : <h3 className="mb-2.5 text-callout font-medium text-text-primary">{row.title}</h3>}
      {control}
      {row.kind === "hours" ? <p className="mt-1 text-footnote text-text-muted">{row.detail}</p> : null}
      <div className="flex flex-wrap gap-x-3">
        <BackToUsual row={row} set={set} busy={busy} />
        {other ? (
          <Button variant="ghost" size="sm" className="-ml-3 mt-1" aria-expanded={more} onClick={() => setMore(!more)}>
            {more ? "Close" : "Other amounts"}
          </Button>
        ) : null}
      </div>
      {more ? <div className="set-drop mt-1">{other}</div> : null}
    </div>
  );
}

function Inside({ section, credit, change, him }: { section: BoardSection; credit: BoardCredit | null; change: SetRow; him: Him }) {
  const [all, setAll] = useState(false);
  const { lead, rows, hidden } = opened(section, all);
  return (
    <div className={cn("set-in border-t border-border", ROWS)}>
      {lead ? <Lead row={lead} credit={credit} change={change} him={him} /> : null}
      {rows.map((r) => (
        <SettingRow key={r.id} row={r} within={inside(section, r)} onSet={change} />
      ))}
      {hidden && !all ? (
        <button
          type="button"
          onClick={() => setAll(true)}
          className="flex min-h-[52px] w-full items-center px-4 text-footnote font-medium text-text-secondary transition-colors duration-fast hover:bg-surface-3/40 active:bg-surface-3/70"
        >
          {hidden} more
        </button>
      ) : null}
    </div>
  );
}

const FOLD_MS = 400;

/** One line that opens where it stands. What is inside leaves once it has closed. */
function Fold({ id, open, onToggle, head, children }: { id: string; open: boolean; onToggle: (id: string) => void; head: React.ReactNode; children: () => React.ReactNode }) {
  const [drawn, setDrawn] = useState(open);
  useEffect(() => {
    if (open) {
      setDrawn(true);
      return;
    }
    const t = setTimeout(() => setDrawn(false), FOLD_MS);
    return () => clearTimeout(t);
  }, [open]);
  return (
    <section data-section={id} className={cn("set-fold group/fold", open && "is-open")}>
      <h3>
        <button
          type="button"
          id={`set-${id}`}
          aria-expanded={open}
          aria-controls={`set-in-${id}`}
          onClick={() => onToggle(id)}
          className="flex min-h-[58px] w-full scroll-mt-20 items-center gap-3 px-3.5 py-2 text-left transition-colors duration-fast hover:bg-surface-3/40 active:bg-surface-3/70"
        >
          {head}
          <ChevronRight className="set-chevron h-4 w-4 flex-none text-text-muted" aria-hidden />
        </button>
      </h3>
      <div id={`set-in-${id}`} role="region" aria-labelledby={`set-${id}`} className="set-room">
        <div className="min-h-0 overflow-hidden">{open || drawn ? children() : null}</div>
      </div>
    </section>
  );
}

function SectionHead({ section }: { section: BoardSection }) {
  const [Icon, colour, move] = LOOKS[section.icon ?? ""] ?? [List, "#6b7280", "rock"];
  return (
    <>
      <span aria-hidden className={cn("set-tile", `does-${move}`)} style={{ background: colour }}>
        <Icon className="h-[19px] w-[19px]" strokeWidth={2} />
      </span>
      <span className="flex-none text-callout font-medium text-text-primary group-[.is-open]/fold:font-semibold">{section.title}</span>
      <span className="set-now min-w-0 flex-1 text-callout font-normal text-text-secondary">
        <span key={section.shown} className="set-roll whitespace-nowrap">
          {section.shown}
        </span>
      </span>
    </>
  );
}

function Group({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="mt-6">
      {label ? <h2 className="mb-2 px-4 text-footnote font-medium text-text-secondary">{label}</h2> : null}
      <div className={cn(CARD, ROWS)}>{children}</div>
    </div>
  );
}

// ---------------------------------------------------------------- Edward

function EdwardHead({ him, news, lately }: { him: Him; news: string; lately: BoardChange[] }) {
  const line = news || (lately.length ? `${lately.length} ${lately.length === 1 ? "thing" : "things"} changed lately` : "Nothing changed lately");
  return (
    <>
      <span aria-hidden className={cn("set-him", him.asleep && "is-night")}>
        <EdwardFigure size={54} variant="bust" mood={him.asleep ? "sleepy" : "idle"} beat={him.nods ? "nod" : null} beatKey={him.nods} glances={false} />
      </span>
      <span className="min-w-0 flex-1 py-2">
        <span className="block text-title3 text-text-primary">Edward</span>
        <span key={line} className="set-roll block truncate text-footnote font-normal text-text-muted">
          {line}
        </span>
      </span>
    </>
  );
}

function Lately({ lately, board, change }: { lately: BoardChange[]; board: Board; change: SetRow }) {
  const rows = board.sections.flatMap((s) => s.rows);
  return (
    <div className="set-in border-t border-border">
      <div className={ROWS}>
        {lately.map((c) => {
          const row = rows.find((r) => r.id === c.id);
          return (
            <div key={`${c.id}-${c.at}`} className="flex min-h-[56px] items-center gap-3 px-4 py-2.5">
              <span className="min-w-0 flex-1">
                <span className="block text-callout font-medium text-text-primary">{c.title}</span>
                <span className="mt-0.5 block text-footnote text-text-muted">
                  Was {c.from_shown}, now {c.to_shown}. {c.who === "edward" ? "I did" : "You did"}, {formatRelative(c.at)}
                </span>
              </span>
              {c.undo && row ? (
                <Button variant="ghost" size="sm" aria-label={`Undo ${c.title}`} onClick={() => void change(row, c.from)}>
                  Undo
                </Button>
              ) : null}
            </div>
          );
        })}
      </div>
      <div className={cn("px-3.5 pb-3.5", lately.length ? "border-t border-border pt-3" : "pt-3.5")}>
        <p className="mb-2 text-footnote font-medium text-text-secondary">How I&apos;m doing</p>
        <HealthStrip />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- search

function Ask({ q, setQ, asks }: { q: string; setQ: (q: string) => void; asks: string[] }) {
  const router = useRouter();
  const [near, setNear] = useState(false);
  const typed = q.trim();
  return (
    <div className="mb-5" onFocus={() => setNear(true)} onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setNear(false)}>
      <form
        role="search"
        className="relative"
        onSubmit={(e) => {
          e.preventDefault();
          if (!typed) return;
          handOver({ text: askWords(typed) });
          router.push("/chat");
        }}
      >
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" aria-hidden />
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") setQ("");
          }}
          placeholder="Search, or say what to change"
          aria-label="Search, or say what to change"
          enterKeyHint="send"
          className={cn(CONTROL, "min-h-[48px] py-3 pl-10 pr-14")}
        />
        {typed ? (
          <button
            type="submit"
            aria-label="Ask Edward"
            className="absolute right-1 top-1/2 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full text-text-primary active:opacity-60"
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-text-primary text-primary-bg">
              <ArrowUp className="h-4 w-4" aria-hidden />
            </span>
          </button>
        ) : null}
      </form>
      {near && !typed && asks.length ? (
        <div className="set-drop flex flex-wrap items-center gap-2 pt-3">
          <span className="text-footnote text-text-muted">You can also just say it:</span>
          {asks.map((a) => (
            <button
              key={a}
              type="button"
              // The field keeps the focus, so the chips are still there to be clicked.
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => setQ(a)}
              className="min-h-[44px] rounded-full bg-surface-3 px-3.5 text-footnote font-medium text-text-primary transition-opacity duration-fast hover:opacity-80 active:opacity-60"
            >
              {a}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function Found({ board, typed, change }: { board: Board; typed: string; change: SetRow }) {
  const router = useRouter();
  const hits = useMemo(() => (typed.length > 1 ? matchRows(board, typed) : []), [board, typed]);
  const all = board.sections.flatMap((s) => s.rows);
  return (
    <div data-setting-hits className="set-in">
      {hits.length ? (
        <div className={cn(CARD, ROWS)} aria-label="Settings that match" role="group">
          {hits.map((r, i) => (
            <SettingRow key={r.id} row={r} within={all.filter((x) => x.under === r.id)} onSet={change} startOpen={i === 0 && hits.length === 1} />
          ))}
        </div>
      ) : null}
      <div className={cn(CARD, "mt-4 p-4")}>
        <p className="text-callout text-text-primary">{hits.length ? "Or leave it to me" : "Nothing by that name. I can still do it."}</p>
        <p className="mt-0.5 text-footnote text-text-muted">I open a chat with your words, make the change and tell you what I did.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Button
            variant="primary"
            onClick={() => {
              handOver({ text: askWords(typed) });
              router.push("/chat");
            }}
          >
            Ask me to do it
          </Button>
          <Link
            href={`/settings/room/memory?q=${encodeURIComponent(typed)}`}
            className="inline-flex min-h-[44px] items-center px-2 text-footnote font-medium text-text-secondary active:opacity-60"
          >
            Look in what I remember
          </Link>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- the page

/** The line under the finger stays where it is while others fold above it. */
function useStandStill(open: string | null) {
  const held = useRef<{ el: HTMLElement; top: number } | null>(null);
  useLayoutEffect(() => {
    const h = held.current;
    held.current = null;
    let box = h?.el.parentElement ?? null;
    while (box && !/auto|scroll/.test(getComputedStyle(box).overflowY)) box = box.parentElement;
    if (!h || !box) return;
    const end = performance.now() + FOLD_MS + 60;
    let frame = 0;
    const hold = () => {
      box!.scrollTop += h.el.getBoundingClientRect().top - h.top;
      if (performance.now() < end) frame = requestAnimationFrame(hold);
    };
    hold();
    // His own scrolling wins.
    const let_go = () => cancelAnimationFrame(frame);
    box.addEventListener("wheel", let_go, { once: true, passive: true });
    box.addEventListener("touchmove", let_go, { once: true, passive: true });
    return let_go;
  }, [open]);
  return (id: string) => {
    const el = document.getElementById(`set-${id}`);
    if (el) held.current = { el, top: el.getBoundingClientRect().top };
  };
}

export function SettingsDashboard() {
  const { board: read, failed, load, change, mac, nods, news } = useBoard();
  const { mindNow } = useEdwardTabStatus();
  const waiting = waitingOnOwner(mindNow) ?? 0;
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [asleep, doze] = useState(false);
  const mark = useStandStill(open);
  // `/settings?open=money`: a link to one section (the Mac's menu uses it).
  const linked = useRef<string | null>(null);
  useEffect(() => {
    linked.current = new URLSearchParams(window.location.search).get("open");
    setOpen(linked.current);
  }, []);

  const board = useMemo(() => {
    const b = read ?? (failed ? panelsOnly() : null);
    if (!b) return null;
    const here = onThisDevice(b, mac);
    const row = waiting ? here.sections.flatMap((s) => s.rows).find((r) => r.id === "notifications") : null;
    if (!row) return here;
    const said = withRow(here, { ...row, shown: `${waiting} waiting on you` });
    return { ...said, sections: said.sections.map((s) => (s.rows.some((r) => r.id === row.id) ? { ...s, shown: `${waiting} waiting` } : s)) };
  }, [read, failed, mac, waiting]);

  // A linked section comes into view, once it is there (the Mac's own rows come after the board).
  useEffect(() => {
    const at = linked.current && document.getElementById(`set-${linked.current}`);
    if (!at) return;
    linked.current = null;
    at.scrollIntoView?.({ block: "start" });
  }, [board]);

  const typed = q.trim();
  const him: Him = { nods, asleep, doze };
  const toggle = (id: string) => {
    mark(id);
    setOpen((was) => (was === id ? null : id));
  };
  const groups = useMemo(() => {
    const out: { label: string; sections: BoardSection[] }[] = [];
    for (const s of board?.sections ?? []) {
      const label = s.label ?? "";
      const last = out[out.length - 1];
      if (last && (last.label === label || !label)) last.sections.push(s);
      else out.push({ label, sections: [s] });
    }
    return out;
  }, [board]);

  return (
    <SettingsColumn width="3xl" className="md:max-w-2xl">
      <h1 className="mb-4 pt-2 font-sans text-title1 text-text-primary">Settings</h1>
      {!board ? (
        <div className="py-16">
          <Pulse center label="Reading my settings" />
        </div>
      ) : (
        <>
          {failed && !read ? (
            <p className="mb-5 text-footnote text-text-secondary" role="status">
              I can&apos;t read my switches right now.{" "}
              <button type="button" onClick={load} className="font-medium text-text-primary underline underline-offset-2">
                Try again
              </button>
            </p>
          ) : null}
          <Ask q={q} setQ={setQ} asks={board.asks} />
          {typed ? (
            <Found board={board} typed={typed} change={change} />
          ) : (
            <>
              {read ? (
                <div className={CARD}>
                  <Fold
                    id="edward"
                    open={open === "edward"}
                    onToggle={toggle}
                    head={<EdwardHead him={him} news={news} lately={read.lately ?? []} />}
                  >
                    {() => <Lately lately={read.lately ?? []} board={read} change={change} />}
                  </Fold>
                </div>
              ) : null}
              {/* Two columns on the open Duo (.fold-open-grid) and up to
                  the md rail (.settings-wide-grid); one everywhere else. */}
              <div className="fold-open-grid settings-wide-grid fold-open-split grid items-start">
                {[groups.slice(0, 1), groups.slice(1)].map((side, i) => (
                  <div key={i} className="min-w-0">
                    {side.map((g) => (
                      <Group key={g.label || g.sections[0].id} label={g.label}>
                        {g.sections.map((s) => (
                          <Fold key={s.id} id={s.id} open={open === s.id} onToggle={toggle} head={<SectionHead section={s} />}>
                            {() => <Inside section={s} credit={board.credit ?? null} change={change} him={him} />}
                          </Fold>
                        ))}
                      </Group>
                    ))}
                  </div>
                ))}
              </div>
              <div className={cn(CARD, "mt-6 px-3")}>
                <Row href="/settings/all" icon={<List aria-hidden />} title="All settings" detail={`Every page, A to Z · ${SETTINGS_INDEX.length}`} />
              </div>
            </>
          )}
        </>
      )}
    </SettingsColumn>
  );
}
