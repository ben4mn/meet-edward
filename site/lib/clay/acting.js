// How Edward acts: key poses made for his own body (a big head, a round belly, short limbs), and what an animator does
// between them. A pose is a flat set of channels, all in the terms of his own trunk, so any two can be blended:
//   x y z      his hips, from where they rest        fwd tw lean   his trunk, degrees
//   hp hy hr   his head: nod, turn, tilt             ex ey         where his eyes go (-1 to 1)
//   R L        each wrist, from his hips             Rf Lf / Rt Lt which way its fingers and its thumb go
//   Rc Lc      how closed it is                      Rl Ll         how far that arm stretches (1 is its length)
//   Ri Li      a pointing finger                     Ru Lu         a thumb that is up
//   fR fL      each foot: out, up, forward, toes down
//   ax ay      his antenna                           turn          which way he stands
// (smoothing borrowed moves made them mush. These are followed as they are written.)

/** Standing there. */
export const REST = {
  x: 0, y: 0, z: 0, fwd: 0, tw: 0, lean: 0, hp: 0, hy: 0, hr: 0, ex: 0, ey: 0, ax: 0.06, ay: 0, turn: -14, jump: 0,
  R: [0.43, 0.04, 0.07], L: [-0.43, 0.04, 0.07], Rf: [0.12, -1, 0.18], Lf: [-0.12, -1, 0.18], Rt: [-0.45, 0, 0.9], Lt: [0.45, 0, 0.9],
  Rc: 0.3, Lc: 0.3, Rl: 1, Ll: 1, Ri: 0, Li: 0, Ru: 0, Lu: 0, fR: [0, 0, 0, 0], fL: [0, 0, 0, 0],
  bit: 0, bu: 0, sit: 0, // the clay in front of him, how far up it is, and how far down he sits
};
const NAMES = Object.keys(REST);

/** What each part waits before it follows the hips, seconds: nothing on a body arrives all at once. */
const LAG = { hp: 0.035, hy: 0.02, hr: 0.05, R: 0.05, L: 0.065, Rf: 0.1, Lf: 0.115, Rt: 0.1, Lt: 0.115, Rc: 0.12, Lc: 0.13, ax: 0.09, ay: 0.09 };

const each = (a, b, f) => (Array.isArray(a) ? a.map((v, i) => f(v, b[i])) : f(a, b));
export const mixed = (a, b, u) => each(a, b, (p, q) => p + (q - p) * u);

/** The same pose the other way round. */
export function mirrored(p) {
  const out = {};
  const flip = (v) => [-v[0], ...v.slice(1)];
  for (const [k, v] of Object.entries(p)) {
    const other = /^[RL]./.test(k) || k === "R" || k === "L" ? (k[0] === "R" ? "L" : "R") + k.slice(1) : k === "fR" ? "fL" : k === "fL" ? "fR" : k;
    out[other] = Array.isArray(v) ? flip(v) : /^(x|tw|lean|hy|hr|ex|ax)$/.test(k) ? -v : v;
  }
  return out;
}

/**
 * A move written as keys: [[seconds, {channel: value}], …]. Each channel has its own keys, eases where it turns back and
 * runs through where it doesn't, and starts and ends where he would have been anyway (`base`).
 */
const tracks = new WeakMap();
export function act(keys, t, long, base) {
  let by = tracks.get(keys);
  if (!by) {
    by = {};
    for (const [at, pose] of keys) for (const k of Object.keys(pose)) if (k !== "face") (by[k] ||= []).push([at, pose[k]]);
    tracks.set(keys, by);
  }
  const out = { ...base };
  for (const [at, pose] of keys) if (pose.face && t >= at - 0.05) out.face = pose.face; // his face gets there first
  for (const [k, list] of Object.entries(by)) {
    const now = t - (LAG[k] || 0);
    // A part that isn't needed yet stays where it is: it sets off half a second before it has to be there.
    const all = list[0][0] > 0.7 ? [[-0.001, base[k]], [list[0][0] - 0.5, base[k]], ...list, [long, base[k]]] : [[-0.001, base[k]], ...list, [long, base[k]]];
    let i = 0;
    while (i < all.length - 2 && now >= all[i + 1][0]) i++;
    const [p0, a, b, p3] = [all[i - 1] || all[i], all[i], all[i + 1], all[i + 2] || all[i + 1]];
    const h = Math.max(1e-3, b[0] - a[0]);
    const u = Math.max(0, Math.min(1, (now - a[0]) / h));
    const curve = (v0, v1, v2, v3) => {
      const slope = (x, y, z, l, r) => ((y - x) * (z - y) <= 0 ? 0 : (2 * (y - x) * (z - y)) / ((y - x) * r + (z - y) * l));
      const s1 = slope(v0, v1, v2, Math.max(1e-3, a[0] - p0[0]), h);
      const s2 = slope(v1, v2, v3, h, Math.max(1e-3, p3[0] - b[0]));
      const u2 = u * u;
      const u3 = u2 * u;
      return (2 * u3 - 3 * u2 + 1) * v1 + (u3 - 2 * u2 + u) * h * s1 + (3 * u2 - 2 * u3) * v2 + (u3 - u2) * h * s2;
    };
    out[k] = Array.isArray(a[1]) ? a[1].map((_, n) => curve(p0[1][n], a[1][n], b[1][n], p3[1][n])) : curve(p0[1], a[1], b[1], p3[1]);
  }
  return out;
}

/**
 * From one thing he does to the next without a cut: what is left of the last pose dies away under the new one.
 * `key` names what he is doing; when it changes, the difference is carried over.
 */
export function carrier() {
  let key = null;
  let last = null;
  let left = null;
  let since = 0;
  let over = 0.4;
  return (name, pose, dt, long = 0.4) => {
    if (!name) return (key = last = left = null);
    since += dt;
    if (name !== key) {
      if (last) left = Object.fromEntries(NAMES.map((k) => [k, each(last[k], pose[k], (a, b) => a - b)]));
      key = name;
      since = 0;
      over = long;
    }
    const out = {};
    for (const k of NAMES) {
      const u = Math.max(0, Math.min(1, (since - (LAG[k] || 0)) / over));
      const w = left ? 1 - u * u * u * (u * (u * 6 - 15) + 10) : 0;
      out[k] = w ? each(pose[k], left[k], (a, b) => a + b * w) : pose[k];
    }
    return (last = out);
  };
}

// ---- moves, second by second

const UP = { Rf: [0.05, 1, 0.12], Rt: [-1, 0, 0.1], Rc: 0 };

/** A wave: a dip, the arm thrown up, three swings from the elbow with the wrist behind them, and a hand that drops. */
export const WAVE = [
  // Oh, it's you: his eyes go wide and he lifts a little.
  [0.0, { face: "surprised" }],
  [0.1, { y: 0.02, hp: -5, hr: 0, x: 0, lean: 0, tw: 0 }],
  // Down into it, eyes shut with the effort.
  [0.26, { face: "delighted", y: -0.085, x: 0.035, lean: -4, hp: 9, hr: -5, tw: -8, R: [0.37, 0.02, 0.22], Rc: 0.75, Rf: [-0.1, -0.7, 0.7], L: [-0.4, 0.05, 0.0], ax: 0.0, Rl: 1 }],
  // And up, everything he has, onto one leg.
  [0.52, { face: "grin", y: 0.045, x: -0.1, lean: 9, hp: -8, hr: 15, hy: 6, tw: 8, R: [0.78, 0.56, 0.14], ...UP, Rf: [0.35, 1, 0.1], L: [-0.5, 0.12, -0.02], Lc: 0.05, Rl: 1.46, fR: [0.03, 0.03, 0, 20] }],
  [0.68, { y: -0.012, R: [0.68, 0.56, 0.15], Rf: [-0.45, 1, 0.12], hr: 9, lean: 6.5 }],
  [0.85, { face: "happy", y: 0.03, R: [0.85, 0.53, 0.13], Rf: [0.62, 1, 0.12], hr: 15.5, lean: 9 }],
  [1.02, { y: -0.008, R: [0.69, 0.55, 0.15], Rf: [-0.42, 1, 0.12], hr: 10, lean: 6.5, hy: 6 }],
  [1.19, { y: 0.02, x: -0.09, R: [0.82, 0.54, 0.13], Rf: [0.5, 1, 0.12], Rt: [-1, 0, 0.1], hr: 14, lean: 8, hp: -6, tw: 6, Rl: 1.44, Rc: 0, fR: [0.03, 0.02, 0, 16] }],
  // The arm drops; he bobs, pleased with himself.
  [1.42, { face: "wink", y: -0.045, x: 0.02, lean: -2, hr: -5, hp: 5, R: [0.5, 0.0, -0.02], Rf: [0.35, -1, -0.15], Rc: 0.5, L: [-0.42, 0.02, 0.12], Rl: 1, fR: [0, 0, 0, 0] }],
  [1.54, { y: 0.012, hp: -2 }],
];

// What his hands do while he talks. Each is a thing he means: here, you, this big, who knows, one more thing.
const palm = (g) => ({ f: [g * 0.5, 0.3, 0.8], t: [g * 0.9, 0.15, -0.2] });
const hand = (id, p, f, t, c, more = {}) => ({ [id]: p, [id + "f"]: f, [id + "t"]: t, [id + "c"]: c, ...Object.fromEntries(Object.entries(more).map(([k, v]) => [id + k, v])) });
export const TALK = [
  { ...hand("R", [0.56, 0.24, 0.27], palm(1).f, palm(1).t, 0.05), ...hand("L", [-0.4, 0.08, 0.16], [0.1, -0.7, 0.7], [0.6, 0.6, 0.2], 0.45), x: 0.05, lean: -4, tw: -7, hr: -7, hy: 6, hp: -2 },
  { ...hand("R", [0.54, 0.2, 0.28], palm(1).f, palm(1).t, 0.05), ...hand("L", [-0.54, 0.2, 0.28], palm(-1).f, palm(-1).t, 0.05), y: 0.01, fwd: -4, hp: -5, hr: 5 },
  { ...hand("R", [0.45, 0.4, 0.27], [0, 1, 0.12], [-0.8, 0, -0.3], 0.95, { i: 1 }), ...hand("L", [-0.39, 0.06, 0.0], [0.1, -0.6, 0.6], [0.7, 0.5, 0], 0.7), x: -0.04, lean: 3, hr: 8, hp: 3, hy: -4, fwd: 4 },
  { ...hand("R", [0.2, 0.27, 0.29], [-0.85, 0.12, 0.1], [0, 1, 0.1], 0.15), ...hand("L", [-0.44, 0.05, 0.08], [-0.1, -1, 0.2], [0.45, 0, 0.9], 0.3), fwd: 3, hp: 6, hr: -6, x: 0.03, lean: -2 },
  { ...hand("R", [0.27, 0.2, 0.36], [0.05, 0.2, 1], [0.1, 1, -0.1], 0.1), ...hand("L", [-0.27, 0.2, 0.36], [-0.05, 0.2, 1], [-0.1, 1, -0.1], 0.1), fwd: 6, hp: 4, y: -0.025 },
  { ...hand("R", [0.6, 0.33, 0.12], [0.75, 0.4, 0.4], [0.6, 0.5, -0.6], 0.02), ...hand("L", [-0.6, 0.33, 0.12], [-0.75, 0.4, 0.4], [-0.6, 0.5, -0.6], 0.02), y: 0.02, fwd: -5, hp: 2, hr: 13, lean: -3 },
];

/** Both hands alike: a pose written for his right one, mirrored onto the left. */
const both = (p, f, t, c, l = 1) => ({ R: p, L: [-p[0], p[1], p[2]], Rf: f, Lf: [-f[0], f[1], f[2]], Rt: t, Lt: [-t[0], t[1], t[2]], Rc: c, Lc: c, Rl: l, Ll: l });
const feet = (up, tip, out = 0, on = 0) => ({ fR: [out, up, on, tip], fL: [-out, up, on, tip] });
const DOWN = feet(0, 0);
const HANG = both([0.43, 0.04, 0.07], [0.12, -1, 0.18], [-0.45, 0, 0.9], 0.3);
const HIPS = both([0.41, 0.09, 0.0], [-0.15, -0.6, 0.65], [0.1, 0.6, 0.6], 0.8);
const BACK = both([0.15, 0.1, -0.33], [-0.7, -0.5, -0.2], [-0.4, 0.2, -0.8], 0.5);
const ROUND = both([0.5, 0.12, -0.2], [-0.1, -0.7, -0.5], [-0.5, 0.2, -0.6], 0.4); // on the way behind him
const FOLD = both([0.12, 0.09, 0.36], [-0.75, -0.2, 0.35], [0, 0.8, 0.5], 0.6);
const OUT = both([0.62, 0.3, 0.1], [0.75, 0.4, 0.4], [0.6, 0.5, -0.6], 0.02, 1.08);
const HIGH = both([0.8, 0.56, 0.12], [0.45, 1, 0.1], [-1, 0.3, 0.1], 0, 1.4);
const TUCK = both([0.4, 0.2, 0.2], [0.1, 0.3, 0.8], [-0.3, 0.9, 0], 0.9);
const CUP = both([0.23, 0.08, 0.3], [-0.75, 0.05, 0.55], [0.4, 0.3, 0.85], 0.2);

/** What happens to him, in the seconds each beat has (BEAT_MS). */
export const BEATS = {
  // Yes! Chin up to load it, one big nod with his knees in it, one small one, and a pleased look.
  nod: [
    [0.11, { face: "grin", hp: -8, y: 0.015 }],
    [0.3, { face: "content", hp: 17, y: -0.045, fwd: 5 }],
    [0.47, { hp: -5, y: 0.012, fwd: -1 }],
    [0.63, { hp: 10, y: -0.02, hr: 5, fwd: 2 }],
    [0.78, { hp: -2, y: 0.004, hr: 5 }],
  ],
  // Ouch: everything draws in, one shoulder first. Then one eye on it. Then, well, never mind.
  wince: [
    [0.0, { face: "wince" }],
    [0.13, { y: -0.08, hp: 10, hr: 9, x: 0.06, lean: -6, tw: 10, ...TUCK, ay: -0.14 }],
    [0.42, { y: -0.075, hp: 8, hr: 11, x: 0.065, lean: -6.5, tw: 8, ay: -0.12, ...TUCK }],
    [0.6, { face: "worried", hp: -2, hr: -4, hy: -9, y: -0.03, ex: -0.5 }],
    [0.84, { face: "sorry + shy", ...both([0.52, 0.12, 0.17], [0.7, 0.1, 0.6], [0.6, 0.6, -0.4], 0.1), y: 0.02, lean: 0, x: 0, tw: 0, hr: 5 }],
  ],
  // There! A dip, a thumb that lands with a bounce, and he looks at you over it.
  acted: [
    [0.0, { face: "cheeky" }],
    [0.17, { y: -0.06, x: 0.04, tw: 10, lean: -3, hp: 7, L: [-0.34, 0.02, 0.18], Lc: 1, Lf: [0.2, -0.5, 0.8] }],
    [0.37, { face: "proud", y: 0.035, x: -0.06, tw: -11, lean: 5, hp: -7, hr: 10, L: [-0.68, 0.36, 0.3], Lf: [0.7, 0.05, 0.75], Lt: [0, 1, 0.1], Lc: 1, Lu: 1, Ll: 1.28, R: [0.4, 0.07, -0.04] }],
    [0.52, { y: -0.008, L: [-0.63, 0.29, 0.27], hr: 7 }],
    [0.67, { face: "proud + happy", y: 0.012, L: [-0.655, 0.335, 0.285], hr: 11, hp: -3 }],
    [1.02, { y: 0.004, x: -0.055, lean: 5, tw: -9, L: [-0.65, 0.33, 0.28], Ll: 1.24, Lu: 1, Lc: 1, hr: 12, hp: 2 }],
    [1.22, { face: "content", y: -0.025, L: [-0.42, 0.06, 0.14], Lu: 0.2, Ll: 1, x: 0.01, hr: 1 }],
  ],
  // Oh! Off the floor before he knows it, and still wide-eyed when he lands.
  perk: [
    [0.0, { face: "surprised" }],
    [0.12, { y: -0.075, hp: 5, ...TUCK, ay: -0.05 }],
    [0.27, { face: "delighted", y: 0.03, jump: 0.12, hp: -10, ...both([0.62, 0.2, 0.12], [0.8, 0.4, 0.3], [0, 0.5, 0.8], 0, 1.1), ...feet(0.02, 24), ay: 0.08 }],
    [0.42, { jump: 0, y: -0.07, hp: 4, ...DOWN }],
    [0.56, { y: 0.015, hp: -6, fwd: 5, z: 0.02, hr: -3, ay: 0.08, ...both([0.42, 0.13, 0.2], [0.1, -0.2, 0.9], [-0.4, 0.9, 0], 0.5) }],
    [0.86, { face: "excited 60% + grin", y: 0.005, hp: -5, fwd: 6, z: 0.02, hr: 7 }],
  ],
  land: [
    [0.08, { face: "effort", y: -0.15, hp: 11, fwd: 5, ...both([0.58, 0.16, 0.08], [0.9, 0.0, 0.3], [0, 0.5, 0.8], 0) }],
    [0.25, { y: 0.02, hp: -5, fwd: -1 }],
  ],
  // Tall as he goes, up on his toes, over one way, over the other, a wobble, and all the air out.
  stretch: [
    [0.22, { face: "effort", y: -0.07, hp: 9, fwd: 5, ...TUCK }],
    [0.72, { y: 0.055, hp: -12, fwd: -5, ...HIGH, Rc: 0.7, Lc: 0.7, ...feet(0.035, 17), ay: 0.06 }],
    [1.02, { x: -0.05, lean: 9, hr: 9, y: 0.06, hp: -9 }],
    [1.36, { x: 0.05, lean: -9, hr: -9, y: 0.06, hp: -9, ...HIGH, ...feet(0.04, 18) }],
    [1.55, { x: 0, lean: 0, hr: 0, y: 0.068, hp: -13, Rc: 0, Lc: 0, ...feet(0.045, 19) }],
    [1.78, { face: "relieved", y: -0.085, hp: 13, fwd: 8, ...HANG, ...DOWN, ay: -0.05 }],
    [2.05, { y: 0.01, hp: -2, fwd: -1 }],
  ],
  // His light flicks; he looks up at it, gives his head a shake, and it does it again.
  flick: [
    [0.14, { face: "curious", hp: -13, ey: 1, hr: 4, ax: 0.2 }],
    [0.32, { hp: -13, ey: 1, ax: -0.1 }],
    [0.5, { face: "skeptical + cheeky", hy: -13, hr: -7, hp: -3, x: 0.02, ey: 0.6, ax: -0.16 }],
    [0.66, { hy: 13, hr: 7, x: -0.02, ax: 0.2 }],
    [0.81, { hy: -8, hr: -4, ax: -0.1 }],
    [1.0, { face: "content", hy: 0, hr: 6, hp: -8, ey: 0.9, ax: 0.14 }],
  ],
  // Waiting, and only pretending to be patient.
  tap: [
    [0.2, { face: "thinking", ...HIPS, x: -0.055, lean: 4, hy: 11, hr: -5, ex: 0.7, y: -0.01, fR: [0.03, 0, 0.04, 0] }],
    [0.38, { fR: [0.03, 0, 0.04, -24], hp: -2 }], [0.52, { fR: [0.03, 0, 0.04, 0], hp: 3 }],
    [0.68, { fR: [0.03, 0, 0.04, -24], hp: -2 }], [0.82, { fR: [0.03, 0, 0.04, 0], hp: 3 }],
    [0.98, { fR: [0.03, 0, 0.04, -24], hp: -2, hy: 11, ex: 0.7, hr: -5 }], [1.12, { fR: [0.03, 0, 0.04, 0], hp: 3 }],
    [1.32, { face: "smug", hy: -7, ex: -0.4, hr: 9, x: -0.055, lean: 4, fR: [0.03, 0, 0.04, -24] }],
    [1.46, { fR: [0.03, 0, 0.04, 0], ...HIPS, hr: 9 }],
  ],
  // One that starts in his feet. The hand gets there late; he shakes it off after.
  yawn: [
    [0.35, { face: "sleepy", hp: 7, y: -0.03, hr: 4 }],
    [0.75, { face: "yawn", hp: -9, y: 0.02, fwd: -4, R: [0.44, 0.42, 0.42], Rf: [-0.4, 0.9, 0.1], Rc: 0.15, Rl: 1.2, L: [-0.44, 0.06, 0] }],
    [1.12, { hp: -17, y: 0.045, fwd: -7, R: [0.2, 0.52, 0.52], Rf: [-0.55, 0.85, 0.1], Rt: [-0.6, 0.2, -0.8], Rl: 1.5, L: [-0.55, 0.16, -0.05], Lc: 0.9, hr: 7, ...feet(0.012, 8), ay: 0.06 }],
    [1.6, { hp: -18, y: 0.05, fwd: -7, R: [0.21, 0.53, 0.52], Rl: 1.5, hr: 8, L: [-0.57, 0.18, -0.05], ...feet(0.014, 9) }],
    [1.98, { face: "sleepy", hp: 9, y: -0.05, fwd: 4, hr: 2, R: [0.42, 0.12, 0.2], Rl: 1, L: [-0.43, 0.04, 0.05], ...DOWN }],
    [2.18, { hy: -10, hr: -6, hp: 3 }],
    [2.34, { face: "relieved", hy: 9, hr: 6, y: 0 }],
    [2.52, { hy: -3, hr: 2 }],
  ],
  // Going. Going. No, awake! Was awake the whole time.
  nodoff: [
    [0.7, { face: "sleepy", hp: 12, hr: 6, y: -0.02, x: 0.02 }],
    [0.98, { hp: 5, hr: 4 }],
    [1.75, { face: "asleep", hp: 21, hr: 12, y: -0.045, x: 0.05, lean: -4, ax: 0.18, ay: -0.05 }],
    [2.3, { hp: 25, hr: 15, y: -0.055, x: 0.065, lean: -6, ax: 0.2 }],
    [2.47, { face: "amazed", hp: -11, hr: -3, y: 0.04, x: -0.02, lean: 2, ax: 0, ay: 0.08, ...both([0.53, 0.14, 0.14], [0.7, 0.0, 0.6], [0, 0.6, 0.8], 0) }],
    [2.72, { hy: -15, hp: -4, y: 0, ex: -0.5 }],
    [3.05, { hy: 15, ex: 0.5, hp: -3 }],
    [3.18, ROUND],
    [3.45, { face: "shy", ...BACK, hy: 4, hr: 9, ex: 0, y: 0.01 }],
    [3.58, { hr: 9, y: 0, ...BACK }],
    [3.76, { ...ROUND, hr: 5 }],
  ],
  // Hm? Over it goes, a bit more, and then the other way to be sure.
  tilt: [
    [0.13, { hr: -4, y: -0.01 }],
    [0.42, { face: "curious", hr: 17, hy: 9, x: -0.05, lean: 4, ax: 0.16, ex: 0.2 }],
    [0.95, { hr: 14, hy: 9, x: -0.05, lean: 3.5 }],
    [1.12, { face: "surprised 60%", hr: 20, hp: -4, fwd: 4 }],
    [1.36, { face: "puzzled", hr: -13, hy: -8, hp: 2, x: 0.05, lean: -3.5, y: -0.02, ax: -0.04 }],
    [1.95, { hr: -15, hy: -9, x: 0.055, lean: -4, y: 0 }],
    [2.2, { face: "grin", hr: 5, hp: -5, y: 0.018, hy: 0, x: 0 }],
  ],
  // He can't keep it in: arms up, and it runs out through his hips.
  wiggle: [
    [0.18, { face: "cheeky", y: -0.09, hp: 9, ...TUCK }],
    [0.4, { face: "laugh", y: 0.045, hp: -9, ...HIGH, x: 0.05, lean: -7, hr: -10, ...feet(0.02, 12) }],
    [0.62, { x: -0.095, lean: 9, hr: 12, y: -0.02, fR: [0.02, 0.04, 0, 16], fL: [0, 0, 0, 0] }],
    [0.84, { x: 0.095, lean: -9, hr: -12, y: -0.02, fL: [-0.02, 0.04, 0, 16], fR: [0, 0, 0, 0], hp: -4 }],
    [1.06, { x: -0.095, lean: 9, hr: 12, y: -0.02, fR: [0.02, 0.04, 0, 16], fL: [0, 0, 0, 0] }],
    [1.28, { x: 0.08, lean: -8, hr: -11, y: -0.01, ...HIGH, fL: [-0.02, 0.03, 0, 14], fR: [0, 0, 0, 0], hp: -7 }],
    [1.52, { face: "delighted", x: 0, lean: 0, hr: 0, y: -0.075, hp: 9, ...TUCK, ...DOWN }],
    [1.73, { y: 0.02, hp: -5, hr: 5 }],
  ],
  // Down, held for a breath, up with all of him, a landing his knees take, and one more little one for luck.
  joyhop: [
    [0.0, { face: "cheeky" }],
    [0.24, { y: -0.16, fwd: 9, hp: 6, jump: 0, ...both([0.45, 0.12, -0.2], [0.3, -0.6, -0.7], [-0.6, 0.4, -0.4], 0.6), ay: -0.04 }],
    [0.31, { y: -0.165, jump: 0 }],
    [0.52, { face: "laugh", y: 0.05, jump: 0.24, fwd: -4, hp: -13, ...HIGH, fR: [0.05, 0.07, -0.05, 30], fL: [-0.05, 0.03, 0.05, 12], ay: 0.05 }],
    [0.74, { jump: 0, y: 0.0, ...DOWN }],
    [0.81, { y: -0.14, hp: 11, fwd: 6, jump: 0, ...both([0.62, 0.16, 0.08], [0.9, 0.1, 0.3], [0, 0.5, 0.8], 0) }],
    [0.97, { face: "delighted", y: 0.03, jump: 0.06, hp: -6, fwd: -1, hr: 7, ...feet(0.0, 14) }],
    [1.1, { jump: 0, y: -0.045, hp: 4, ...DOWN }],
    [1.22, { y: 0.008, hp: -1, hr: 5 }],
  ],
};

/** What he does with himself, in seconds, written with "that way" on his right. Every one is a small story. */
export const PLAYS = {
  // What was that? ... Nothing. ... Over there? ... No. Oh well.
  look: [
    [0.25, { face: "curious", hy: 6, ex: 1, hp: -3, y: 0.015 }],
    [0.6, { hy: 30, ex: 0.3, tw: 13, x: 0.05, lean: -5, hr: -5, turn: 2 }],
    [1.5, { face: "curious", hy: 34, tw: 15, x: 0.06, lean: -6, hp: 3, fwd: 4, hr: -8, ex: 0.4, turn: 4, y: -0.01 }],
    [1.95, { hy: 31, x: 0.055 }],
    [2.15, { face: "surprised", ex: -1, hy: 27, hp: -4, tw: 13, turn: 2, y: 0.01 }],
    [2.6, { hy: -28, ex: -0.3, tw: -13, x: -0.055, lean: 5, hr: 6, hp: -8, turn: -30 }],
    [3.5, { face: "puzzled", hy: -32, tw: -14, x: -0.065, lean: 6, hr: 9, hp: -10, ey: 0.4, turn: -32, ...feet(0.012, 8) }],
    [4.1, { hy: 0, ex: 0, ey: 0, tw: 0, x: 0, lean: 0, hr: 0, hp: 3, turn: -14, ...DOWN }],
    [4.45, { face: "smug", ...OUT, y: 0.022, hr: 11, hp: -2 }],
    [4.95, { hr: 10, y: 0.01, ...OUT }],
  ],
  // Hands on hips, chest out: look at all this. Rather good.
  hips: [
    [0.3, { y: -0.04, hp: 5, ...both([0.52, 0.16, 0.12], [0.3, 0, 0.9], [0, 1, 0], 0.4) }],
    [0.65, { face: "proud", ...HIPS, y: 0.028, fwd: -7, hp: -6, x: 0.05, lean: -4, hr: -4 }],
    [1.5, { hy: 20, hp: -8, hr: -7, y: 0.018, x: 0.055, lean: -4, fwd: -6 }],
    [2.0, { y: -0.01, hy: 8, hp: 2 }],
    [2.4, { face: "grin", x: -0.055, lean: 4, hy: -18, hr: 6, y: 0.024, hp: -7, fwd: -7 }],
    [3.4, { hy: -21, hr: 8, x: -0.06, lean: 4.5, hp: -6, y: 0.014 }],
    [3.9, { hy: 0, hp: 9, hr: 2, fwd: -2, y: 0 }],
    [4.2, { hp: 0 }],
    [4.5, { face: "happy", hp: 10, hr: 4, x: -0.03, lean: 2, fwd: -4, y: -0.012 }],
    [5.2, { hp: 1, hr: 7, y: 0.01, ...HIPS, x: -0.02, lean: 2, fwd: -4 }],
    [5.7, { face: "content", y: -0.03, ...HANG, fwd: 1, x: 0, lean: 0, hr: 0 }],
  ],
  // Hands behind him, up on his toes, back on his heels, humming to himself. Nearly goes over.
  behind: [
    [0.5, { face: "content", ...BACK, y: -0.02, hp: -4, hr: 6 }],
    [1.05, { y: 0.04, fwd: 4, z: 0.02, hp: -8, hr: 8, ...feet(0.035, 18) }],
    [1.65, { y: -0.012, fwd: -4, z: -0.02, hp: 1, hr: 2, ...feet(0.0, -13) }],
    [2.25, { y: 0.04, fwd: 4, z: 0.02, hp: -8, hr: -7, ...feet(0.035, 18) }],
    [2.85, { y: -0.012, fwd: -4, z: -0.02, hp: 1, hr: -2, ...feet(0.0, -13), ...BACK }],
    [3.45, { face: "cheeky", y: 0.055, fwd: 7, z: 0.045, hp: -10, hr: 5, ...feet(0.05, 24) }],
    [3.75, { face: "amazed", y: 0.05, fwd: 11, z: 0.07, hp: -16, ...both([0.66, 0.26, -0.05], [0.9, 0.2, -0.3], [0, 0.6, 0.8], 0, 1.1), ...feet(0.05, 25) }],
    [3.95, { fwd: 7, lean: 5, ...both([0.68, 0.36, 0], [0.9, 0.3, 0], [0, 0.6, 0.8], 0, 1.1) }],
    [4.15, { fwd: 9, lean: -5, z: 0.06 }],
    [4.45, { y: -0.07, fwd: 0, z: 0, lean: 0, hp: 7, ...DOWN, ...both([0.58, 0.14, 0.08], [0.8, -0.2, 0.4], [0, 0.6, 0.8], 0.1) }],
    [4.75, { face: "shy + cheeky", y: 0.01, hp: -2, hy: -13, ex: -0.6 }],
    [5.0, ROUND],
    [5.35, { hy: 12, ex: 0.6, ...BACK }],
    [5.7, { face: "content", hy: 0, ex: 0, hr: 9, y: 0.012, hp: -4, ...BACK }],
    [6.4, { hr: 7, y: 0, ...BACK }],
  ],
  // Hands together, looking up at someone nice.
  clasp: [
    [0.5, { ...FOLD, y: -0.02, hp: 5, face: "content" }],
    [1.1, { x: 0.06, lean: -5, hr: -10, hy: 7, hp: -4, tw: 9, y: 0.01 }],
    [1.9, { x: -0.06, lean: 5, hr: 10, hy: -7, hp: -5, tw: -9, y: 0.01 }],
    [2.7, { x: 0.05, lean: -4, hr: -9, hy: 5, tw: 7, hp: -3 }],
    [3.3, { face: "hopeful", x: 0, lean: 0, tw: 0, hr: 0, hy: 0, hp: -9, ey: 0.7, y: 0.025, ...FOLD }],
    [3.9, { face: "love", ...both([0.12, 0.22, 0.38], [-0.45, 0.8, 0.2], [0.2, 0.2, -0.9], 0.35), hr: 11, hp: -3, ey: 0, y: 0.03, ...feet(0.02, 12) }],
    [4.6, { hr: 13, y: 0.02, ...both([0.12, 0.22, 0.38], [-0.45, 0.8, 0.2], [0.2, 0.2, -0.9], 0.35), ...feet(0.018, 11) }],
    [5.1, { face: "content", y: -0.035, hp: 6, hr: 3, ...HANG, ...DOWN }],
  ],
  // Up it goes. Higher. Too high! ... Got it. Nobody saw that.
  toss: [
    [0.45, { ...CUP, bit: 1, hp: 12, y: -0.01, face: "love 40% + content", ey: -0.5 }],
    [0.75, { y: -0.055, hp: 14, ...both([0.23, 0.03, 0.3], [-0.75, 0.05, 0.55], [0.4, 0.3, 0.85], 0.2), bu: 0 }],
    [0.95, { y: 0.02, ...both([0.24, 0.17, 0.32], [-0.6, 0.2, 0.6], [0.4, 0.3, 0.85], 0.05), bu: 0.12 }],
    [1.2, { hp: -9, ey: 0.8, bu: 0.42, y: 0.01, ...CUP }],
    [1.55, { hp: 11, ey: -0.5, bu: 0, y: -0.03, ...both([0.23, 0.05, 0.3], [-0.75, 0.05, 0.55], [0.4, 0.3, 0.85], 0.3) }],
    [1.85, { y: -0.085, hp: 15, face: "determined", bu: 0, ...both([0.23, 0.0, 0.3], [-0.75, 0.05, 0.55], [0.4, 0.3, 0.85], 0.2) }],
    [2.05, { y: 0.045, ...both([0.26, 0.24, 0.34], [-0.4, 0.5, 0.6], [0.4, 0.3, 0.85], 0), bu: 0.22, ...feet(0.02, 14) }],
    [2.45, { face: "amazed", hp: -17, ey: 1, bu: 0.95, y: 0.0, ...DOWN, ...both([0.5, 0.26, 0.24], [0.4, 0.5, 0.7], [0, 0.7, -0.6], 0) }],
    [2.75, { x: 0.04, lean: -4, hp: -14, bu: 0.75, ...both([0.4, 0.2, 0.3], [0, 0.4, 0.8], [0.3, 0.8, 0], 0) }],
    [3.05, { hp: 13, ey: -0.6, bu: 0, y: -0.11, x: 0, lean: 0, fwd: 6, ...both([0.2, 0.05, 0.31], [-0.75, 0.05, 0.55], [0.4, 0.3, 0.85], 0.45) }],
    [3.35, { y: -0.03, hp: 12, fwd: 3, bu: 0 }],
    [3.7, { face: "worried", hy: -16, ex: -0.7, hp: 0, ey: 0, y: 0 }],
    [4.15, { hy: 16, ex: 0.7 }],
    [4.6, { face: "laugh", hy: 0, ex: 0, hp: 5, hr: 9, y: 0.01, bit: 1, ...CUP }],
    [5.2, { bit: 0, hr: 4, ...FOLD }],
    [5.6, { face: "relieved", ...HANG, hp: -2 }],
  ],
  // One foot draws on the floor; he watches it; then he looks up to see if you're watching too.
  scuff: [
    [0.4, { ...BACK, x: -0.065, lean: 4, hp: 14, hy: 10, hr: -5, y: -0.015, fR: [0.04, 0.03, 0.0, 14], ey: -0.6, face: "shy" }],
    [0.8, { fR: [0.06, 0.02, 0.12, 12], hy: 12 }],
    [1.15, { fR: [0.02, 0.02, -0.03, 16], hy: 8 }],
    [1.5, { fR: [0.07, 0.02, 0.12, 12], hy: 13, hp: 14, ey: -0.6 }],
    [1.85, { fR: [0.02, 0.02, -0.02, 16], hp: 13 }],
    [2.25, { face: "cheeky", hp: -4, hy: -6, hr: 10, ey: 0.3, x: -0.065, lean: 4 }],
    [2.9, { hp: -5, hy: -7, hr: 12, ey: 0.3, x: -0.06, fR: [0.02, 0.02, -0.02, 16], ...BACK }],
    [3.2, { face: "happy", x: 0.02, lean: -1, y: 0.02, hr: -2, hp: 0, fR: [0, 0, 0, 0] }],
    [3.6, { y: -0.02, ...HANG }],
  ],
  // His own light! He tries to catch it looking at him.
  bead: [
    [0.3, { face: "curious", hp: -11, ey: 1, hr: 4, ax: 0.18 }],
    [0.8, { hp: -16, ey: 1, hr: 10, x: -0.03, lean: 3, ax: -0.05, ...BACK }],
    [1.3, { hr: -10, ex: 0.4, x: 0.04, lean: -3, ax: 0.2 }],
    [1.75, { face: "thinking + cheeky", hr: 10, ex: -0.4, x: -0.04, lean: 3, ax: -0.08, hp: -15, ey: 1 }],
    [2.15, { hr: 0, ex: 0, x: 0, lean: 0, y: -0.05, hp: 3, ax: 0.05, ...TUCK }],
    [2.36, { face: "delighted", y: 0.05, hp: -17, ey: 1, ...HIGH, ...feet(0.04, 18), ay: 0.07 }],
    [2.75, { hp: -16, ey: 1, y: 0.045, ...HIGH, ax: 0.2, ...feet(0.04, 18) }],
    [2.95, { ax: -0.12 }], [3.15, { ax: 0.18 }],
    [3.4, { face: "content", y: -0.04, hp: 6, ey: 0, ...HANG, ...DOWN, ax: 0.0 }],
    [3.75, { hr: 9, hp: -3, y: 0.01 }],
  ],
  // Down he goes, with a bump. Feet. He has feet! A pat on his belly, and up again.
  sit: [
    [0.4, { face: "curious", hy: 24, hp: 12, tw: 12, ex: 0.6, ey: -0.6, y: -0.03, turn: 10 }],
    [0.95, { face: "focus", fwd: 14, hp: 4, hy: 0, tw: 0, ex: 0, y: -0.09, sit: 0.25, z: -0.02, ...both([0.5, 0.1, 0.16], [0.6, -0.4, 0.6], [0, 0.7, 0.6], 0.1) }],
    [1.3, { face: "amazed", sit: 1, y: -0.02, z: 0, fwd: -7, hp: 9, ...both([0.58, 0.2, 0.05], [0.8, 0.2, 0.4], [0, 0.7, 0.6], 0), ...feet(0.05, -6) }],
    [1.5, { face: "laugh", y: 0.03, fwd: 1, hp: -7, ...DOWN }],
    [1.7, { y: 0, hp: 2 }],
    [2.4, { face: "content", ...both([0.47, 0.02, -0.12], [0.5, -0.5, -0.5], [-0.3, 0.3, 0.9], 0.05), fwd: -8, hp: 9, hr: 4, ey: -0.5, ...DOWN }],
    [2.75, { fR: [0.03, 0, 0, -22] }], [3.05, { fR: [0, 0, 0, 0], fL: [0, 0, 0, 0] }],
    [3.35, { fL: [-0.03, 0, 0, -22], fR: [0, 0, 0, 0], hr: -5, face: "grin" }], [3.65, { fL: [0, 0, 0, 0], fR: [0, 0, 0, 0] }],
    [3.9, { ...feet(0, -22, 0.03), hr: 0, hp: 11 }], [4.15, { ...feet(0, 6) }], [4.4, { ...feet(0, -22, 0.03) }], [4.7, { ...DOWN, hp: 9, ey: -0.5 }],
    [5.3, { face: "relieved", hp: -9, ey: 0.4, hy: 20, hr: -7, fwd: -9, x: 0.02, lean: -2 }],
    [6.35, { hp: -11, hy: -17, hr: 8, x: -0.02, lean: 2, fwd: -9, ey: 0.4, ...both([0.47, 0.02, -0.12], [0.5, -0.5, -0.5], [-0.3, 0.3, 0.9], 0.05) }],
    [6.7, both([0.62, 0.16, 0.16], [0.2, 0, 0.9], [0, 1, 0], 0.1)],
    [7.0, { hy: 0, hr: 0, hp: 9, ey: -0.3, fwd: 0, x: 0, lean: 0, ...both([0.29, 0.13, 0.35], [-0.7, 0.2, 0.3], [0, 1, 0.2], 0.1) }],
    [7.25, { ...both([0.36, 0.13, 0.41], [-0.7, 0.2, 0.3], [0, 1, 0.2], 0.05) }], [7.45, { hp: 11, ...both([0.29, 0.13, 0.35], [-0.7, 0.2, 0.3], [0, 1, 0.2], 0.1) }],
    [7.7, { ...both([0.36, 0.13, 0.41], [-0.7, 0.2, 0.3], [0, 1, 0.2], 0.05) }], [7.9, { hp: 8, ...both([0.29, 0.13, 0.35], [-0.7, 0.2, 0.3], [0, 1, 0.2], 0.1) }],
    [8.5, { face: "effort", sit: 1, fwd: 17, hp: 2, ey: 0, y: 0, ...both([0.52, 0.02, 0.12], [0.6, -0.6, 0.5], [0, 0.6, 0.8], 0.1), turn: 10 }],
    [9.15, { sit: 0, fwd: 13, y: -0.16, hp: -6, ...both([0.52, 0.14, 0.14], [0.6, -0.2, 0.7], [0, 0.7, 0.6], 0.1) }],
    [9.6, { face: "proud", sit: 0, y: 0.045, fwd: -4, hp: -7, turn: -14, ...OUT, ...feet(0.02, 14) }],
    [9.95, { y: -0.035, hp: 5, fwd: 1, ...DOWN, ...HANG }],
    [10.3, { face: "content", y: 0.008, hr: 6, hp: -2 }],
  ],
  // The big one. Then he checks whether it worked.
  flex: [
    [0.3, { face: "cheeky", y: -0.07, hp: 8, ...TUCK, fwd: 6 }],
    [0.62, { face: "determined", y: 0.03, fwd: -6, hp: -5, ...both([0.68, 0.52, 0.1], [-0.3, 1, 0.1], [0, 0, -1], 1), Rl: 1.2, Ll: 1.2, hr: 0 }],
    [0.85, { y: -0.012, ...both([0.65, 0.48, 0.12], [-0.4, 1, 0.1], [0, 0, -1], 1) }],
    [1.1, { y: 0.025, fwd: -8, ...both([0.68, 0.54, 0.1], [-0.35, 1, 0.1], [0, 0, -1], 1) }],
    [1.6, { hy: 24, hr: -8, x: 0.045, lean: -5, hp: -2, tw: 8 }],
    [2.1, { face: "smug", hy: 25, hr: -11, x: 0.05, lean: -5, y: 0.03, tw: 8 }],
    [2.6, { hy: -24, hr: 9, x: -0.045, lean: 5, tw: -8, y: 0.0 }],
    [3.1, { face: "proud + laugh", hy: -25, hr: 12, x: -0.05, lean: 5, tw: -8, y: 0.03, fwd: -7, Rl: 1.2, Ll: 1.2, ...both([0.68, 0.53, 0.1], [-0.35, 1, 0.1], [0, 0, -1], 1) }],
    [3.55, { hy: 0, hr: 0, x: 0, lean: 0, tw: 0, y: -0.06, hp: 8, fwd: 3, ...HANG }],
    [3.95, { face: "shy + content", y: 0.015, hp: -3, hr: 7 }],
  ],
  // Something small flies past. He follows it all the way round. It lands on him. He doesn't breathe.
  moth: [
    [0.35, { face: "curious", hy: 26, ex: 0.7, hp: -10, ey: 0.6, y: 0.01 }],
    [0.9, { hy: 14, hp: -16, ey: 1, ex: 0.3, x: 0.03, hr: -4 }],
    [1.35, { hy: -4, hp: 2, ey: -0.3, y: -0.03 }],
    [1.85, { hy: -27, hp: -9, ex: -0.6, ey: 0.4, x: -0.05, lean: 4, hr: 5, tw: -10 }],
    [2.4, { face: "delighted", hy: -20, hp: -19, ey: 1, hr: 9, y: 0.03, ...feet(0.025, 15) }],
    [2.95, { hy: 0, tw: 0, x: 0, lean: 0, hr: 0, hp: -12, ey: 1, ex: 0, y: 0.0, ...DOWN, ax: 0.05 }],
    [3.1, { face: "amazed", ax: 0.2, ay: -0.05, hp: -7, y: -0.02, ...both([0.5, 0.12, 0.1], [0.8, -0.3, 0.3], [0, 0.6, 0.8], 0) }],
    [3.3, { ax: 0.02 }], [3.45, { ax: 0.1 }],
    [4.5, { hp: -7, ey: 1, y: -0.02, ax: 0.08, ...both([0.5, 0.12, 0.1], [0.8, -0.3, 0.3], [0, 0.6, 0.8], 0) }],
    [4.7, { face: "worried", ax: -0.1, hy: 0, ex: 0.4, y: 0 }],
    [5.2, { hy: 24, hp: -17, ex: 0.5, ey: 0.9, hr: -5, x: 0.03 }],
    [5.7, { face: "love 50% + content", hy: 26, hp: -17, hr: -9, R: [0.7, 0.42, 0.14], Rf: [0.4, 1, 0.1], Rt: [-1, 0, 0.1], Rc: 0, Rl: 1.2 }],
    [5.9, { Rc: 0.7 }], [6.08, { Rc: 0 }], [6.26, { Rc: 0.7 }], [6.44, { Rc: 0, R: [0.7, 0.42, 0.14], Rl: 1.2, hy: 25, hr: -9, hp: -15, ey: 0.7 }],
    [6.85, { ...HANG, y: -0.02, hp: 1 }],
  ],
  // Ah... ah... no. Ah... CHOO. Goodness.
  sneeze: [
    [0.45, { face: "sleepy", hp: -8, y: 0.015, R: [0.42, 0.24, 0.26], Rf: [0, 0.6, 0.6], Rc: 0.3 }],
    [0.8, { face: "yawn", hp: -14, y: 0.03, fwd: -4 }],
    [1.15, { face: "puzzled", hp: 2, y: 0, fwd: 0, ex: 0.4, R: [0.42, 0.2, 0.24] }],
    [1.5, { hp: 1, ex: -0.4 }],
    [1.85, { face: "yawn", hp: -17, y: 0.045, fwd: -7, ex: 0, ...both([0.5, 0.26, 0.2], [0.2, 0.5, 0.8], [0, 0.8, -0.5], 0), ay: 0.08 }],
    [2.1, { hp: -19, y: 0.05, fwd: -8 }],
    [2.22, { face: "wince", hp: 25, y: -0.12, fwd: 15, z: 0.02, ...both([0.5, 0.12, -0.16], [0.4, -0.5, -0.7], [0, 0.6, -0.6], 0.8), ay: -0.16 }],
    [2.45, { hp: 18, y: -0.08, fwd: 10, ay: 0.05 }],
    [2.75, { face: "amazed", hp: -5, y: 0.01, fwd: -2, z: 0, ...HANG, ay: 0 }],
    [3.1, { hy: -8, hr: -7 }], [3.28, { hy: 8, hr: 7 }], [3.46, { hy: -4, hr: -3 }],
    [3.85, { face: "shy", hr: 9, hy: 0, hp: 3, R: [0.4, 0.2, 0.3], Rf: [-0.5, 0.4, 0.7], Rc: 0.3, y: -0.01 }],
    [4.3, { hr: 9, hp: 0, R: [0.4, 0.18, 0.28], y: 0.01 }],
  ],
};
export const PLAY_S = { look: 5.5, hips: 6.3, behind: 7, clasp: 5.8, tune: 6.4, toss: 6.2, scuff: 4.2, bead: 4.4, dance: 8, sit: 11, flex: 4.6, moth: 7.2, sneeze: 5 };

/** What each mood comes back to, over and over, and the small things he does on the way: [seconds round, keys]. */
export const MOODS = {
  // Hm. A tap on the chin, a look up for it. Is it over there? Ah... no. Hm.
  think: [9.6, [
    [0.0, { face: "thinking" }],
    [0.7, { hr: 9, hy: -12, hp: -7, ex: -0.6, ey: 0.7, x: -0.035, lean: 3 }],
    [1.25, { R: [0.21, 0.35, 0.44] }], [1.45, { R: [0.22, 0.4, 0.43] }], [1.65, { R: [0.21, 0.35, 0.44] }], [1.85, { R: [0.22, 0.4, 0.43] }], [2.05, { R: [0.21, 0.35, 0.44] }], [2.25, { R: [0.22, 0.4, 0.43] }],
    [2.9, { hr: 11, hy: -14, hp: -9, ex: -0.6, ey: 0.8, x: -0.04, lean: 3.5 }],
    [3.3, { ex: 0.6, hp: 2, hr: 3, y: -0.015 }],
    [3.8, { hr: -9, hy: 13, hp: -6, ex: 0.6, ey: 0.6, x: 0.045, lean: -3.5, tw: 6, y: 0 }],
    [5.0, { hr: -11, hy: 15, hp: -8, x: 0.05, lean: -4, ex: 0.5, ey: 0.7, tw: 7 }],
    // Got it!
    [5.25, { face: "surprised", y: -0.03, hp: 2, ex: 0, ey: 0 }],
    [5.5, { face: "delighted", y: 0.04, hp: -9, hr: 0, hy: 0, x: 0, lean: 0, tw: 0, R: [0.62, 0.52, 0.2], Rf: [0.05, 1, 0.1], Rt: [-0.8, 0, -0.3], Rc: 0.95, Ri: 1, Rl: 1.2, ay: 0.08 }],
    [6.1, { hp: -6, y: 0.03, ey: 0.6, R: [0.62, 0.5, 0.2], Rl: 1.2, Ri: 1, ay: 0.06 }],
    // Oh. No.
    [6.5, { face: "thinking", ex: 0.5, ey: 0.3, hr: -7, hp: 2, y: 0 }],
    [7.0, { R: [0.52, 0.26, 0.26], Rl: 1, Ri: 0.6, hp: 8, hr: 4, y: -0.03, ey: -0.4, ex: 0, ay: -0.04 }],
    [8.0, { hp: 6, hr: 5, y: -0.02, ey: -0.3 }],
  ]],
  // Hand to his ear, all of him leaning in. Mm. Mm-hm. Oh? Go on.
  listen: [7.4, [
    [0.9, { hp: 7, y: -0.012 }], [1.15, { hp: -1, y: 0.004, face: "listening" }], [1.4, { hp: 5, y: -0.008 }], [1.65, { hp: 0, y: 0 }],
    [2.8, { hr: -14, lean: -6, x: 0.06, hy: 8 }],
    [3.1, { face: "surprised 70%", hr: -8, hp: -8, y: 0.022, fwd: 0, ay: 0.08, L: [-0.44, 0.1, 0.14] }],
    [3.8, { hr: -9, hp: -6, y: 0.016, ay: 0.06, L: [-0.44, 0.1, 0.14] }],
    [4.3, { face: "content", hr: -15, hp: 3, y: -0.01, fwd: 6, ay: 0, x: 0.055 }],
    [5.0, { hp: 8, fwd: 6 }], [5.25, { hp: 0, y: 0.003 }], [5.5, { hp: 6 }], [5.8, { hp: 0, hr: -13, y: 0, face: "listening" }],
  ]],
  // Over here! Up on his toes, big wave; a look: did you see? Again, bigger.
  attention: [4.6, [
    [0.0, { face: "hopeful" }],
    [0.2, { y: -0.08, hp: 8, x: -0.03, L: [-0.4, 0.05, 0.2], Lc: 0.6, Ll: 1 }],
    [0.44, { face: "delighted", y: 0.06, x: 0.08, lean: -8, hr: -13, hp: -8, L: [-0.78, 0.5, 0.14], Lf: [-0.35, 1, 0.1], Lt: [1, 0, 0.1], Lc: 0, Ll: 1.38, ...feet(0.04, 19) }],
    [0.62, { L: [-0.7, 0.56, 0.15], Lf: [0.45, 1, 0.12], y: 0.03 }], [0.8, { L: [-0.86, 0.46, 0.13], Lf: [-0.62, 1, 0.12], y: 0.06 }],
    [0.98, { L: [-0.7, 0.55, 0.15], Lf: [0.45, 1, 0.12], y: 0.03 }], [1.16, { L: [-0.86, 0.46, 0.13], Lf: [-0.62, 1, 0.12], y: 0.06, x: 0.08, lean: -8, hr: -13, ...feet(0.04, 19) }],
    [1.34, { L: [-0.7, 0.55, 0.15], Lf: [0.4, 1, 0.12], Lt: [1, 0, 0.1], Lc: 0, Ll: 1.38 }],
    [1.7, { face: "hopeful", y: -0.05, x: 0, lean: 0, hr: 5, hp: -4, fwd: 9, z: 0.03, ...DOWN, ...TUCK, Rc: 0.5, Lc: 0.5 }],
    [2.0, { y: 0.0, hp: -7, fwd: 10, z: 0.035 }],
    [2.6, { hr: 9, hp: -7, fwd: 10, z: 0.035, y: 0, ex: 0, ...TUCK, Rc: 0.5, Lc: 0.5 }],
    [2.9, { face: "cheeky", y: -0.11, fwd: 6, hp: 8, hr: 0, z: 0, jump: 0 }],
    [3.12, { face: "laugh", y: 0.04, jump: 0.13, hp: -11, ...HIGH, ...feet(0.03, 24), fwd: -3 }],
    [3.32, { jump: 0, y: -0.08, hp: 5, ...DOWN }],
    [3.52, { y: 0.03, x: -0.05, lean: 5, hr: 9 }], [3.74, { x: 0.05, lean: -5, hr: -9, ...HIGH, y: 0.01 }],
    [4.05, { x: 0, lean: 0, hr: 0, ...HANG, y: -0.03 }],
  ]],
  // His head gets heavier, and heavier, and he hauls it back up, and it does it again.
  sleepy: [7.2, [
    [1.6, { hp: 15, hr: 8, y: -0.045, x: 0.03, lean: -2.5, face: "sleepy" }],
    [2.6, { hp: 20, hr: 11, y: -0.055, x: 0.045, lean: -4, face: "asleep", ax: 0.18 }],
    [2.95, { face: "sleepy", hp: 3, hr: 2, y: -0.01, x: 0, lean: 0, ax: 0.1 }],
    [3.5, { hp: 6, hr: 0 }],
    [5.2, { hp: 18, hr: -10, y: -0.05, x: -0.04, lean: 3.5, ax: 0.02, face: "asleep" }],
    [5.6, { face: "sleepy", hp: 2, hr: -4, y: 0.0 }],
    [5.9, { hy: -8 }], [6.15, { hy: 7 }], [6.45, { hy: 0, hp: 6 }],
  ]],
};
/** Where he stands to begin with in each mood. */
export const STANCE = {
  think: { R: [0.21, 0.35, 0.44], Rf: [-0.6, 0.75, 0.05], Rt: [-0.6, -0.1, -0.7], Rc: 0.85, Ri: 0.75, Rl: 1.15, L: [-0.19, 0.12, 0.3], Lf: [0.85, -0.1, 0.25], Lt: [0, 1, 0.3], Lc: 0.35, hp: 1, hr: 5, fwd: 1 },
  listen: { x: 0.05, lean: -5, hr: -11, hy: 8, hp: 1, fwd: 3, turn: -6, R: [0.72, 0.7, 0.24], Rf: [-0.15, 1, 0.1], Rt: [-0.4, 0, -0.9], Rc: 0.1, Rl: 1.42, ax: 0.14, ay: 0.02 },
  attention: {},
  sleepy: { hp: 7, hr: 3, fwd: 3, y: -0.02, ...both([0.4, 0.02, 0.12], [0.02, -1, 0.15], [-0.45, 0, 0.9], 0.25), ax: 0.13, ay: -0.04 },
};

// ---- moves from the launch film ----
Object.assign(BEATS, {
  // what is out there? up from below, a look each way, then: you!
  arrive: [
    [0.0, { face: "curious", hp: -6, ey: 0.6, ...TUCK }],
    [0.55, { hy: -24, ex: -0.9, ey: 0.1, hr: 5, hp: -3, face: "curious" }],
    [0.95, { hy: -26, ex: -0.9, hr: 6 }],
    [1.3, { hy: 24, ex: 0.9, hr: -6, hp: -4 }],
    [1.7, { hy: 26, ex: 0.9, hr: -7 }],
    [2.0, { face: "surprised", hy: 0, ex: 0, ey: 0, hr: 0, hp: 4, y: -0.05, turn: 0, ...TUCK }],
    [2.25, { face: "delighted", y: 0.04, hp: -7, hr: 7, ay: 0.08, turn: 0, ...both([0.62, 0.3, 0.2], [0.5, 0.8, 0.4], [-0.5, 0.6, 0.5], 0, 1.1) }],
    [3.0, { face: "delighted", y: 0.01, hp: -4, hr: 9, turn: 0, ...both([0.56, 0.26, 0.22], [0.4, 0.8, 0.4], [-0.5, 0.6, 0.5], 0.1, 1.05) }],
  ],
  // you. yes, you.
  you: [
    [0.0, { face: "cheeky" }],
    [0.25, { y: -0.05, hp: 6, fwd: -3, ...TUCK }],
    [0.5, { face: "grin", y: 0.01, fwd: 9, hp: -7, hr: 8, turn: -4, R: [0.34, 0.34, 0.66], Rf: [-0.25, 0.05, 1], Rt: [-0.7, 0.7, 0], Rc: 1, Ri: 1, Rl: 1.35, ...{ L: [-0.45, 0.1, -0.05] } }],
    [0.66, { fwd: 7, R: [0.34, 0.32, 0.6], Rl: 1.3 }],
    [0.82, { fwd: 9, R: [0.34, 0.34, 0.66], Rl: 1.35, Ri: 1, Rc: 1, hr: 9 }],
    [1.7, { fwd: 8, hp: -6, hr: 11, R: [0.34, 0.33, 0.64], Rl: 1.33, Ri: 1, Rc: 1, turn: -4 }],
  ],
  // look at this (on your left)
  show: [
    [0.22, { face: "grin", y: -0.05, hp: 5, ...TUCK }],
    [0.52, { y: 0.02, hy: -22, ex: -0.6, hr: 7, x: 0.03, lean: -3, tw: -10, L: [-0.76, 0.36, 0.28], Lf: [-0.85, 0.35, 0.4], Lt: [0.1, 0.9, 0.3], Lc: 0, Ll: 1.35, turn: -12 }],
    [1.4, { hy: -24, ex: -0.5, hr: 8, x: 0.035, lean: -3, tw: -10, L: [-0.74, 0.34, 0.28], Lc: 0.05, Ll: 1.33 }],
    [1.75, { face: "cheeky", hy: 2, ex: 0, hr: 9, L: [-0.74, 0.33, 0.28], Ll: 1.33, tw: -7 }],
    [2.4, { hy: 2, hr: 10, L: [-0.72, 0.32, 0.28], Ll: 1.3, turn: -12 }],
  ],
  // he reads it. hm. no.
  reads: [
    [0.3, { face: "curious", hy: -24, ex: -0.7, hr: 4, hp: -2, x: -0.03, lean: 2, tw: -8 }],
    [0.9, { face: "skeptical", hy: -25, ex: -0.6, hr: 9, hp: 1, ...HIPS }],
    [1.35, { face: "unimpressed", hy: -6, ex: 0, hr: 9, hp: 3, ...HIPS }],
    [1.9, { face: "skeptical + cheeky", hy: -4, hr: 11, hp: 1, ...HIPS }],
  ],
  // swipes it away with one hand
  swipe: [
    [0.16, { face: "cheeky", y: -0.03, tw: 12, hy: -14, L: [-0.25, 0.3, 0.42], Lf: [0.5, 0.7, 0.4], Lt: [0, 0.4, -0.9], Lc: 0 }],
    [0.4, { face: "determined", y: 0.02, tw: -14, hy: -24, x: -0.03, L: [-0.84, 0.42, 0.24], Lf: [-0.9, 0.4, 0.2], Lc: 0, Ll: 1.45 }],
    [0.72, { face: "smug", tw: -8, hy: -8, hr: 9, L: [-0.6, 0.2, 0.2], Ll: 1.1 }],
  ],
  // all those stars
  stars: [
    [0.6, { face: "amazed", hp: -18, hy: -12, ey: 1, ex: -0.3, y: 0.01, ...both([0.5, 0.1, 0.12], [0.5, -0.4, 0.5], [0, 0.7, 0.6], 0.1) }],
    [1.6, { face: "love 30% + content", hp: -21, hy: 10, ey: 1, ex: 0.3, hr: -5, ...BACK }],
    [2.8, { hp: -19, hy: 14, hr: -7, ey: 1, y: 0.02, ...BACK, ...feet(0.02, 10) }],
  ],
  // aww
  aww: [
    [0.25, { face: "surprised", y: 0.02, hp: -5 }],
    [0.6, { face: "love", y: -0.02, hp: 3, hr: 10, ...both([0.14, 0.2, 0.38], [-0.45, 0.8, 0.2], [0.2, 0.2, -0.9], 0.3) }],
    [1.2, { face: "love", y: 0.02, hp: -4, hr: -8, x: 0.03, lean: -3, ...both([0.14, 0.2, 0.38], [-0.45, 0.8, 0.2], [0.2, 0.2, -0.9], 0.3), ...feet(0.02, 10) }],
    [1.9, { face: "love", y: 0.01, hp: -3, hr: 9, x: -0.03, lean: 3, ...both([0.14, 0.2, 0.38], [-0.45, 0.8, 0.2], [0.2, 0.2, -0.9], 0.3) }],
  ],
  // the last look
  wink: [
    [0.14, { y: -0.03, hp: 5, face: "grin" }],
    [0.34, { face: "wink", y: 0.025, hp: -5, hr: 13, x: -0.04, lean: 3 }],
    [0.85, { face: "wink", hr: 12, x: -0.04, lean: 3, y: 0.01 }],
    [1.05, { face: "grin", hr: 7, x: -0.02 }],
  ],
});
