// A headless browser with Edward in it, served from this checkout and nowhere else.
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const TYPES = { ".html": "text/html", ".js": "text/javascript" };

exports.open = async (root) => {
  const { chromium } = require("playwright");
  const server = http.createServer((req, res) => {
    const file = path.join(root, path.normalize(new URL(req.url, "http://x").pathname));
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !TYPES[path.extname(file)]) return res.writeHead(404).end();
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] }).end(fs.readFileSync(file));
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage();
  page.on("pageerror", (e) => console.error(e));
  await page.goto(`http://127.0.0.1:${server.address().port}/scripts/clay/render.html`);
  await page.waitForFunction(() => window.ready);
  return {
    still: async (o) => Buffer.from((await page.evaluate((x) => window.still(x), o)).split(",")[1], "base64"),
    card: async (o) => Buffer.from((await page.evaluate((x) => window.card(x), o)).split(",")[1], "base64"),
    close: async () => {
      await browser.close();
      server.close();
    },
  };
};
