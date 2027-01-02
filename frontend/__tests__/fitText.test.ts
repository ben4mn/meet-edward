// Set type that fits its box: Edward's words step down until they no longer
// overflow — never below 12 px, never more than 14 steps.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { fitText } from "../app/(display)/display/hooks/useFitText.ts";

function fixture(height: number, linesAt: (px: number) => number) {
  const style = document.createElement("style");
  style.textContent = ".fit-t { font-size: 100px; }";
  document.head.appendChild(style);
  const box = document.createElement("div");
  const text = document.createElement("div");
  text.className = "fit-t";
  box.appendChild(text);
  document.body.appendChild(box);
  const px = () => parseFloat(text.style.fontSize || getComputedStyle(text).fontSize);
  Object.defineProperty(box, "clientHeight", { get: () => height });
  Object.defineProperty(box, "clientWidth", { get: () => 800 });
  Object.defineProperty(box, "scrollWidth", { get: () => 800 });
  Object.defineProperty(box, "scrollHeight", { get: () => linesAt(px()) * px() });
  return { box, text, px, done: () => { box.remove(); style.remove(); } };
}

describe("fitText", () => {
  it("steps the words down until they fit", () => {
    const f = fixture(150, (px) => (px > 60 ? 2 : 1) + 1); // two lines and a caption at size, fewer when smaller
    fitText(f.box, f.text);
    assert.ok(f.box.scrollHeight <= 150, `still ${f.box.scrollHeight}`);
    assert.ok(f.px() >= 40, `shrank too far: ${f.px()}`);
    f.done();
  });

  it("leaves words that fit alone", () => {
    const f = fixture(300, () => 2);
    fitText(f.box, f.text);
    assert.equal(f.text.style.fontSize, "");
    f.done();
  });

  it("never below 12 px, however long", () => {
    const f = fixture(10, () => 50);
    fitText(f.box, f.text);
    assert.ok(f.px() >= 12);
    f.done();
  });

  it("an unlaid-out box is left alone", () => {
    const f = fixture(0, () => 5);
    fitText(f.box, f.text);
    assert.equal(f.text.style.fontSize, "");
    f.done();
  });
});

// at a 1280×800 tab "A thought" (a words piece) still overflowed at 12 px
// and was cut mid-line. Words that cannot fit whole are clamped to the lines
// that do, ending in an ellipsis — never half a line.
import { readFileSync } from "node:fs";
import { wholeLines } from "../app/(display)/display/hooks/useFitText.ts";

describe("wholeLines", () => {
  it("counts the lines that fit whole", () => {
    assert.equal(wholeLines(100, 24), 4);
    assert.equal(wholeLines(96, 24), 4);
    assert.equal(wholeLines(95.5, 24), 4, "sub-pixel rounding forgiven");
    assert.equal(wholeLines(70, 24), 2);
  });
  it("always keeps one line, and nothing when not laid out", () => {
    assert.equal(wholeLines(10, 24), 1);
    assert.equal(wholeLines(0, 24), 0);
    assert.equal(wholeLines(100, 0), 0);
  });
});

describe("fitText with a clamp", () => {
  it("clamps words that still overflow at the floor to whole lines", () => {
    const f = fixture(60, () => 50);
    f.text.style.lineHeight = "20px";
    fitText(f.box, f.text, { clamp: true });
    assert.equal(f.text.dataset.clamped, "true");
    assert.equal(f.text.style.getPropertyValue("--clamp-lines"), "3");
    f.done();
  });
  it("a unitless line height is read against the font size", () => {
    const f = fixture(60, () => 50);
    f.text.style.lineHeight = "1.25";
    fitText(f.box, f.text, { clamp: true });
    const px = f.px();
    assert.equal(f.text.style.getPropertyValue("--clamp-lines"), String(Math.max(1, Math.floor(61 / (px * 1.25)))));
    f.done();
  });
  it("words that fit are never clamped, and a refit lifts an old clamp", () => {
    const f = fixture(300, () => 2);
    f.text.dataset.clamped = "true";
    f.text.style.setProperty("--clamp-lines", "2");
    fitText(f.box, f.text, { clamp: true });
    assert.equal(f.text.dataset.clamped, undefined);
    assert.equal(f.text.style.getPropertyValue("--clamp-lines"), "");
    f.done();
  });
  it("without the option nothing is clamped (the speech lane)", () => {
    const f = fixture(60, () => 50);
    fitText(f.box, f.text);
    assert.equal(f.text.dataset.clamped, undefined);
    f.done();
  });
  it("the stage's words clamp with an ellipsis", () => {
    const css = readFileSync(new URL("../app/(display)/display/display.css", import.meta.url), "utf8");
    const m = /\.st-words-text\[data-clamped="true"\]\s*\{([^}]*)\}/.exec(css);
    assert.ok(m, "a clamped rule");
    assert.match(m![1], /display:\s*-webkit-box/);
    assert.match(m![1], /-webkit-box-orient:\s*vertical/);
    assert.match(m![1], /-webkit-line-clamp:\s*var\(--clamp-lines\)/);
    assert.match(m![1], /overflow:\s*hidden/);
    const tiles = readFileSync(new URL("../app/(display)/display/components/AuthoredTiles.tsx", import.meta.url), "utf8");
    assert.match(tiles, /useFitText\(boxRef, textRef, `\$\{piece\.size\}\|\$\{piece\.text\}[^`]*`, \{ clamp: true \}\)/);
  });
});
