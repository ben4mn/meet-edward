// The app's version and changelog, shown in Settings → House → Version.
//
// Bump APP_VERSION and add an entry at the TOP of CHANGELOG with each notable
// release. APP_VERSION is baked into the bundle at build time, so the Version
// panel shows what THIS loaded bundle is — compared against the live
// /build-id, that tells you whether your installed PWA is up to date.

export const APP_VERSION = "2.0.0";

export interface ChangelogEntry {
  version: string;
  /** YYYY-MM-DD. */
  date: string;
  title: string;
  items: string[];
}

export const CHANGELOG: ChangelogEntry[] = [
  {
    version: "2.0.0",
    date: "2027-01-01",
    title: "Edward 2.0",
    items: [
      "A clay body he moves himself: he picks his shape, his face and how he carries himself.",
      "One Edward: every chat, text and wake knows what the others are doing, so you hear one voice.",
      "He paces his own wakes and works at goals over days, on his own list and yours.",
      "Today is calmer: one thing at a time, then everything you two did in one list.",
      "Settings on one page, with every switch and its value.",
      "He can answer with an interface he writes, and change this app himself.",
      "Reactions, phone calls, live voice, and a kitchen screen with its own apps.",
      "Improving myself: his own list of changes. He builds, tests and installs them, and tells you after.",
    ],
  },
];
