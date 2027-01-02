// The Fuel card's wording: what today cost on the Claude API, the credit left
// and who spent it (GET /api/settings/fuel, services/llm_spend.py).

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { describeFuel, howFuelWorks, spenderLabel, type FuelPayload } from "../lib/fuel.ts";

describe("spenderLabel", () => {
  it("maps known purposes and keeps the rest", () => {
    assert.equal(spenderLabel("reflection_service.reflect"), "reflecting after chats");
    assert.equal(spenderLabel("unknown"), "unlabelled");
    assert.equal(spenderLabel("some_new_service.do_it"), "some_new_service.do_it");
  });

  // The Fuel card showed raw purposes — the mind's wakes (mind:<reason>), the
  // pulse, the graph worker, the greeting — and batch B's labels for unlabelled
  // turns (turn:<source>). Every one the spend ledger writes now reads as plain
  // words in Edward's voice, and none says an internal name (pulse, heartbeat,
  // surplus).
  it("names the mind, the pulse, turns and the greeting in plain words", () => {
    const cases: [string, string][] = [
      ["mind:messages", "my wakes"],
      ["mind:reflect", "my wakes"],
      ["pulse", "my screens"],
      ["expression_service.run_expression_pulse", "my screens"],
      ["turn:chat", "our chats"],
      ["turn:voice", "talking with you"],
      // The household hub's voice: not necessarily Ellis.
      ["turn:hub_voice", "talking at the hub"],
      ["turn:heartbeat", "reading your messages"],
      ["turn:scheduled_event", "my scheduled jobs"],
      ["turn:worker", "my helpers"],
      ["turn:mind", "my wakes"],
      ["turn:pulse", "my screens"],
      ["turn:some_new_source", "some new source"],
      ["routers.chat._astream_fresh_greeting", "my greetings"],
      ["routers.chat._stream", "our chats"],
      ["heartbeat.heartbeat_service._synthesize_briefing_narrative", "reading your messages"],
      ["entity_service.extract_entities", "noting names"],
      ["attachment_vision.describe_image", "looking at photos"],
      ["dream.context._generate", "recalling"],
    ];
    for (const [purpose, label] of cases) assert.equal(spenderLabel(purpose), label, purpose);
    for (const [purpose] of cases) {
      assert.doesNotMatch(spenderLabel(purpose), /pulse|heartbeat|surplus|graphiti|routers|turn:|mind:|_/, purpose);
    }
  });

  // Every turn_source the backend's thread and ledger code labels a call with
  // (batch B: purpose = "turn:<source>" for a turn nothing else labelled), plus
  // the mind's wakes and the pulse, in words Edward would say about his own
  // week.
  it("says every turn:<source> the backend writes, the mind and the pulse in Edward's words", () => {
    const cases: [string, string][] = [
      ["turn:chat", "our chats"],
      ["turn:voice", "talking with you"],
      ["turn:scheduled_event", "my scheduled jobs"],
      ["turn:heartbeat", "reading your messages"],
      ["turn:worker", "my helpers"],
      ["turn:widget", "your widget"],
      ["turn:alexa", "talking through Alexa"],
      ["turn:twilio", "texts to my number"],
      ["turn:briefing", "my briefings"],
      ["turn:background", "my background work"],
      ["mind:morning", "my wakes"],
      ["mind:free", "my wakes"],
      ["pulse", "my screens"],
    ];
    for (const [purpose, label] of cases) assert.equal(spenderLabel(purpose), label, purpose);
  });
});

function claudePayload(claude: Record<string, unknown> = {}): FuelPayload {
  return {
    claude: {
      provider: "anthropic", active: true, day: "2026-10-12", timezone: "America/Chicago",
      spent_today_usd: 3.4, credit_left_usd: 87.6,
      state: "ok", background_allowed: true,
      by_purpose: {
        "turn:chat": { calls: 4, cost_usd: 1.9 },
        "mind:morning": { calls: 2, cost_usd: 1.0 },
        "mind:messages": { calls: 1, cost_usd: 0.25 },
        "memory_service.extract": { calls: 10, cost_usd: 0.25 },
      },
      credits: { start_usd: 100, remaining_usd: 87.6, days_left: 12.4, burn_per_day_usd: 7.06,
        note: "tracked locally; check console.anthropic.com for the authoritative balance" },
      ...claude,
    },
  };
}

describe("howFuelWorks", () => {
  it("says the day's cap and what is kept for the owner, and where the real balance is", () => {
    const text = howFuelWorks({ cap_usd: 5, interactive_reserve_usd: 3 });
    assert.match(text, /up to \$5 a day/);
    assert.match(text, /keep \$3 past that for your own messages/);
    assert.match(text, /console\.anthropic\.com/);
  });

  it("says there is no limit when the cap is empty or 0", () => {
    for (const cap of [null, 0, undefined]) assert.match(howFuelWorks({ cap_usd: cap }), /no limit/i);
  });
});

describe("describeFuel", () => {
  // 2026-12-21 (Ellis: no money limits, only warnings): the block carries no
  // cap, so the card never reads "of $0"; it says what is left and who spent.
  it("has no cap to measure against: spent today, credit left, who spent", () => {
    const f = describeFuel(claudePayload({ credit_left_usd: 115,
      credits: { remaining_usd: 115, grant_usd: 200, renews_on: "2026-12-11", days_left: 20 } }));
    assert.equal(f.headline, "Spent today $3.40 · ~$115 of this month's $200 left · renews Dec 11");
    assert.doesNotMatch(f.headline, /of \$0/);
    assert.equal(f.tone, "ok");
    assert.deepEqual(f.spenders.map((s) => s.label).slice(0, 1), ["our chats"]);
  });

  it("measures today against the cap when there is one", () => {
    assert.equal(describeFuel(claudePayload({ cap_usd: 5, credits: null })).headline, "Spent today $3.40 of $5");
    assert.equal(describeFuel(claudePayload({ cap_usd: 5, credits: null, state: "background_paused" })).tone, "warn");
  });

  it("is bad only while the credit is out", () => {
    const out = describeFuel(claudePayload({ state: "credit_out", credit_out: true }));
    assert.equal(out.tone, "bad");
    const big = describeFuel(claudePayload({ spent_today_usd: 80, state: "ok" }));
    assert.notEqual(big.tone, "bad");
  });

  it("says what today cost and how long the credits last", () => {
    const f = describeFuel(claudePayload());
    assert.equal(f.headline, "Spent today $3.40 · credits left ~$88 (~12 days)");
    assert.equal(f.tone, "ok");
    assert.deepEqual(f.spenders.map((s) => [s.label, s.text]), [
      ["our chats", "$1.90"], ["my wakes", "$1.25"], ["remembering", "$0.25"],
    ]);
  });

  it("tells the month's grant and when it renews (2026-11-23)", () => {
    const f = describeFuel(claudePayload({ credits: { remaining_usd: 115, grant_usd: 200,
      renews_on: "2026-12-11", days_left: 20 } }));
    assert.equal(f.headline, "Spent today $3.40 · ~$115 of this month's $200 left · renews Dec 11");
  });

  it("leaves the days out until there is a burn to measure", () => {
    const f = describeFuel(claudePayload({ spent_today_usd: 0, credits: { remaining_usd: 100, days_left: null } }));
    assert.equal(f.headline, "Spent today $0.00 · credits left ~$100");
  });

  it("writes cents where they matter and a short runway plainly; low credit warns", () => {
    const f = describeFuel(claudePayload({ credits: { remaining_usd: 7.4, days_left: 0.6 } }));
    assert.equal(f.headline, "Spent today $3.40 · credits left ~$7.40 (under a day)");
    assert.equal(f.tone, "warn");
    const one = describeFuel(claudePayload({ credits: { remaining_usd: 9, days_left: 1.2 } }));
    assert.equal(one.headline, "Spent today $3.40 · credits left ~$9.00 (~1 day)");
  });

  it("is honest when the credits are gone", () => {
    const broke = describeFuel(claudePayload({ credits: { remaining_usd: -1.5, days_left: 0 } }));
    assert.equal(broke.headline, "Spent today $3.40 · credits used up — check console.anthropic.com");
    assert.equal(broke.tone, "bad");
  });

  it("says so when it cannot read the spend", () => {
    const f = describeFuel(claudePayload({ error: "OperationalError: database is down", spent_today_usd: undefined }));
    assert.equal(f.headline, "I can't read today's spend right now");
    assert.equal(f.tone, "neutral");
  });
});

describe("a payload with no Claude block", () => {
  it("is said, never a blank card", () => {
    assert.equal(describeFuel({}).headline, "I can't read today's spend right now");
  });
});
