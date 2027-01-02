// Edward's face (lib/clay/faces.js): what it can do, how feelings mix, and the ones he puts on himself.
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { BEATS as ACTED, MOODS as ROUNDS, PLAYS } from "../lib/clay/acting.js";
import { Clay } from "../lib/clay/engine.js";
import { FEELINGS, KEYS, PARTS, ROOM, faceOf, fitFace, lively, reach } from "../lib/clay/faces.js";
import { MOODS, pebble } from "../lib/clay/pebble.js";
import { MoveRunner, getMoving, setMoving } from "../lib/clay/moves";

const at = (face: number[] | null, key: string) => face![KEYS.indexOf(key)];
const inRange = (f: number[], slack = 0) => (PARTS as [string, number, number][]).every(([, lo, hi], i) => Number.isFinite(f[i]) && f[i] >= lo - slack && f[i] <= hi + slack);

describe("Edward's faces", () => {
  it("the server offers the ones the engine draws, and every one is whole", () => {
    const py = readFileSync(resolve(import.meta.dirname, "../../backend/services/faces_service.py"), "utf8");
    const from = (a: string) => py.slice(py.indexOf(a), py.indexOf(")\n", py.indexOf(a)));
    assert.deepEqual([...from("FEELINGS = (").matchAll(/"([a-z]+)"/g)].map((m) => m[1]), Object.keys(FEELINGS));
    const parts = [...py.slice(py.indexOf("PARTS:"), py.indexOf("\n}", py.indexOf("PARTS:"))).matchAll(/"(\w+)": "/g)].map((m) => m[1]);
    const known = new Set(parts.flatMap((k) => (k === "brows" ? ["browR", "browL"] : ["lid", "slant", "cheek", "wink", "tilt", "big"].includes(k) ? [k + "R", k + "L"] : [k])));
    assert.deepEqual([...known].sort(), [...KEYS].sort());
    for (const name of Object.keys(FEELINGS)) assert.ok(inRange(faceOf(name)!), name);
    assert.equal(faceOf("purple"), null);
  });

  it("no two feelings look the same", () => {
    const names = Object.keys(FEELINGS);
    for (const a of names) for (const b of names) if (a < b) {
      const far = faceOf(a)!.reduce((n: number, v: number, i: number) => n + Math.abs(v - faceOf(b)![i]) / (PARTS[i][2] as number), 0);
      assert.ok(far > 0.4, `${a} and ${b}: ${far}`);
    }
  });

  it("stay on his visor: any feeling, blend or face of his own, wherever he looks and however he is turned", () => {
    const names = Object.keys(FEELINGS);
    const own = [Object.fromEntries((PARTS as [string, number, number][]).map(([k, , hi]) => [k, hi])), Object.fromEntries((PARTS as [string, number, number][]).map(([k, lo]) => [k, lo])), { of: "love", big: 0.5, gap: 0.36, brows: 1.5 }, { of: "teary", h: 0.26, side: -1, skew: -1 }];
    const faces = [...names.map((n) => faceOf(n)!), ...names.map((n, i) => faceOf(`${n} + ${names[(i * 7 + 3) % names.length]}`)!), ...own.map((o) => faceOf(o)!)];
    for (const face of faces) for (const look of [[0, 0], [1, 1], [-1, -1], [1, -1]]) for (const toward of [[0, 0, 1], [0.6, 0.1, 0.79], [-0.8, 0.3, 0.5]]) {
      const live = lively(face, 3.3, 0.2, 0.7);
      const [dx, dy, size] = fitFace(live, look, 1, toward);
      for (const [x, y] of reach(live)) assert.ok(((size * x + dx) / ROOM.visor[0]) ** 4 + ((size * y + dy) / ROOM.visor[1]) ** 4 <= 1.001, `${look} ${toward} ${x} ${y}`);
    }
    const [dx, dy, size] = fitFace(faceOf("calm")!);
    assert.deepEqual([dx, dy, size].map((v) => +v.toFixed(6) + 0), [0, 0, 1], "his calm face is where it always was");
    assert.ok(fitFace(faceOf("amazed")!)[2] > 0.8, "a big feeling still looks big");
  });

  it("no lasting blush: his resting face has none, few feelings bring it, and it fades while the face stays", () => {
    for (const calm of ["calm", "content", "happy", "grin", "proud", "listening", "thinking", "attention"]) assert.equal(at(faceOf(calm), "blush"), 0, calm);
    assert.ok(at(lively(faceOf("proud + shy")!, 1, 1), "blush") > 0.3);
    assert.equal(at(lively(faceOf("proud + shy")!, 7, 7), "blush"), 0);
  });

  it("left alone he rests, with one small thing every few minutes; under the pointer he plays, and then rests again", () => {
    let seed = 7;
    const luck = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const state: Record<string, unknown> = { mood: "idle", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", mouth: 0, level: 0, live: true, turn: null, luck };
    const he = pebble(state) as unknown as { rig: { busy: boolean; rest: boolean; at(t: number, dt: number): unknown } };
    let t = 0;
    const over = (seconds: number) => {
      let [rest, plays, was, n] = [0, [] as unknown[], state.doing, 0];
      for (const end = t + seconds; t < end; t += 0.05, n++) {
        he.rig.at(t, 0.05);
        if (he.rig.rest) rest++;
        if (state.doing && state.doing !== was) plays.push(state.doing);
        was = state.doing;
      }
      return { rest: rest / n, plays };
    };
    const alone = over(600);
    assert.ok(alone.rest > 0.8 && alone.plays.length >= 1 && alone.plays.length <= 5, JSON.stringify(alone));
    assert.ok(alone.plays.every((p) => ["look", "hips", "behind", "scuff"].includes(p as string)));
    Object.assign(state, { hover: true, greeted: t });
    const hovered = over(60);
    assert.ok(hovered.rest === 0 && hovered.plays.length >= 3, JSON.stringify(hovered));
    state.hover = false;
    over(15);
    assert.ok(over(40).rest > 0.7, "he settles again");
    Object.assign(state, { hover: true, live: false });
    assert.ok(over(30).plays.length >= 1, "with his idle moments off he still answers the pointer");
  });

  it("mixes them, takes a share of one, and lets him set his own numbers", () => {
    const [proud, shy, both] = ["proud", "shy", "proud + shy"].map((n) => faceOf(n)!);
    both.forEach((v: number, i: number) => assert.ok(Math.abs(v - (proud[i] + shy[i]) / 2) < 1e-9));
    assert.ok(at(faceOf("sad 30%"), "curve") > at(faceOf("sad"), "curve") && at(faceOf("sad 30%"), "curve") < at(faceOf("calm"), "curve"));
    const own = faceOf({ of: "happy", browR: 1, lid: 9 })!;
    assert.equal(at(own, "browR"), 1);
    assert.equal(at(own, "lidL"), 1, "held to what it can do");
    assert.equal(at(own, "blush"), at(faceOf("happy"), "blush"));
    assert.equal(at(faceOf("excited 20% + calm"), "star"), 0, "never half a star");
  });

  it("every move is acted with faces that exist", () => {
    const keys = [...Object.values(ACTED), ...Object.values(PLAYS), ...Object.values(ROUNDS).map((r) => (r as [number, unknown[]])[1])] as [number, { face?: string }][][];
    let n = 0;
    for (const list of keys) for (const [, pose] of list) if (pose.face) { n++; assert.ok(faceOf(pose.face), pose.face); }
    assert.ok(n > 100, String(n));
    for (const m of MOODS) assert.ok(faceOf(m), m);
  });

  it("is never quite still, stays a face, and shapes words", () => {
    for (const name of Object.keys(FEELINGS)) for (let t = 0; t < 12; t += 0.37) assert.ok(lively(faceOf(name)!, t, t, (t % 1) * 0.9).every(Number.isFinite), name);
    const calm = faceOf("happy")!;
    assert.notDeepEqual(lively(calm, 1, 1), lively(calm, 2, 2));
    const said = [0, 0.2, 0.4, 0.6].map((t) => at(lively(calm, t, 9, 0.8), "round"));
    assert.ok(new Set(said.map((v) => v.toFixed(2))).size > 2);
  });

  it("his own goes over what he does, and over the shape he wears", () => {
    const state: Record<string, unknown> = { mood: "work", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", mouth: 0, level: 0, live: true, turn: null, face: faceOf("love") };
    const shape = pebble(state);
    for (let t = 0; t < 3; t += 0.05) shape.rig.at(t, 0.05);
    assert.equal(at(shape.rig.look, "heart"), 1);
    state.face = null;
    shape.rig.at(3.05, 0.05);
    assert.equal(at(shape.rig.look, "heart"), 0);
    const lump = new Clay.Lump(shape);
    for (let i = 0; i < 60; i++) lump.step(1 / 60);
    assert.ok(lump.face.length === 9 + KEYS.length && lump.face.every(Number.isFinite), "every part of it moves");
  });

  it("a move can carry one, taken off when the move is over", () => {
    const said: (string | null)[] = [];
    const runner = new MoveRunner();
    const body = { free: () => true, play: () => {}, fire: () => 1000, walk: () => 0, face: (f: string | null) => void said.push(f) };
    const m = { id: "a", moves: ["wave:proud + shy"], loop: false, roam: false, age_s: 0, left_s: 300 };
    let ms = 0;
    while (runner.tick(m, body, (ms += 300))) assert.ok(ms < 1e4);
    assert.deepEqual([said.includes("proud + shy"), said[said.length - 1]], [true, null]);
  });

  it("arrives with his moves, or alone", () => {
    setMoving({ id: "", moves: [], face: { id: "f", show: { of: "happy", browR: 1 }, left_s: 60 } });
    assert.deepEqual(getMoving()?.face, { id: "f", show: { of: "happy", browR: 1 }, left_s: 60 });
    setMoving({ id: "", moves: [], face: { id: "f", show: 3 } });
    assert.equal(getMoving()?.face, null);
    setMoving(null);
  });
});
