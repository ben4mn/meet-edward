// An unread receipt is a quiet "new since you looked" mark on the rows that show
// it — never a badge — and it is seen once it has been on screen (POST
// /api/mind/thoughts/seen).

import { describe, it, beforeEach } from "node:test";
import assert from "node:assert/strict";

import { thoughtIdOf, newThoughtIds, markThoughtsSeen, _resetSeen } from "../lib/thoughtsSeen.ts";

describe("thoughtIdOf", () => {
  it("reads a journal entry's id from its /chat link", () => {
    assert.equal(thoughtIdOf("/chat?c=t-parker"), "t-parker");
    assert.equal(thoughtIdOf("/chat?c=thought%3A12&x=1"), "thought:12");
  });
  it("is null for anything else", () => {
    assert.equal(thoughtIdOf("/settings/thoughts"), null);
    assert.equal(thoughtIdOf(""), null);
    assert.equal(thoughtIdOf(undefined), null);
  });
});

describe("newThoughtIds", () => {
  it("names the rows on screen whose thought is unread", () => {
    const rows = [{ href: "/chat?c=t-a" }, { href: "/chat?c=t-b" }, { href: "/settings/thoughts" }];
    assert.deepEqual(newThoughtIds(rows, ["t-b", "t-z"]), ["t-b"]);
    assert.deepEqual(newThoughtIds(rows, []), []);
  });
});

describe("markThoughtsSeen", () => {
  const posts: unknown[] = [];
  beforeEach(() => {
    posts.length = 0;
    _resetSeen();
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      posts.push({ path: String(input).replace(/^https?:\/\/[^/]+/, ""), body: JSON.parse(String(init?.body)) });
      return new Response(JSON.stringify({ seen: 1 }), { status: 200 });
    }) as typeof fetch;
  });

  it("posts the ids once, and never again for the same ones", async () => {
    assert.equal(await markThoughtsSeen(["t-a", "t-b"]), true);
    assert.equal(await markThoughtsSeen(["t-a", "t-b"]), false, "already sent");
    assert.equal(await markThoughtsSeen(["t-b", "t-c"]), true);
    assert.deepEqual(posts, [
      { path: "/api/mind/thoughts/seen", body: { ids: ["t-a", "t-b"] } },
      { path: "/api/mind/thoughts/seen", body: { ids: ["t-c"] } },
    ]);
  });

  it("sends nothing for nothing", async () => {
    assert.equal(await markThoughtsSeen([]), false);
    assert.equal(posts.length, 0);
  });

  it("a failed post is tried again next time", async () => {
    globalThis.fetch = (async () => {
      throw new Error("offline");
    }) as typeof fetch;
    assert.equal(await markThoughtsSeen(["t-a"]), false);
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      posts.push({ body: JSON.parse(String(init?.body)) });
      return new Response("{}", { status: 200 });
    }) as typeof fetch;
    assert.equal(await markThoughtsSeen(["t-a"]), true);
    assert.deepEqual(posts, [{ body: { ids: ["t-a"] } }]);
  });
});
