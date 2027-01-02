/**
 * Fetch the fonts `next/font/google` asks for into frontend/fonts/, so a build
 * reads them from the repo (fonts/google.js) and never from Google.
 *
 *   node scripts/fetch-fonts.js
 *
 * Run it after adding or changing a font in a layout: put the URL the build
 * names ("Missing mocked response for URL: …") in URLS first.
 */
const fs = require('fs');
const path = require('path');

const URLS = [
  'https://fonts.googleapis.com/css2?family=Inter:wght@100..900&display=swap',
  'https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@100..800&display=swap',
  'https://fonts.googleapis.com/css2?family=Fraunces:wght@400;500&display=swap',
];
// What next/font sends, so Google answers with the same woff2 files.
const UA =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/104.0.0.0 Safari/537.36';
const DIR = path.join(__dirname, '..', 'fonts');

async function get(url) {
  const res = await fetch(url, { headers: { 'user-agent': UA } });
  if (!res.ok) throw new Error(`${res.status} for ${url}`);
  return res;
}

async function main() {
  const css = {};
  const files = new Map(); // file name -> bytes
  for (const url of URLS) {
    const names = new Map(); // Google's file -> ours
    let text = await (await get(url)).text();
    const family = /family=([^:&]+)/.exec(url)[1].replace(/\+/g, '').toLowerCase();
    for (const [, subset, file] of text.matchAll(/\/\* ([\w-]+) \*\/[^}]*?src: url\(([^)]+)\)/g)) {
      if (!file.endsWith('.woff2')) throw new Error(`Google answered with ${file}; try again`);
      if (names.has(file)) continue;
      const name = `${family}-${subset}.woff2`;
      if (files.has(name)) throw new Error(`${name} would hold two different files`);
      names.set(file, name);
      files.set(name, Buffer.from(await (await get(file)).arrayBuffer()));
    }
    for (const [file, name] of names) text = text.split(file).join(name);
    if (!names.size || text.includes('https://')) throw new Error(`not every file of ${url} was read`);
    css[url] = text;
  }
  // Only once everything arrived.
  for (const old of fs.readdirSync(DIR)) if (old.endsWith('.woff2')) fs.unlinkSync(path.join(DIR, old));
  for (const [name, bytes] of files) fs.writeFileSync(path.join(DIR, name), bytes);
  fs.writeFileSync(path.join(DIR, 'google.json'), `${JSON.stringify(css, null, 2)}\n`);
  console.log(`${files.size} files in ${DIR}`);
}

main().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
