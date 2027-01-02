// Edward's changes to the app (lib/appLayer.ts, components/layout/AppLayer.tsx).
import { afterEach, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  cachedLayer, endTrial, isPlain, itemsOn, keepLayer, offVersion, pieceHost, readLayer, settle, shutsOwnerOut, startTrial, turnOff,
  type LayerItem,
} from "../lib/appLayer.ts";

const item = (more: Partial<LayerItem> = {}): LayerItem => ({
  name: "a.html", kind: "html", on: [], place: "after", at: "#here", text: "<p>hi</p>", ...more,
});

describe("which page has what", () => {
  it("no pages named is every page, a page covers what is under it", () => {
    const all = item(), today = item({ on: ["/today"] }), settings = item({ on: ["/settings"] });
    assert.deepEqual(itemsOn([all, today, settings], "/today"), [all, today]);
    assert.deepEqual(itemsOn([all, today, settings], "/settings/model"), [all, settings]);
    assert.deepEqual(itemsOn([today], "/todayish"), []);
  });
  it("?plain=1 is the app as built", () => {
    assert.equal(isPlain("?c=1&plain=1"), true);
    assert.equal(isPlain("?c=1"), false);
  });
  it("an answer with no items is nothing new; the last layer is kept for the next open", () => {
    assert.equal(readLayer({ version: "v1" }), null);
    const kept = new Map<string, string>();
    const storage = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
    assert.equal(cachedLayer(storage), null);
    keepLayer(storage, { version: "v1", items: [item()] });
    assert.deepEqual(cachedLayer(storage), { version: "v1", items: [item()] });
  });
});

describe("where a piece goes", () => {
  beforeEach(() => {
    document.body.innerHTML = '<main><section id="here"><b>x</b></section><footer></footer></main>';
  });
  afterEach(() => {
    document.body.innerHTML = "";
  });
  const order = (el: string) => [...document.querySelector(el)!.children].map((c) => c.getAttribute("data-edward-app") ?? c.tagName);

  it("before, after, first and last inside", () => {
    for (const place of ["before", "after", "start", "end"] as const) assert.ok(settle(pieceHost(place), item({ place })));
    assert.deepEqual(order("main"), ["before", "SECTION", "after", "FOOTER"]);
    assert.deepEqual(order("#here"), ["start", "B", "end"]);
  });
  it("two pieces at one place settle once: neither pushes the other for ever", () => {
    const a = pieceHost("a"), b = pieceHost("b");
    settle(a, item());
    settle(b, item());
    const first = order("main");
    settle(a, item());
    settle(b, item());
    assert.deepEqual(order("main"), first);
  });
  it("comes back when the page around it was drawn again, and leaves with its element", () => {
    const host = pieceHost("a");
    settle(host, item());
    document.querySelector("main")!.innerHTML = '<section id="here"></section>';
    assert.ok(settle(host, item()));
    assert.deepEqual(order("main"), ["SECTION", "a"]);
    document.querySelector("#here")!.remove();
    assert.equal(settle(host, item()), false);
    assert.equal(host.isConnected, false);
  });
  it("words that are no selector place nothing", () => {
    assert.equal(settle(pieceHost("a"), item({ at: "section[" })), false);
  });
});

describe("a change that breaks the app takes itself off", () => {
  const store = () => {
    const kept = new Map<string, string>();
    return { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v), removeItem: (k: string) => void kept.delete(k) };
  };
  it("a version the app did not live through is off at the next open, and found out once", () => {
    const s = store();
    startTrial(s, "v1"); // and the page froze: nothing ended the trial
    assert.deepEqual(offVersion(s), { version: "v1", froze: true });
    assert.deepEqual(offVersion(s), { version: "v1", froze: false });
  });
  it("one it lived through stays, and one turned off is remembered", () => {
    const s = store();
    startTrial(s, "v1");
    endTrial(s);
    assert.equal(offVersion(s).version, null);
    turnOff(s, "v2");
    assert.deepEqual(offVersion(s), { version: "v2", froze: false });
  });
  it("only when his styles are why there is no way in", () => {
    document.body.innerHTML = '<style data-edward-style="a.css">x{}</style><main><textarea></textarea></main>';
    const style = document.querySelector("style")!;
    const without = () => style.getAttribute("media") === "not all";
    assert.equal(shutsOwnerOut(() => without()), true); // there once his are off
    assert.equal(style.hasAttribute("media"), false); // and they are put back
    assert.equal(shutsOwnerOut(() => true), false);
    assert.equal(shutsOwnerOut(() => false), false); // a page with nothing of its own
    assert.equal(shutsOwnerOut((sel) => !sel.includes("settings") || false), false); // buttons, never a box: a sheet
    document.body.innerHTML = "";
  });
});
