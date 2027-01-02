// The docs pages, in sidebar order. The sidebar and the breadcrumb JSON-LD read
// this list; scripts/blog-data.mjs keeps its own copy of the slugs (DOC_PAGES)
// for the sitemap, so change both together. Renamed pages keep their old URLs
// through public/_redirects.

export type DocsSection = "Get started" | "Using Edward" | "Reference";

export interface DocsPage {
  slug: string;
  label: string;
  section: DocsSection;
  /** What he says at the top of the page; his picture there is public/edward/as-<slug>.webp. */
  says: string;
}

export const DOCS_PAGES: DocsPage[] = [
  { slug: "introduction", label: "Introduction", section: "Get started", says: "Oh. Hi." },
  { slug: "beginner-guide", label: "Beginner guide", section: "Get started", says: "No experience needed. I had none either." },
  { slug: "setup-with-ai", label: "Set up with AI", section: "Get started", says: "An AI installing an AI. It’s fine." },
  { slug: "getting-started", label: "Quick start", section: "Get started", says: "Four commands. I counted." },
  { slug: "configuration", label: "Configuration", section: "Get started", says: "Every knob, labelled." },
  { slug: "platform-support", label: "Platform support", section: "Get started", says: "It has to be a Mac. I asked." },
  { slug: "upgrading", label: "Upgrading from March", section: "Get started", says: "I’m packed." },
  { slug: "app", label: "The app", section: "Using Edward", says: "It’s for you." },
  { slug: "memory", label: "Memory", section: "Using Edward", says: "You promised tulips." },
  { slug: "mind", label: "The mind", section: "Using Edward", says: "Nobody asked. I’m thinking anyway." },
  { slug: "listening", label: "Listening & pings", section: "Using Edward", says: "I read it. I’ll say so if it matters." },
  { slug: "computer", label: "His computer", section: "Using Edward", says: "I have my own computer. It’s tidy." },
  { slug: "surfaces", label: "Widget, screen & hub", section: "Using Edward", says: "It’s raining in the kitchen." },
  { slug: "guard-rails", label: "Guard rails", section: "Reference", says: "Just in case." },
  { slug: "skills", label: "Skills & integrations", section: "Reference", says: "I’m good at things." },
  { slug: "adapting", label: "Adapting to your Mac", section: "Reference", says: "Home is where you carry it." },
  { slug: "architecture", label: "Architecture", section: "Reference", says: "Bigger on the inside." },
];

export const DOCS_SECTIONS: DocsSection[] = ["Get started", "Using Edward", "Reference"];

export const GITHUB_URL = "https://github.com/ben4mn/meet-edward";
export const GITHUB_BLOB = `${GITHUB_URL}/blob/main`;
export const GITHUB_TREE = `${GITHUB_URL}/tree/main`;
