// The site's default link-preview card, public/og.png (1200 × 630): Edward's wave, his name and the tagline.
// Not part of the build: run it by hand when the tagline changes, and commit the PNG.
// Run: node scripts/generate-og-default.mjs

import satori from 'satori';
import sharp from 'sharp';
import { readFileSync, writeFileSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const font = async (weight) => {
  const css = await (await fetch(`https://fonts.googleapis.com/css2?family=Inter:wght@${weight}`, { headers: { 'User-Agent': 'Mozilla/4.0' } })).text();
  const url = /url\((https:\/\/[^)]+\.ttf)\)/.exec(css)[1];
  return { name: 'Inter', weight, style: 'normal', data: Buffer.from(await (await fetch(url)).arrayBuffer()) };
};
const div = (style, children) => ({ type: 'div', props: { style: { display: 'flex', ...style }, children } });

const edward = await sharp(readFileSync(join(ROOT, 'public/edward/beat-wave.webp'))).resize({ width: 1080 }).png().toBuffer();
const svg = await satori(
  div({ width: '1200px', height: '630px', backgroundColor: '#a8dcf7', backgroundImage: 'radial-gradient(circle at 24% 45%, #c4e9fc 0%, #a8dcf7 45%, #7cc0e8 100%)', fontFamily: 'Inter', color: '#0f2a3a', alignItems: 'center' }, [
    { type: 'img', props: { src: `data:image/png;base64,${edward.toString('base64')}`, width: 1080, height: 1140, style: { position: 'absolute', left: -250, top: -222 } } },
    div({ flexDirection: 'column', marginLeft: 590 }, [
      div({ fontSize: 116, fontWeight: 600, letterSpacing: '-0.05em', lineHeight: 1 }, 'Edward'),
      div({ fontSize: 40, lineHeight: 1.25, marginTop: 20, width: 470, letterSpacing: '-0.015em' }, 'What happens when you give an AI tools instead of rules'),
    ]),
  ]),
  { width: 1200, height: 630, fonts: await Promise.all([400, 600].map(font)) },
);
writeFileSync(join(ROOT, 'public/og.png'), await sharp(Buffer.from(svg)).png().toBuffer());
