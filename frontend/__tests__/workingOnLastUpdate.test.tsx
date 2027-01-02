// updates belong to the task. A tell_owner(pursuit=…)
// stamps when Ellis last heard about it, and Today's "Working on"
// card says so: "Last update: Tue" (backend `pursuit_logic.today_card`'s
// `last_update`). A task Ellis has heard nothing about says nothing. says
// it as a status board does: "Last told you: Tue".

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";

import { lastUpdateText } from "../components/today/workingOnModel.ts";
import { WorkingOnSection } from "../components/today/WorkingOnSection.tsx";
import { normalizeTodayFeed, type TodayWorkingOn } from "../components/today/todayModel.ts";

afterEach(cleanup);

const base: TodayWorkingOn = {
  id: "p-mirror", title: "Best mirror on Marketplace under $150", goal: "a mirror Ellis likes", status: "active",
  checks: 11, last_note: null, last_check_ago: "12h ago", next_check_in: "in 6h", result: null,
  last_update: "Tue",
};

describe("a pursuit's card says when Ellis last heard about it", () => {
  it("lastUpdateText is one short line, or nothing", () => {
    assert.equal(lastUpdateText(base), "Last told you: Tue");
    assert.equal(lastUpdateText({ ...base, last_update: null }), null);
    assert.equal(lastUpdateText({ ...base, last_update: undefined }), null);
  });
  it("the card shows it", () => {
    render(<WorkingOnSection items={[base]} />);
    assert.ok(screen.queryByText(/Last told you: Tue/));
  });
  it("a card Ellis has had no update on shows none", () => {
    render(<WorkingOnSection items={[{ ...base, last_update: null }]} />);
    assert.equal(screen.queryByText(/Last told you/), null);
  });
  it("Today's feed carries last_update, and survives without it", () => {
    const feed = normalizeTodayFeed({
      working_on: [
        { id: "a", title: "A", goal: "g", status: "active", last_update: "yesterday" },
        { id: "b", title: "B", goal: "g", status: "active" },
      ],
    });
    assert.equal(feed.working_on[0].last_update, "yesterday");
    assert.equal(feed.working_on[1].last_update, null);
  });
});
