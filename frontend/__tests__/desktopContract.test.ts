// Edward for Mac plays the same body as the web.
//
// desktop/Sources/EdwardCore/BodyContract.swift mirrors lib/edwardBody.ts, and
// the app bundles public/edward/body.html. These fail when either drifts, so a
// change to him can't ship to the web and leave the app on the old one.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import {
  BEAT_CLIP_MS,
  BEAT_INPUT,
  GAZE_INPUT,
  LOCOMOTION_INPUT,
  MOOD_INPUT,
  PROP_INPUT,
  BODY_INPUTS,
} from "../lib/edwardBody.ts";
import { ARTBOARD, POSTER_FOOT } from "../lib/edwardBox.ts";

const REPO = resolve(import.meta.dirname, "../..");
const swift = readFileSync(resolve(REPO, "desktop/Sources/EdwardCore/BodyContract.swift"), "utf8");

function swiftList(name: string): string[] {
  const m = new RegExp(`static let ${name} = \\[([^\\]]*)\\]`).exec(swift);
  assert.ok(m, `${name} missing from BodyContract.swift`);
  return [...m[1].matchAll(/"([^"]*)"/g)].map((x) => x[1]);
}

describe("what the Mac app tells his body", () => {
  it("lists every enum in the same order", () => {
    assert.deepEqual(swiftList("moods"), [...MOOD_INPUT]);
    assert.deepEqual(swiftList("locomotions"), [...LOCOMOTION_INPUT]);
    assert.deepEqual(swiftList("props"), [...PROP_INPUT]);
    assert.deepEqual(swiftList("beats"), [...BEAT_INPUT]);
    assert.deepEqual(swiftList("gazes"), [...GAZE_INPUT]);
  });

  it("declares the same inputs, in the same order", () => {
    const pairs = [...swift.matchAll(/\("(\w+)", "(number|boolean|trigger)"\)/g)].map((m) => ({ name: m[1], type: m[2] }));
    assert.deepEqual(pairs, BODY_INPUTS.map((i) => ({ name: i.name, type: i.type })));
  });

  it("knows every clip's length", () => {
    for (const [k, ms] of Object.entries(BEAT_CLIP_MS)) {
      assert.match(swift, new RegExp(`"${k}": ${ms}\\b`), k);
    }
  });

  it("stands on the artboard's foot point", () => {
    // The apps count two units to one of the web's box.
    const fx = (POSTER_FOOT.x - ARTBOARD.viewBoxX) * 2;
    const fy = (POSTER_FOOT.y - ARTBOARD.viewBoxY) * 2;
    assert.match(swift, new RegExp(`artboardSize = \\(width: ${ARTBOARD.width * 2}\\.0, height: ${ARTBOARD.height * 2}\\.0\\)`));
    assert.match(swift, new RegExp(`footPoint = \\(x: ${fx}\\.0, y: ${fy}\\.0\\)`));
  });
});

describe("the Mac app bundles his body", () => {
  const web = readFileSync(resolve(REPO, "frontend/public/edward/body.html"));
  for (const copy of ["desktop/Sources/EdwardForMac/Resources/body.html"]) {
    it(`${copy} is the web's (run scripts/clay/body.cjs)`, () => {
      assert.ok(Buffer.compare(readFileSync(resolve(REPO, copy)), web) === 0);
    });
  }

  it("is packed from the source as it stands", () => {
    execFileSync("node", [resolve(REPO, "frontend/scripts/clay/body.cjs"), "--check"], { stdio: "pipe" });
  });
});
