// Edward, alive on one canvas. The same small contract everywhere he is drawn: named inputs in, a picture out.
// The web calls it from ClayEdward.tsx; the Mac and iPhone apps run the same file in a web view (public/edward/body.html).
//
// His inputs are the ones his old rig had (lib/edwardBody.ts, BodyContract.swift), so every surface that could move him
// still can. `shape` is new: a shape he made himself, worn until it is taken off.
import { Clay } from "./engine.js";
import { faceOf, lively } from "./faces.js";
import { BEATS, BEAT_MS, GAZES, LOCOMOTIONS, MOODS, PROPS, pebble } from "./pebble.js";

/** The box: 72 × 76 of the poster's units (lib/edwardBox.ts ARTBOARD), his feet at 53 from the top, 14.9 units to one of his. */
export const UNIT = 14.9;
const SPAN = 76 / UNIT / 2;
const MID = 0.0055 + (2 * (53 / 76) - 1) * SPAN;

const LISTS = { mood: MOODS, beat: BEATS, gaze: GAZES, locomotion: LOCOMOTIONS, prop: PROPS };
const GAZE_LOOK = { left: [-0.85, 0], right: [0.85, 0], up: [0, 0.8], down: [0, -0.8] };

// What a worn shape's face does while he is in each mood, and for the beats that change it.
const SHAPE_MOOD = { idle: "idle", think: "think", work: "work", listen: "listen", speak: "idle", attention: "want", sleepy: "sleep", resting: "sleep", offline: "sleep" };
const GLAD = new Set(["nod", "wave", "acted", "wiggle", "joyhop", "shimmy"]);

// His skin is pressed once and shared by every Edward on the page, a group of lumps at a time: small things (a hand, a
// joint) get a grain as fine as they need, and dark never smears into pale. The number is a group's grid at detail 76.
// What he can hold is pressed apart too and added on, so picking something up never stops him.
const GROUPS = [
  [/^(chest|belly|head)$/, 62],
  [/^neck$/, 13],
  [/^ear1$/, 20],
  [/^ear-1$/, 20],
  [/^stem$/, 26],
  [/^socket$/, 14],
  [/^bead$/, 15],
  [/^bit$/, 14],
  ...["R", "L"].flatMap((s) => [
    [new RegExp(`^shoulder${s}$`), 14],
    [new RegExp(`^(arm|palm|f1|f2|f3|thumb)${s}$`), 48],
    [new RegExp(`^hip${s}$`), 14],
    [new RegExp(`^sole2?${s}$`), 18],
    [new RegExp(`^(leg|boot|toe)${s}$`), 26],
  ]),
];
const skins = new Map();
function press(prop, only, grid) {
  const lump = new Clay.Lump(pebble({ mood: "idle", locomotion: "idle", prop, bind: true, only, turn: 0 }));
  lump.made("smooth");
  lump.fin = Clay.FINISH.smooth.slice();
  for (let i = 0; i < 4; i++) lump.move(0.016);
  return Clay.bindTo(lump, grid);
}
const glue = (lists, C) => {
  const out = new C(lists.reduce((n, l) => n + l.length, 0));
  let at = 0;
  for (const l of lists) {
    out.set(l, at);
    at += l.length;
  }
  return out;
};
/** Skins made into one. `ids[i]` says which of his lumps each lump of the i-th skin is; `n` how many he has. */
function join(list, ids, n) {
  let past = 0;
  const inks = [];
  const ix = [];
  const id = [];
  list.forEach((s, i) => {
    ids[i].forEach((to, from) => (inks[to] = s.inks[from]));
    ix.push(s.ix.map((v) => v + past));
    id.push(s.id.map((v) => ids[i][v]));
    past += s.nv;
  });
  const all = (k) => glue(list.map((s) => s[k]), Float32Array);
  return { ...list[0], v: all("v"), v0: all("v0"), w: all("w"), at: all("at"), ix: glue(ix, Uint32Array), id: glue(id, Uint8Array), inks, nv: past, ni: ix.reduce((c, l) => c + l.length, 0), n };
}
const names = (only) => pebble({ mood: "idle", locomotion: "idle", bind: true, only }).parts.map((p) => p.id);
function bare(detail) {
  const key = `body/${detail}`;
  let skin = skins.get(key);
  if (!skin) {
    const all = names("body");
    const ids = GROUPS.map(([only]) => names(only).map((id) => all.indexOf(id)));
    skins.set(key, (skin = join(GROUPS.map(([only, grid]) => press("none", only, Math.max(9, Math.round((grid * detail) / 76)))), ids, all.length)));
  }
  return skin;
}
/** His bare skin at this fineness, pressed here (a worker's job on a slow machine: seconds on the kitchen Pi). */
export const pressSkin = (detail) => bare(detail);
/** The skin a worker pressed: nobody on this page has to press it again. */
export const giveSkin = (detail, skin) => void skins.set(`body/${detail}`, skin);
function skinFor(prop, detail) {
  const body = bare(detail);
  if (prop === "none") return body;
  const key = `${prop}/${detail}`;
  let skin = skins.get(key);
  if (!skin) {
    const held = press(prop, "held", 40);
    skins.set(key, (skin = join([body, held], [body.inks.map((_, i) => i), held.inks.map((_, i) => body.n + i)], body.n + held.n)));
  }
  return skin;
}

export class ClayFigure {
  /** @param {HTMLCanvasElement} canvas  @param {{detail?: number, scale?: number, fps?: number, calm?: number, ground?: {walk?: number, run?: number}}} options `calm`: pictures a second while he only breathes; `ground`: how fast the host moves him, in units of his 144 × 152 stage a second */
  constructor(canvas, options = {}) {
    this.canvas = canvas;
    this.detail = options.detail || 76;
    this.scale = options.scale;
    this.gap = options.fps ? 1000 / options.fps : 0;
    this.calm = options.calm ? 1000 / options.calm : 0;
    this.stirred = 0;
    this.nap = 0;
    this.state = { mood: "idle", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", handsDown: false, left: false, mouth: 0, level: 0, live: true, turn: null, ground: { walk: (options.ground?.walk || 0) / (UNIT * 2), run: (options.ground?.run || 0) / (UNIT * 2) } };
    this.lump = new Clay.Lump(pebble(this.state));
    this.lump.made("smooth");
    this.lump.fin = Clay.FINISH.smooth.slice();
    this.lump.t = 0;
    this.lump.nb = 1e9; // blinks are asked for
    this.painter = Clay.mesher(canvas);
    this.shape = null;
    /** Nothing under him to throw a shadow on: he sits on a word. */
    this.noShadow = Boolean(options.noShadow);
    this.playing = false;
    this.last = 0;
    this.onError = null;
    this.tick = this.tick.bind(this);
  }

  /** One input by name: a number is an index into its list, as the old rig took it; a word is itself. */
  setInput(name, value) {
    const list = LISTS[name];
    if (list) value = typeof value === "number" ? list[value] || list[0] : list.includes(value) ? value : list[0];
    if (name === "beat") {
      if (value !== "none") this.fire(value);
      return;
    }
    if (name === "mouth" || name === "level") value = Math.max(0, Math.min(1, value / 100));
    if (this.state[name] === value) return;
    this.state[name] = value;
    this.stirred = this.lump.t;
    this.wake();
    // Someone's pointer came onto him: he looks up, glad (pebble.js), if he hasn't only just done it. A shape gives a nod.
    if (name === "hover" && value && !(this.lump.t - this.state.greeted < 8)) {
      this.state.greeted = this.lump.t;
      this.lump.bl = 0;
      if (this.shape && this.state.mood === "idle") this.fire("nod");
    }
    if (name === "gaze") this.lump.gaze = GAZE_LOOK[value] || null;
  }

  /** `blink`, `spin` (a full turn; asked again while he turns, one more), or a beat. */
  fire(name) {
    this.wake();
    if (name === "blink") this.lump.bl = 0;
    else if (name === "spin") this.spins = Math.min(2, (this.spins || 0) + 1);
    else if (BEATS.includes(name) && name !== "none") {
      this.state.beat = name;
      this.state.beatAt = this.lump.t;
      this.stirred = this.lump.t + BEAT_MS[name] / 1000;
      if (this.shape) this.lump.poke();
    }
  }

  /** Become a shape he made (null: himself again). Returns what the reader had to put right. */
  wear(shape) {
    const key = shape ? JSON.stringify(shape) : null;
    if (key === this.shapeKey) return [];
    this.shapeKey = key;
    this.settled = null;
    this.stirred = this.lump.t + 2; // he melts into it
    this.wake();
    if (!shape) {
      this.shape = null;
      this.lump.go(pebble(this.state));
      this.lump.made("smooth");
      return [];
    }
    const read = Clay.read(shape);
    this.shape = read;
    this.lump.made("smooth");
    this.lump.go(read);
    return read.notes || [];
  }

  /** A face of his own (faces.js faceOf), over whatever he does and whatever he wears; null: it follows him again. */
  setFace(spec) {
    const face = spec ? faceOf(spec) : null;
    if (face === this.state.face) return;
    this.state.face = face;
    this.faced = this.lump.t;
    this.stirred = this.lump.t + 0.6;
    if (this.shape && face) this.lump.bl = 0;
    this.wake();
  }

  /** How much of his 144 × 152 stage a worn shape fills: the y of its top, half its width, and how far it comes below his
   * feet's line. null: himself. */
  outline() {
    const box = this.shape?.box;
    return box ? { headTop: 106 - box[1] * UNIT * 2, halfWidth: box[0] * UNIT * 2, below: box[2] * UNIT * 2 } : null;
  }

  /** Move him on by dt seconds without drawing. */
  step(dt) {
    const { lump: l, state } = this;
    if (this.shape) {
      const on = l.t - state.beatAt < (BEAT_MS[state.beat] || 0) / 1000;
      l.feel(on && GLAD.has(state.beat) ? "happy" : on && state.beat === "perk" ? "wonder" : SHAPE_MOOD[state.mood]);
      const face = state.face || l.ft.slice(9);
      if (state.face || state.mouth > 0.02) lively(face, l.t, l.t - (this.faced ?? -9), state.mouth, state.hover ? 1 : 0.3).forEach((v, i) => (l.ft[9 + i] = v));
      l.ink = state.mood === "offline" ? "#66727f" : state.handsDown || state.mood === "attention" ? "amber" : "light";
    } else l.ink = l.shape.rig.ink;
    if (!this.shape && state.gaze === "none") l.gaze = l.shape.rig.eyes;
    l.step(dt);
    if (!this.shape && l.shape.rig.blink) {
      l.shape.rig.blink = false;
      if (l.bl > 0.35) l.bl = 0; // people blink as they look away
    }
    if (!this.shape && !l.fresh) l.sq = l.shape.rig.squash; // he gives a little as he lands
    if (this.spins) {
      this.spun = (this.spun || 0) + dt / (0.55 + 0.4 * this.spins);
      if (this.spun >= 1) this.spins = this.spun = 0;
    }
  }

  draw() {
    const l = this.lump;
    const view = l.view;
    if (this.spins) {
      const u = this.spun;
      l.view = [view[0] + 360 * this.spins * u * u * (3 - 2 * u), view[1]];
    }
    try {
      this.press(l);
    } finally {
      l.view = view;
    }
  }

  press(l) {
    const options = { cover: true, span: SPAN, mid: MID, scale: this.scale, low: 1 };
    if (this.noShadow || this.state.locomotion === "fall") options.shadow = 0; // nothing under him to throw it on
    const rig = l.shape.rig;
    const melting = l.age < (rig ? 0.9 : 2.2) && l.fresh;
    if (this.exact) options.grid = this.detail; // a still: pressed for this very pose
    else if (melting) options.grid = Math.min(rig ? 56 : 44, this.detail); // his antenna is thin
    else if (l.shape.rig) options.bound = skinFor(l.shape.rig.carry, this.detail);
    else options.bound = this.settled || (this.settled = Clay.bindTo(l, this.detail));
    this.painter.draw(l, options);
  }

  /** Milliseconds from one picture to the next. Only standing there, breathing, fewer look the same and cost less; a shape
   * with moving parts, and himself busy on his spot (thinking, waiting, a small story), get half as many again; at rest, half as many. */
  pace() {
    const { locomotion, mood } = this.state;
    const still = (locomotion === "idle" || locomotion === "sit") && mood !== "speak" && mood !== "listen" && !this.spins && this.lump.bl > 0.35 && this.lump.t - this.stirred > 1.2;
    const rig = this.lump.shape.rig;
    return this.calm && still ? this.calm * (this.shape || rig?.busy ? 0.67 : rig?.rest ? 2 : 1) : this.gap;
  }

  tick(now) {
    if (!this.playing) return;
    const gap = this.pace();
    if (gap && now - this.last < gap - 2) return this.next(gap - (now - this.last));
    const dt = Math.min(gap > 40 ? 0.1 : 0.05, Math.max(0, (now - this.last) / 1000));
    this.last = now;
    try {
      this.step(dt);
      this.draw();
    } catch (error) {
      this.pause();
      this.onError?.(error);
      return;
    }
    this.next(this.pace());
  }

  /** The next picture, in `wait` ms: asleep until just before it, so a calm Edward leaves the machine alone. */
  next(wait) {
    clearTimeout(this.nap);
    this.nap = 0;
    const ask = () => {
      this.nap = 0;
      this.frame = requestAnimationFrame(this.tick);
    };
    if (wait > 30) this.nap = setTimeout(ask, wait - 8);
    else ask();
  }

  /** Something changed: he answers on the next picture, not after his nap. */
  wake() {
    if (this.playing && this.nap) this.next(0);
  }

  play() {
    if (this.playing) return;
    this.playing = true;
    this.last = performance.now();
    this.frame = requestAnimationFrame(this.tick);
  }

  pause() {
    this.playing = false;
    cancelAnimationFrame(this.frame);
    clearTimeout(this.nap);
    this.nap = 0;
  }

  /** Straight to a settled pose: reduced motion, posters, pictures. */
  settle(seconds = 2.4) {
    for (let i = 0; i < seconds * 60; i++) this.step(1 / 60);
    this.lump.bl = 1;
    this.draw();
  }

  destroy() {
    this.pause();
    this.painter.free?.();
  }
}
