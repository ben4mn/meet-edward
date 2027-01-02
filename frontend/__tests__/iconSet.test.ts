// Edward's icons and pictures, drawn by his own engine: `node scripts/clay/icons.cjs` (2026-12-29: Pebble on sky blue).
// These pin that every place that names an icon names a file that exists at the size it claims, that the manifest lists
// every icon on disk, and that the maskable and badge icons are their own art.

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";

const ROOT = resolve(import.meta.dirname, "..");
const REPO = resolve(ROOT, "..");
const PUBLIC = resolve(ROOT, "public");

/** A PNG's width and height, from its IHDR chunk. */
function pngSize(path: string): [number, number] {
  const b = readFileSync(path);
  assert.equal(b.toString("ascii", 1, 4), "PNG", `${path} is not a PNG`);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
}

interface Icon { src: string; sizes: string; type?: string; purpose?: string }
const manifest = JSON.parse(readFileSync(resolve(PUBLIC, "manifest.json"), "utf8")) as {
  icons: Icon[]; shortcuts: { icons: Icon[] }[];
};
const rowan = JSON.parse(readFileSync(resolve(PUBLIC, "photo-door-manifest.json"), "utf8")) as { icons: Icon[] };
const allManifestIcons = [...manifest.icons, ...manifest.shortcuts.flatMap((s) => s.icons), ...rowan.icons];

describe("the PWA manifests", () => {
  it("every icon a manifest names exists, at the size it claims", () => {
    for (const i of allManifestIcons) {
      const path = resolve(PUBLIC, i.src.replace(/^\//, ""));
      assert.ok(existsSync(path), `${i.src} missing`);
      const [w, h] = pngSize(path);
      assert.equal(`${w}x${h}`, i.sizes, i.src);
    }
  });

  it("lists every icon PNG on disk (none drawn and forgotten)", () => {
    const listed = new Set(allManifestIcons.map((i) => i.src));
    const onDisk = readdirSync(resolve(PUBLIC, "icons")).filter((f) => f.endsWith(".png"));
    for (const f of onDisk) {
      if (f.startsWith("badge-")) continue; // the notification badge is named by sw-push.js (below)
      assert.ok(listed.has(`/icons/${f}`), `/icons/${f} is on disk but no manifest lists it`);
    }
  });

  it("maskable icons are their own art, sized for the 80 % safe zone", () => {
    const maskable = manifest.icons.filter((i) => i.purpose === "maskable");
    assert.deepEqual(maskable.map((i) => i.sizes).sort(), ["192x192", "512x512"]);
    for (const i of maskable) {
      assert.match(i.src, /maskable/, `${i.src} reuses the plain icon`);
      assert.ok(!manifest.icons.some((a) => a.purpose !== "maskable" && a.src === i.src));
    }
  });
});

describe("the head, the push and the badge", () => {
  it("layout.tsx's icon links exist", () => {
    const layout = readFileSync(resolve(ROOT, "app/layout.tsx"), "utf8");
    const urls = [...layout.matchAll(/["'`](\/(?:icons\/[^"'`?]+|favicon[^"'`?]*|og-image\.png))(\?v=\$\{ICON_VERSION\})?["'`]/g)];
    assert.ok(urls.length >= 4, urls.map((m) => m[1]).join(", "));
    for (const [, u] of urls) assert.ok(existsSync(resolve(PUBLIC, u.slice(1))), `${u} missing`);
    // the icon set's version busts the caches outside the service worker (a favicon, iOS's touch icon)
    assert.match(layout, /const ICON_VERSION = "pebble3";/);
    for (const u of ["/favicon.png", "/icons/apple-touch-icon.png"]) assert.ok(layout.includes(`${u}?v=\${ICON_VERSION}`), u);
  });

  it("a push carries the app icon and a monochrome silhouette badge, both on disk", () => {
    const sw = readFileSync(resolve(PUBLIC, "sw-push.js"), "utf8");
    const icon = /icon: data\.icon \|\| '([^']+)'/.exec(sw)?.[1];
    const badge = /badge: '([^']+)'/.exec(sw)?.[1];
    assert.ok(icon && badge, "sw-push names an icon and a badge");
    assert.notEqual(badge, icon, "the badge is not the full-colour icon");
    assert.match(badge!, /badge/);
    for (const u of [icon!, badge!]) assert.ok(existsSync(resolve(PUBLIC, u.slice(1))), `${u} missing`);
    const pushService = readFileSync(resolve(REPO, "backend/services/push_service.py"), "utf8");
    const def = /"icon": icon or "([^"]+)"/.exec(pushService)?.[1];
    assert.ok(def && existsSync(resolve(PUBLIC, def.slice(1))), `push_service's default icon ${def} missing`);
  });
});

describe("the native icons", () => {

  it("the native icons are on disk at every size their catalogs list", () => {
    for (const dir of ["desktop/App/Assets.xcassets/AppIcon.appiconset"]) {
      const contents = JSON.parse(readFileSync(resolve(REPO, dir, "Contents.json"), "utf8")) as { images: { filename?: string; size: string; scale?: string }[] };
      for (const img of contents.images) {
        if (!img.filename) continue;
        const [w] = pngSize(resolve(REPO, dir, img.filename));
        const pt = Number(img.size.split("x")[0]);
        assert.equal(w, pt * Number((img.scale ?? "1x").replace("x", "")), `${dir}/${img.filename}`);
      }
    }
  });
});
