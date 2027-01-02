// What Google Fonts answered for the fonts in the layouts, kept here with the
// files themselves (scripts/fetch-fonts.js). next.config.js hands this module
// to next/font/google, so a build never asks Google: on 2026-12-29 one odd
// answer from there failed a release (`next/font`: "Cannot read properties of
// null"). A font that is not here fails the build and names its URL.
const path = require('path');

const css = require('./google.json');

module.exports = Object.fromEntries(
  Object.entries(css).map(([url, text]) => [
    url,
    text.replace(/url\(([\w-]+\.woff2)\)/g, (_, file) => `url(${path.join(__dirname, file)})`),
  ]),
);
