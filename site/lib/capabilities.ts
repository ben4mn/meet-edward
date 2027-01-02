// What Edward can do, and where: the one list the front page reads. Keep it true to the release in this repository.
//
//   included  in this repository, working after setup
//   setup     in this repository, off until you turn it on or connect something
//   original  only in the Edward this one grew from; not in this repository

export type Where = "included" | "setup" | "original";

export const WHERE: Record<Where, { tag: string; title: string; note: string }> = {
  included: { tag: "Included", title: "Included", note: "Works once he is set up." },
  setup: { tag: "Included, you switch it on", title: "You switch it on", note: "In the code, off until you ask for it or connect an account." },
  original: { tag: "Not in this version", title: "Not in this version", note: "Made for the home he grew up in." },
};

export const CAPABILITIES = {
  memory: { where: "included", name: "Memory that knows where he heard it" },
  app: { where: "included", name: "His app in your browser and on your phone" },
  body: { where: "included", name: "A clay body: shapes, faces and moves he picks" },
  wakes: { where: "included", name: "Time of his own, and a journal of what he did with it" },
  pursuits: { where: "included", name: "Goals he works at over days" },
  lessons: { where: "included", name: "Lessons he draws from what you did with his help" },
  runs: { where: "included", name: "One Edward across everything he is doing" },
  computer: { where: "included", name: "His own shell, files and browser" },
  live: { where: "included", name: "Changing his own app while it runs, with undo" },
  interfaces: { where: "included", name: "Answers he draws as small interfaces" },
  night: { where: "included", name: "A nightly tidy of what he knows" },
  surfaces: { where: "included", name: "An iPhone widget and a screen on your Mac he fills himself" },
  pings: { where: "setup", name: "@Edward in iMessage" },
  noticing: { where: "setup", name: "Noticing what matters in messages and mail" },
  voice: { where: "setup", name: "Live voice" },
  calls: { where: "setup", name: "Phone calls" },
  chrome: { where: "setup", name: "Hands in your own Chrome" },
  mac: { where: "setup", name: "An app for your Mac, so he can stand by the Dock (you build it with Xcode)" },
  kitchen: { where: "setup", name: "A kitchen touchscreen" },
  evolve: { where: "included", name: "Building changes to his own code, with Claude Code signed in on his Mac" },
  backup: { where: "setup", name: "A backup model for when Claude is out of credit" },
  iphone: { where: "original", name: "An iPhone app of his own (his web app installs on a phone)" },
  home: { where: "original", name: "Apps made for one household" },
} satisfies Record<string, { where: Where; name: string }>;

export type Capability = keyof typeof CAPABILITIES;
