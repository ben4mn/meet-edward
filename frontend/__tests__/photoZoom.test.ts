// Looking closely at a photo: where a pinch, a double tap and a drag leave it.
// lib/photoZoom.ts; the fingers are PhotoStage.tsx's.

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { REST, closeUpScale, fitSize, maxScale, resist, settle, stretch, zoomAt } from "../lib/photoZoom.ts";

const phone = { w: 400, h: 800 };
const wide = { w: 4000, h: 3000 };
const fit = fitSize(wide, phone);

describe("the photo on the stage", () => {
  it("fits whole, and before it has loaded takes the stage's own size", () => {
    assert.deepEqual(fit, { w: 400, h: 300 });
    assert.deepEqual(fitSize({ w: 0, h: 0 }, phone), phone);
  });

  it("keeps what is under the fingers under them", () => {
    const at = { x: 100, y: -40 };
    const v = zoomAt(REST, 3, at);
    // The photo point that was at `at` is drawn at `at` again.
    assert.deepEqual({ x: at.x * 3 + v.x, y: at.y * 3 + v.y }, at);
  });

  it("zooms a double tap until the stage is full, never past the limit", () => {
    assert.equal(closeUpScale(wide, phone).toFixed(2), (800 / 300).toFixed(2));
    assert.equal(closeUpScale({ w: 400, h: 800 }, phone), 2.5);
    assert.ok(closeUpScale({ w: 9000, h: 500 }, phone) <= maxScale({ w: 9000, h: 500 }, phone));
    assert.equal(maxScale({ w: 40000, h: 30000 }, phone), 8);
    assert.equal(maxScale({ w: 200, h: 100 }, phone), 4, "a small photo can still be looked at closely");
  });
});

describe("letting go", () => {
  it("goes back to whole from anything smaller", () => {
    assert.deepEqual(settle({ scale: 0.6, x: 50, y: 9 }, fit, phone, 5), REST);
  });

  it("never rests with black beside a photo wider than the stage", () => {
    assert.deepEqual(settle({ scale: 2, x: 999, y: 50 }, fit, phone, 5), { scale: 2, x: 200, y: 0 });
  });

  it("comes back to the limit from past it", () => {
    assert.equal(settle({ scale: 7, x: 0, y: 0 }, fit, phone, 5).scale, 5);
  });

  it("gives at the edge while the finger is down", () => {
    assert.equal(resist(80, 100), 80);
    assert.equal(resist(-200, 100), -135);
    assert.equal(stretch({ scale: 2, x: 300, y: 0 }, fit, phone).x, 235);
  });
});
