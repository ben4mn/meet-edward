// The Edward tab speaks as Edward (design contract: first person). The room
// intros and the Work room's timeline said "he"/"his" beside panels that say
// "I" ("Who I phoned").

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const read = (p: string) => readFileSync(join(__dirname, "..", p), "utf8");

describe("the Edward tab's room copy is first person", () => {
  it("room intros, the timeline and the A–Z header never say he or his", () => {
    const room = read("app/(app)/settings/room/[room]/page.tsx");
    const intro = room.slice(room.indexOf("const INTRO"), room.indexOf("};", room.indexOf("const INTRO")));
    assert.doesNotMatch(intro, /\b(he|his|he's)\b/i);
    assert.match(room, /label="What I did"/);
    assert.match(room, /action="My journal"/);
    assert.doesNotMatch(read("app/(app)/settings/all/page.tsx"), /his five rooms/);
  });
});
