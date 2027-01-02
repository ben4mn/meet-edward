// Settings URLs that outlived their panel (old pushes, notes, bookmarks).
// Each goes to where that work lives now instead of a 404. Pure; pinned in
// __tests__/settingsNotFound.test.tsx.
//
//   evolution → wishlist   ("Improving myself": the changes he makes to himself)
//   dreams,
//   dreaming  → the Memory room (the overnight memory tidy became the
//               `dreaming` panel, then was deleted on 2026-10-25; old
//               pushes and notes still link to its contradiction flags)
//   wakeup    → thoughts   (the wake-up ticks became the mind's wakes)
//   orchestrator → sessions (the dormant Workers panel, retired for the
//               coding sessions in 2026-12-20)

const MOVED: Readonly<Record<string, string>> = {
  evolution: "/settings/wishlist",
  dreams: "/settings/room/memory",
  dreaming: "/settings/room/memory",
  wakeup: "/settings/thoughts",
  orchestrator: "/settings/sessions",
};

export function movedTo(slug: string): string | null {
  return Object.prototype.hasOwnProperty.call(MOVED, slug) ? MOVED[slug] : null;
}
