// Slide advance for the photo screensaver.
//
// Two layers, alternating. The rule that keeps it from glitching:
//
//   **A photo in a visible slot is never changed.**
//
// New photos are written only into the hidden slot; visibility flips
// afterwards. The previous implementation derived both layers' images from
// a single `index`, so advancing swapped the outgoing photo at the same
// instant its opacity began to fall — the fade ran on the wrong picture
// and the album appeared to skip a frame.

export interface SlideshowState {
  /** slots[0] and slots[1] are the two stacked layers. */
  slots: [string | null, string | null];
  /** Which slot is currently on screen. */
  active: 0 | 1;
  /** Album position of the photo in the active slot. */
  index: number;
  /**
   * The slot holding the photo that just left the screen, if any.
   *
   * The two hidden states are not the same and the CSS has to tell them
   * apart: a slot that just went hidden must slide out to the LEFT, while
   * a slot parked with the upcoming photo waits off-screen RIGHT. Without
   * the distinction both slides travel the same direction and cross over
   * each other.
   */
  exiting: 0 | 1 | null;
}

const other = (a: 0 | 1): 0 | 1 => (a === 0 ? 1 : 0);

export function initSlideshow(photos: string[]): SlideshowState {
  return {
    slots: [photos[0] ?? null, photos[1] ?? null],
    active: 0,
    index: 0,
    exiting: null,
  };
}

export function advance(s: SlideshowState, photos: string[]): SlideshowState {
  // Nothing to cross-fade to.
  if (photos.length < 2) return s;

  const nextIndex = (s.index + 1) % photos.length;
  const nextActive = other(s.active);

  // The hidden slot already holds photos[nextIndex] (preloaded last time),
  // so flipping is enough to show it. The slot we are leaving keeps the
  // outgoing photo untouched so it can fade out correctly; the upcoming
  // photo is written there only once it is off screen.
  const slots: [string | null, string | null] = [...s.slots] as [
    string | null,
    string | null,
  ];
  slots[nextActive] = photos[nextIndex];

  return { slots, active: nextActive, index: nextIndex, exiting: s.active };
}

/**
 * The photo to write into the hidden slot *after* a transition settles.
 * Kept separate from `advance` so the component can delay it until the
 * fade has finished — writing it during the fade is what caused the
 * original glitch.
 */
export function queueUpcoming(s: SlideshowState, photos: string[]): SlideshowState {
  if (photos.length < 2) return s;
  const upcoming = photos[(s.index + 1) % photos.length];
  const hidden = other(s.active);
  if (s.slots[hidden] === upcoming) return { ...s, exiting: null };

  const slots: [string | null, string | null] = [...s.slots] as [
    string | null,
    string | null,
  ];
  slots[hidden] = upcoming;
  // No longer leaving — it is parked off-screen waiting to come in.
  return { ...s, slots, exiting: null };
}

export function visiblePhoto(s: SlideshowState): string | null {
  return s.slots[s.active];
}

export function hiddenPhoto(s: SlideshowState): string | null {
  return s.slots[other(s.active)];
}

/**
 * Step back one photo (a swipe right on the screensaver). The same rule as
 * `advance`: the previous photo is written into the HIDDEN slot and then
 * visibility flips, so the photo on screen is never swapped under its own
 * fade. `queueUpcoming` re-parks the next photo afterwards.
 */
export function retreat(s: SlideshowState, photos: string[]): SlideshowState {
  if (photos.length < 2) return s;
  const prevIndex = (s.index - 1 + photos.length) % photos.length;
  const nextActive = other(s.active);
  const slots: [string | null, string | null] = [...s.slots] as [string | null, string | null];
  slots[nextActive] = photos[prevIndex];
  return { slots, active: nextActive, index: prevIndex, exiting: s.active };
}

/**
 * A slideshow already showing `current` — used when the album is re-listed
 * (a photo was added from a phone) so the frame does not jump back to the
 * first photo. Falls back to the start when `current` has left the album.
 */
export function startAt(photos: string[], current: string | null): SlideshowState {
  const at = current ? photos.indexOf(current) : -1;
  if (at < 0) return initSlideshow(photos);
  return {
    slots: [photos[at], photos.length > 1 ? photos[(at + 1) % photos.length] : null],
    active: 0,
    index: at,
    exiting: null,
  };
}

export type RealTransition = "crossfade" | "kenburns" | "slide";
const MIX: RealTransition[] = ["kenburns", "crossfade", "slide"];

/**
 * The transition a photo arrives with. "mix" picks one per photo from its
 * name (stable across re-renders, no Math.random in render) and never the
 * one just used.
 */
export function transitionFor(
  setting: RealTransition | "mix",
  photo: string | null,
  last: string | null,
): RealTransition {
  if (setting !== "mix") return setting;
  let h = 0;
  for (const ch of photo ?? "") h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  let pick = MIX[h % MIX.length];
  if (pick === last) pick = MIX[(MIX.indexOf(pick) + 1) % MIX.length];
  return pick;
}

// ---- one time round the album ----
//
// The screensaver comes and goes all day, and it used to deal a new shuffle
// each time: 70 shows in two days, none long enough to get through 128
// photos, so some hardly ever came up (design decision, 2026-12-31). The lap is kept in
// the browser instead, and each show goes on from the last one.

export interface Lap {
  /** The shuffle being played. */
  seed: number;
  /** The photo this lap began on; null until the album answers. */
  from: string | null;
  /** The photo last on screen. */
  at: string | null;
}

const LAP_KEY = "hub.lap";

export function newLap(): Lap {
  return { seed: Math.floor(Math.random() * 100000) + 1, from: null, at: null };
}

export function readLap(): Lap {
  try {
    const l = JSON.parse(window.localStorage.getItem(LAP_KEY) ?? "null") as Partial<Lap> | null;
    if (l && Number.isInteger(l.seed) && (l.seed as number) > 0) {
      return { seed: l.seed as number, from: typeof l.from === "string" ? l.from : null, at: typeof l.at === "string" ? l.at : null };
    }
  } catch {
    /* a fresh lap is fine */
  }
  return newLap();
}

export function keepLap(lap: Lap): void {
  try {
    window.localStorage.setItem(LAP_KEY, JSON.stringify(lap));
  } catch {
    /* this show still plays; the next one starts over */
  }
}

/** `photo` is up. The first one of a lap is where the lap began. */
export function lapAt(lap: Lap, photo: string, photos: string[]): Lap {
  if (!photos.includes(photo)) return lap;
  return { ...lap, from: lap.from ?? photo, at: photo };
}

/** Every photo has had its turn: the next one is where the lap began. When
 *  that one has left the album, the end of the list will do. */
export function lapDone(lap: Lap, photos: string[], index: number): boolean {
  if (photos.length < 2) return false;
  const next = (index + 1) % photos.length;
  return lap.from !== null && photos.includes(lap.from) ? photos[next] === lap.from : next === 0;
}
