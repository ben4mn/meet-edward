// The moves Edward asks his body for (lib/clay/moves.ts).
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { PLAY_S } from "../lib/clay/acting.js";
import { BEATS, pebble } from "../lib/clay/pebble.js";
import { GESTURES, MoveRunner, PLACES, STORIES, getMoving, setMoving, type Moving } from "../lib/clay/moves";

const asked = (over: Partial<Moving> = {}): Moving => ({ id: "a", moves: ["left", "dance", "wave"], loop: false, roam: false, age_s: 0, left_s: 300, ...over });

/** A body that takes a second over everything. */
function stage() {
  const did: string[] = [];
  let busy = 0;
  let ms = 0;
  const runner = new MoveRunner();
  const body = {
    free: () => ms >= busy,
    play: (n: string) => { did.push(n); busy = ms + 1000; },
    fire: (n: string) => { did.push(n); return 1000; },
    walk: (n: string) => { did.push(`walk ${n}`); return 1000; },
  };
  return { did, run: (m: Moving | null, seconds: number) => { let more = false; for (const end = ms + seconds * 1000; ms < end; ms += 300) more = runner.tick(m, body, ms, () => 0.5); return more; } };
}

describe("what he asks his body to do", () => {
  it("knows only moves the body has, and the server offers the same ones", () => {
    assert.deepEqual([...STORIES].sort(), Object.keys(PLAY_S).sort());
    for (const g of GESTURES) assert.ok(BEATS.includes(g), g);
    const py = readFileSync(resolve(import.meta.dirname, "../../backend/services/moves_service.py"), "utf8");
    const names = (at: string, end: string) => [...py.slice(py.indexOf(at), py.indexOf(end, py.indexOf(at))).matchAll(at.startsWith("STORIES") ? /"([a-z]+)": /g : /"([a-z]+)"/g)].map((m) => m[1]);
    assert.deepEqual(names("STORIES", "}").sort(), [...STORIES].sort());
    assert.deepEqual(names("GESTURES =", ")"), [...GESTURES]);
    assert.deepEqual(names("PLACES =", ")"), [...PLACES]);
  });

  it("plays them once, in order, and is done", () => {
    const s = stage();
    assert.equal(s.run(asked(), 20), false);
    assert.deepEqual(s.did, ["walk left", "dance", "wave"]);
    s.run(asked(), 20);
    assert.equal(s.did.length, 3, "the same ask again is not a new one");
    s.run(asked({ id: "b", moves: ["sit"] }), 5);
    assert.equal(s.did[3], "sit");
  });

  it("over and over while it holds, with a breath between, and stops when it lapses", () => {
    const s = stage();
    s.run(asked({ moves: ["tune"], loop: true }), 60);
    assert.ok(s.did.length >= 6 && s.did.length <= 15, String(s.did.length));
    const n = s.did.length;
    assert.equal(s.run(null, 30), false);
    assert.equal(s.did.length, n);
  });

  it("a page opened long after leaves an old one alone", () => {
    const s = stage();
    s.run(asked({ age_s: 200 }), 20);
    assert.deepEqual(s.did, []);
  });

  it("reads only what looks like one", () => {
    setMoving({ id: "x", moves: ["wave", 3], roam: true });
    assert.deepEqual(getMoving(), { id: "x", moves: ["wave"], loop: false, roam: true, age_s: 0, left_s: 0, face: null });
    for (const odd of [null, undefined, "x", {}, []]) { setMoving(odd); assert.equal(getMoving(), null); }
  });
});

describe("something waits for Ellis", () => {
  it("he calls once, goes back to his own small things, and calls again minutes later", () => {
    const state: Record<string, unknown> = { mood: "attention", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", mouth: 0, level: 0, live: true, turn: null };
    const shape = pebble(state);
    let calls = 0;
    let was = true;
    let stories = 0;
    for (let t = 0; t < 600; t += 0.05) {
      shape.rig.at(t, 0.05);
      if (state.free !== was) { was = !!state.free; if (!was) calls++; }
      if (state.doing) stories++;
      assert.equal(shape.rig.ink, "amber");
    }
    assert.equal(calls, 3, "at once, and every 4 to 5 minutes");
    assert.ok(stories > 0);
  });
});

describe("left alone", () => {
  it("he rests, does a small quiet thing every few minutes, and nothing big unless he asks", () => {
    const state: Record<string, unknown> = { mood: "idle", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", mouth: 0, level: 0, live: true, turn: null };
    const shape = pebble(state);
    const seen: string[] = [];
    let on = 0;
    let steps = 0;
    for (let t = 0; t < 3600; t += 0.1, steps++) {
      shape.rig.at(t, 0.1);
      const doing = state.doing as string | null;
      if (doing) on++;
      if (doing && doing !== seen[seen.length - 1]) seen.push(doing);
    }
    assert.deepEqual([...new Set(seen)].sort(), ["behind", "hips", "look", "scuff"]);
    assert.ok(seen.length >= 10 && seen.length <= 30, String(seen.length));
    assert.ok(on / steps < 0.06, String(on / steps));
    state.play = "sneeze";
    let did = false;
    for (let t = 3600; t < 3630; t += 0.1) { shape.rig.at(t, 0.1); did ||= state.doing === "sneeze"; }
    assert.ok(did, "asked, he sneezes");
  });
});
