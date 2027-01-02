// Settings → Listening: a status that doesn't say whether iMessage is read
// must not show (and then save) it as on — reading Ellis's messages is opt-in
// (public-release review, 2026-10-12: the client defaulted it to true).

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { configFrom } from "../components/settings/HeartbeatPanel.tsx";

describe("the Listening panel's config defaults", () => {
  it("reads a missing imessage_enabled as off", () => {
    const status = { enabled: true, triage_interval_seconds: 120, allowed_senders: [] } as never;
    assert.equal(configFrom(status).imessage_enabled, false);
  });

  it("keeps what the server says", () => {
    const on = { enabled: true, triage_interval_seconds: 120, imessage_enabled: true } as never;
    assert.equal(configFrom(on).imessage_enabled, true);
  });
});
