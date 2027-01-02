// The kitchen screen's photo album: types and the pure half of
// components/album/AlbumManager.tsx (__tests__/album.test.ts).
//
// No React and no fetch here, so the photo door and the owner's Settings
// panel share one set of rules: how a photo moves when it is arranged, what
// each filter shows, how the viewer wraps, what a typed tag becomes.

import { getOwnerName } from "./owner";

/** Who added a photo: the owner, or someone through the household photo door. */
export type AlbumPerson = "owner" | "household";

export interface AlbumPhoto {
  name: string;
  favorite: boolean;
  hidden: boolean;
  caption: string;
  tags: string[];
  /** The tags came from the model and nobody has edited them yet. */
  tags_auto: boolean;
  /** "YYYY-MM-DD" when the photo says when it was taken. */
  taken: string | null;
  added: string | null;
  by: AlbumPerson | null;
}

export interface AlbumTagging {
  enabled: boolean;
  running: boolean;
  untagged: number;
}

export interface Album {
  photos: AlbumPhoto[];
  skipped_unsupported: number;
  dir_present: boolean;
  tags: Record<string, number>;
  tagging: AlbumTagging;
}

export type SlideTransition = "crossfade" | "kenburns" | "slide" | "mix";
export type SlideOrder = "shuffle" | "album" | "newest";
export type NightMode = "off" | "dim" | "black";

export interface AlbumSettings {
  slide_seconds: number;
  transition: SlideTransition;
  edward_presents: boolean;
  order: SlideOrder;
  /** "all", "favorites", or a tag. */
  only: string;
  show_clock: boolean;
  show_captions: boolean;
  memories: boolean;
  /** Minutes untouched before the photos take over the hub; 0 = never. */
  screensaver_minutes: number;
  night_mode: NightMode;
  night_start: number;
  night_end: number;
}

export interface UploadRejected {
  name: string;
  reason: string;
}

/** An album answer from an older server (bare names, no tags) still opens. */
export function normalizeAlbum(raw: unknown): Album {
  const r = (raw ?? {}) as Partial<Album> & { photos?: unknown[] };
  const photos = (Array.isArray(r.photos) ? r.photos : []).map((p): AlbumPhoto => {
    const o = (typeof p === "string" ? { name: p } : (p ?? {})) as Partial<AlbumPhoto>;
    return {
      name: String(o.name ?? ""),
      favorite: Boolean(o.favorite),
      hidden: Boolean(o.hidden),
      caption: typeof o.caption === "string" ? o.caption : "",
      tags: Array.isArray(o.tags) ? o.tags.map(String) : [],
      tags_auto: Boolean(o.tags_auto),
      taken: typeof o.taken === "string" ? o.taken : null,
      added: typeof o.added === "string" ? o.added : null,
      by: o.by === "owner" ? "owner" : o.by ? "household" : null,
    };
  });
  const t = (r.tagging ?? {}) as Partial<AlbumTagging>;
  return {
    photos: photos.filter((p) => p.name),
    skipped_unsupported: Number(r.skipped_unsupported) || 0,
    dir_present: r.dir_present !== false,
    tags: r.tags && typeof r.tags === "object" ? r.tags : {},
    tagging: { enabled: Boolean(t.enabled), running: Boolean(t.running), untagged: Number(t.untagged) || 0 },
  };
}

// ---- arranging -----------------------------------------------------------

/** `name` lands right before `before`. The same list back when it is a no-op. */
export function moveBefore(names: string[], name: string, before: string): string[] {
  const from = names.indexOf(name);
  const to = names.indexOf(before);
  if (from < 0 || to < 0 || from === to || from + 1 === to) return names;
  const out = names.filter((n) => n !== name);
  out.splice(out.indexOf(before), 0, name);
  return out;
}

export function moveToFront(names: string[], name: string): string[] {
  const from = names.indexOf(name);
  if (from <= 0) return names;
  return [name, ...names.filter((n) => n !== name)];
}

export function moveToEnd(names: string[], name: string): string[] {
  const from = names.indexOf(name);
  if (from < 0 || from === names.length - 1) return names;
  return [...names.filter((n) => n !== name), name];
}

/** The photos in the order `names` gives; anything unnamed keeps its place after. */
export function orderPhotos(photos: AlbumPhoto[], names: string[]): AlbumPhoto[] {
  const byName = new Map(photos.map((p) => [p.name, p]));
  const out: AlbumPhoto[] = [];
  for (const n of names) {
    const p = byName.get(n);
    if (p) {
      out.push(p);
      byName.delete(n);
    }
  }
  return [...out, ...Array.from(byName.values())];
}

// ---- filtering -----------------------------------------------------------

export type AlbumFilter =
  | { kind: "all" }
  | { kind: "favorites" }
  | { kind: "hidden" }
  | { kind: "by"; who: AlbumPerson }
  | { kind: "tag"; tag: string };

export function filterKey(f: AlbumFilter): string {
  if (f.kind === "tag") return `tag:${f.tag}`;
  return f.kind === "by" ? `by:${f.who}` : f.kind;
}

export function filterPhotos(photos: AlbumPhoto[], f: AlbumFilter): AlbumPhoto[] {
  switch (f.kind) {
    case "favorites":
      return photos.filter((p) => p.favorite);
    case "hidden":
      return photos.filter((p) => p.hidden);
    case "by":
      return photos.filter((p) => p.by === f.who);
    case "tag":
      return photos.filter((p) => p.tags.includes(f.tag));
    default:
      return photos;
  }
}

export interface FilterChip {
  key: string;
  label: string;
  count: number;
  filter: AlbumFilter;
}

export const MAX_TAG_CHIPS = 8;

/** Tags with at least one photo, biggest first (then by name). */
export function sortedTags(tags: Record<string, number>): [string, number][] {
  return Object.entries(tags)
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

export function filterChips(photos: AlbumPhoto[], tags: Record<string, number>, max = MAX_TAG_CHIPS): FilterChip[] {
  const chip = (label: string, filter: AlbumFilter, count: number): FilterChip => ({
    key: filterKey(filter),
    label,
    count,
    filter,
  });
  const favorites = photos.filter((p) => p.favorite).length;
  const hidden = photos.filter((p) => p.hidden).length;
  const people = (["household", "owner"] as const).map((who) => ({ who, n: photos.filter((p) => p.by === who).length }));
  return [
    chip("All", { kind: "all" }, photos.length),
    ...(favorites > 0 ? [chip("Favourites", { kind: "favorites" }, favorites)] : []),
    // Whose is whose, once there is more than one of them.
    ...(people.every((p) => p.n > 0) ? people.map((p) => chip(`From ${whoAdded(p.who)}`, { kind: "by", who: p.who }, p.n)) : []),
    ...sortedTags(tags)
      .slice(0, max)
      .map(([tag, n]) => chip(tag, { kind: "tag", tag }, n)),
    ...(hidden > 0 ? [chip("Hidden", { kind: "hidden" }, hidden)] : []),
  ];
}

// ---- the viewer ----------------------------------------------------------

/** The next index, wrapping. -1 when there is nothing; a photo that is no
 *  longer in the list (index -1) starts from the matching end. */
export function stepIndex(index: number, count: number, delta: 1 | -1): number {
  if (count <= 0) return -1;
  if (index < 0) return delta > 0 ? 0 : count - 1;
  return (index + delta + count) % count;
}

export const SWIPE_MIN_PX = 48;

/** A finger's travel read as next (1), previous (-1) or neither (0). */
export function swipeStep(dx: number, dy: number): 1 | -1 | 0 {
  if (Math.abs(dx) < SWIPE_MIN_PX || Math.abs(dx) < Math.abs(dy) * 1.5) return 0;
  return dx < 0 ? 1 : -1;
}

export function renamePhoto(photos: AlbumPhoto[], previous: string, next: string): AlbumPhoto[] {
  return photos.map((p) => (p.name === previous ? { ...p, name: next } : p));
}

// ---- tags ----------------------------------------------------------------

export const TAG_MAX_LENGTH = 24;

/** What was typed, as a tag: lower case, one space between words, no "#"
 *  or trailing comma. null when nothing is left. */
export function cleanTag(raw: string): string | null {
  const t = raw
    .toLowerCase()
    .replace(/[#,]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, TAG_MAX_LENGTH)
    .trim();
  return t || null;
}

export function addTag(tags: string[], raw: string): string[] {
  const t = cleanTag(raw);
  if (!t || tags.includes(t)) return tags;
  return [...tags, t];
}

export function removeTag(tags: string[], tag: string): string[] {
  return tags.filter((t) => t !== tag);
}

/** 0–100: how much of the batch that was untagged at the start is done. */
export function taggingProgress(atStart: number, untagged: number): number {
  if (atStart <= 0) return 0;
  return Math.round(Math.min(1, Math.max(0, (atStart - untagged) / atStart)) * 100);
}

// ---- words ---------------------------------------------------------------

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** "2025-06-14" → "June 14, 2025". Read as written: a date has no zone. */
export function formatTaken(taken: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(taken ?? "");
  if (!m) return "";
  const month = MONTHS[Number(m[2]) - 1];
  const day = Number(m[3]);
  if (!month || day < 1 || day > 31) return "";
  return `${month} ${day}, ${m[1]}`;
}

export function whoAdded(who: AlbumPerson): string {
  return who === "owner" ? getOwnerName() || "the owner" : "the household";
}

export function factsLine(p: AlbumPhoto): string {
  const taken = formatTaken(p.taken);
  return [taken ? `Taken ${taken}` : "", p.by ? `Added by ${whoAdded(p.by)}` : ""].filter(Boolean).join(" · ");
}

/** What to call a photo out loud: its caption, else the day, else "photo". */
export function spokenName(p: AlbumPhoto): string {
  const taken = formatTaken(p.taken);
  return p.caption || (taken ? `photo from ${taken}` : "photo");
}

// ---- looking back --------------------------------------------------------

export interface PhotoMonth {
  key: string;
  label: string;
  photos: AlbumPhoto[];
}

/** By when they were taken, newest month first; undated ones last. */
export function byMonth(photos: AlbumPhoto[]): PhotoMonth[] {
  const months = new Map<string, AlbumPhoto[]>();
  for (const p of photos) {
    const key = formatTaken(p.taken) ? (p.taken as string).slice(0, 7) : "";
    months.set(key, [...(months.get(key) ?? []), p]);
  }
  return Array.from(months.entries())
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([key, list]) => ({
      key: key || "undated",
      label: key ? `${MONTHS[Number(key.slice(5)) - 1]} ${key.slice(0, 4)}` : "No date",
      photos: [...list].sort((a, b) => (b.taken ?? "").localeCompare(a.taken ?? "")),
    }));
}

export interface AlbumCover {
  photo: AlbumPhoto;
  line: string;
}

/** The photo at the top of the album today: one from this day in another
 *  year when there is one, else a favourite, else any; a new one each day.
 *  `today` is "YYYY-MM-DD" where the page is open. */
export function coverFor(photos: AlbumPhoto[], today: string): AlbumCover | null {
  const showing = photos.filter((p) => !p.hidden);
  if (showing.length === 0) return null;
  const day = Math.floor(Date.parse(`${today}T00:00:00Z`) / 86_400_000) || 0;
  const pick = (list: AlbumPhoto[]) => list[day % list.length];
  const back = showing.filter((p) => p.taken && p.taken.slice(5, 10) === today.slice(5) && p.taken < today);
  if (back.length > 0) {
    const photo = pick(back);
    return { photo, line: `On this day, ${(photo.taken as string).slice(0, 4)}` };
  }
  const loved = showing.filter((p) => p.favorite);
  return loved.length > 0 ? { photo: pick(loved), line: "One of your favourites" } : { photo: pick(showing), line: "From the album" };
}

/** What the other person added since this phone last looked. */
export function newFromOther(photos: AlbumPhoto[], me: AlbumPerson, since: string | null): AlbumPhoto[] {
  const from = since ? Date.parse(since) : NaN;
  if (Number.isNaN(from)) return [];
  return photos.filter((p) => p.by !== null && p.by !== me && p.added !== null && Date.parse(p.added) > from);
}

/** An hour of the day in the app's one clock format: "7 am", "10 pm". */
export function hourLabel(hour: number): string {
  const h = ((Math.round(hour) % 24) + 24) % 24;
  return `${h % 12 || 12} ${h < 12 ? "am" : "pm"}`;
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
