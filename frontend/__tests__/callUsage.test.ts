// Calling credits at the top of the Calls panel. One calm line in Edward's
// voice: minutes left when he can estimate them, else credits left of the limit
// as a plain meter, else "I can't see my calling credits right now"; when it
// renews; this month so far; the phone line's balance. Low (under ~15 % or ~10
// minutes) is a warning, never emerald. Pure (lib/callUsage.ts), so it runs
// under node --test.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { minutesWords, normaliseUsage, usageView, type CallUsage } from "../lib/callUsage.ts";

const tz = "America/Chicago";
const now = new Date("2026-12-20T20:00:00Z");

function u(over: Partial<CallUsage> = {}): CallUsage {
  return {
    credits_used: 12000,
    credits_limit: 30000,
    credits_left: 18000,
    resets_at: "2027-01-11T06:00:00Z",
    calls_this_month: 12,
    minutes_this_month: 34.4,
    spent_usd_this_month: 4.1,
    avg_cost_per_min_usd: 0.119,
    est_minutes_left: 143.2,
    twilio_balance_usd: 18.4,
    error: null,
    ...over,
  };
}

describe("normaliseUsage", () => {
  it("never crashes on nulls, junk or a missing body", () => {
    const empty = normaliseUsage(null);
    assert.equal(empty.credits_left, null);
    assert.equal(empty.est_minutes_left, null);
    assert.equal(empty.calls_this_month, 0);
    assert.equal(empty.minutes_this_month, 0);
    assert.equal(empty.spent_usd_this_month, 0);
    assert.equal(empty.error, null);
    const junk = normaliseUsage({ credits_left: "lots", est_minutes_left: NaN, error: 42, calls_this_month: null } as never);
    assert.equal(junk.credits_left, null);
    assert.equal(junk.est_minutes_left, null);
    assert.equal(junk.calls_this_month, 0);
    assert.equal(junk.error, "42");
  });

  it("works out credits left from used and limit when left is missing", () => {
    assert.equal(normaliseUsage({ credits_used: 1000, credits_limit: 4000 }).credits_left, 3000);
  });
});

describe("minutesWords", () => {
  it("rounds like a person would", () => {
    assert.equal(minutesWords(1), "1 minute");
    assert.equal(minutesWords(7.4), "7 minutes");
    assert.equal(minutesWords(43), "45 minutes");
    assert.equal(minutesWords(143.2), "140 minutes");
    assert.equal(minutesWords(0.4), "under a minute");
  });
});

describe("usageView", () => {
  it("leads with minutes left, then when it renews", () => {
    const v = usageView(u(), { tz, now });
    assert.equal(v.state, "ok");
    assert.equal(v.headline, "About 140 minutes of calling left this month");
    assert.equal(v.renews, "Renews Jan 11");
    assert.ok(v.meter);
    assert.equal(Math.round((v.meter?.fraction ?? 0) * 100), 60);
    assert.equal(v.oneLine, "About 140 minutes left · renews Jan 11");
  });

  it("says this month so far and the phone line", () => {
    const v = usageView(u(), { tz, now });
    assert.equal(v.month, "12 calls · 34 min · $4.10 · about $0.12 a minute");
    assert.equal(v.phoneLine, "$18.40 on the phone line");
    const one = usageView(u({ calls_this_month: 1, minutes_this_month: 0.7, avg_cost_per_min_usd: null }), { tz, now });
    assert.equal(one.month, "1 call · 1 min · $4.10");
    assert.equal(usageView(u({ calls_this_month: 0 }), { tz, now }).month, "No calls yet this month");
    assert.equal(usageView(u({ twilio_balance_usd: null }), { tz, now }).phoneLine, null);
  });

  it("falls back to credits left of the limit as a meter", () => {
    const v = usageView(u({ est_minutes_left: null }), { tz, now });
    assert.equal(v.headline, "18,000 of 30,000 calling credits left");
    assert.equal(Math.round((v.meter?.fraction ?? 0) * 100), 60);
    assert.equal(v.oneLine, "18,000 of 30,000 credits left · renews Jan 11");
    const noLimit = usageView(u({ est_minutes_left: null, credits_limit: null, credits_used: null }), { tz, now });
    assert.equal(noLimit.headline, "18,000 calling credits left");
    assert.equal(noLimit.meter, null);
  });

  it("is low under ~10 minutes or ~15 % left — a warning, never emerald", () => {
    assert.equal(usageView(u({ est_minutes_left: 8, credits_left: 20000 }), { tz, now }).state, "low");
    assert.equal(usageView(u({ est_minutes_left: 60, credits_left: 3000 }), { tz, now }).state, "low");
    assert.equal(usageView(u({ est_minutes_left: null, credits_left: 3000 }), { tz, now }).state, "low");
    const out = usageView(u({ est_minutes_left: 0, credits_left: 0 }), { tz, now });
    assert.equal(out.state, "low");
    assert.equal(out.headline, "I'm out of calling for this month");
  });

  it("says plainly when it can't see the credits, and still shows the month", () => {
    const v = usageView(
      u({ error: "upstream 503", credits_left: null, credits_limit: null, credits_used: null, est_minutes_left: null, resets_at: null }),
      { tz, now },
    );
    assert.equal(v.state, "unknown");
    assert.equal(v.headline, "I can't see my calling credits right now");
    assert.equal(v.meter, null);
    assert.equal(v.renews, null);
    assert.equal(v.month, "12 calls · 34 min · $4.10 · about $0.12 a minute");
    assert.equal(v.oneLine, "I can't see my calling credits right now");
  });

  it("never prints an internal word or Intl's AM/PM", () => {
    for (const x of [u(), u({ est_minutes_left: null }), u({ error: "Twilio said no", est_minutes_left: null, credits_left: null })]) {
      const v = usageView(x, { tz, now });
      const all = [v.headline, v.renews, v.month, v.phoneLine, v.oneLine].filter(Boolean).join(" ");
      assert.doesNotMatch(all, /twilio|elevenlabs|webhook|api|AM|PM/i);
    }
  });
});
