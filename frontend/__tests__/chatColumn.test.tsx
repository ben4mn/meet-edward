//. : one reading column on desktop. At 1440 the title sat at x=312 and its
// age at x=1424, 200 px outside the text (508-1228), and the composer (484-1252)
// was wider than the text it belongs to. The header's title, source and age, the
// transcript and the composer's box now share one column (lib/chatColumn.ts
// READING_COLUMN); only tables and code go wider.

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import React from "react";
import { cleanup, render } from "@testing-library/react";

import { READING_COLUMN } from "../lib/chatColumn.ts";
import { TitleRow } from "../components/chat/ConversationHeader.tsx";
import { InputBar } from "../components/chat/InputBar.tsx";

afterEach(cleanup);

const classes = (el: Element) => new Set(el.className.split(/\s+/).filter(Boolean));
const hasColumn = (el: Element) => READING_COLUMN.split(/\s+/).every((c) => classes(el).has(c));

describe("one reading column", () => {
  it("is the transcript's own width: max-w-3xl with its padding", () => {
    for (const c of ["mx-auto", "w-full", "max-w-3xl", "px-4", "md:px-6"]) assert.ok(READING_COLUMN.split(" ").includes(c), c);
  });

  it("the header's title, source and age sit inside it", () => {
    const { container } = render(<TitleRow title="Cabin weekend" source={{ label: "iMessage", edward: false }} when="28m ago" />);
    const col = container.querySelector("[data-reading-column]")!;
    assert.ok(col, "a column inside the row");
    assert.ok(hasColumn(col), col.className);
    assert.ok(col.textContent?.includes("Cabin weekend") && col.textContent.includes("28m ago"));
  });

  it("the composer's box is exactly the text's width", () => {
    const { container } = render(<InputBar onSend={() => {}} isLoading={false} />);
    const col = container.querySelector("[data-composer] > [data-reading-column]")!;
    assert.ok(col, "the composer's column");
    assert.ok(hasColumn(col), col.className);
  });

  it("the transcript uses the same column", () => {
    const src = readFileSync(path.join(process.cwd(), "components/chat/ChatWindow.tsx"), "utf8");
    assert.match(src, /READING_COLUMN/);
  });
});
