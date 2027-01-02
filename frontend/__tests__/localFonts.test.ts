/**
 * A build takes its fonts from the repo, never from Google (2026-12-29: one
 * odd answer from fonts.googleapis.com failed a release). next.config.js
 * points next/font/google at fonts/google.js; these pin that every font a
 * layout uses is there, by the URL next/font itself asks for.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = path.resolve(__dirname, "..");
const kept: Record<string, string> = require("../fonts/google.js");

test("next.config.js hands next/font the fonts in the repo", () => {
  const config = fs.readFileSync(path.join(root, "next.config.js"), "utf8");
  assert.match(config, /NEXT_FONT_GOOGLE_MOCKED_RESPONSES = require\.resolve\('\.\/fonts\/google\.js'\)/);
});

test("every file the kept answers name is in the repo", () => {
  for (const [url, css] of Object.entries(kept)) {
    const files = Array.from(css.matchAll(/url\(([^)]+)\)/g), (m) => m[1]);
    assert.ok(files.length > 0, url);
    for (const file of files) {
      assert.ok(path.isAbsolute(file), `${file} is not a file here`);
      assert.equal(fs.readFileSync(file).subarray(0, 4).toString("latin1"), "wOF2", file);
    }
  }
});

test("every Google font used in app/ is kept", () => {
  const used = new Set<string>();
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const at = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(at);
      else if (/\.tsx?$/.test(entry.name)) {
        const names = /import \{([^}]+)\} from "next\/font\/google"/.exec(fs.readFileSync(at, "utf8"))?.[1] ?? "";
        for (const name of names.split(",")) if (name.trim()) used.add(name.trim().split(" ")[0]);
      }
    }
  };
  walk(path.join(root, "app"));
  assert.ok(used.size > 0);
  const families = Object.keys(kept).map((url) => /family=([^:&]+)/.exec(url)?.[1]);
  for (const name of Array.from(used)) {
    assert.ok(families.includes(name.replace(/_/g, "+")), `${name}: run node scripts/fetch-fonts.js`);
  }
});
