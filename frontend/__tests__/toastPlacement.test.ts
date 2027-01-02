// On a foldable's cover screen a toast above the dock covered the card
// under it for 4.5–7 s — after "Log given" the next card's button sat under
// "Logged · Undo". On the phone a toast now takes the presence bar's band
// (Edward is the status bar: the toast is his line for its moment), clear of the
// bar's own buttons on the right, one row at most 48 px tall, and
// touch-transparent but for its own button — so no card is ever under it and
// nothing under it loses a tap. md+ keeps bottom-right; pages without the phone
// shell keep the old place.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const css = fs.readFileSync(path.join(ROOT, "app/globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

/** The body of the first `@media (max-width: 767px)` block that mentions `needle`. */
function phoneBlock(needle: string): string {
  const re = /@media\s*\(max-width:\s*767px\)\s*\{/g;
  for (let m = re.exec(css); m; m = re.exec(css)) {
    let depth = 1;
    let i = re.lastIndex;
    for (; i < css.length && depth; i++) depth += css[i] === "{" ? 1 : css[i] === "}" ? -1 : 0;
    const body = css.slice(re.lastIndex, i - 1);
    if (body.includes(needle)) return body;
  }
  return "";
}

function decl(block: string, selector: string): string {
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let out = "";
  for (let m = re.exec(block); m; m = re.exec(block)) {
    if (m[1].split(",").map((s) => s.trim()).includes(selector)) out += m[2];
  }
  return out;
}

const SHELL = "html:has([data-mobile-header])";

describe("toasts on the phone take the presence bar's band", () => {
  const block = phoneBlock("data-toast-viewport");

  it("sit at the top, under the status inset, never above the dock", () => {
    const v = decl(block, `${SHELL} [data-toast-viewport]`);
    assert.ok(v, "a phone-shell rule for the viewport");
    assert.match(v, /top:\s*calc\(var\(--app-top-inset,\s*var\(--safe-top\)\)/);
    assert.match(v, /bottom:\s*auto/);
  });

  it("stay clear of the bar's own buttons on the right (two 44 pt icons)", () => {
    const v = decl(block, `${SHELL} [data-toast-viewport]`);
    const right = /right:\s*(\d+)px/.exec(v);
    assert.ok(right && Number(right[1]) >= 94, `right ${right?.[1]}`);
    assert.match(v, /left:\s*\d+px/);
  });

  it("are one row no taller than the bar, with a 44 pt button", () => {
    const item = decl(block, `${SHELL} [data-toast-viewport] > div`);
    assert.match(item, /min-height:\s*44px/);
    const max = /max-height:\s*(\d+)px/.exec(item);
    assert.ok(max && Number(max[1]) <= 48, `max-height ${max?.[1]}`);
    const lines = decl(block, `${SHELL} [data-toast-viewport] p`);
    assert.match(lines, /white-space:\s*nowrap/);
    assert.match(lines, /text-overflow:\s*ellipsis/);
  });

  it("give a long title a second line inside the bar, not an ellipsis", () => {
    // "You picked Fence One Fence" read "You picked Fence O…" beside Open.
    const title = decl(block, `${SHELL} [data-toast-viewport] p:first-child`);
    assert.match(title, /white-space:\s*normal/);
    assert.match(title, /-webkit-line-clamp:\s*2/);
    const line = /line-height:\s*(\d+)px/.exec(title);
    assert.ok(line && Number(line[1]) * 2 <= 44, `line-height ${line?.[1]}`);
  });

  it("let every tap through but their own button's", () => {
    assert.match(decl(block, `${SHELL} [data-toast-viewport] > div`), /pointer-events:\s*none/);
    assert.match(decl(block, `${SHELL} [data-toast-viewport] button`), /pointer-events:\s*auto/);
  });

  it("show only the newest on the phone (no stack spilling over the page)", () => {
    assert.match(decl(block, `${SHELL} [data-toast-viewport] > div:not(:last-child)`), /display:\s*none/);
  });

  it("keep the old place where there is no phone shell", () => {
    const rule = css.match(/\.toast-viewport\s*\{[^}]*\}/)?.[0] ?? "";
    assert.match(rule, /var\(--dock-h\)/);
  });

  it("still fade only under reduced motion", () => {
    assert.match(css, /prefers-reduced-motion:\s*reduce\)\s*\{[^@]*\.animate-fade-rise/);
  });
});
