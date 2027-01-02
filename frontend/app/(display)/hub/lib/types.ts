// Payload shape from GET /api/hub/board. Mirrors services/hub_pet_service.py.

export type CareStatus =
  | "due"
  | "given"
  | "overdue"
  | "missed"
  | "refused"
  | "skipped";

export type CareWindow = "am" | "pm";

export interface FeedingEntry {
  item_id: string | null;
  done: boolean;
  by: string | null;
  at_local: string | null;
  /** Structurally always false — feeding is windowed and never overdue. */
  overdue: boolean;
  /** e.g. "+P" for a probiotic powder that rides in a cat's PM bowl. */
  marker: string | null;
  bundled_item_ids: string[];
}

export interface MedEntry {
  id: string;
  name: string;
  dose: string | null;
  kind: string;
  window: CareWindow | null;
  at_time: string | null;
  status: CareStatus;
  by: string | null;
  at_local: string | null;
  needs_review: boolean;
  minutes_late: number | null;
}

export interface HubPet {
  id: string;
  name: string;
  species: string | null;
  photo_url: string | null;
  feedings: Record<CareWindow, FeedingEntry>;
  meds: MedEntry[];
}

export interface HubAlert {
  pet: string;
  item: string;
  minutes_late: number;
}

export interface HubBoard {
  care_day: string;
  window: CareWindow;
  pets: HubPet[];
  alerts: HubAlert[];
}

// ---- Who is at the hub (GET /api/hub/who) ----

export interface HubWho {
  /** Who was last at the hub; null after 30 minutes idle. */
  person: string | null;
  since: string | null;
  last_seen: string | null;
  /** The household, owner first (EDWARD_HOUSEHOLD). */
  people: string[];
}

// ---- Today ----

export interface CalendarEvent {
  title: string;
  start: string;
  end?: string | null;
  all_day?: boolean;
  kind?: string;
}

export interface CalendarResponse {
  source: string;
  fetched_at: string;
  events: CalendarEvent[];
}

export interface ScheduledEvent {
  id: string;
  description: string;
  next_fire_at: string;
  recurrence_pattern: string | null;
  status: string;
}

// ---- Lists ----

export interface ListItem {
  id: string;
  list_name: string;
  text: string;
  done: boolean;
  created_by: string | null;
  done_by: string | null;
  /** Where in the shop it is (services/hub_list_service.aisle_for). */
  aisle?: string;
}

export interface ListsResponse {
  lists: Record<string, ListItem[]>;
  names: string[];
  aisles?: string[];
  /** What this house keeps buying and does not have down: one-tap chips. */
  usuals?: string[];
}

// ---- The counter: messages, the shared calendar, the video shelf ----

export type MessageKind = "note" | "delivery" | "reminder" | "heads_up";

export interface HubMessage {
  id: string;
  title: string | null;
  body: string;
  kind: MessageKind;
  /** What it is about, when he said so: a name of lib/storyIcons.ts. */
  icon?: string | null;
  /** A name of the household (EDWARD_HOUSEHOLD), or "everyone". */
  to: string;
  sender: string;
  created_at: string;
  expires_at: string;
  seen_by: string[];
}

export interface HubCalEvent {
  id: string;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  where: string;
  calendar: string;
  /** On the household's shared calendar. */
  shared: boolean;
}

export interface HubCalDay {
  date: string;
  events: HubCalEvent[];
}

export interface HubCalendar {
  start: string;
  days_count: number;
  today: string;
  shared_calendar: string;
  available: boolean;
  reason?: string;
  stale: boolean;
  days: HubCalDay[];
}

export interface HubVideo {
  url: string;
  video_id: string | null;
  title: string | null;
  thumb: string | null;
  played_at: string;
}

// ---- Health ----

export type HealthStatus = "healthy" | "repaired" | "stale" | "unknown" | "problem";

export interface HealthComponent {
  label: string;
  /** A LaunchAgent's service name without the host's prefix ("backend"). */
  name?: string;
  status: HealthStatus;
  detail?: string | null;
  pid?: number | null;
  exit?: number | null;
  pct?: number | null;
}

export interface WatchdogState {
  status: HealthStatus;
  stale: boolean;
  age_minutes: number | null;
  checked_at: string | null;
  problems: string[];
  repairs: string[];
}

export interface HealthResponse {
  overall: HealthStatus;
  watchdog: WatchdogState;
  agents: HealthComponent[];
  components: HealthComponent[];
  /** The LaunchAgent label prefix (EDWARD_LAUNCHD_PREFIX). */
  label_prefix?: string;
  host: string;
  checked_at: string;
}

// ---- Vitals & settings ----

export interface VitalsResponse {
  host: string;
  uptime_seconds: number;
  cpu_pct: number;
  mem_pct: number;
  disk_pct: number;
  model: string;
  tokens_in_today: number;
  tokens_out_today: number;
  cost_today: number;
  convos_today: number;
  memory_count: number;
  docs_count: number;
}

export interface EdwardSettings {
  name: string;
  provider: string;
  model: string;
  temperature: number;
  debug_streaming?: boolean;
  timezone?: string;
}

export interface ModelOption {
  id: string;
  name: string;
}

export interface ModelsResponse {
  providers: Record<string, { available: boolean; models: ModelOption[] }>;
}

// ---- Photo screensaver ----

export interface PhotoInfo {
  name: string;
  favorite: boolean;
  hidden: boolean;
  caption: string;
  tags: string[];
  taken: string | null;
}

export interface PhotosResponse {
  photos: string[];
  /** Per-photo facts for captions (album rewrite, 2026-11-09). */
  items?: Record<string, PhotoInfo>;
  skipped_unsupported: number;
  dir: string;
  dir_present: boolean;
}

// ---- Screensaver settings ----

export type SlideTransition = "crossfade" | "kenburns" | "slide" | "mix";

export interface HubSettings {
  slide_seconds: number;
  transition: SlideTransition;
  edward_presents: boolean;
  order?: "shuffle" | "album" | "newest";
  only?: string;
  show_clock?: boolean;
  show_captions?: boolean;
  memories?: boolean;
  /** Minutes untouched before the slideshow takes over; 0 = never. */
  screensaver_minutes?: number;
  night_mode?: "off" | "dim" | "black";
  night_start?: number;
  night_end?: number;
  show_pets?: boolean;
  /** The town the weather is for; empty = the time zone's city. */
  weather_place?: string;
}

// ---- The one poll (GET /api/hub/live) ----

export interface HubLive {
  at: string;
  /** null when the canvas could not be read this beat (keep what is up). */
  canvas: { content: import("./canvas").CanvasContent | null; commands?: import("./live").HubCommand[] } | null;
  settings?: HubSettings | null;
  messages?: HubMessage[] | null;
  calendar?: HubCalendar | null;
  lists?: ListsResponse | null;
  board?: HubBoard | null;
  /** A part that failed, and why; that part is null and the last good copy stands. */
  errors?: Record<string, string>;
}
