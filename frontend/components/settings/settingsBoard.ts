// The settings page's rows (GET/PATCH /api/settings/board, 2026-12-26). The
// server says what there is, in what words and with which values
// (backend/services/switches_service.py), so a new switch needs no client.
// Pure but for the two fetches; pinned in __tests__/settingsBoard.test.tsx.

import { API_URL, authFetch } from "@/lib/api";
import { SETTINGS_INDEX } from "./settingsIndex";
import { ROOMS, roomFor } from "./settingsRooms";

export interface BoardOption {
  value: string;
  label: string;
  detail: string;
  /** What it sounds like, beside a slider. */
  sample?: string;
}

export interface BoardRow {
  id: string;
  title: string;
  detail: string;
  /** `action` is a button (the Mac app's own rows); `own` a control of this page's. */
  kind: "toggle" | "choice" | "hours" | "link" | "action" | "own";
  value: string | null;
  on: boolean | null;
  /** The value in his words: "10 pm to 7 am". */
  shown: string;
  options: BoardOption[];
  /** What a value beyond the options looks like; null when there is none. */
  custom_hint: string | null;
  default: string | null;
  default_shown: string | null;
  changed: boolean;
  /** Behind "more" in its section. */
  more: boolean;
  link: string | null;
  /** Other words for it: searched, never shown. */
  words: string;
  /** A slider, its options in order: what each end means. */
  ends?: [string, string] | null;
  /** The row it belongs to, and opens with. */
  under?: string | null;
  /** Turned by holding a button: the words for on, and for off. */
  hold?: [string, string] | null;
}

export interface BoardSection {
  id: string;
  title: string;
  detail: string;
  rows: BoardRow[];
  /** The heading it stands under. */
  label?: string;
  /** What it says while closed. */
  shown?: string;
  icon?: string;
  /** The row whose control it opens with. */
  lead?: string | null;
}

/** One change of the last two weeks, by the owner or by Edward. */
export interface BoardChange {
  id: string;
  title: string;
  who: "owner" | "edward";
  at: string;
  from: string;
  from_shown: string;
  to_shown: string;
  /** It is the switch's last change and still holds. */
  undo: boolean;
}

export interface BoardCredit {
  left: number;
  of: number;
  renews_on: string | null;
}

export interface Board {
  asks: string[];
  sections: BoardSection[];
  lately?: BoardChange[];
  credit?: BoardCredit | null;
}

/** What a change answers: the row, and what else on the page it moved. */
export interface ChangedRow extends BoardRow {
  section?: string;
  section_shown?: string | null;
  lately?: BoardChange[] | null;
}

export async function fetchBoard(): Promise<Board> {
  const res = await authFetch(`${API_URL}/api/settings/board`);
  if (!res.ok) throw new Error(`settings ${res.status}`);
  return res.json();
}

/** The row as it now stands. The server's own words when it says no. */
export async function changeSetting(id: string, value: string | boolean | null): Promise<ChangedRow> {
  const res = await authFetch(`${API_URL}/api/settings/board`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, value }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : "The Mac didn't answer.");
  }
  return res.json();
}

export function withRow(board: Board, row: BoardRow): Board {
  return {
    ...board,
    sections: board.sections.map((s) => ({ ...s, rows: s.rows.map((r) => (r.id === row.id ? row : r)) })),
  };
}

/** The board after a change: the row, its closed section's words, the last changes. */
export function withChange(board: Board, now: ChangedRow): Board {
  const { section, section_shown, lately, ...row } = now;
  const next = withRow(board, row);
  return {
    ...next,
    lately: lately ?? next.lately,
    sections: next.sections.map((s) => (s.id === section && section_shown != null ? { ...s, shown: section_shown } : s)),
  };
}

/** What a section opens to: the row that leads it, the rows in sight, how
 *  many wait behind "more", and which rows open inside another. */
export function opened(section: BoardSection, all: boolean) {
  const top = section.rows.filter((r) => !r.under || !section.rows.some((o) => o.id === r.under));
  const lead = top.find((r) => r.id === section.lead) ?? null;
  const rest = top.filter((r) => r !== lead);
  const first = rest.filter((r) => !r.more);
  // One row behind "1 more" is one tap for nothing.
  const hidden = rest.length - first.length > 1 ? rest.length - first.length : 0;
  return { lead, rows: all || !hidden ? rest : first, hidden };
}

export const inside = (section: BoardSection, row: BoardRow): BoardRow[] => section.rows.filter((r) => r.under === row.id);

const HERE = { value: null, on: null, shown: "", options: [], custom_hint: null, default: null, default_shown: null, changed: false, more: false, link: null };
const LOOK: BoardRow = { ...HERE, id: "look", title: "Appearance", detail: "How this app looks", kind: "own", words: "light dark mode theme system colour color" };
const SIGN_OUT: BoardRow = { ...HERE, id: "signout", title: "Sign out", detail: "Only this device", kind: "own", words: "log out logout leave" };
const DEVICE_SECTION: BoardSection = { id: "device", label: "Account and device", title: "This device", detail: "", icon: "phone", rows: [] };
const MAC_SECTION: BoardSection = { id: "mac", label: "Account and device", title: "Edward on this Mac", detail: "Me on your desktop", icon: "laptop", rows: [] };

/** The page as this device has it: its own rows, and in the Mac app the ones
 *  the app answers for (lib/macSettings.ts), each in the section it names. */
export function onThisDevice(board: Board, mac: (BoardRow & { section: string })[] | null): Board {
  const taken = mac?.length ? new Set(["mac", "version"]) : new Set<string>();
  const all = board.sections.some((s) => s.id === "device") ? board.sections : [...board.sections, DEVICE_SECTION];
  const sections = all.flatMap((s) => {
    const rows = s.rows.filter((r) => !taken.has(r.id));
    const own = (mac ?? []).filter((r) => r.section === s.id);
    if (s.id !== "device") return [{ ...s, rows: [...own, ...rows] }];
    const update = own.find((r) => r.id === "mac_version" && r.shown.startsWith("Update"));
    const here = { ...s, shown: update ? "Update ready" : s.shown, title: mac?.length ? "This Mac" : s.title, rows: [...own, LOOK, ...rows, SIGN_OUT] };
    const his = (mac ?? []).filter((r) => r.section === "mac");
    return his.length ? [{ ...MAC_SECTION, shown: his.some((r) => r.id === "mac_show" && r.on === false) ? "Hidden" : "", rows: his }, here] : [here];
  });
  return { ...board, sections };
}

/** Every panel by room, for when the switches can't be read. */
export function panelsOnly(): Board {
  const sections = ROOMS.map((room) => ({
    id: room.id,
    label: "Every page",
    title: room.label,
    detail: room.question,
    icon: room.id,
    rows: SETTINGS_INDEX.filter((i) => roomFor(i.slug) === room.id).map<BoardRow>((i) => ({
      id: i.slug, title: i.title, detail: i.description, kind: "link", value: null, on: null, shown: "", options: [],
      custom_hint: null, default: null, default_shown: null, changed: false, more: false, link: `/settings/${i.slug}`, words: "",
    })),
  }));
  return { asks: [], sections };
}

// Words that say what he wants done, not to what.
const FILLER = new Set(
  "a an and are at be can change do for from have how i in is it let make me more my of off on please set settings should so stop that the to turn up want what when who with you your less".split(" "),
);

const PANEL_WORDS = new Map(SETTINGS_INDEX.map((i) => [i.slug, `${i.title} ${i.description} ${i.keywords ?? ""}`]));

/** The rows an ask is about, best first: a word in the title counts more
 *  than one in the small print. "Be quieter at night" finds quiet hours. */
export function matchRows(board: Board, ask: string): BoardRow[] {
  const all = ask.toLowerCase().split(/[^a-z0-9@']+/).filter(Boolean);
  const said = all.filter((w) => !FILLER.has(w));
  const words = said.length ? said : all;
  const starts = (text: string, w: string) => text.toLowerCase().split(/[^a-z0-9@']+/).some((t) => t.startsWith(w) || (t.length > 3 && w.startsWith(t)));
  return board.sections
    .flatMap((s) => s.rows)
    .map((row, order) => {
      const extra = `${row.words} ${PANEL_WORDS.get(row.id) ?? ""}`;
      const score = words.reduce(
        (n, w) => n + (starts(row.title, w) ? 4 : starts(extra, w) ? 3 : starts(`${row.detail} ${row.shown}`, w) ? 1 : 0), 0);
      return { row, order, score };
    })
    .filter((m) => m.score > 1)
    .sort((a, b) => b.score - a.score || a.order - b.order)
    .slice(0, 8)
    .map((m) => m.row);
}

/** A date without a time, "2027-01-11", as "Jan 11". */
export function dayWords(day: string | null | undefined): string {
  const m = /^\d{4}-(\d{2})-(\d{2})/.exec(day ?? "");
  return m ? `${"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[Number(m[1]) - 1]} ${Number(m[2])}` : "";
}

/** What he is asked, with what it is about: the words alone, in a new chat,
 *  would read as a remark. */
export function askWords(typed: string): string {
  return `About your settings: ${typed.trim()}`;
}

export function hourWords(h: number): string {
  return `${h % 12 || 12} ${h < 12 ? "am" : "pm"}`;
}

/** "22-7" → [22, 7]; null when there are none ("off"). */
export function quietWindow(value: string | null): [number, number] | null {
  const m = /^(\d{1,2})-(\d{1,2})$/.exec(value ?? "");
  return m ? [Number(m[1]), Number(m[2])] : null;
}
