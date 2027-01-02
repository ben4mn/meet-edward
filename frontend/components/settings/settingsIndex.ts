// The Edward tab's index: every panel's slug, title, one-line description,
// icon and search keywords — and nothing that renders a panel. The rail
// (on every settings route), the landing, the rooms and the A–Z page read
// this; only the panel page imports settingsConfig, which adds the render.
// Pinned in __tests__/settingsIndex.test.ts.
//
// Titles and descriptions speak to the owner (docs/design-system-2026-09-25.md
// §6: no "heartbeat", "orchestrator", "MCP" on owner-facing surfaces). The old and
// technical names stay findable through `keywords`, and the pre-redesign
// category through `category` — both searchable, never shown.

import {
  BarChart3,
  Bell,
  Brain,
  Calendar,
  Cpu,
  Database,
  FileText,
  Tag,
  Target,
  TerminalSquare,
  FolderOpen,
  Globe,
  Image as ImageIcon,
  Laptop,
  Lightbulb,
  Mail,
  Phone,
  Sparkles,
  Volume2,
  Zap,
  Ear,
  NotebookPen,
  Library,
  Server,
  type LucideIcon,
} from "lucide-react";
import { ROOM_SLUGS, type RoomId } from "./settingsRooms";

export type SettingsCategory = "core" | "integrations" | "automation" | "system";

export const CATEGORY_LABEL: Record<SettingsCategory, string> = {
  core: "Core",
  integrations: "Integrations",
  automation: "Automation",
  system: "System",
};

export interface SettingsIndexItem {
  slug: string;
  title: string;
  description: string;
  icon: LucideIcon;
  /** Pre-redesign category — searchable, never shown. */
  category: SettingsCategory;
  /** Old or technical names — searchable, never shown. */
  keywords?: string;
}

export const SETTINGS_INDEX: readonly SettingsIndexItem[] = [
  // Mind
  { slug: "thoughts", title: "Thoughts", description: "What I intend, and what each wake did", icon: Brain, category: "core", keywords: "mind wakes intentions" },
  { slug: "journal", title: "Journal", description: "My week: what I noticed and decided", icon: NotebookPen, category: "automation", keywords: "week observations" },
  { slug: "model", title: "Model", description: "Which model I think with", icon: Cpu, category: "core", keywords: "provider claude backup reasoning" },
  { slug: "skills", title: "Skills", description: "What I can use: messages, search, code…", icon: Zap, category: "core", keywords: "integrations tools" },
  { slug: "mcp", title: "Servers", description: "Extra tools I installed for myself", icon: Server, category: "integrations", keywords: "mcp custom servers edward's servers" },
  // Memory
  { slug: "memories", title: "Memories", description: "What I remember, and where it came from", icon: Library, category: "core", keywords: "long-term memory forget" },
  { slug: "documents", title: "Documents", description: "Pages I keep: notes, recipes, my state", icon: FileText, category: "core", keywords: "docs" },
  { slug: "files", title: "Files", description: "Files I saved and files you sent", icon: FolderOpen, category: "system", keywords: "storage uploads" },
  { slug: "databases", title: "Databases", description: "Data tables I keep", icon: Database, category: "system", keywords: "sql tables" },
  // Attention
  { slug: "heartbeat", title: "Listening", description: "What I heard in messages and mail, and what I did", icon: Ear, category: "automation", keywords: "heartbeat triage imessage calendar email" },
  { slug: "notifications", title: "Notifications", description: "What I sent your phone, and what waits on you", icon: Bell, category: "system", keywords: "notifications notification alerts alert push pushes phone sent badge clear approval approve held sends waiting" },
  { slug: "proactive", title: "Proactive", description: "When I wake on my own, and what I keep on people", icon: Sparkles, category: "integrations", keywords: "wakes dossiers" },
  { slug: "gmail", title: "Gmail", description: "Let me read your Gmail", icon: Mail, category: "integrations", keywords: "email google" },
  { slug: "alexa", title: "Alexa", description: "Echo announcements and voice", icon: Volume2, category: "integrations", keywords: "echo speaker" },
  // Work
  { slug: "pursuits", title: "Working on", description: "What I'm looking for and keeping up with over days", icon: Target, category: "automation", keywords: "pursuits pursuit watch watches watching deals deal hunt hunting errand errands price tracking track finds found listings bargain loops goals" },
  { slug: "sessions", title: "Coding sessions", description: "Yours and mine: what's running, waiting or done", icon: TerminalSquare, category: "automation", keywords: "agents claude code sessions orchestrate orchestrator workers helpers" },
  { slug: "calls", title: "Calls", description: "Who I phoned, who rang me, and what was said", icon: Phone, category: "automation", keywords: "phone call calls calling credits minutes left twilio voice phone number dial dialed rang ring transcript voicemail" },
  { slug: "events", title: "Events", description: "Reminders and tasks I have scheduled", icon: Calendar, category: "automation", keywords: "scheduled reminders cron" },
  { slug: "wishlist", title: "Improving myself", description: "What I'm changing about me, and what's next", icon: Lightbulb, category: "automation", keywords: "wishlist wishes wish features evolution evolve self code changes improve" },
  { slug: "usage", title: "Money", description: "What's left to spend, and where it went", icon: BarChart3, category: "system", keywords: "money budget spend spending spent cost costs credit credits grant dollars balance usage tokens fuel quota" },
  // House
  { slug: "locale", title: "Locale", description: "Where you live, and the timezone we keep", icon: Globe, category: "core", keywords: "timezone time zone home city live" },
  { slug: "mac", title: "Edward for Mac", description: "Download the Mac app: me on your desktop", icon: Laptop, category: "system", keywords: "desktop macos dmg download app install macbook" },
  { slug: "version", title: "Version", description: "What you're running, and what's new", icon: Tag, category: "system", keywords: "changelog build update release what's new about" },
  { slug: "hub-photos", title: "Hub Photos", description: "The photos the kitchen screen plays", icon: ImageIcon, category: "system", keywords: "screensaver pi hub album slideshow" },
];

const BY_SLUG = new Map(SETTINGS_INDEX.map((i) => [i.slug, i]));

export function indexItem(slug: string): SettingsIndexItem | undefined {
  return BY_SLUG.get(slug);
}

export function itemsInRoom(room: RoomId): SettingsIndexItem[] {
  return ROOM_SLUGS[room].map((s) => BY_SLUG.get(s)).filter((i): i is SettingsIndexItem => Boolean(i));
}

/** Rows for searchSettings: the old category joins the keywords. */
export function searchableIndex(): Array<SettingsIndexItem & { was: string }> {
  return SETTINGS_INDEX.map((i) => ({ ...i, was: CATEGORY_LABEL[i.category] }));
}
