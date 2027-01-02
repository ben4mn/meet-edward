// The Pane section of globals.css.
//
// His motion is his clay body's (__tests__/edwardBody.test.ts). What is left in CSS is his still: the fade to the
// canvas, its beats as other pictures, the mirror. These pin the design system's rules for it (§4 and §7):
//   * no keyframes and no loops: nothing in CSS moves him;
//   * every transition is opacity only, at most 120 ms;
//   * reduced motion keeps readable poses (the canvas never mounts there);
//   * .pane-static is fully still;
//   * no [class*=] selectors.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { BEATS } from "../lib/edwardMood.ts";

const globalsCss = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");

const START = "/* === Pane buddy";
const END = "/* === end Pane buddy === */";

/** The section with its comments removed (a comment is never a selector). */
function paneSection(): string {
  const a = globalsCss.indexOf(START);
  const b = globalsCss.indexOf(END);
  assert.ok(a >= 0, "pane section start marker missing");
  assert.ok(b > a, "pane section end marker missing");
  return globalsCss.slice(a, b + END.length).replace(/\/\*[\s\S]*?\*\//g, "");
}

/** Top-level-ish [selector, body] pairs, ignoring @keyframes contents. */
function rules(css: string): Array<[string, string]> {
  const noFrames = css.replace(/@keyframes[^{]+\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, "");
  const out: Array<[string, string]> = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(noFrames)) !== null) out.push([m[1].trim(), m[2]]);
  return out;
}

function keyframes(css: string): Map<string, string> {
  const out = new Map<string, string>();
  const re = /@keyframes\s+([\w-]+)\s*\{((?:[^{}]*\{[^{}]*\})*[^{}]*)\}/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(css)) !== null) out.set(m[1], m[2]);
  return out;
}

function reducedMotionBlock(css: string): string {
  const i = css.indexOf("@media (prefers-reduced-motion: reduce)");
  assert.ok(i >= 0, "no reduced-motion block in the pane section");
  // Balanced-brace scan from the @media's opening brace.
  let depth = 0;
  let start = -1;
  for (let j = i; j < css.length; j++) {
    if (css[j] === "{") {
      if (depth === 0) start = j;
      depth++;
    } else if (css[j] === "}") {
      depth--;
      if (depth === 0) return css.slice(start + 1, j);
    }
  }
  assert.fail("unbalanced reduced-motion block");
}

/** Rules outside @media blocks (the always-on rules). */
function outsideMedia(css: string): string {
  let out = "";
  let i = 0;
  while (i < css.length) {
    const at = css.indexOf("@media", i);
    if (at < 0) {
      out += css.slice(i);
      break;
    }
    out += css.slice(i, at);
    let depth = 0;
    let j = css.indexOf("{", at);
    for (; j < css.length; j++) {
      if (css[j] === "{") depth++;
      else if (css[j] === "}") {
        depth--;
        if (depth === 0) break;
      }
    }
    i = j + 1;
  }
  return out;
}

describe("pane section", () => {
  it("is delimited so other agents can leave it alone", () => {
    assert.ok(paneSection().length > 0);
  });

  it("has no [class*=] selectors", () => {
    assert.doesNotMatch(paneSection(), /\[class\*=/);
  });
});

describe("no motion in CSS", () => {
  it("declares no keyframes and runs no animation", () => {
    const css = paneSection();
    assert.equal(keyframes(css).size, 0);
    assert.doesNotMatch(outsideMedia(css), /animation\s*:/);
  });

  it("every transition is an opacity fade of at most 120 ms", () => {
    for (const [sel, body] of rules(outsideMedia(paneSection()))) {
      const t = body.match(/transition\s*:\s*([^;]+);/);
      if (!t || t[1].trim() === "none") continue;
      assert.match(t[1], /^opacity\s+(\d+)ms/, sel);
      assert.ok(Number(t[1].match(/(\d+)ms/)![1]) <= 120, sel);
    }
  });

  it("only transform, opacity, overflow and the picture change by state", () => {
    for (const [sel, body] of rules(outsideMedia(paneSection()))) {
      if (!/\[data-|\.face-left|\.pane-static/.test(sel)) continue;
      for (const decl of body.split(";").map((d) => d.trim()).filter(Boolean)) {
        assert.match(decl, /^(opacity|transform|overflow|transition|background-image)\s*:/, `${sel} { ${decl} }`);
      }
    }
  });
});

describe("the poster hands over to the canvas", () => {
  it("fades the poster out once the canvas has drawn, and the canvas in", () => {
    const css = paneSection();
    assert.match(css, /\.pane-avatar\[data-alive="ready"\] > \.pane-still \{ opacity: 0; \}/);
    assert.match(css, /\.pane-avatar\[data-alive="ready"\] > \.pane-alive \{ opacity: 1; \}/);
    assert.match(css, /\.pane-avatar > \.pane-alive \{[^}]*opacity: 0;/);
  });

  it("the bust clips the canvas to head and shoulders", () => {
    assert.match(paneSection(), /\.pane-avatar\[data-variant="bust"\] \{ overflow: hidden; \}/);
  });
});

describe("his still's beats", () => {
  it("every beat has a picture", () => {
    const css = paneSection();
    for (const b of BEATS) assert.match(css, new RegExp(`\\[data-beat="${b}"\\]`), b);
  });
});

describe("reduced motion", () => {
  it("stops any animation and caps every transition at 120 ms", () => {
    const block = reducedMotionBlock(paneSection());
    assert.match(block, /animation: none !important/);
    assert.match(block, /transition-duration: 120ms !important/);
  });
});

describe("still avatars", () => {
  it(".pane-static has no transitions at all", () => {
    assert.match(paneSection(), /\.pane-avatar\.pane-static \*,\s*\.pane-avatar\.pane-static > \.pane-still \{ transition: none; \}/);
  });
});

describe("drawing contract", () => {
  it("face-left mirrors only his still: the live one turns round", () => {
    assert.match(paneSection(), /\.pane-avatar\.face-left > \.pane-still \{ transform: scaleX\(-1\); \}/);
    assert.doesNotMatch(paneSection(), /face-left[^{]*pane-alive/);
  });
});
