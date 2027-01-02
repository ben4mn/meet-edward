// Edward's body: the attributes on his element become inputs (lib/edwardBody.ts), and Pebble's skeleton
// (lib/clay/pebble.js) does something sensible with every one of them.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";

import {
  BEAT_CLIP_MS, BEAT_INPUT, GAZE_INPUT, LOCOMOTION_INPUT, MOOD_INPUT, PROP_INPUT, RUN_CYCLE_S, WALK_CYCLE_S,
  bodyStateFor, fidgetsAllowed, lightFor, locomotionFromClass, locomotionIndex, moodIndex, pickFidget, propForTool,
  type PosterAttrs,
} from "../lib/edwardBody.ts";
import { ARTBOARD, POSTER_FOOT } from "../lib/edwardBox.ts";
import { Clay } from "../lib/clay/engine.js";
import * as body from "../lib/clay/pebble.js";
import { POSES } from "../lib/clay/poses.ts";

const ROOT = resolve(import.meta.dirname, "..");
const base = { mood: "idle", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", mouth: 0, level: 0 };

/** The lowest point of a ball, however it is turned. */
function lowest({ at, size, q }: { at?: number[]; size?: number | number[]; q?: number[] }) {
  const [x, y, z, w] = q!;
  const row = [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)];
  return at![1] - Math.hypot(...(Array.isArray(size) ? size : [size!, size!, size!]).map((v, i) => (v / 2) * row[i]));
}
/** Run him for a while; every frame's lumps, by id. */
function run(state: Record<string, unknown>, seconds = 3) {
  const p = body.pebble({ ...base, ...state });
  const frames: Record<string, { at: number[]; color?: string; low: number }>[] = [];
  let shape: body.PebbleShape = p;
  const looks: number[][] = [];
  for (let i = 1; i <= seconds * 60; i++) {
    shape = p.rig.at(i / 60, 1 / 60);
    looks.push(p.rig.look);
    frames.push(Object.fromEntries(shape.parts.map((q) => [q.id, { at: (q.at ?? q.to)!, color: q.color, low: q.size && q.q ? lowest(q) : 0 }])));
  }
  return { frames, last: frames[frames.length - 1], shape, rig: p.rig, looks };
}
const dist = (a: number[], b: number[]) => Math.hypot(...a.map((v, i) => v - b[i]));

describe("one contract, both sides", () => {
  it("his body lists every input in the same order", () => {
    assert.deepEqual(body.MOODS, MOOD_INPUT);
    assert.deepEqual(body.LOCOMOTIONS, LOCOMOTION_INPUT);
    assert.deepEqual(body.BEATS, BEAT_INPUT);
    assert.deepEqual(body.PROPS, PROP_INPUT);
    assert.deepEqual(body.GAZES, GAZE_INPUT);
    assert.deepEqual(body.BEAT_MS, { ...BEAT_CLIP_MS });
    assert.equal(body.WALK_CYCLE_S, WALK_CYCLE_S);
    assert.equal(body.RUN_CYCLE_S, RUN_CYCLE_S);
  });
});

describe("Pebble", () => {
  const all: [string, Record<string, unknown>][] = [
    ...MOOD_INPUT.map((mood) => [mood, { mood }] as [string, Record<string, unknown>]),
    ...LOCOMOTION_INPUT.map((locomotion) => [locomotion, { locomotion }] as [string, Record<string, unknown>]),
    ...PROP_INPUT.map((prop) => [prop, { prop }] as [string, Record<string, unknown>]),
    ...BEAT_INPUT.slice(1).map((beat) => [beat, { beat, beatAt: 0.5 }] as [string, Record<string, unknown>]),
  ];

  it("stays in one piece whatever he does: real numbers, few enough lumps, hands on their arms, never wild", () => {
    for (const [name, state] of all) {
      const { frames, shape } = run(state);
      assert.ok(shape.parts.length <= Clay.RIG, `${name}: ${shape.parts.length} lumps`);
      for (const f of frames) {
        for (const [id, p] of Object.entries(f)) assert.ok(p.at.every((v) => Number.isFinite(v) && Math.abs(v) < 4), `${name} ${id}`);
        for (const s of ["L", "R"]) assert.ok(dist(f[`palm${s}`].at, f[`arm${s}`].at) < 0.19, `${name}: a hand came off`);
      }
    }
  });

  it("his feet are on the floor while he stands, and lift while he walks", () => {
    for (const mood of ["idle", "think", "work", "listen", "speak", "sleepy"]) {
      const { last } = run({ mood });
      for (const s of ["L", "R"]) assert.ok(Math.abs(last[`sole${s}`].at[1] - 0.05) < 0.03, `${mood} ${last[`sole${s}`].at[1]}`);
    }
    const walk = run({ locomotion: "walk" }).frames.slice(60);
    assert.ok(Math.max(...walk.map((f) => f.soleL.at[1])) > 0.1);
const low = (f: (typeof walk)[0], s: string) => Math.min(f[`sole${s}`].low, f[`sole2${s}`].low);
    for (const f of walk) {
      const [l, r] = [low(f, "L"), low(f, "R")];
      assert.ok(Math.min(l, r) < 0.02, `one foot is always down: ${l} ${r}`);
      assert.ok(Math.min(l, r) > -0.02, `and never through the floor: ${l} ${r}`);
    }
  });

  it("a foot on the floor goes back as fast as whoever moves him takes him forward", () => {
    for (const [locomotion, speeds] of [["walk", [0, 0.85]], ["run", [0, 1.9]]] as ["walk" | "run", number[]][]) {
      for (const speed of speeds) {
        const frames = run({ locomotion, turn: null, ground: { [locomotion]: speed } }, 6).frames.slice(120);
        const back: number[] = [];
        frames.slice(1).forEach((f, i) => {
          for (const s of ["L", "R"]) {
            const [a, b] = [frames[i][`sole${s}`].at, f[`sole${s}`].at];
            if (a[1] < 0.075 && b[1] < 0.075) back.push(Math.hypot(b[0] - a[0], b[2] - a[2]) * 60);
          }
        });
        const middle = back.sort((a, b) => a - b)[Math.floor(back.length / 2)];
        const want = speed || body.GROUND[locomotion];
        assert.ok(Math.abs(middle / want - 1) < 0.15, `${locomotion} at ${want}: his foot goes ${middle}`);
      }
    }
  });

  it("his hands go round him and round each other, never through", () => {
    const inside = (at: number[], ball: { at: number[]; size: number | number[] }) => {
      const half = (Array.isArray(ball.size) ? ball.size : [ball.size, ball.size, ball.size]).map((v) => v / 2);
      return at.every(Number.isFinite) && Math.hypot(...at.map((v, i) => (v - ball.at[i]) / half[i])) < 1;
    };
    const plays = ["hips", "behind", "clasp", "toss", "scuff", "bead", "dance", "sit", "flex", "moth", "sneeze"].map((play) => [play, { live: true, play, luck: () => 0.5 }] as [string, Record<string, unknown>]);
    for (const [name, state] of [...all, ...plays]) {
      const p = body.pebble({ ...base, ...state });
      for (let i = 1; i <= 60 * 8; i++) {
        const parts = Object.fromEntries(p.rig.at(i / 60, 1 / 60).parts.map((q) => [q.id, q])) as Record<string, { at: number[]; to: number[]; size: number[] }>;
        if (i < 40) continue;
        for (const s of ["L", "R"]) {
          const points = [parts[`palm${s}`].at, ...["f1", "f2", "f3", "thumb"].map((f) => parts[f + s].to)];
          for (const at of points) for (const id of ["belly", "chest"]) assert.ok(!inside(at, parts[id]), `${name}: a hand is in his ${id} at ${i / 60}`);
        }
        assert.ok(dist(parts.palmL.at, parts.palmR.at) > 0.15, `${name}: one hand is in the other at ${i / 60}`);
      }
    }
  });

  it("moves calmly: at rest nothing goes faster than a slow drift", () => {
    for (const mood of ["idle", "sleepy", "resting"]) {
      const f = run({ mood }, 6).frames.slice(180);
      for (let i = 1; i < f.length; i++) for (const id of ["head", "palmL", "palmR", "bead"]) assert.ok(dist(f[i][id].at, f[i - 1][id].at) * 60 < (mood === "resting" ? 0.35 : id === "bead" ? 2 : 0.6), `${mood} ${id}`);
    }
  });

  it("left to himself he finds things to do, each different from the last, and never in a hurry", () => {
    const seen: string[] = [];
    for (const play of ["look", "hips", "behind", "clasp", "tune", "toss", "scuff", "bead", "dance", "sit", "flex", "moth", "sneeze"]) {
      const f = run({ live: true, play, luck: () => 0.5 }, 9).frames;
      const far = Math.max(...f.map((x) => dist(x.head.at, f[0].head.at) + dist(x.palmL.at, f[0].palmL.at) + dist(x.bead.at, f[0].bead.at)));
      if (far > 0.08) seen.push(play);
      for (let i = 1; i < f.length; i++) for (const id of ["head", "palmL", "palmR"]) assert.ok(dist(f[i][id].at, f[i - 1][id].at) * 60 < (["bead", "flex", "sneeze"].includes(play) ? 6 : 3.6), `${play} ${id}`);
    }
    assert.equal(seen.length, 13, seen.join());
  });

  it("asked for something, he drops what he was doing on his own", () => {
    const state: Record<string, unknown> = { ...base, live: true, play: "toss", luck: () => 0.5 };
    const p = body.pebble(state);
    let t = 0;
    const go = (n: number) => { for (let i = 0; i < n; i++) p.rig.at((t += 1 / 60), 1 / 60); };
    go(90);
    assert.equal(p.rig.busy, true);
    state.mood = "listen";
    go(5);
    assert.equal(p.rig.busy, false);
  });

  it("offline he is still", () => {
    const f = run({ mood: "offline" }, 8).frames.slice(400);
    for (let i = 1; i < f.length; i++) assert.ok(dist(f[i].palmR.at, f[i - 1].palmR.at) < 1e-3);
  });

  it("the bead on his antenna is the trust light", () => {
    for (const mood of MOOD_INPUT)
      for (const handsDown of [false, true]) {
        const want = { light: "light", amber: "amber", grey: "#7d8a9c" }[lightFor(mood, handsDown)];
        assert.equal(run({ mood, handsDown }, 0.1).last.bead.color, want, `${mood} ${handsDown}`);
      }
  });

  it("the mouth follows the voice", () => {
    assert.ok(run({ mood: "speak", mouth: 0.9 }).looks.at(-1)![6] > 0.9);
    assert.ok(run({ mood: "speak", mouth: 0 }).looks.at(-1)![6] < 0.3);
  });

  it("holds a thing in his hand, and puts one down before he takes the next", () => {
    const state: Record<string, unknown> = { ...base, prop: "wrench" };
    const p = body.pebble(state);
    let t = 0;
    const go = (n: number) => { for (let i = 0; i < n; i++) p.rig.at((t += 1 / 60), 1 / 60); };
    go(60);
    assert.equal(p.rig.carry, "wrench");
    state.prop = "envelope";
    go(1);
    assert.equal(p.rig.carry, "wrench", "still shrinking away");
    go(90);
    assert.equal(p.rig.carry, "envelope");
    state.prop = "none";
    go(120);
    assert.equal(p.rig.carry, "none");
  });

  it("turns round to walk left", () => {
    assert.ok(run({ locomotion: "walk" }).shape.view.turn > 45);
    assert.ok(run({ locomotion: "walk", left: true }).shape.view.turn < -45);
  });
});

describe("the shapes he makes himself", () => {
  it("a shape with mistakes in it is still read, with a note about each", () => {
    const s = Clay.read({ name: "odd", parts: [{ kind: "ball", at: [0, 1, 0], size: 1 }, { kind: "zeppelin" }], face: { on: "nose" } });
    assert.ok(s.parts.length >= 1);
    assert.ok(s.notes.some((n: string) => /nose/.test(n)));
  });

  it("he melts from himself into it and back", () => {
    const l = new Clay.Lump(body.pebble({ ...base }));
    l.go({ name: "ball", parts: [{ kind: "ball", at: [0, 1, 0], size: 1 }] });
    for (let i = 0; i < 240; i++) l.step(1 / 60);
    assert.equal(l.s.length, 1);
    l.go(body.pebble({ ...base }));
    for (let i = 0; i < 240; i++) l.step(1 / 60);
    assert.ok(l.s.length > 15);
  });
});

describe("his stills", () => {
  it("one for every mood, for his hands down, and for every beat, named by its content", () => {
    for (const m of MOOD_INPUT) assert.ok(m in POSES, m);
    for (const b of ["nod", "wince", "wave", "acted", "perk", "shimmy"]) assert.ok(`beat-${b}` in POSES, b);
    for (const u of Object.values(POSES)) {
      assert.match(u, /^\/edward\/pose\/[\w-]+-[0-9a-f]{8}\.webp$/);
      assert.ok(existsSync(resolve(ROOT, `public${u}`)), u);
    }
    assert.equal(readdirSync(resolve(ROOT, "public/edward/pose")).length, Object.keys(POSES).length, "one drawn and forgotten");
  });

  it("the picture's box puts his feet on the poster's foot line", async () => {
    const { UNIT } = await import("../lib/clay/figure.js");
    assert.equal(POSTER_FOOT.y - ARTBOARD.viewBoxY, 53);
    assert.ok(2.15 * UNIT < 34, "he fits the box, antenna and all");
  });
});

describe("reading the poster's attributes", () => {
  const base = { mood: "idle", gaze: null, glance: null, hands: null, live: false, className: "pane-avatar", locomotion: null, prop: null };

  it("maps every attribute to its input index", () => {
    const s = bodyStateFor({ ...base, mood: "work", gaze: "up", hands: "down", live: true, className: "face-left", locomotion: "climb", prop: "clipboard" });
    assert.deepEqual(s, {
      mood: MOOD_INPUT.indexOf("work"),
      gaze: GAZE_INPUT.indexOf("up"),
      handsDown: true,
      live: true,
      left: true,
      locomotion: LOCOMOTION_INPUT.indexOf("climb"),
      prop: PROP_INPUT.indexOf("clipboard"),
    });
  });

  it("an explicit gaze wins over an idle glance", () => {
    assert.equal(bodyStateFor({ ...base, gaze: "left", glance: "right" }).gaze, GAZE_INPUT.indexOf("left"));
    assert.equal(bodyStateFor({ ...base, glance: "down" }).gaze, GAZE_INPUT.indexOf("down"));
  });

  it("unknown values fall back to index 0, never a guess", () => {
    assert.deepEqual(bodyStateFor({ ...base, mood: "dancing", gaze: "sideways", locomotion: "moonwalk", prop: "cake" }), {
      mood: 0, gaze: 0, handsDown: false, live: false, left: false, locomotion: 0, prop: 0,
    });
  });

  it("the hub's old walking classes become locomotion", () => {
    assert.equal(locomotionFromClass("pane-avatar walking"), "walk");
    assert.equal(locomotionFromClass("pane-avatar hub-pushing"), "push");
    assert.equal(locomotionFromClass("pane-avatar walk-arrive"), "idle");
    assert.equal(bodyStateFor({ ...base, className: "pane-avatar walking" }).locomotion, LOCOMOTION_INPUT.indexOf("walk"));
  });
});

describe("props tell the truth about the work", () => {
  it("only a running tool earns a prop", () => {
    assert.equal(propForTool("web_search"), "magnifier");
    assert.equal(propForTool("web_fetch"), "magnifier");
    assert.equal(propForTool("browser"), "magnifier");
    assert.equal(propForTool("bash"), "wrench");
    assert.equal(propForTool("str_replace_based_edit_tool"), "wrench");
    assert.equal(propForTool("plan"), "clipboard");
    assert.equal(propForTool("send_message"), "envelope");
    assert.equal(propForTool("tell_owner"), "envelope");
    assert.equal(propForTool("memory"), "none");
    assert.equal(propForTool(null), "none");
    assert.equal(propForTool(undefined), "none");
  });
});

describe("idle fidgets", () => {
  it("only the live Edward, standing idle, fidgets", () => {
    assert.equal(fidgetsAllowed("idle", "idle", true), true);
    assert.equal(fidgetsAllowed("idle", "idle", false), false);
    assert.equal(fidgetsAllowed("idle", "walk", true), false);
    assert.equal(fidgetsAllowed("work", "idle", true), false);
    assert.equal(fidgetsAllowed("offline", "idle", true), false);
  });

  it("are rare (2–4 min apart), small, and sleepy ones are yawns and nodding off", () => {
    for (const r of [0, 0.5, 0.999]) {
      const f = pickFidget("idle", () => r);
      assert.ok(f.inMs >= 120000 && f.inMs <= 240000);
      assert.ok(["tilt", "wiggle", "stretch"].includes(f.fidget));
      assert.ok(["yawn", "nodoff"].includes(pickFidget("sleepy", () => r).fidget));
    }
  });
});

describe("loading", () => {
  const figure = readFileSync(resolve(ROOT, "components/pane/EdwardFigure.tsx"), "utf8");
  it("the engine is never in a page's first load", () => {
    assert.match(figure, /lazy\(\(\) => import\("\.\/ClayEdward"\)\)/);
    assert.doesNotMatch(figure, /clay\/(engine|figure|pebble)/);
  });
  it("reduced motion never mounts the canvas", () => {
    assert.match(figure, /if \(!animated \|\| prefersReducedMotion\(\) \|\| !canRunLive\(\)\) return;/);
  });
});
