#!/usr/bin/env node
// Edward's portrait everywhere a picture stands for him: the app icons (web and Mac), the favicon, the
// notification badge and the share card. Drawn by the live Edward's own engine on his sky blue. Run from frontend/: `node scripts/clay/icons.cjs`, then bump ICON_VERSION in app/layout.tsx.
const fs = require("node:fs");
const path = require("node:path");
const { open } = require("./studio.cjs");

const ROOT = path.join(__dirname, "../..");
const PUBLIC = path.join(ROOT, "public");
const REPO = path.join(ROOT, "..");
const SKY = ["#b4e1f7", "#5fb0df"];
// Head and shoulders, in the units of the 72 × 76 picture: [x, y, w, h].
const around = (cx, cy, side) => [cx - side / 2, cy - side / 2, side, side];
const HEAD = around(36, 30, 27.8);
const SAFE = around(36, 31.6, 34); // a maskable icon loses its outer tenth
const TIGHT = around(36, 29.6, 26.6);
const PORTRAIT = { set: { turn: -14 }, type: "image/png" };

// The strength of each part of him where only one colour is allowed.
const MAGENTA = "#ff00ff";
const SOLID = { light: 1, shell: 1, trim: 1, visor: 0 };
// His head alone, for the menu bar.
const FACE = around(36, 27.8, 25.8);
const MENUBAR = { head: [-9, 0, 0], turn: 0, tip: [0, 0] };

const write = (file, data) => {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, data);
};

(async () => {
  const studio = await open(ROOT);
  const icon = (px, extra = {}) => studio.still({ ...PORTRAIT, box: px <= 48 ? TIGHT : HEAD, sky: SKY, w: px, h: px, over: px < 200 ? 6 : 3, ...extra });

  for (const px of [192, 512]) write(path.join(PUBLIC, `icons/icon-${px}.png`), await icon(px));
  for (const px of [192, 512]) write(path.join(PUBLIC, `icons/icon-maskable-${px}.png`), await icon(px, { box: SAFE }));
  write(path.join(PUBLIC, "icons/apple-touch-icon.png"), await icon(180));
  write(path.join(PUBLIC, "favicon.png"), await icon(48, { round: 0.24 }));

  // The badge: the system keeps only its alpha, so his shell and his light are solid and the visor is a hole.
  write(path.join(PUBLIC, "icons/badge-96.png"), await studio.still({ ...PORTRAIT, set: { turn: 0 }, box: TIGHT, w: 96, h: 96, over: 6, extra: { trim: MAGENTA, only: "head", bold: 1.5 }, mono: SOLID }));

  // The Mac: a rounded tile, 824 of 1024.
  const mac = path.join(REPO, "desktop/App/Assets.xcassets/AppIcon.appiconset");
  for (const [pt, scale] of [16, 32, 128, 256, 512].flatMap((p) => [[p, 1], [p, 2]]))
    write(path.join(mac, `icon_${pt}x${pt}${scale === 2 ? "@2x" : ""}.png`), await icon(pt * scale, { round: 0.225, tile: 824 / 1024 }));

  // The Mac's menu bar: one solid shape, 18 points.
  write(path.join(REPO, "desktop/Sources/EdwardForMac/Resources/menubar.png"), await studio.still({ type: "image/png", box: FACE, w: 72, h: 72, over: 6, mono: SOLID, set: { mood: "idle" }, extra: { pose: { lean: 0, fwd: 0, by: 0, sit: 0, ...MENUBAR }, only: "head", trim: MAGENTA, bold: 2.2 } }));

  write(path.join(PUBLIC, "og-image.png"), await studio.card({ sky: SKY }));
  await studio.close();
  console.log("icons, badge, favicon and share card drawn");
})();
