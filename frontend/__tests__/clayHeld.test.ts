// What he holds and the skin he is drawn from must agree, also just after he took a shape off. They once didn't: picking
// up a prop after wearing a shape stopped his picture, and he stayed a still until the page was opened again.
import assert from "node:assert/strict";
import { test } from "node:test";

import { Clay } from "../lib/clay/engine.js";
import { PROPS, pebble } from "../lib/clay/pebble.js";

const parts = (state: Record<string, unknown>) => pebble({ mood: "idle", locomotion: "idle", bind: true, ...state }).parts.length;
const BALL = { name: "ball", parts: [{ kind: "ball", at: [0, 1, 0], size: [1, 1, 1] }], face: { at: [0, 1, 0.5], size: 0.6 } };

test("after a shape, every prop he picks up or puts away has its lumps", () => {
  const need = Object.fromEntries(PROPS.map((prop) => [prop, parts({ prop })]));
  for (const wait of [0, 20, 45, 53, 70, 200]) {
    const state = { mood: "work", locomotion: "idle", beat: "none", beatAt: -99, prop: "none", gaze: "none", live: true, turn: null, ground: { walk: 0, run: 0 }, mouth: 0, level: 0 };
    const lump = new Clay.Lump(pebble(state));
    lump.made("smooth");
    lump.t = 0;
    lump.go(Clay.read(BALL));
    for (let i = 0; i < 60; i++) lump.step(1 / 60);
    lump.go(pebble(state));
    for (const prop of ["wrench", "clipboard", "none"]) {
      for (let i = 0; i < wait; i++) lump.step(1 / 60);
      state.prop = prop;
      for (let i = 0; i < 90; i++) {
        lump.step(1 / 60);
        if (lump.fresh && lump.age < 0.9) continue; // still melting: pressed from the lumps themselves (figure.js)
        const held = need[lump.shape.rig.carry];
        const there = lump.s.slice(0, held).filter((o: { dead: boolean }) => !o.dead).length;
        assert.equal(there, held, `${prop}, ${wait} frames after the last change, ${i} frames in`);
      }
    }
  }
});
