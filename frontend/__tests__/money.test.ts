// Money: what's left of today's cap, or of the month's credit when a grant is
// set, and when it renews, the pace, a bar a day, and where it went in plain
// words. Read from `GET /api/health/spend?days=30` → `claude`. Pure
// (lib/money.ts).

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { moneySummary, spenderLabel, spenders, renewsLine } from "../lib/money.ts";

const live = {
  provider: "anthropic",
  active: true,
  day: "2026-12-21",
  timezone: "America/Chicago",
  spent_today_usd: 6.1299,
  by_purpose: {
    "mind:self": { calls: 316, cost_usd: 4.430466 },
    "mind:free": { calls: 37, cost_usd: 0.885421 },
    "ping:friend": { calls: 9, cost_usd: 0.127678 },
    pulse: { calls: 33, cost_usd: 0.107682 },
  },
  credits: {
    grant_usd: 200,
    extra_usd: 0,
    period_start: "2026-12-11",
    renews_on: "2027-01-11",
    days_to_renewal: 21,
    spent_usd: 40.57,
    remaining_usd: 159.43,
    burn_per_day_usd: 5.438,
    days_left: 29.3,
    credit_out: false,
  },
  by_day: [
    { day: "2026-12-11", calls: 103, cost_usd: 0.5421 },
    { day: "2026-12-12", calls: 565, cost_usd: 3.8364 },
    { day: "2026-12-21", calls: 483, cost_usd: 6.1299 },
  ],
  period: {
    start: "2026-12-11",
    by_purpose: {
      "turn:scheduled_event": { calls: 200, cost_usd: 12 },
      "mind:free": { calls: 900, cost_usd: 10.5 },
      "mind:speak": { calls: 900, cost_usd: 6 },
    },
  },
};

describe("spenderLabel", () => {
  it("reads every ledger label as Ellis would say it", () => {
    const table: Array<[string, string]> = [
      ["mind:free", "Thinking on my own"],
      ["mind:pursuit", "Working on goals"],
      ["mind:nightly", "Overnight thinking"],
      ["mind:speak", "Reading your messages"],
      ["turn:chat", "Answering you"],
      ["routers.chat._astream_fresh_greeting", "Answering you"],
      ["ping:friend", "Pings"],
      ["turn:scheduled_event", "Scheduled jobs"],
      ["pulse", "The widget and screen"],
      ["mind:call", "Calls"],
      ["recall_cache.context._generate", "Remembering"],
      ["", "Background work"],
      ["something_new", "Background work"],
    ];
    for (const [label, words] of table) assert.equal(spenderLabel(label), words, label);
  });

  it("groups, sorts dearest first and folds the rest", () => {
    const s = spenders({ "mind:free": 3, "mind:self": 1.5, pulse: 2, "turn:chat": 1, "ping:owner": 0.5 }, 2);
    assert.deepEqual(s.map((x) => x.label), ["Thinking on my own", "The widget and screen", "Everything else"]);
    assert.equal(s[0].text, "$4.50");
  });
});

describe("moneySummary", () => {
  it("the top: left of the grant, renewal, today, pace", () => {
    const s = moneySummary(live)!;
    assert.equal(s.headline, "$159 of $200 left");
    assert.equal(s.renews, "Renews Jan 11 · in 21 days");
    assert.equal(s.today, "$6.13 today");
    assert.equal(s.pace, "About 29 days at this pace ($5.44 a day) — past the renewal");
    assert.equal(s.tone, "ok");
    assert.equal(s.glance, "$159 left · $6.13 today · about 29 days");
  });

  it("a bar a day from the grant day to today, gaps at zero", () => {
    const s = moneySummary(live)!;
    assert.equal(s.bars.length, 11);
    assert.equal(s.bars[2].day, "2026-12-13");
    assert.equal(s.bars[2].cost, 0);
    assert.equal(s.bars[10].isToday, true);
    assert.equal(s.periodTotal, "$40.57 since Dec 11");
  });

  it("where it went today and this period", () => {
    const s = moneySummary(live)!;
    assert.equal(s.today_spenders[0].label, "Thinking on my own");
    assert.deepEqual(s.period_spenders.map((x) => x.label), ["Scheduled jobs", "Thinking on my own", "Reading your messages"]);
  });

  it("short of the renewal is a warning", () => {
    const s = moneySummary({ active: true, day: "2026-12-21", spent_today_usd: 9,
      credits: { grant_usd: 200, remaining_usd: 40, renews_on: "2027-01-11", days_to_renewal: 21, burn_per_day_usd: 8.8, days_left: 4.5 } })!;
    assert.equal(s.pace, "About 4 days at this pace ($8.80 a day) — 17 days short of the renewal");
    assert.equal(s.tone, "neutral"); // a fact, not an alarm: the colour follows what's left
    assert.equal(s.warning, "Under $50 left this month");
  });

  it("no limits, only warnings: $50, $20 (amber), $5; red only when out; the new block's fields", () => {
    const at = (left: number) => moneySummary({ active: true, day: "2026-12-21", spent_today_usd: 1, credits: { grant_usd: 200, remaining_usd: left } })!;
    assert.equal(at(80).warning, null);
    assert.equal(at(45).warning, "Under $50 left this month");
    assert.equal(at(45).tone, "neutral");
    assert.equal(at(19).tone, "warn");
    assert.equal(at(4).warning, "Under $5 left: when it runs out, I answer you on my backup model if I have one, and my other thinking waits");
    assert.equal(moneySummary({ active: true, day: "2026-12-21", spent_today_usd: 2, credit_left_usd: 33.5 })!.headline, "$33 left");
    assert.equal(moneySummary({ active: true, day: "2026-12-21", state: "credit_out", credits: { remaining_usd: 12 } })!.tone, "bad");
  });

  it("with no grant: what is left of today's cap, and today alone when there is none", () => {
    const s = moneySummary({ active: true, day: "2026-12-21", spent_today_usd: 1.84, cap_usd: 5, credits: { grant_usd: null, remaining_usd: null } })!;
    assert.equal(s.headline, "$3.16 of today's $5.00 left");
    assert.equal(s.scope, "today");
    assert.equal(s.tone, "ok");
    assert.equal(moneySummary({ active: true, day: "2026-12-21", spent_today_usd: 6, cap_usd: 5 })!.tone, "warn");
    assert.equal(moneySummary({ active: true, day: "2026-12-21", spent_today_usd: 1.84, cap_usd: null })!.headline, "$1.84 spent today");
  });

  it("out of credit, an error, another provider, junk", () => {
    const out = moneySummary({ active: true, day: "2026-12-21", credits: { remaining_usd: 0, credit_out: true } })!;
    assert.equal(out.headline, "I'm out of credit");
    assert.equal(out.tone, "bad");
    assert.equal(moneySummary({ active: true, error: "gone" }), null);
    assert.equal(moneySummary({ provider: "openrouter", active: false }), null);
    assert.equal(moneySummary(null), null);
    assert.equal(moneySummary("junk"), null);
  });

  it("renewal words", () => {
    assert.equal(renewsLine("2027-01-11", 0), "Renews today");
    assert.equal(renewsLine("2027-01-11", 1), "Renews tomorrow · Jan 11");
    assert.equal(renewsLine("2027-01-11", null), "Renews Jan 11");
    assert.equal(renewsLine(null, 3), null);
  });
});
