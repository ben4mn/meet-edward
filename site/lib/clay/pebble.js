// Pebble: Edward's usual body. A round robot with a big helmet, built on a skeleton.
//
// He has hips, shoulders and a head, and arms that bend where an elbow would. What he does with them is acted: key poses
// with a small story in each (acting.js), followed closely, his head and hands a moment behind his hips. Springs carry
// him from one thing to the next, so any of them can cut into any other and nothing comes apart.
//
// Units: his feet are on y = 0 and the bead on his antenna is at about 2.1. He faces +z.
import { Clay } from "./engine.js";
import { apart, faceOf, lively, KEYS } from "./faces.js";
import { BEATS as HAPPENS, MOODS as ACTED, PLAYS as STORIES, PLAY_S, REST, STANCE, TALK, WAVE, act, carrier, mirrored, mixed } from "./acting.js";

const add = (a, b) => a.map((v, i) => v + b[i]);
const sub = (a, b) => a.map((v, i) => v - b[i]);
const mul = (a, k) => a.map((v) => v * k);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len = (a) => Math.hypot(...a);
const norm = (a) => mul(a, 1 / (len(a) || 1));
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const RAD = Math.PI / 180;
const TAU = Math.PI * 2;

/** Turn a point by degrees about x, then y, then z. */
const mul3 = (a, b) => [a[0] * b[0], a[1] * b[1], a[2] * b[2]];
function rot([x, y, z], [a, b, c]) {
  let s = Math.sin(x * RAD);
  let k = Math.cos(x * RAD);
  [b, c] = [b * k - c * s, b * s + c * k];
  s = Math.sin(y * RAD);
  k = Math.cos(y * RAD);
  [a, c] = [a * k + c * s, c * k - a * s];
  s = Math.sin(z * RAD);
  k = Math.cos(z * RAD);
  return [a * k - b * s, a * s + b * k, c];
}
const quat = (r) => Clay.frameQ(rot(r, [1, 0, 0]), rot(r, [0, 1, 0]), rot(r, [0, 0, 1]));
/** 0 before a, 1 after b, eased between. */
const step = (u, a, b) => {
  u = Math.max(0, Math.min(1, (u - a) / (b - a)));
  return u * u * (3 - 2 * u);
};
/** A value through named moments: [[when, value], …], eased from each to the next. */
const key = (u, list) => {
  let i = 0;
  while (i < list.length - 2 && u > list[i + 1][0]) i++;
  return list[i][1] + (list[i + 1][1] - list[i][1]) * step(u, list[i][0], list[i + 1][0]);
};
/** Slow drift that never comes round the same way twice, about -1..1. `every` is roughly how long a sway takes. */
const drift = (t, every, late = 0) => {
  const a = (TAU * t) / every + late * 9;
  return 0.6 * Math.sin(a) + 0.4 * Math.sin(a * 0.618 + 1.7 + late * 5);
};
/** 0 → 1 → 0 across a beat. */
const swell = (u, rise = 0.25, fall = 0.7) => step(u, 0, rise) * (1 - step(u, fall, 1));

const HEAD = { up: 0.385, size: [1.24, 0.9, 0.96], round: 0.44 };
const NECK = 0.21;
const ARM = 0.39;
const LEG = 0.44;
const HIP_UP = 0.59;
const ANKLE = 0.185;
const SHOULDER = [0.285, 0.375, 0];
const JOINT = [0.185, 0.185, 0.185];
const LAP = 0.1; // how high his hands work, from the hips
const FRONT = 0.38; // how far in front of him
const EARS = "#2b3f3a";

const HAND = 0.84;

/** His fingers: where each starts across the palm and along it, how long, how far it fans out. */
const FINGERS = [[0.084, 0.165, 0.092, 13], [0, 0.175, 0.106, 0], [-0.084, 0.165, 0.088, -13]];
/** Where a finger is, `part` of the way along, bent by `bend` (0 to 1): across the palm, along it, out of it. */
function along(a, b, long, fan, bend, part) {
  const c = (6 + 104 * bend) * RAD * (part < 1 ? 0.42 : 1);
  const f = fan * RAD * (1 - bend);
  const l = long * part;
  return [a + l * Math.sin(f) * Math.cos(c), b + l * Math.cos(f) * Math.cos(c), 0.008 + l * Math.sin(c)];
}

/** One hand from the wrist: `dir` along the fingers, `x` toward the thumb, `n` out of the palm. Three full fingers and a thumb. */
function hand(put, id, { E, dir, x, n, curl, point, up }) {
  const k = HAND;
  const at = (a, b, c) => add(E, add(mul(x, a * k), add(mul(dir, b * k), mul(n, c * k))));
  const y = cross(x, dir);
  const q = Clay.frameQ(x, dir, y);
  const finger = (name, [a, b, long, fan], bend) => put({ id: name + id, kind: "stick", up: n, upAt: "from", from: at(a * 0.95, b - 0.02, 0), to: at(...along(a, b, long, fan, bend, 1)), via: at(...along(a, b, long, fan, bend, 0.55)), thick: [0.118 * k, 0.116 * k], soft: 0.028 });
  const first = curl * (1 - point);
  const t = 0.1 + 0.9 * curl;
  put({ id: "palm" + id, kind: "slab", at: at(0, 0.105, 0), size: mul([0.25, 0.185, 0.155], k), round: 0.074 * k, q, soft: 0.034 });
  finger("f1", FINGERS[0], first);
  finger("f2", FINGERS[1], curl);
  finger("f3", FINGERS[2], curl);
  // Its own thumb: tucked in as the fingers close, or straight up when he means it (`up`).
  const lift = (a, b) => a + (b - a) * up;
  put({ id: "thumb" + id, kind: "stick", up: n, upAt: "from", from: at(0.08, 0.07, 0.01), to: at(lift(0.2 - 0.09 * t, 0.29), lift(0.14, 0.075), lift(0.02 + 0.1 * t, 0.02)), via: at(lift(0.16 - 0.02 * t, 0.19), lift(0.08, 0.07), lift(0.02 + 0.05 * t, 0.02)), thick: [0.118 * k, 0.112 * k], soft: 0.03 });
}

/** How far below his ankle the lowest point of a boot is, tipped `pitch` degrees (toes down is positive). */
function under(pitch) {
  const c = Math.cos(pitch * RAD);
  const n = Math.sin(pitch * RAD);
  return Math.max(...[[0.115, 0.185], [-0.035, 0.16]].map(([z, h]) => (ANKLE - 0.062) * c + z * n + Math.hypot(0.062 * c, h * n)));
}

/** One boot, from the ankle: the sole is ANKLE below it and flat. */
function foot(put, id, { at, r, dark }) {
  const p = (a, b, c) => add(at, rot(r, [a, b, c]));
  const q = quat(r);
  const floor = -ANKLE;
  put({ id: "sole" + id, kind: "ball", at: p(0, floor + 0.062, 0.115), size: [0.35, 0.124, 0.37], q, color: dark, soft: 0.05 });
  put({ id: "sole2" + id, kind: "ball", at: p(0, floor + 0.062, -0.035), size: [0.31, 0.124, 0.32], q, color: dark, soft: 0.05 });
  put({ id: "boot" + id, kind: "slab", at: p(0, floor + 0.145, -0.035), size: [0.275, 0.2, 0.26], round: 0.088, q, soft: 0.05 });
  put({ id: "toe" + id, kind: "ball", at: p(0, floor + 0.13, 0.115), size: [0.31, 0.2, 0.32], q, soft: 0.05 });
}

/** Where a joint between two bones goes: `from` to `to`, bent toward `pole`. */
function bend(from, to, a, b, pole) {
  const d = sub(to, from);
  const l = Math.max(1e-4, Math.min(a + b - 1e-4, len(d)));
  const ax = norm(d);
  const u = norm(sub(pole, mul(ax, dot(pole, ax))));
  const x = (a * a - b * b + l * l) / (2 * l);
  return add(from, add(mul(ax, x), mul(u, Math.sqrt(Math.max(0, a * a - x * x)))));
}

/** How far `p` is outside a lump, and the way out: a ball, a rounded block (`round`) or a stick from `a` to `b`. */
function outside(p, o) {
  if (o.a) {
    const d = sub(o.b, o.a);
    const u = Math.max(0, Math.min(1, dot(sub(p, o.a), d) / Math.max(1e-6, dot(d, d))));
    const v = sub(p, add(o.a, mul(d, u)));
    return [len(v) - o.r, norm(v)];
  }
  const v = sub(p, o.at);
  const at = o.axes.map((x) => dot(v, x));
  let d;
  let n;
  if (o.round) {
    const q = at.map((c, i) => Math.abs(c) - (o.half[i] - o.round));
    const over = q.map((c) => Math.max(0, c));
    const most = q.indexOf(Math.max(...q));
    d = len(over) + Math.min(0, q[most]) - o.round;
    n = len(over) > 1e-6 ? over.map((c, i) => c * Math.sign(at[i])) : [0, 1, 2].map((i) => (i === most ? Math.sign(at[i]) || 1 : 0));
  } else {
    const k0 = Math.hypot(...at.map((c, i) => c / o.half[i]));
    n = at.map((c, i) => c / o.half[i] ** 2);
    d = (k0 * (k0 - 1)) / Math.max(len(n), 1e-4);
  }
  return [d, norm(n.reduce((sum, c, i) => add(sum, mul(o.axes[i], c)), [0, 0, 0]))];
}
const axes = (r) => [rot(r, [1, 0, 0]), rot(r, [0, 1, 0]), rot(r, [0, 0, 1])];

/** Seconds for one stride pair. */
export const WALK_CYCLE_S = 1.1;
export const RUN_CYCLE_S = 0.7;
const STRIDE = 0.13;
/** How fast each of these takes him over the ground, in his own units a second, stepping as they come. */
export const GROUND = { walk: 0.4, run: 0.91 };

export const MOODS = ["idle", "think", "work", "listen", "speak", "attention", "sleepy", "resting", "offline"];
export const LOCOMOTIONS = ["idle", "walk", "run", "hop", "climb", "sit", "fall", "peek", "push"];
export const BEATS = ["none", "nod", "wince", "wave", "acted", "perk", "land", "stretch", "flick", "tap", "yawn", "nodoff", "tilt", "wiggle", "joyhop", "shimmy", "arrive", "you", "show", "reads", "swipe", "stars", "aww", "wink"];
export const PROPS = ["none", "magnifier", "wrench", "clipboard", "suitcase", "envelope", "broom"];
export const GAZES = ["none", "left", "right", "up", "down"];
/** How long each beat runs, ms (lib/edwardMood.ts BEAT_MS, lib/edwardBody.ts BEAT_CLIP_MS). */
export const BEAT_MS = { nod: 900, wince: 1100, wave: 1600, acted: 1400, perk: 1100, land: 420, stretch: 2250, flick: 1350, tap: 1950, yawn: 2850, nodoff: 3900, tilt: 2700, wiggle: 1950, joyhop: 1350, shimmy: 3000, arrive: 3200, you: 2000, show: 2700, reads: 2200, swipe: 1000, stars: 3200, aww: 2300, wink: 1300 };

// What he holds, standing in his right hand: lumps around the hand's own point.
const GRIP = "#8d5a3c";
const METAL = "#9aa3a5";
const HELD = {
  none: [],
  magnifier: [
    { kind: "stick", from: [0, -0.1, 0], to: [0, 0.16, 0], thick: 0.075, color: GRIP },
    { kind: "ring", at: [0, 0.35, 0], size: 0.42, thick: 0.085, color: METAL },
  ],
  wrench: [
    { kind: "stick", from: [0, -0.13, 0], to: [0, 0.24, 0], thick: 0.095, color: METAL },
    { kind: "ring", at: [0, 0.36, 0], size: 0.25, thick: 0.095, arc: 250, spin: 180, color: METAL },
  ],
  clipboard: [
    { kind: "slab", at: [0, 0.16, 0], size: [0.42, 0.54, 0.05], round: 0.024, color: GRIP },
    { kind: "slab", at: [0, 0.14, 0.03], size: [0.34, 0.42, 0.035], round: 0.016, color: "white" },
    { kind: "slab", at: [0, 0.42, 0.03], size: [0.16, 0.07, 0.06], round: 0.025, color: METAL },
  ],
  suitcase: [
    { kind: "slab", at: [0, -0.24, 0], size: [0.44, 0.3, 0.17], round: 0.06, color: GRIP },
    { kind: "ring", at: [0, -0.08, 0], size: 0.18, thick: 0.05, arc: 180, color: "#5f3a26" },
  ],
  envelope: [
    { kind: "slab", at: [0, 0.13, 0], size: [0.46, 0.31, 0.05], round: 0.022, color: "white" },
    { kind: "ball", at: [0, 0.13, 0.03], size: [0.1, 0.1, 0.05], color: "red" },
  ],
  broom: [
    { kind: "stick", from: [0, -0.34, 0], to: [0, 0.6, 0], thick: 0.075, color: GRIP },
    { kind: "slab", at: [0, -0.4, 0], size: [0.34, 0.24, 0.13], round: 0.05, color: "yellow" },
  ],
};

// Left alone he rests: he stands there, breathes and blinks, looks up now and then, and every few minutes does one small
// quiet thing (ALONE). Less is more here. With the pointer on him (`hover`) he is awake: he looks
// about and plays (PLAYS, and how likely each is; at 0 only when he asks for it himself, lib/clay/moves.ts).
const PINK = KEYS.indexOf("blush");
const ALONE = Object.entries({ look: 3, hips: 2, behind: 2, scuff: 2 });
const PLAYS = Object.entries({ look: 4, hips: 3, behind: 3, clasp: 3, tune: 3, toss: 1, scuff: 3, bead: 3, dance: 1, sit: 2, flex: 0, moth: 1, sneeze: 0 });
const flipped = (of) => Object.fromEntries(Object.entries(of).map(([name, keys]) => [name, keys.map(([t, p]) => [t, mirrored(p)])]));
const BEATS_R = { ...HAPPENS, acted: flipped(HAPPENS).acted, wave: WAVE }; // the hand he shows is the one that isn't holding anything
const BEATS_L = flipped(BEATS_R);
const STORIES_L = flipped(STORIES);

// Something waits for his owner: he calls once, then goes back to his own small things, amber, and calls again after this long
// (whole rounds of the call). Waving and hopping without end was a nag, and it kept the machine drawing at full speed.
const CALL_AGAIN = 60 * ACTED.attention[0];

/**
 * One Pebble. `state` says what he is doing and may be changed at any time:
 * mood, locomotion, beat (with `beatAt` in his own seconds), prop, gaze, handsDown, mouth and level (0..1), and `turn`
 * (degrees; null lets him choose), `hover` (someone's pointer is on him), `left` (he is facing left) and `ground` ({walk, run}: how fast whoever moves him does
 * it, in his units a second; longer and quicker steps keep his feet where they land).
 */
export function pebble(state) {
  const pos = {};
  const vel = {};
  let first = true;
  let mood = null;
  let mooded = null;
  let shown = null; // the face he has on, and since when
  let shownAt = 0;
  let pinkAt = -99; // when his cheeks last warmed
  let awake = 0; // 0 while he only rests, 1 when something is up
  let hovered = false;
  let gliding = false;
  let since = 0;
  let move = null;
  let moving = 0;
  const luck = state.luck || Math.random;
  const life = { side: 1, next: 50 + 70 * luck(), play: null, at: 0, long: 0, way: 1 };
  const carry = carrier();
  const rig = { kind: "pebble", whole: [0, 0, 0], look: faceOf("idle").slice(), ink: null, carry: "none", set() {}, at };

  // One spring for each joint: heavy things slow, hands quick, the antenna loose.
  function go(k, to, dt, stiff, damp) {
    const list = Array.isArray(to);
    if (first || !(k in pos)) {
      pos[k] = list ? to.slice() : to;
      vel[k] = list ? to.map(() => 0) : 0;
      return pos[k];
    }
    const n = Math.max(1, Math.ceil(dt / 0.008));
    const h = dt / n;
    for (let i = 0; i < n; i++) {
      if (list) {
        for (let j = 0; j < to.length; j++) {
          vel[k][j] += ((to[j] - pos[k][j]) * stiff * stiff - vel[k][j] * 2 * damp * stiff) * h;
          pos[k][j] += vel[k][j] * h;
        }
      } else {
        vel[k] += ((to - pos[k]) * stiff * stiff - vel[k] * 2 * damp * stiff) * h;
        pos[k] += vel[k] * h;
      }
    }
    return pos[k];
  }

  /** His owner has something to see to, and he has called already. */
  const waiting = (t) => state.mood === "attention" && (t - begun.attention) % CALL_AGAIN >= ACTED.attention[0];

  /** What he is up to on his own, if anything. */
  function live(t) {
    const free = (state.live || state.hover) && (state.mood === "idle" || waiting(t)) && state.locomotion === "idle" && !state.pose && (!state.prop || state.prop === "none") && !(t - state.beatAt < (BEAT_MS[state.beat] || 0) / 1000 + 0.6);
    state.free = !!free;
    if (!free) {
      life.play = null;
      life.next = Math.max(life.next, t + (state.hover ? 2.5 : 25));
      return null;
    }
    if (!!state.hover !== hovered) {
      hovered = !!state.hover;
      life.next = hovered ? Math.min(life.next, t + 3) : Math.max(life.next, t + 60 + 60 * luck());
      for (const k of Object.values(life.turns || {})) k.next = Math.min(k.next, t + 0.5 + luck()); // he comes round to you, or back to rest
    }
    if (state.play && !life.ask) Object.assign(life, { play: null, next: t - 0.001, ask: state.play }); // a page that shows him off asks by name
    if (life.play && t - life.at > life.long) {
      life.last = life.play;
      life.play = null;
      life.side = -life.side;
      life.next = t + (state.hover ? 4 + 5 * luck() : 120 + 120 * luck()); // calm to live beside, and cheap to draw
    }
    if (!life.play && t > life.next) {
      const pool = (state.hover || life.ask ? PLAYS : ALONE).filter(([name]) => (life.ask ? name === life.ask : name !== life.last));
      let pick = luck() * pool.reduce((n, p) => n + p[1], 0);
      const [name] = pool.find((p) => (pick -= p[1]) <= 0) || pool[0] || PLAYS[0];
      Object.assign(life, { play: name, at: t, long: PLAY_S[name] * (0.95 + 0.12 * luck()), way: luck() < 0.5 ? -1 : 1, ask: null });
      state.play = null;
    }
    return life.play;
  }

  /** Something new to do now and then: `every` seconds, give or take, and how it went about it. */
  let seed = 4242;
  const roll = () => (state.live || state.hover || state.luck ? luck() : (seed = (seed * 16807) % 2147483647) / 2147483647); // a still comes out the same each time
  function turnOf(name, t, every, pick) {
    const c = (life.turns ||= {});
    let k = c[name];
    if (!k || t >= k.next || t < k.at) {
      const was = k?.to;
      const at = t;
      k = c[name] = { from: was ?? pick(null), to: was === undefined ? pick(null) : pick(was), at: was === undefined ? t - 9 : at, next: 0 };
      const [least, most] = typeof every === "function" ? every(k.to) : every;
      k.next = t + least + (most - least) * roll();
    }
    return k;
  }
  const glide = (u) => ((u = Math.max(0, Math.min(1, u))), u * u * u * (u * (u * 6 - 15) + 10));
  /** Out quickly, a little too far, and back: how a hand gets where it is going. */
  const swing = (u) => ((u = Math.max(0, Math.min(1, u))), 1 - (1 - u) ** 3 * (1 + 3 * u - 5.2 * u * u * (1 - u)) + 0.22 * Math.sin(Math.PI * u) ** 2 * u);

  /** Just standing, and there: he breathes, looks at things, and shifts from one leg to the other. */
  function standing(t, { calm = 1, look = 1 } = {}) {
    const q = { ...REST };
    const deep = 0.6 + 0.4 * awake; // at rest even his breath is small
    const b = (TAU * t) / 3.7;
    const breath = deep * Math.sin(b + 0.35 * Math.sin(b));
    const late = deep * Math.sin(b - 0.7 + 0.35 * Math.sin(b - 0.7));
    q.breath = breath;
    q.y = 0.011 * breath - 0.012;
    q.fwd = -1.1 * breath;
    q.hp = -1.6 * late;
    for (const [n, g] of [["R", 1], ["L", -1]]) q[n] = [g * (0.43 + 0.008 * late), 0.04 + 0.012 * late, 0.07 + 0.012 * awake * Math.sin(t * 0.9 + g)];
    const up = state.hover || (state.mood !== "idle" && !waiting(t)); // he looks about while something is up; alone, up and back now and then
    if (look) {
      // His eyes go first, then his head, on a small arc; his body comes a little way after it.
      const k = turnOf("look", t, (to) => (up ? [1.5, 4] : Math.hypot(...to) > 6 ? [1.6, 3] : [24, 50]), (was) => ((up ? was && Math.hypot(...was) > 6 && roll() < 0.6 : !was || Math.hypot(...was) > 6) ? [0, 0] : [(roll() < 0.5 ? -1 : 1) * (9 + 19 * roll()), -9 + 17 * roll()]));
      const far = Math.hypot(k.to[0] - k.from[0], k.to[1] - k.from[1]);
      const long = 0.36 + far / 130;
      const u = (t - k.at - 0.09) / long;
      const g = glide(u);
      if (t - k.at < 0.3 + long * 1.5) gliding = true;
      const yaw = k.from[0] + (k.to[0] - k.from[0]) * g;
      const pitch = k.from[1] + (k.to[1] - k.from[1]) * g;
      if (far > 11 && t - k.at < 0.05) rig.blink = true;
      const lead = Math.min(1, (t - k.at) / 0.07);
      q.ex = Math.max(-1, Math.min(1, ((k.from[0] + (k.to[0] - k.from[0]) * lead - yaw) / 16 + yaw / 60) * look));
      q.ey = Math.max(-1, Math.min(1, -((k.from[1] + (k.to[1] - k.from[1]) * lead - pitch) / 14 + pitch / 40) * look));
      q.hy = yaw * look;
      q.hp += (pitch + 3.5 * Math.sin(Math.PI * Math.max(0, Math.min(1, u))) * Math.min(1, far / 20)) * look;
      q.hr = -yaw * 0.16 * look;
      const after = k.from[0] + (k.to[0] - k.from[0]) * glide((t - k.at - 0.2) / (long * 1.5));
      q.tw = after * 0.32 * look;
    }
    if (state.hover && t - state.greeted < 2.6) Object.assign(q, { face: "grin", y: q.y + 0.022, hp: q.hp - 5, hr: q.hr + 5 }); // oh, hello
    // Weight on one leg; the other knee goes soft and its heel comes up.
    const w = turnOf("weight", t, up ? [3.2, 7] : [50, 95], (was) => -(was || life.side));
    const v = (t - w.at) / 0.75;
    const side = w.from + (w.to - w.from) * glide(v);
    if (v < 1.2 && calm) gliding = true;
    const dip = Math.sin(Math.PI * Math.max(0, Math.min(1, v)));
    q.x = 0.062 * side * calm;
    q.lean = -4 * side * calm;
    q.hr += 3.4 * side * calm;
    q.y -= 0.03 * dip * calm;
    const idle = (g) => Math.max(0, -side * g) * calm;
    q.fR = [0.025 * idle(1), 0.03 * dip * idle(1), 0.045 * idle(1), 11 * idle(1)];
    q.fL = [-0.025 * idle(-1), 0.03 * dip * idle(-1), 0.045 * idle(-1), 11 * idle(-1)];
    return q;
  }

  /** Talking: he goes from one thing he means to the next, each with a snap and a hold that is never quite still. */
  function talking(t) {
    const m = 0.4 + 0.6 * (state.mouth || 0);
    const base = standing(t, { calm: 0.4, look: 0 });
    const k = turnOf("talk", t, [1.1, 2.1], (was) => {
      const n = TALK.length;
      return [was ? (was[0] + 1 + Math.floor(roll() * (n - 1))) % n : Math.floor(roll() * n), roll() < 0.5]; // never the same twice
    });
    const read = ([i, flip]) => ({ ...base, ...(flip ? mirrored(TALK[i]) : TALK[i]) });
    const [a, b] = [read(k.from), read(k.to)];
    const s = t - k.at;
    const out = { ...base };
    for (const n of Object.keys(REST)) {
      const slow = /^[RL]/.test(n) ? 0.07 : /^h/.test(n) ? 0 : 0.03;
      const u = (s - slow) / (/^[RL]$/.test(n) ? 0.42 : 0.5);
      out[n] = mixed(a[n], b[n], /^[RL]$|^h/.test(n) ? swing(u) : glide(u));
    }
    // Hands travel on an arc; he dips into the change and comes up out of it.
    const mid = Math.sin(Math.PI * Math.max(0, Math.min(1, s / 0.42)));
    for (const [n, g] of [["R", 1], ["L", -1]]) out[n] = [out[n][0] + g * 0.07 * mid, out[n][1] - 0.05 * mid, out[n][2] + 0.03 * mid];
    out.y += base.y - 0.035 * Math.sin(Math.PI * Math.max(0, Math.min(1, s / 0.3)));
    if (s < 0.05 && roll() < 0.5) rig.blink = true;
    // The beat of what he says: down on the stressed word, hands and head together, the hands a hair later.
    const beat = (late) => {
      const f = (((t - late) / 0.62) % 1 + 1) % 1;
      return f < 0.22 ? glide(f / 0.22) : 1 - glide((f - 0.22) / 0.78);
    };
    out.hp += 5.5 * m * beat(0) - 2;
    out.y -= 0.014 * m * beat(0);
    out.R = [out.R[0], out.R[1] - 0.05 * m * beat(0.05), out.R[2] + 0.03 * m * beat(0.05)];
    out.L = [out.L[0], out.L[1] - 0.05 * m * beat(0.08), out.L[2] + 0.03 * m * beat(0.08)];
    out.hy += 3 * drift(t, 3.1);
    out.turn = -8;
    return out;
  }

  /** A value that goes round once a step, through [[when, value], …], without a stop at each. */
  const loop = (q, list) => {
    const n = list.length;
    const at = (k) => [list[((k % n) + n) % n][0] + Math.floor(k / n), list[((k % n) + n) % n][1]];
    let i = -1;
    while (at(i + 1)[0] <= q) i++;
    const [a, b, c, d] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    const h = c[0] - b[0];
    const u = (q - b[0]) / h;
    const slope = (x, y, z) => {
      const [m, k] = [(y[1] - x[1]) / (y[0] - x[0]), (z[1] - y[1]) / (z[0] - y[0])];
      return m * k <= 0 ? 0 : (2 * m * k) / (m + k);
    };
    const [s1, s2] = [slope(a, b, c) * h, slope(b, c, d) * h];
    return ((2 * u - 3) * u * u + 1) * b[1] + ((u - 2) * u + 1) * u * s1 + (3 - 2 * u) * u * u * c[1] + (u - 1) * u * u * s2;
  };
  // One step of a foot: off his toes, up behind, reaching out past where it lands, down on the heel, and then back under
  // him exactly as fast as he goes forward. `z` is in strides, `y` how high, `r` toes down (degrees).
  const STEPS = {
    walk: { z: [[0, -1], [0.05, -1.12], [0.2, 0.1], [0.35, 1.4], [0.42, 1], [0.6, 0.38], [0.8, -0.31]], y: [[0, 0.03], [0.1, 0.105], [0.22, 0.11], [0.34, 0.075], [0.42, 0], [0.84, 0]], r: [[0, 28], [0.08, 36], [0.2, 10], [0.34, -22], [0.42, -16], [0.5, 0], [0.82, 0]] },
    run: { z: [[0, -1], [0.1, -1.9], [0.25, -1.1], [0.42, 1.3], [0.53, 1.8], [0.6, 1], [0.73, 0.35], [0.87, -0.35]], y: [[0, 0.05], [0.1, 0.16], [0.22, 0.23], [0.4, 0.2], [0.53, 0.075], [0.6, 0], [0.88, 0]], r: [[0, 30], [0.1, 62], [0.22, 52], [0.42, 2], [0.53, -16], [0.6, -8], [0.68, 0], [0.86, 0]] },
  };
  /** To cover more ground he reaches further first, then steps quicker. */
  const brisk = (how) => {
    const k = (state.ground?.[how] || GROUND[how]) / GROUND[how];
    const long = Math.min(1.45, Math.max(0.7, Math.sqrt(k)));
    return { long, quick: k / long };
  };
  const stepping = (u, how) => (late) => {
    const q = (((u + late) % 1) + 1) % 1;
    const s = STEPS[how];
    return [0, loop(q, s.y), STRIDE * brisk(how).long * loop(q, s.z), loop(q, s.r)];
  };

  /** Walking, as someone round on short legs does: he rocks from foot to foot, loose arms, his head a beat behind. */
  function walking(t) {
    const u = (t * brisk("walk").quick) / WALK_CYCLE_S;
    const over = (late) => Math.cos(TAU * (u - 0.21 - late)); // + while his right foot is in the air
    const reach = (late) => Math.cos(TAU * (u - 0.4 - late)); // + as it comes down in front
    const up = (late) => Math.cos(2 * TAU * (u - 0.2 - late));
    const q = { ...REST };
    q.x = -0.06 * over(0);
    q.y = 0.034 * up(0) - 0.028;
    q.lean = 5 * over(0.02);
    q.tw = 8 * reach(0);
    q.fwd = 4 + 1.5 * up(0.1);
    q.hr = -4.5 * over(0.09);
    q.hp = -3 - 3 * up(0.11);
    q.hy = -5 * reach(0.02) + 2 * drift(t, 5);
    for (const [n, g] of [["R", 1], ["L", -1]]) {
      const a = g * reach(0.02); // + with his own foot in front, so this hand is behind him
      const late = g * reach(0.09);
      q[n] = [g * 0.46, 0.05 + 0.035 * Math.abs(a) - 0.015 * up(0.05), 0.07 - 0.17 * a];
      q[n + "f"] = [g * 0.2, -0.9, 0.3 - 0.5 * late];
      q[n + "c"] = 0.4;
    }
    q.ax = 0.02 - 0.05 * over(0.12);
    q.ay = -0.02 * up(0.12);
    const foot = stepping(u, "walk");
    q.fR = foot(0);
    q.fL = foot(0.5);
    // He faces where he is going, or his feet would slide; only his head comes round to you.
    q.turn = 76;
    const k = turnOf("stroll", t, [1.8, 3.8], (was) => (was && was[0] ? [0, 0, 0] : roll() < 0.65 ? [-24, 1, 1] : [-4, -13, 2]));
    const g = glide((t - k.at) / 0.6);
    q.hy += -20 + k.from[0] + (k.to[0] - k.from[0]) * g;
    q.hp += k.from[1] + (k.to[1] - k.from[1]) * g;
    q.ex = Math.max(-0.7, Math.min(0.7, k.to[0] / 40));
    q.ey = k.to[1] < -5 ? 0.6 : 0;
    if (t - k.at < 0.05 && k.to[0]) rig.blink = true;
    q.face = k.to[2] === 1 ? "grin" : k.to[2] ? "content" : "idle";
    return q;
  }

  /** Running, flat out on short legs: leaning into it, heels up behind, and off the floor between steps. */
  function running(t) {
    const u = (t * brisk("run").quick) / RUN_CYCLE_S;
    const over = (late) => Math.cos(TAU * (u - 0.3 - late));
    const reach = (late) => Math.cos(TAU * (u - 0.5 - late));
    const up = (late) => Math.cos(2 * TAU * (u - 0.02 - late)); // + while neither foot is down
    const q = { ...REST, x: -0.03 * over(0), y: 0.045 * up(0) - 0.02, lean: 3 * over(0), tw: 12 * reach(0), fwd: 16 - 2.5 * up(0.05), hr: -4 * over(0.09), hp: -12 + 3.5 * up(0.1), hy: -24 - 7 * reach(0.03), face: "grin", turn: 78 };
    for (const [n, g] of [["R", 1], ["L", -1]]) {
      const a = g * reach(0.02);
      q[n] = [g * 0.45, 0.17 - 0.07 * a + 0.03 * a * a, 0.13 - 0.22 * a];
      q[n + "f"] = [g * -0.1, 0.3 - 0.55 * a, 0.75];
      q[n + "t"] = [g * -0.3, 0.9, -0.2];
      q[n + "c"] = 0.85;
    }
    q.ax = -0.05 * over(0.12);
    q.ay = -0.07 - 0.03 * up(0.12);
    const foot = stepping(u, "run");
    q.fR = foot(0);
    q.fL = foot(0.5);
    return q;
  }

  const blend = (a, b, w) => Object.fromEntries(Object.keys(REST).map((k) => [k, mixed(a[k], b[k], w)]));

  /** A song only he hears: first his head, then his hips, then all of him. `big` is how far gone he is. */
  function groove(t, base, big) {
    const b = t / 0.52; // beats
    const side = (late) => Math.sin(Math.PI * (b - late)) ;
    const bob = (late) => 1 - Math.abs(Math.sin(Math.PI * (b - late))) ** 0.7; // down on the beat
    const bar = Math.floor(b / 4) % 3;
    const mix = Math.min(1, big);
    const q = { ...REST, face: big > 0.6 ? (bar === 2 ? "happy" : "content") : "content" };
    q.x = 0.085 * side(0) * mix;
    q.y = -0.075 * bob(0) * mix + 0.012;
    q.lean = -7 * side(0.04) * mix;
    q.tw = 9 * side(0.1) * mix;
    q.hp = 9 * bob(0.12) - 5;
    q.hr = 11 * side(0.16);
    q.hy = 6 * side(0.2);
    q.ax = 0.1 * side(0.3);
    const ways = [
      (g) => [[g * 0.44, 0.19 + 0.09 * g * side(0.08), 0.24], [g * -0.2, 0.5, 0.8], [0, 0.8, -0.5], 0.85, 1], // fists rolling
      (g) => [[g * 0.62 + 0.06 * side(0.1), 0.3 + 0.12 * g * side(0.1), 0.14], [g * 0.8, 0.3 + 0.5 * g * side(0.22), 0.3], [0, 0.6, -0.8], 0.05, 1.08], // a wave through both arms
      (g) => [[g * 0.79 + 0.05 * side(0.08), 0.52, 0.12], [g * 0.4 + 0.45 * side(0.2), 1, 0.1], [g * -1, 0.2, 0.1], 0, 1.38], // up in the air
    ];
    const next = glide((b % 4) - 3); // he is on his way to the next one before it comes
    for (const [n, g] of [["R", 1], ["L", -1]]) {
      const [from, to] = [ways[bar](g), ways[(bar + 1) % 3](g)];
      [q[n], q[n + "f"], q[n + "t"], q[n + "c"], q[n + "l"]] = from.map((v, i) => mixed(v, to[i], next));
    }
    const heel = (v) => [0, 0.045 * Math.max(0, v) * mix, 0, 17 * Math.max(0, v) * mix];
    q.fR = heel(-side(0));
    q.fL = heel(side(0));
    return q;
  }

  /** Making something: kneading, a squeeze he puts his back into, then up to the light, one way, the other. Yes. That's it. */
  function making(t) {
    const long = 8.4;
    const c = t % long;
    const see = key(c, [[0, 0], [4.7, 0], [5.25, 1], [7.4, 1], [7.9, 0], [long, 0]]);
    const push = key(c, [[2.7, 0], [3.0, 0.4], [3.35, 1], [3.6, 0.3], [3.95, 1], [4.4, 0]]);
    const go1 = (1 - see) * (1 - 0.8 * push);
    const a = Math.sin((TAU * t) / 0.95) * go1;
    const b = Math.cos((TAU * t) / 0.95) * go1;
    const q = { ...REST, bit: 1, bu: 0.2 * see, turn: -12 };
    for (const [n, g] of [["R", 1], ["L", -1]]) {
      q[n] = [g * (0.17 + 0.02 * see - 0.02 * push) + 0.025 * a, LAP - 0.02 + 0.05 * b * g + 0.2 * see - 0.02 * push, FRONT + 0.02 * a * g];
      q[n + "f"] = [g * -0.6, 0.1, 0.75];
      q[n + "t"] = [g * -0.2, 0.9, 0.2];
      q[n + "c"] = 0.35 + 0.1 * a * g + 0.3 * push;
    }
    q.x = 0.018 * a + 0.03 * drift(t, 8) * (1 - see);
    q.y = -0.012 * Math.abs(b) - 0.055 * push + 0.015 * see;
    q.lean = 2.2 * a;
    q.fwd = 5 + 8 * push - 7 * see;
    q.hp = 13 + 5 * push - 9 * see + 1.6 * b;
    const turn = key(c, [[5.2, 0], [5.6, 1], [6.1, 1], [6.5, -1], [6.9, -1], [7.3, 0]]);
    q.hr = 2 * a + 14 * turn;
    q.hy = 4 * drift(t, 4.2) * (1 - see) - 7 * turn;
    q.lean += 3 * turn;
    q.x -= 0.03 * turn;
    q.hp += key(c, [[6.95, 0], [7.15, 8], [7.35, 0], [7.5, 5], [7.7, 0]]);
    q.ey = -0.6 + 0.5 * see;
    q.ax = 0.04 * a;
    q.face = push > 0.5 ? "wince" : c > 6.9 && c < 8 ? "happy" : c > 5.2 && c < 6.2 ? "oh" : "work";
    return q;
  }

  /** A round of something he keeps coming back to. */
  function round(name, t) {
    const base = { ...standing(t, { look: 0, calm: 0.35 }), ...STANCE[name] };
    base.y += 0.011 * base.breath;
    const [long, keys] = ACTED[name];
    if (!(name in begun)) begun[name] = t;
    return { ...act(keys, (t - begun[name]) % long, long, base), breath: base.breath };
  }
  const begun = {};

  /** Take a pose on: carried over from whatever he was doing, with his hands and head dragging behind his hips. */
  function wear(P, name, q, dt, over) {
    const c = carry(name, q, dt, over);
    const heavy = go("dx", c.x, dt, 11, 0.38) - c.x;
    const drop = go("dy", c.y, dt, 14, 0.36) - c.y;
    P.led = 1;
    [P.bx, P.by, P.bz, P.fwd, P.twist, P.lean] = [c.x, c.y, c.z, c.fwd, c.tw, c.lean];
    P.head = [c.hp - 40 * drop, c.hy, c.hr - 26 * heavy];
    P.eyes = [c.ex, c.ey];
    for (const n of ["R", "L"]) P[n] = { k: "b", p: add(c[n], [heavy * 0.55, drop * 0.7, 0]), pole: [n === "R" ? 1 : -1, 0.1, -0.75], face: c[n + "f"], thumb: c[n + "t"], curl: c[n + "c"], point: c[n + "i"], up: c[n + "u"], long: c[n + "l"] };
    P.fR = c.fR;
    P.fL = c.fL;
    P.tip = [c.ax + heavy * 0.5, c.ay + drop * 0.4];
    if (q.face) P.face = faceOf(q.face);
    P.turn = c.turn;
    P.jump = c.jump;
    P.bit = c.bit;
    P.bitUp = c.bu;
    P.sit = Math.max(0, Math.min(1, c.sit));
    P.breath = q.breath || 0;
  }

  /** Where everything would like to be. */
  function wish(t, dt) {
    const w = (every, late = 0) => Math.sin(TAU * (t / every + late));
    const breath = w(5.2);
    const chin = -HEAD.size[1] / 2;
    const loose = 0.03 * drift(t, 6.5);
    const hang = (s) => ({ k: "sh", p: [s * (0.42 + 0.015 * breath) + loose, -0.85 + 0.012 * breath, 0.14 + 0.04 * drift(t, 7, s)], pole: [s * 0.55, 0, -1], curl: 0.2 + 0.05 * drift(t, 5, s) });
    // He never stands square: his weight is on one leg, and moves to the other now and then.
    const lean = life.side * (state.live && !state.pose ? 1 : 0.45);
    const P = { bx: 0.045 * lean, by: -0.014, lean: -2.2 * lean + 0.8 * drift(t, 8), twist: 0, fwd: 0, head: [0, 5 * drift(t, 11), 2.4 * lean - 1.2 * drift(t, 9, 0.2)], turn: -14, R: hang(1), L: hang(-1), fR: [0, 0, 0, 0], fL: [0, 0, 0, 0], tip: [0.06 + 0.02 * w(5.3), 0], jump: 0, eyes: null, bitUp: 0, sit: 0, bit: 0, dangle: 0, face: faceOf(state.mood) || faceOf("idle") };

    // ---- what he is doing
    switch (state.mood) {
      case "resting":
      case "offline": {
        const s = state.mood === "offline" ? 0 : w(5.4);
        const hand = (g) => ({ k: "body", p: [g * 0.47, 0.0, 0.08], pole: [g, 0.2, -0.6], curl: 0.3, face: [g * 0.1, -0.35, 0.85], thumb: [g * -0.9, 0.2, 0.2] });
        P.sit = 1;
        P.head = [15 + 1.4 * s, -6, 9];
        P.fwd = 6 + 0.8 * s;
        P.R = hand(1);
        P.L = hand(-1);
        P.tip = [0.2, -0.07];
        P.turn = -18;
        break;
      }
    }
    if (state.mood !== mooded) for (const k of Object.keys(begun)) delete begun[k];
    if (state.mood !== mooded && state.mood === "attention") begun.attention = t;
    mooded = state.mood;

    // ---- how he gets about, and what he does there: one pose, all of him
    const long = (BEAT_MS[state.beat] || 0) / 1000;
    const since = t - state.beatAt;
    const beating = long > 0 && since >= 0 && since < long;
    const doing = live(t);
    state.doing = doing;
    const legs = state.locomotion;
    const still = state.mood === "resting" || state.mood === "offline";
    const run = legs === "run";
    let name = null;
    let q = null;
    if (!state.pose) {
      if (legs === "walk" || run) [name, q] = [legs, run ? running(t) : walking(t)];
      else if ((legs === "idle" || legs === "sit") && !still) {
        name = waiting(t) ? "idle" : state.mood;
        q = state.mood === "speak" ? talking(t) : state.mood === "work" ? making(t) : ACTED[state.mood] && !waiting(t) ? round(state.mood, t) : standing(t, { look: state.gaze === "none" && (state.live || state.hover) && !doing && !beating ? 1 : 0 });
      }
    }
    if (q && doing) {
      const s = (t - life.at) * (PLAY_S[doing] / life.long);
      const [breath, end] = [q.breath, PLAY_S[doing]];
      const story = (life.way > 0 ? STORIES : STORIES_L)[doing];
      if (story) q = act(story, s, end, q);
      else q = { ...blend(q, groove(s, q, doing === "tune" ? 0.45 : 1), swell(s / end, 0.12, 0.9)), face: "content" };
      q.breath = breath;
      name = "play" + life.at;
    }
    if (beating) {
      const base = q || REST;
      let b = state.beat === "shimmy" ? { ...blend(base, groove(since, base, 1), swell(since / long, 0.12, 0.88)), face: "happy" } : act((state.left ? BEATS_R : BEATS_L)[state.beat] || [], since, long, base);
      b.breath = base.breath;
      if (legs !== "idle" && q) for (const k of ["x", "y", "z", "fR", "fL", "turn", "sit"]) b[k] = base[k]; // his legs have somewhere to be
      if (q) [name, q] = ["beat" + state.beatAt, b];
      else {
        P.head = add(P.head, [b.hp, b.hy, b.hr]);
        P.by += b.y;
        if (b.face) P.face = faceOf(b.face);
      }
    }
    // Drawn at the full rate while something of him is on its way, and slowly while he only breathes.
    rig.busy = !!doing || beating || gliding || ((legs === "idle" || legs === "sit") && /^(think|work|attention)$/.test(state.mood) && !waiting(t));
    gliding = false;
    awake += ((state.hover || doing || beating || !(state.mood === "idle" || waiting(t)) || legs !== "idle" ? 1 : 0) - awake) * Math.min(1, dt * 1.6);
    rig.rest = !rig.busy && awake < 0.06;
    if (q) {
      const w0 = P.sit;
      wear(P, name, q, dt, beating ? 0.16 : doing ? 0.3 : 0.42);
      P.sit = Math.max(P.sit, w0);
    } else carry(null);
    if (state.gaze === "left") P.head = add(P.head, [0, -13, 0]);
    if (state.gaze === "right") P.head = add(P.head, [0, 13, 0]);
    if (state.gaze === "up") P.head = add(P.head, [-8, 0, 0]);
    if (state.gaze === "down") P.head = add(P.head, [8, 0, 0]);

    // ---- what he holds
    if (state.prop && state.prop !== "none") {
      P.bit = 0;
      if (state.prop === "suitcase") P.R = { k: "sh", p: [0.82, -0.38, 0.1], pole: [0.6, 0.3, -1], curl: 0.9, face: [0.1, -1, 0] };
      else if (state.prop === "broom") {
        const s = w(1.9);
        P.R = { k: "body", p: [0.62 + 0.07 * s, 0.2, 0.3], pole: [0.8, -0.8, -0.3], curl: 0.9, face: [-0.2, 0.6, 0.7] };
        P.lean = 2.5 * s;
      } else {
        P.R = { k: "body", p: [0.4 + 0.015 * w(2.3), 0.24 + 0.02 * w(1.7), 0.4], pole: [1, -0.8, -0.3], curl: 0.9, face: [-0.35, 0.45, 0.8] };
        P.head = add(P.head, [2, 9, 0]);
        if (state.prop === "magnifier") P.R.p = [0.36 + 0.06 * w(3.4), 0.34 + 0.02 * w(1.7), 0.5];
      }
    }

    // ---- how he gets about
    switch (state.locomotion) {
      case "push": {
        const u = t / WALK_CYCLE_S;
        const foot = stepping(u, "walk");
        const s = Math.sin(TAU * (u + 0.04)); // + while his right foot swings
        const bob = Math.cos(2 * TAU * (u + 0.02));
        P.fR = foot(0);
        P.fL = foot(0.5);
        P.by = 0.024 * bob - 0.022;
        P.fwd = 15;
        P.bx = -0.035 * s; // over the leg that carries him
        P.twist = 10 * Math.cos(TAU * (u + 0.21));
        P.lean = 2.4 * s;
        P.head = [-3 - 2 * bob - 6 + 1.5 * drift(t, 5), 4 * drift(t, 6), -1.2 * s];
        P.sit = 0;
        P.bit = 0;
        P.tip = [-0.02 * s, -0.02 * bob];
        P.turn = 74;
        const palm = (g) => ({ k: "sh", p: [g * 0.12, 0.08, 0.92], pole: [g, -0.8, 0], curl: 0, face: [g * -0.1, 1, 0.35] });
        P.R = palm(1);
        P.L = palm(-1);
        break;
      }
      case "hop": {
        const u = Math.min(1, moving / 0.62);
        const air = Math.sin(Math.PI * step(u, 0.16, 0.9));
        const crouch = 1 - step(u, 0.04, 0.2);
        P.by = -0.09 * crouch;
        P.fwd = 7;
        P.head = [-6 * air, 0, 0];
        P.fR = [0.02 * air, 0.05 * air, -0.09 * air, 24 * air];
        P.fL = [-0.02 * air, 0.05 * air, 0.1 * air, -10 * air];
        for (const [g, n] of [[1, "R"], [-1, "L"]]) P[n] = { k: "sh", p: [g * (0.5 + 0.3 * air), -0.7 + 0.95 * air, 0.2], pole: [g * 0.6, -0.4, -0.4], curl: 0.2 };
        P.turn = 48;
        break;
      }
      case "climb": {
        const s = w(1.1);
        const hand = (g, q) => ({ k: "sh", p: [g * 0.8, 0.42 + 0.2 * q, 0.35], pole: [g, -0.8, -0.2], curl: 0.8, face: [0, 1, 0.4] });
        P.R = hand(1, s);
        P.L = hand(-1, -s);
        P.fR = [0.03, 0.09 * (1 - s), 0.05, 0];
        P.fL = [-0.03, 0.09 * (1 + s), 0.05, 0];
        P.lean = 5 * s;
        P.head = [-14, 0, -4 * s];
        P.turn = 150;
        break;
      }
      case "sit": {
        // On an edge: his seat is on the ground line and his feet swing below it.
        P.sit = 1;
        P.dangle = 1;
        P.by = 0.03;
        P.fR = [0, 0, 0.05 * w(2.6), 14 * w(2.6)];
        P.fL = [0, 0, 0.05 * w(2.6, 0.45), 14 * w(2.6, 0.45)];
        if (state.mood === "idle") for (const [g, n] of [[1, "R"], [-1, "L"]]) P[n] = { k: "sh", p: [g * 0.62, -0.66, 0.08], pole: [g * 0.5, 0.2, -1], curl: 0.1, face: [g * 0.5, -0.5, 0.6] };
        break;
      }
      case "fall": {
        const s = w(0.34);
        for (const [g, n] of [[1, "R"], [-1, "L"]]) P[n] = { k: "sh", p: [g * (0.7 + 0.06 * s), 0.6 + 0.1 * s * g, 0.1], pole: [g * 0.4, -0.8, -0.1], curl: 0, face: [g * 0.4, 1, 0] };
        P.fR = [0.06, 0.05 + 0.04 * s, 0.05, 18];
        P.fL = [-0.06, 0.05 - 0.04 * s, -0.05, 24];
        P.head = [-6, 0, 3 * s];
        P.tip = [0, 0.1];
        P.face = faceOf("wide");
        break;
      }
      case "peek":
        P.lean = -9 + 1.5 * w(3.4);
        P.head = [0, 6, -10];
        P.R = { k: "head", p: [HEAD.size[0] / 2 + 0.02, -0.3, 0.32], pole: [1, -0.8, 0], curl: 0.6, face: [-0.4, 0.8, 0.3] };
        P.turn = 12;
        break;
    }

    if (state.pose) Object.assign(P, state.pose, { face: faceOf(state.pose.face) || P.face }); // a still says exactly how he stands
    if (state.face) P.face = faceOf(state.face) || P.face; // his own choice goes over whatever the move would show
    if (state.left) P.turn = -P.turn;
    if (state.turn !== null && state.turn !== undefined) P.turn = state.turn;
    return P;
  }

  /** His lumps at time t. */
  function at(t, dt) {
    since = state.mood === mood ? since + dt : 0;
    mood = state.mood;
    moving = state.locomotion === move ? moving + dt : 0;
    move = state.locomotion;
    const P = state.bind ? bound() : wish(t, dt);

    // A made move is followed closely, once he has eased into it; everything else is his springs' own.
    const led = (rig.led = first ? (P.led ? 1 : 0) : rig.led + ((P.led ? 1 : 0) - rig.led) * (1 - Math.exp(-dt * (P.led ? 3.5 : 7))));
    const near = (k, to, stiff, damp, by = led) => go(k, to, dt, stiff + (50 - stiff) * by * by, damp + (1 - damp) * by);
    near("by", P.by, 14, 0.62);
    near("bx", P.bx, 7, 0.85);
    near("bz", P.bz || 0, 7, 0.85);
    near("lean", P.lean, 8, 0.72);
    near("twist", P.twist, 12, 0.8);
    near("fwd", P.fwd, 8.5, 0.75);
    near("head", P.head, 8.5, 0.68);
    // His eyes get there first; his head follows them, and his body follows his head.
    const ahead = (j, by) => Math.max(-0.9, Math.min(0.9, (P.head[j] - pos.head[j]) / by));
    rig.eyes = P.eyes || [ahead(1, 14), -ahead(0, 16)];
    near("fR", P.fR, 20, 0.95);
    near("fL", P.fL, 20, 0.95);
    // The antenna trails whatever his head does, then settles.
    const trail = (v, by, top) => Math.max(-top, Math.min(top, v * by));
    go("tip", first ? P.tip : [P.tip[0] + trail(vel.head[2], 0.0022, 0.16) - trail(vel.bx, 0.3, 0.08), P.tip[1] - trail(vel.jump, 0.03, 0.045) - trail(vel.by, 0.03, 0.025)], dt, 11, 0.22);
    near("sit", P.sit, 8, 0.8);
    go("dangle", P.dangle, dt, 8, 0.9);
    go("turn", P.turn, dt, 6 + 5 * led, 0.9);
    go("jump", P.jump, dt, 40, 1);
    go("bit", P.bit, dt, 9, 0.8);
    go("bitUp", P.bitUp, dt, 40, 1);
    rig.squash = first ? 1 : 1 + trail(vel.jump, 0.045, 0.07) + trail(vel.by, 0.09, 0.05);
    // A thing he puts down shrinks away before the next one grows.
    const prop = state.prop || "none";
    go("held", prop !== "none" && (first || prop === rig.carry) ? 1 : 0, dt, 11, 0.75);
    if (prop !== rig.carry && (first || rig.carry === "none" || pos.held < 0.06)) rig.carry = prop;

    const { sit, dangle, head, lean, fwd } = pos;
    const swell1 = 1 + (P.breath === undefined ? 0.012 * Math.sin((TAU * t) / 5.2) * (state.mood === "resting" ? 2 : 1) : 0.022 * P.breath);
    const hip = [pos.bx, HIP_UP * (1 - sit) + 0.16 * sit + pos.by, pos.bz];
    const bd = (p) => add(hip, rot([fwd, pos.twist, lean], p));
    const neck = bd([0, 0.615, 0]);
    const hr = [head[0] + fwd * 0.4, head[1] + pos.twist * 0.15, head[2] + lean * 0.4];
    const hd = (p) => add(neck, rot(hr, add([0, HEAD.up, 0], p)));
    const parts = [];
    const put = (o) => parts.push(o);
    const bodyQ = quat([fwd, pos.twist, lean]);
    const headQ = quat(hr);
    put({ id: "chest", kind: "ball", at: bd([0, 0.29, 0]), size: [0.46 * swell1, 0.42, 0.42 * swell1], q: bodyQ, soft: 0.1 });
    put({ id: "belly", kind: "ball", at: bd([0, 0.13, 0]), size: [0.64 * swell1, 0.54, 0.56 * swell1], q: bodyQ, soft: 0.12 });
    // His head sits on a thin dark neck, as a robot's does.
    put({ id: "neck", kind: "stick", from: bd([0, 0.4, 0]), to: hd([0, 0.1 - HEAD.size[1] / 2, 0]), thick: [NECK, NECK], color: state.trim || EARS, soft: 0.012 });
    put({ id: "head", kind: "slab", at: hd([0, 0, 0]), size: HEAD.size, round: HEAD.round, q: headQ, soft: 0.03 });

    // Where his legs are; they go on after his arms.
    const legs = [];
    for (const [s, id] of [[1, "R"], [-1, "L"]]) {
      const f = pos["f" + id];
      const ankle = [s * (0.185 + sit * 0.05) + f[0], ANKLE + f[1] + sit * 0.02 - dangle * 0.3, f[2] + sit * 0.3375 - dangle * 0.02];
      const hp = bd([s * 0.16, 0.02, sit * 0.08]);
      const toe = -52 * sit * (1 - 0.6 * dangle) + (f[3] || 0);
      ankle[1] = Math.max(ankle[1], under(toe) * (1 - dangle)); // on its heel or its toes, never through the floor
      const K = bend(hp, ankle, LEG * 0.5, LEG * 0.5, [s * 0.15, sit * 0.7, 1]);
      legs.push({ s, id, ankle, hp, toe, K });
    }

    // He knows where the rest of him is: his hands and arms go round it, and never through.
    const solid = [
      { at: bd([0, 0.29, 0]), half: [0.23, 0.21, 0.21], axes: axes([fwd, pos.twist, lean]) },
      { at: bd([0, 0.13, 0]), half: [0.32, 0.27, 0.28], axes: axes([fwd, pos.twist, lean]) },
      { at: hd([0, 0, 0]), half: HEAD.size.map((v) => v / 2), round: HEAD.round, axes: axes(hr), head: true },
      ...[1, -1].map((e) => ({ at: hd([e * 0.625, -0.01, 0]), half: [0.065, 0.18, 0.18], axes: axes(hr), head: true })),
      ...legs.flatMap((l) => [{ a: l.hp, b: l.K, r: 0.088 }, { a: l.K, b: l.ankle, r: 0.095 }, { a: add(l.ankle, rot([l.toe, l.s * 9, 0], [0, -0.05, 0])), b: add(l.ankle, rot([l.toe, l.s * 9, 0], [0, -0.05, 0.13])), r: 0.13 }]),
    ];
    const b = Math.max(0.001, pos.bit);
    const clay = bd([0, LAP + 0.15 + pos.bitUp, (state.bind ? 1.4 : FRONT + 0.07) * Math.min(1, 0.1 + b)]);
    if (b > 0.4 && pos.bitUp < 0.24) solid.push({ a: clay, b: clay, r: 0.115 * Math.min(1, b), clay: true });
    for (const o of solid) {
      o.mid = o.a ? mul(add(o.a, o.b), 0.5) : o.at;
      o.size = o.a ? len(sub(o.b, o.a)) / 2 + o.r : Math.max(...o.half) * (o.round ? 1.3 : 1);
    }
    const side = rot([fwd, pos.twist, lean], [1, 0, 0]);
    const hands = {};
    const arms = [];
    for (const [s, h, id] of [[1, P.R, "R"], [-1, P.L, "L"]]) {
      const S = bd([s * SHOULDER[0], SHOULDER[1], SHOULDER[2]]);
      // Each hand eases into a made move and out of it: it never snaps to a new place.
      const made = h.k === "w" || h.k === "b" ? 1 : 0;
      const grip = (rig["grip" + id] = first ? made : made ? rig["grip" + id] + (1 - rig["grip" + id]) * (1 - Math.exp(-dt * 3.5)) : 0);
      const goal = h.k === "w" ? add(S, mul(h.p, ARM)) : h.k === "sh" ? add(S, mul(rot([fwd, pos.twist * 0.5, lean], h.p), ARM)) : h.k === "head" ? hd(h.p) : bd(h.p);
      near("h" + id, sub(goal, S), rig.busy ? 6 : 7.5, rig.busy ? 0.85 : 0.7, grip); // unhurried when it is his own idea
      near("p" + id, norm(h.pole), 10, 0.9, grip);
      go("c" + id, h.curl, dt, made ? 30 : 10, made ? 1 : 0.8);
      go("a" + id, h.long || 1, dt, 30, 1);
      go("t" + id, h.thumb || [s * -0.55, 0, 0.85], [s * -0.55, 0, 0.85], dt, made ? 26 : 10, 1);
      near("q" + id, h.face ? norm(h.face) : [0, 0, 0], 11, 0.6, grip);
      // A hand that travels swings out around him, and its fingers trail.
      const fly = first ? [0, 0, 0] : vel["h" + id];
      const pace = len(fly);
      const near0 = Math.max(0, ARM * 0.75 - len(pos["h" + id])) * Math.min(1, pace / 1.2); // never through his own shoulder
      let d = add(pos["h" + id], mul([s * 0.6, 0, 0.8], Math.min(0.09, pace * 0.035) * (1 - led) + near0));
      arms.push({ s, h, id, S, d, dark: state.trim || EARS, curl: pos["c" + id], push: mul(pos["o" + id] || [0, 0, 0], Math.exp(-dt * 5)) });
    }
    /** Where an arm that reaches for S + d ends up: its hand, its elbow and the way its fingers go. */
    const settle = (m) => {
      const { S, id, h } = m;
      const reach = ARM * pos["a" + id]; // clay gives: a long reach stretches him a little
      const l = Math.max(ARM * 0.3, Math.min(reach * 0.985, len(m.d)));
      m.E = add(S, mul(norm(m.d), l));
      if (dangle < 0.05) m.E[1] = Math.max(m.E[1], 0.1); // a hand rests on the floor, never in it
      m.K = bend(S, m.E, reach * 0.48, reach * 0.52, pos["p" + id]);
      let dir = norm(sub(m.E, m.K));
      const want = pos["q" + id];
      const wl = Math.min(1, len(want));
      if (wl > 0.05) dir = norm(add(mul(dir, 1 - wl * 0.8), mul(want, 0.8)));
      m.dir = norm(add(dir, mul(first ? [0, 0, 0] : vel["h" + id], -0.06 * (1 - 0.5 * led))));
      m.x = norm(sub(pos["t" + id], mul(m.dir, dot(pos["t" + id], m.dir))));
      m.n = mul(cross(m.x, m.dir), -m.s); // out of his palm
      // What of his hand can touch something: the palm, each fingertip and the thumb.
      const point = (h.point || 0) * m.curl;
      const wrist = add(m.E, mul(m.dir, 0.045));
      const spot = ([a, b, c], r) => ({ at: add(wrist, mul(add(add(mul(m.x, a), mul(m.dir, b)), mul(m.n, c)), HAND)), r: r * HAND });
      const t = 0.1 + 0.9 * m.curl;
      const up = h.up || 0;
      m.balls = [spot([0, 0.09, 0], 0.095), ...FINGERS.map((f, i) => spot(along(...f, i ? m.curl : m.curl - point, 1), 0.06)), ...FINGERS.map((f, i) => spot(along(...f, i ? m.curl : m.curl - point, 0.55), 0.06)), spot([0.2 - 0.09 * t + up * 0.09, 0.14 - 0.06 * up, 0.02 + 0.1 * t * (1 - up)], 0.058)];
    };
    if (!state.bind) {
      // Going round something, he keeps to the side he was already on, and comes back in gently once he is past it.
      const free = arms.map((m) => m.d);
      arms.forEach((m) => (m.d = add(m.d, m.push)));
      for (let round = 0; round < 8; round++) {
        arms.forEach(settle);
        const [a, b] = arms;
        const move = arms.map(() => [0, 0, 0]);
        // As far out as each thing asks, and no further for being asked twice.
        const press = (i, way, much) => {
          const w = much < 0 ? mul(way, -1) : way;
          const short = Math.abs(much) - dot(move[i], w);
          if (short > 0) move[i] = add(move[i], mul(w, short * 0.9));
        };
        arms.forEach((m, i) => {
          const palm = m.balls[0].at;
          const close = solid.filter((o) => len(sub(palm, o.mid)) < o.size + 0.34);
          for (const ball of m.balls) for (const o of close) {
            const [far, way] = outside(ball.at, o);
            if (far < ball.r) press(i, way, ball.r - far);
          }
          const other = arms[1 - i];
          if (len(sub(palm, other.E)) < 0.6) for (const ball of m.balls) {
            const [far, way] = outside(ball.at, { a: other.K, b: other.E, r: 0.065 });
            if (far < ball.r) press(i, way, (ball.r - far) * 0.6);
          }
        });
        if (len(sub(a.E, b.E)) < 0.75) for (const p of a.balls) for (const q of b.balls) {
          const v = sub(p.at, q.at);
          const deep = (p.r + q.r) * 0.95 - len(v); // two hands that hold each other touch
          if (deep > 0) {
            const way = norm(add(v, mul(side, 0.08))); // his right hand stays on the right
            press(0, way, deep / 2);
            press(1, way, -deep / 2);
          }
        }
        if (len(move[0]) + len(move[1]) < 0.0015) break;
        arms.forEach((m, i) => {
          m.d = add(m.d, move[i]);
          m.push = add(m.push, move[i]);
        });
      }
      arms.forEach((m, i) => (m.d = add(free[i], go("o" + m.id, m.push, dt, 38, 1))));
    }
    for (const m of arms) {
      settle(m);
      const { h, id, S, dir, x, n, E, dark } = m;
      let K = m.K;
      if (!state.bind) {
        for (let round = 0; round < 3; round++) for (const o of solid) if (!o.clay) for (const u of [0.55, 1]) {
          const [far, way] = outside(add(mul(S, 1 - u), mul(K, u)), o);
          if (far < 0.07 && (u === 1 || o.head)) K = add(K, mul(way, (0.07 - far) * 0.8));
        }
        K = add(m.K, go("k" + id, sub(K, m.K), dt, 20, 1));
      }
      // A dark ball where each arm and leg goes in, and nothing else to count: one smooth limb from there.
      put({ id: "shoulder" + id, kind: "ball", at: S, size: JOINT, q: bodyQ, color: dark, soft: 0.012 });
      put({ id: "arm" + id, kind: "stick", up: n, from: add(S, mul(norm(sub(K, S)), 0.05)), to: add(E, mul(dir, 0.04)), via: K, thick: [0.128, 0.15], soft: 0.03 });
      hand(put, id, { E: add(E, mul(dir, 0.045)), dir, x, n, curl: pos["c" + id], point: go("i" + id, h.point || 0, dt, 12, 0.7), up: go("u" + id, h.up || 0, dt, 14, 0.7) });
      hands[id] = add(E, mul(dir, 0.14));
    }

    for (const { s, id, ankle, hp, toe, K } of legs) {
      const dark = state.trim || EARS;
      put({ id: "hip" + id, kind: "ball", at: add(hp, mul(norm(sub(K, hp)), 0.08)), size: [0.24, 0.2, 0.24], q: bodyQ, color: dark, soft: 0.012 });
      put({ id: "leg" + id, kind: "stick", up: rot([toe, s * 9, 0], [1, 0, 0]), from: add(hp, mul(norm(sub(K, hp)), 0.1)), to: add(ankle, [0, -0.03, 0]), via: K, thick: [0.175, 0.2], soft: 0.05 });
      foot(put, id, { at: ankle, r: [toe, s * 9, 0], dark });
    }

    for (const s of [1, -1]) put({ id: "ear" + s, kind: "ball", at: hd([s * 0.625, -0.01, 0]), size: [0.13, 0.36, 0.36], q: headQ, color: state.trim || EARS, soft: 0.012 });
    // The ball of clay he works on; a speck inside him the rest of the time.
    put({ id: "bit", kind: "ball", at: clay, size: [0.25 * b + 0.004, 0.24 * b + 0.004, 0.25 * b + 0.004], color: "light", soft: 0.008 });

    const bold = state.bold || 1; // drawn 18 points tall, a thin antenna is gone
    const top = HEAD.size[1] / 2;
    const tip = hd([0.05 + pos.tip[0], top + 0.31 + pos.tip[1], 0]);
    const root = hd([0, top - 0.05, 0]);
    const light = state.pose?.unlit ? state.trim || "#7d8a9c" : state.mood === "offline" ? "#7d8a9c" : state.handsDown || state.mood === "attention" || state.mood === "resting" ? "amber" : "light";
    put({ id: "stem", kind: "stick", from: root, to: tip, via: add(mul(add(root, tip), 0.5), rot(hr, [-0.035, 0, 0])), thick: [0.066 * bold, 0.05 * bold], soft: 0.02 });
    put({ id: "socket", kind: "ball", at: hd([0, top, 0]), size: [0.17, 0.13, 0.17], q: headQ, color: state.trim || EARS, soft: 0.012 });
    put({ id: "bead", kind: "ball", at: add(tip, rot(hr, [0.01, 0.06, 0])), size: mul([0.15, 0.15, 0.15], bold ** 0.5 + 0.25 * (state.mood === "listen" ? state.level || 0 : 0)), color: light, glow: state.mood === "offline" || state.pose?.unlit ? 0 : undefined, soft: 0.012 });

    // What he holds stands upright in his hand.
    const z = Math.max(0.02, pos.held);
    const held = state.bind ? [0, 0.3, 2.4] : hands.R;
    const at3 = (p) => add(held, rot([fwd, 0, lean], mul(p, z)));
    HELD[rig.carry].forEach((o, i) => {
      const thick = Array.isArray(o.thick) ? mul(o.thick, z) : o.thick && o.thick * z;
      const size = Array.isArray(o.size) ? mul(o.size, z) : o.size && o.size * z;
      put({ ...o, id: "held" + i, soft: 0.008, thick, size, round: o.round && o.round * z, q: o.spin ? quat([fwd, 0, lean + o.spin]) : bodyQ, ...(o.from ? { from: at3(o.from), to: at3(o.to) } : { at: at3(o.at) }) });
    });

    // `only`: "body" without what he holds, "held" without him, "head" for the smallest pictures; or what their names match.
    const kept = state.only instanceof RegExp ? state.only : { held: /^held/, body: /^(?!held)/, head: /^(head|ear|stem|socket|bead)/ }[state.only];
    if (kept) for (let i = parts.length - 1; i >= 0; i--) if (!kept.test(parts[i].id)) parts.splice(i, 1);

    if (P.face !== shown) {
      if (shown && !first && apart(shown, P.face) > 0.75) rig.blink = true; // one feeling to another goes through a blink
      shown = P.face;
      shownAt = t;
      if (P.face[PINK] > 0.1 && (state.face || t - pinkAt > 45)) pinkAt = t; // one story after another doesn't keep them warm
    }
    rig.look = state.pose ? P.face : lively(P.face, t, t - shownAt, state.mouth, awake, t - pinkAt);
    rig.ink = state.mood === "offline" ? "#66727f" : state.mood === "attention" ? "amber" : "light";
    rig.whole = [0, pos.jump, 0];
    first = false;
    return {
      name: "Edward",
      keep: true,
      fit: false,
      raw: true,
      mood: state.mood === "resting" || state.mood === "offline" ? "sleep" : "idle",
      parts,
      face: { on: ["head"], free: true, at: hd([0, -0.01, 0]), toward: rot(hr, [0, 0, 1]), tilt: hr[2], size: 1, style: "set" },
      view: { turn: pos.turn, tilt: 6 },
    };
  }

  /** Arms out and nothing touching: the pose his skin is pressed in, once. */
  function bound() {
    const arm = (g) => ({ k: "sh", p: [g * 0.82, -0.5, 0.1], pole: [g, 0.3, -0.4], curl: 0, face: [g * 0.8, -0.6, 0] });
    return { by: 0, lean: 0, fwd: 0, head: [0, 0, 0], turn: 0, R: arm(1), L: arm(-1), bx: 0, twist: 0, eyes: null, bitUp: 0, fR: [0, 0, 0, 0], fL: [0, 0, 0, 0], tip: [0, 0], jump: 0, sit: 0, bit: 1, dangle: 0, face: faceOf("idle") };
  }

  return { ...at(0, 0), rig };
}
