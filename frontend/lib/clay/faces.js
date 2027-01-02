// Edward's face: what each part of it can do, and what he feels with it.
//
// A face is a set of numbers, all 0 when that part does nothing, so any two can be blended and any of them can be his
// own. R and L are the eye on your right and on your left; the two are free of each other, which is where most of the
// life is (a raised brow, a wink, a crooked smile). The engine draws them and gives each part its own spring: brows
// first, then eyes, then the mouth, and the colour in his cheeks last (engine.js QUICK).

/** The numbers in the order the engine takes them, with how far each may go. */
export const PARTS = [
  ["w", 0.02, 0.2], ["h", 0.012, 0.26], ["bend", -0.9, 0.9], ["gap", 0.2, 0.36], // the eyes: half width, half height, curled up (or down), how far apart
  ["mw", 0.02, 0.2], ["curve", -1.2, 1.2], ["open", 0, 1.8], // the mouth: half width, smile, how open
  ["lidR", 0, 1], ["lidL", 0, 1], ["slantR", -1, 1], ["slantL", -1, 1], // a lid coming down over an eye; its slope: + worried, - fierce
  ["cheekR", 0, 1], ["cheekL", 0, 1], ["winkR", 0, 1], ["winkL", 0, 1], // a cheek pushing up under it; shut in a wink
  ["browR", -1, 1.5], ["browL", -1, 1.5], ["tiltR", -1, 1], ["tiltL", -1, 1], // brows: how high; tilted: + the inner end up, - down
  ["brow", 0, 1], ["side", -1, 1], ["skew", -1, 1], ["round", 0, 1], // how much of a brow shows; the mouth to one side, one corner up; round, not a smile
  ["blush", 0, 1], ["tear", 0, 1], ["heart", 0, 1], ["star", 0, 1], // colour in his cheeks, a tear, hearts or stars for eyes
  ["tongue", 0, 1], ["bigR", -0.5, 0.5], ["bigL", -0.5, 0.5], ["shine", 0, 1], // his tongue, one eye bigger than the other, a light in his eyes
];
export const KEYS = PARTS.map(([k]) => k);
const BOTH = { lid: 1, slant: 1, cheek: 1, wink: 1, tilt: 1, big: 1 };

/** Himself, awake and glad to be here. Every other face says only what is different. */
export const CALM = { w: 0.105, h: 0.165, gap: 0.27, mw: 0.1, curve: 0.5 };

// Colour in his cheeks is for being fond, shy, sorry or laughing hard, and it fades (lively): the owner didn't like it always on.
/** What he can feel. `lid`, `slant`, `cheek`, `wink`, `tilt` and `big` alone mean both sides; `brows` is how high both are. */
export const FEELINGS = {
  calm: {},
  // glad, from a little to all of him
  content: { w: 0.13, h: 0.06, bend: 0.55, mw: 0.1, curve: 0.75 },
  happy: { w: 0.135, h: 0.075, bend: 0.62, cheek: 0.1, gap: 0.28, mw: 0.135, curve: 0.85, open: 0.85, tongue: 0.6, brow: 0.7, brows: 0.5, tilt: 0.15 },
  grin: { w: 0.115, h: 0.185, cheek: 0.2, gap: 0.275, mw: 0.14, curve: 0.95, open: 0.8, tongue: 0.4, brow: 0.6, brows: 0.5, shine: 0.4 },
  laugh: { w: 0.14, h: 0.045, bend: 0.8, gap: 0.27, mw: 0.15, curve: 0.8, open: 1.45, tongue: 1, blush: 0.35, brow: 1, brows: 0.9, tilt: 0.35 },
  delighted: { w: 0.13, h: 0.215, cheek: 0.16, gap: 0.285, mw: 0.13, curve: 0.9, open: 1.1, tongue: 0.8, shine: 1, brow: 1, brows: 0.9, tilt: 0.2 },
  excited: { w: 0.135, h: 0.2, star: 1, gap: 0.29, mw: 0.145, curve: 0.9, open: 1.3, tongue: 0.9, brow: 1, brows: 1.1, tilt: 0.1 },
  love: { w: 0.14, h: 0.2, heart: 1, gap: 0.29, mw: 0.1, curve: 0.95, open: 0.4, blush: 0.9, brow: 0.7, brows: 0.9, tilt: 0.4 },
  proud: { w: 0.12, h: 0.15, lid: 0.32, cheek: 0.2, mw: 0.125, curve: 1, brow: 1, brows: 0.9, tilt: 0.1, skew: 0.12 },
  relieved: { w: 0.13, h: 0.035, bend: -0.35, mw: 0.085, curve: 0.55, open: 0.35, brow: 1, brows: 0.7, tilt: 0.75 },
  // playful
  cheeky: { w: 0.12, h: 0.15, lidR: 0.14, lidL: 0.4, cheek: 0.24, mw: 0.115, curve: 0.9, side: 0.55, skew: 0.5, brow: 1, browR: 0.95, browL: 0, tiltR: 0.1, tiltL: -0.25 },
  wink: { w: 0.12, h: 0.17, winkL: 1, cheekR: 0.2, mw: 0.12, curve: 0.95, open: 0.5, side: -0.4, skew: -0.35, tongue: 0.5, brow: 1, browR: 0.8, browL: -0.2 },
  shy: { w: 0.105, h: 0.15, lid: 0.16, slant: 0.35, mw: 0.055, curve: 0.9, side: -0.3, blush: 1, brow: 0.9, brows: 0.5, tilt: 0.7 },
  smug: { w: 0.125, h: 0.13, lid: 0.45, cheek: 0.14, mw: 0.11, curve: 0.8, side: 0.7, skew: 0.65, brow: 1, browR: 0.8, browL: 0.3, tilt: -0.15 },
  // wondering
  curious: { w: 0.118, h: 0.19, bigR: 0.12, bigL: -0.06, lidL: 0.12, mw: 0.05, curve: 0.45, side: 0.25, brow: 1, browR: 1.1, browL: 0.1, tiltR: 0.2, tiltL: -0.15, shine: 0.5 },
  hopeful: { w: 0.125, h: 0.205, gap: 0.28, mw: 0.07, curve: 0.8, open: 0.15, shine: 1, brow: 1, brows: 0.8, tilt: 0.8 },
  puzzled: { w: 0.112, h: 0.16, bigR: 0.14, bigL: -0.1, lidL: 0.28, slantL: -0.2, mw: 0.075, curve: -0.35, side: -0.35, skew: 0.5, brow: 1, browR: 1, browL: -0.35, tiltR: 0.3, tiltL: -0.5 },
  thinking: { w: 0.105, h: 0.145, lid: 0.2, mw: 0.055, curve: 0.1, side: 0.5, skew: 0.25, brow: 1, browR: 0.65, browL: -0.1, tiltR: 0.15, tiltL: -0.3 },
  skeptical: { w: 0.118, h: 0.15, lidL: 0.5, lidR: 0.2, mw: 0.085, curve: -0.2, side: 0.35, skew: -0.45, brow: 1, browR: 1.15, browL: -0.4, tiltR: 0.15, tiltL: -0.35 },
  surprised: { w: 0.122, h: 0.21, gap: 0.285, mw: 0.05, curve: 0.2, open: 0.8, round: 1, brow: 1, brows: 1.15, tilt: 0.1, shine: 0.4 },
  amazed: { w: 0.135, h: 0.235, gap: 0.295, mw: 0.07, curve: 0.15, open: 1.5, round: 1, brow: 1, brows: 1.35, tilt: 0.2, shine: 1 },
  // at it
  focus: { w: 0.115, h: 0.135, lid: 0.26, slant: -0.12, cheek: 0.12, mw: 0.055, curve: 0.3, side: 0.2, brow: 1, brows: -0.15, tilt: -0.3 },
  determined: { w: 0.12, h: 0.16, lid: 0.22, slant: -0.4, cheek: 0.15, mw: 0.1, curve: 0.55, skew: 0.2, brow: 1, brows: 0, tilt: -0.55 },
  effort: { w: 0.13, h: 0.07, lid: 0.25, slant: -0.35, cheek: 0.4, gap: 0.255, mw: 0.095, curve: -0.35, open: 0.25, brow: 1, brows: -0.35, tilt: -0.65 },
  listening: { w: 0.115, h: 0.195, gap: 0.28, mw: 0.065, curve: 0.65, brow: 0.9, browR: 0.8, browL: 0.5, tilt: 0.3, shine: 0.5 },
  // not so good
  worried: { w: 0.112, h: 0.18, lid: 0.1, slant: 0.45, gap: 0.275, mw: 0.075, curve: -0.45, brow: 1, brows: 0.45, tilt: 0.9 },
  sad: { w: 0.11, h: 0.155, lid: 0.26, slant: 0.6, mw: 0.075, curve: -0.75, brow: 1, brows: 0.25, tilt: 1, shine: 0.6 },
  teary: { w: 0.125, h: 0.19, lid: 0.14, slant: 0.6, cheek: 0.14, mw: 0.075, curve: -0.85, open: 0.2, brow: 1, brows: 0.5, tilt: 1, shine: 1, tear: 1 },
  sorry: { w: 0.11, h: 0.16, lid: 0.2, slant: 0.5, mw: 0.06, curve: 0.3, skew: -0.3, brow: 1, brows: 0.5, tilt: 0.95, blush: 0.3 },
  wince: { w: 0.13, h: 0.045, bend: 0.3, slant: -0.3, gap: 0.25, mw: 0.085, curve: -0.5, open: 0.2, skew: 0.2, brow: 1, brows: -0.25, tilt: -0.7 },
  grumpy: { w: 0.12, h: 0.145, lid: 0.36, slant: -0.4, mw: 0.07, curve: -0.6, brow: 1, brows: -0.2, tilt: -0.75 },
  unimpressed: { w: 0.125, h: 0.13, lid: 0.55, mw: 0.075, curve: -0.05, side: 0.2, brow: 1, brows: 0.1 },
  // the day's end
  sleepy: { w: 0.118, h: 0.12, lid: 0.55, slant: 0.18, mw: 0.055, curve: 0.35, brow: 0.8, brows: 0.35, tilt: 0.45 },
  yawn: { w: 0.12, h: 0.026, bend: -0.5, mw: 0.085, curve: 0.15, open: 1.6, round: 1, tongue: 0.7, brow: 1, brows: 0.9, tilt: 0.55 },
  asleep: { w: 0.12, h: 0.026, bend: -0.5, mw: 0.055, curve: 0.35 },
};

/** The names the moves, moods and older surfaces use for some of them. */
const ALSO = { idle: "calm", think: "thinking", work: "focus", listen: "listening", oh: "surprised", wide: "amazed", resting: "asleep" };
const MORE = {
  speak: { mw: 0.1, open: 0.12, brow: 0.5, brows: 0.35 },
  attention: { ...FEELINGS.hopeful, open: 0.45, mw: 0.085 },
  offline: { w: 0.11, h: 0.024, mw: 0.06, curve: 0 },
};

/** A feeling, or a set of his own numbers, as the engine's list. */
function listed(of) {
  const full = { ...CALM, ...of };
  if ("brows" in full) [full.browR, full.browL] = [full.browR ?? full.brows, full.browL ?? full.brows];
  for (const k of Object.keys(BOTH)) if (k in full) for (const s of ["R", "L"]) full[k + s] ??= full[k];
  return PARTS.map(([k, lo, hi]) => Math.max(lo, Math.min(hi, Number.isFinite(+full[k]) ? +full[k] : Math.max(lo, 0))));
}
const named = (name) => FEELINGS[ALSO[name] || name] || MORE[name];
const cache = new Map();
/**
 * What a face says, as numbers: a feeling ("shy"), several of them mixed ("proud + shy", "curious 40% + happy"), or an
 * object with his own numbers (with `of`: a feeling to start from). A share alone is that much of it, the rest calm.
 * null: no such face.
 */
export function faceOf(spec) {
  if (Array.isArray(spec)) return spec;
  if (spec && typeof spec === "object") {
    const { of, ...own } = spec;
    if (!of) return listed(own);
    const from = faceOf(of);
    const to = listed(own);
    const said = new Set(Object.keys(own).flatMap((k) => (k === "brows" ? ["browR", "browL"] : BOTH[k] ? [k + "R", k + "L"] : [k])));
    return from && from.map((v, i) => (said.has(KEYS[i]) ? to[i] : v));
  }
  const key = String(spec || "");
  if (cache.has(key)) return cache.get(key);
  const mix = [];
  for (const part of key.toLowerCase().split(/[+,&]|\band\b/)) {
    const m = /^\s*([a-z ]+?)\s*(?:[*:]?\s*(\d*\.?\d+)\s*(%)?)?\s*$/.exec(part);
    const of = m && named(m[1].replace(/ /g, ""));
    if (!of) {
      mix.length = 0;
      break;
    }
    mix.push([listed(of), m[2] === undefined ? null : Math.min(1, m[2] / (m[3] || m[2] > 1 ? 100 : 1))]);
  }
  let out = null;
  if (mix.length) {
    const calm = listed({});
    const open = mix.filter(([, w]) => w === null).length;
    const told = mix.reduce((n, [, w]) => n + (w || 0), 0);
    const rest = open ? Math.max(0.2, 1 - told) / open : 0;
    const all = told + rest * open;
    const less = all > 1 ? 1 / all : 1;
    out = calm.map((c, i) => c + mix.reduce((n, [list, w]) => n + (w ?? rest) * less * (list[i] - c), 0));
  }
  if (out) for (const k of ["heart", "star"]) out[KEYS.indexOf(k)] = out[KEYS.indexOf(k)] > 0.35 ? 1 : 0; // half a star is a smudge
  if (cache.size < 400) cache.set(key, out);
  return out;
}

const AT = Object.fromEntries(KEYS.map((k, i) => [k, i]));
const sway = (t, every, late = 0) => 0.6 * Math.sin((6.283 * t) / every + late) + 0.4 * Math.sin((6.283 * t) / (every * 0.61) + 2.1 * late + 1);
/**
 * A face that is alive: nobody holds one still. His brows shift, his smile comes and goes a little, a laugh shakes, a
 * heart beats, and while he talks his mouth takes shapes and his brows lean on the words. `since`: how long this face
 * has been on; `mouth`: how loud he is, 0 to 1; `awake`: 0 while he only rests (his face holds still then), 1 when
 * something is up; `pink`: how long his cheeks have been warm. They cool within seconds, however long the face stays.
 */
export function lively(face, t, since, mouth = 0, awake = 1, pink = since) {
  const f = face.slice();
  const by = (k, v) => (f[AT[k]] += v);
  f[AT.blush] *= Math.max(0, Math.min(1, (6 - pink) / 3.5));
  if (f[AT.brow] > 0.2) {
    by("browR", 0.09 * awake * sway(t, 4.7));
    by("browL", 0.09 * awake * sway(t, 5.6, 1.4));
  }
  by("curve", 0.06 * awake * f[AT.curve] * sway(t, 5.2, 0.6));
  by("side", 0.06 * awake * sway(t, 7.3, 2));
  if (f[AT.shine] > 0.3) by("shine", 0.12 * awake * sway(t, 1.3));
  // A laugh comes in bursts, strongest at first
  if (f[AT.open] > 1.2 && f[AT.round] < 0.4) {
    const shake = Math.max(awake, Math.exp(-since * 0.5)) * Math.sin(t * 21) * (0.35 + 0.65 * Math.exp(-since * 0.9)) * (0.55 + 0.45 * Math.sin(t * 2.3));
    by("open", 0.24 * shake);
    by("cheekR", 0.05 * shake);
    by("cheekL", 0.05 * shake);
  }
  for (const k of ["heart", "star"])
    if (f[AT[k]] > 0.4) {
      const beat = Math.max(awake, Math.exp(-since * 0.3)) * Math.max(0, Math.sin(t * 5.6)) ** 6;
      by("bigR", 0.13 * beat);
      by("bigL", 0.13 * beat);
    }
  if (mouth > 0.02) {
    const oo = Math.max(0, sway(t, 0.83, 0.4)); // the vowels: some round, some wide
    f[AT.open] = Math.max(f[AT.open] * 0.4, 1.15 * mouth);
    f[AT.round] = Math.max(f[AT.round], oo * 0.9);
    f[AT.mw] = 0.105 - 0.05 * oo + 0.02 * mouth;
    f[AT.brow] = Math.max(f[AT.brow], 0.6);
    by("browR", 0.55 * mouth);
    by("browL", 0.45 * mouth);
  }
  return f;
}
/** How different two faces are, by what people look at: enough of it, and he goes through a blink. */
export const apart = (a, b) =>
  Math.abs(a[AT.h] - b[AT.h]) * 5 + Math.abs(a[AT.bend] - b[AT.bend]) * 0.6 + Math.abs(a[AT.curve] - b[AT.curve]) * 0.4 + Math.abs(a[AT.heart] - b[AT.heart]) + Math.abs(a[AT.star] - b[AT.star]) + (Math.abs(a[AT.lidR] - b[AT.lidR]) + Math.abs(a[AT.slantR] - b[AT.slantR])) * 0.5;

/** How far his face may reach from the middle of his visor (half width, half height; the glass itself is .545 by .37), and on a shape without one. */
export const ROOM = { visor: [0.5, 0.338], drawn: [0.43, 0.33] };
/** The outermost points of every part a face shows, before it is fitted: as the shader draws them (engine.js eye, brows, mouth, faceInk). */
export function reach(f) {
  const v = (k) => f[AT[k]];
  const out = [];
  const oval = (x, y, a, b) => out.push([x - a, y], [x + a, y], [x, y - b], [x, y + b], [x - a * 0.72, y - b * 0.72], [x + a * 0.72, y - b * 0.72], [x - a * 0.72, y + b * 0.72], [x + a * 0.72, y + b * 0.72]);
  for (const s of ["R", "L"]) {
    const g = s === "R" ? 1 : -1;
    const x = g * v("gap") * 0.72;
    const big = 1 + v("big" + s);
    const [a, b] = [Math.max(0.02, v("w")) * 0.72 * big, Math.max(0.013, v("h") * big)];
    const up = v("bend") * 0.8 * a; // curled: the middle goes up, the ends go down
    out.push([x, 0.02 + b + up], [x, 0.02 - b + up], [x - a, 0.02 - up], [x + a, 0.02 - up]);
    const sign = Math.min(1, Math.max(v("heart"), v("star"))) * 0.178 * big;
    oval(x, 0.02, Math.max(a, sign), Math.max(b * 0.9, sign));
    const show = Math.min(1, Math.max(0, v("brow") * 3));
    const half = 0.074 * (0.55 + 0.45 * v("brow"));
    const rise = Math.abs(Math.sin(v("tilt" + s) * 0.55)) * half;
    const over = Math.max(0.1, v("h") * (1 - 0.5 * v("lid" + s))) + 0.058 + 0.042 * v("brow" + s) + 0.03 + rise * 0.8;
    for (const w of [-half, 0, half]) out.push([(x + w) * show, 0.02 + over * show]);
    const pink = Math.min(1, Math.max(0, v("blush")) * 3);
    oval(g * (v("gap") * 0.72 + 0.135) * pink, -0.13 * pink, 0.09 * pink, 0.05 * pink);
  }
  const wet = Math.min(1, Math.max(0, v("tear")) * 3);
  if (wet) out.push([(v("gap") * 0.72 + v("w") * 0.5) * wet, (-0.05 - Math.max(0.012, v("h"))) * wet]);
  const [open, mw, curl] = [Math.max(0, v("open")), Math.max(0.02, v("mw")), v("curve") * 0.45];
  const [cos, sin] = [Math.cos(v("skew") * 0.42), Math.sin(v("skew") * 0.42)];
  const [mx, my] = [v("side") * 0.055, -0.225];
  const deep = 0.02 + 0.07 * open;
  for (const [x, y] of [[0, -deep - curl * mw], [0, deep - curl * mw], [-mw, curl * mw], [mw, curl * mw], [-mw * 0.7, -deep * 0.72], [mw * 0.7, -deep * 0.72]]) out.push([mx + x * cos - y * sin, my - 0.012 * open + x * sin + y * cos]);
  return out;
}
/**
 * Where to put a face so that all of it stays on his visor, wherever he looks: [aside, up, size]. A big feeling first
 * moves over to make room (raised brows push the rest down), and only then gets a little smaller. It is worked out from
 * the face as it is this very moment, springs and all, so the moments in between stay inside too. `toward` is where the
 * one who looks at him is, as his head sees it: his visor is round, so the side that has turned away has less room, and
 * his face comes round to them a little, as an animator would cheat it.
 */
export function fitFace(f, look = [0, 0], glass = 1, toward = [0, 0, 1]) {
  const pts = reach(f);
  const away = (v) => Math.max(0.3, 1 - 0.55 * Math.max(0, -v / Math.max(0.3, toward[2]) - 0.1)); // how much of its room a side keeps
  const [W, H] = ROOM.visor.map((v, i) => ROOM.drawn[i] + (v - ROOM.drawn[i]) * Math.min(1, Math.max(0, glass)));
  const [L, R, B, T] = [W * away(-toward[0]), W * away(toward[0]), H * away(-toward[1]), H * away(toward[1])];
  let [l, r, b, t] = [0, 0, 0, 0];
  for (const [x, y] of pts) {
    l = Math.min(l, x);
    r = Math.max(r, x);
    b = Math.min(b, y);
    t = Math.max(t, y);
  }
  const k = Math.min(1, (L + R) / (r - l), (B + T) / (t - b));
  const dx = Math.max(-L - k * l, Math.min(R - k * r, look[0] * 0.05));
  const dy = Math.max(-B - k * b, Math.min(T - k * t, look[1] * 0.045));
  // its corners are round: once for the side that is left to him, once for the whole visor
  const within = ([dx, dy, k], cx, cy, w, h) => {
    const m = pts.reduce((n, [x, y]) => Math.max(n, (((k * x + dx - cx) / w) ** 4 + ((k * y + dy - cy) / h) ** 4) ** 0.25), 1);
    return [cx + (dx - cx) / m, cy + (dy - cy) / m, k / m];
  };
  return within(within([dx, dy, k], (R - L) / 2, (T - B) / 2, (L + R) / 2, (B + T) / 2), 0, 0, W, H);
}
