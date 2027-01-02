// The Edward extension's real background.js, without Google Chrome: node runs
// it, Playwright's headless shell answers the chrome.* calls it makes, and
// stdin/stdout are its WebSocket, one JSON message a line. Chrome keeps each
// site in its own process; the shell does with --site-per-process.
//
//   node chrome_stub.mjs <chrome-headless-shell> <background.js> [shell flags]
//
// Used by tests/fixtures/sites.py; it exits when stdin closes.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import vm from "node:vm";

const [shell, script, ...flags] = process.argv.slice(2);
if (/Google Chrome/.test(shell)) throw new Error("never Google Chrome");

// ---- the shell, over CDP

const profile = fs.mkdtempSync(path.join(os.tmpdir(), "edward-chrome-stub-"));
const browser = spawn(shell, ["--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1280,900", ...flags, "about:blank"],
  { stdio: ["ignore", "ignore", "pipe"] });
const quit = () => { browser.kill("SIGKILL"); fs.rmSync(profile, { recursive: true, force: true, maxRetries: 20, retryDelay: 50 }); process.exit(0); };
process.on("SIGTERM", quit);
const endpoint = await new Promise((resolve) => {
  let said = "";
  browser.stderr.on("data", (d) => { said += d; const m = said.match(/ws:\/\/\S+/); if (m) resolve(m[0]); });
});
const cdp = new WebSocket(endpoint);
await new Promise((resolve) => { cdp.onopen = resolve; });
let last = 0;
const waiting = new Map();
const send = (method, params = {}, sessionId = undefined) => new Promise((resolve, reject) => {
  waiting.set(++last, { resolve, reject });
  cdp.send(JSON.stringify({ id: last, method, params, sessionId }));
});

// ---- chrome.*

const event = () => { const fns = []; return { addListener: (f) => fns.push(f), fire: (...a) => fns.forEach((f) => f(...a)) }; };
const tabs = new Map();      // tab id -> { id, windowId, targetId, url, title, active, openerTabId, session }
const sessions = new Map();  // CDP session id -> { tabId, sessionId } (sessionId only for a frame's)
let nextTab = 101;
let creating = 0;            // chrome.tabs.create at work: that tab has no opener
let popup = false;           // the page asked for a window of its own
const byTarget = (targetId) => [...tabs.values()].find((t) => t.targetId === targetId);
const shown = (t) => ({ id: t.id, windowId: t.windowId, title: t.title, url: t.url, active: t.active, status: "complete", openerTabId: t.openerTabId });
const the = (id) => { const t = tabs.get(id); if (!t) throw new Error(`No tab with id: ${id}.`); return t; };
const front = (t) => { for (const x of tabs.values()) x.active = x === t; };

const chrome = {
  tabs: {
    query: async () => [...tabs.values()].map(shown),
    get: async (id) => shown(the(id)),
    create: async ({ url, active }) => {
      creating += 1;
      const { targetId } = await send("Target.createTarget", { url }).finally(() => { creating -= 1; });
      const t = byTarget(targetId) || seen({ targetId, url, title: "" }, true);
      if (active !== false) front(t);
      return shown(t);
    },
    update: async (id, { active, url }) => {
      const t = the(id);
      if (active) { front(t); chrome.tabs.onActivated.fire({ tabId: id }); }
      if (url) await chrome.debugger.sendCommand({ tabId: id }, "Page.navigate", { url });
      return shown(t);
    },
    // Chrome asks the page first, and one that says "Leave site?" stays until somebody has answered.
    remove: async (id) => {
      const { sessionId } = await send("Target.attachToTarget", { targetId: the(id).targetId, flatten: true });
      send("Page.enable", {}, sessionId).catch(() => {});      // a page that hangs never answers this one
      await send("Page.close", {}, sessionId);
      while (tabs.has(id)) await new Promise((ok) => setTimeout(ok, 20));
    },
    onCreated: event(), onRemoved: event(), onUpdated: event(), onActivated: event(),
  },
  windows: { update: async () => ({}) },
  debugger: {
    attach: async ({ tabId }) => {
      const t = the(tabId);
      t.session = (await send("Target.attachToTarget", { targetId: t.targetId, flatten: true })).sessionId;
      sessions.set(t.session, { tabId });
    },
    detach: async ({ tabId }) => { await send("Target.detachFromTarget", { sessionId: the(tabId).session }); the(tabId).session = null; },
    sendCommand: async ({ tabId, sessionId }, method, params) => {
      if (!the(tabId).session) throw new Error(`Debugger is not attached to the tab with id: ${tabId}.`);
      // A frame's process answers when it gets to it: what is inside the frame is known a moment later.
      if (sessionId && method === "Target.setAutoAttach") await new Promise((ok) => setTimeout(ok, 200));
      return send(method, params, sessionId || the(tabId).session);
    },
    onEvent: event(), onDetach: event(),
  },
  alarms: { create() {}, onAlarm: event() },
  runtime: { onStartup: event(), onInstalled: event() },
};

// Chrome calls the tab in front the opener of a new one, whoever opened it (a
// page, or Ellis with Cmd+click), and a window of its own has none.
function seen(info, created = creating > 0) {
  const opener = created || popup ? undefined : [...tabs.values()].find((x) => x.active)?.id;
  const t = { id: nextTab++, windowId: 1, targetId: info.targetId, url: info.url, title: info.title, active: false, session: null, openerTabId: opener };
  if (popup) t.windowId = t.id;
  popup = false;
  tabs.set(t.id, t);
  if (info.openerId) front(t);
  chrome.tabs.onCreated.fire(shown(t));
  return t;
}

cdp.onmessage = ({ data }) => {
  const m = JSON.parse(data);
  if (m.id) {
    const w = waiting.get(m.id);
    waiting.delete(m.id);
    if (m.error) w.reject(new Error(JSON.stringify(m.error))); else w.resolve(m.result);
    return;
  }
  const info = m.params.targetInfo;
  if (!m.sessionId) {
    if (m.method === "Target.targetCreated" && info.type === "page" && !byTarget(info.targetId)) seen(info);
    if (m.method === "Target.targetInfoChanged" && byTarget(info.targetId)) {
      const t = byTarget(info.targetId);
      Object.assign(t, { url: info.url, title: info.title });
      chrome.tabs.onUpdated.fire(t.id, { title: info.title });
    }
    if (m.method === "Target.targetDestroyed" && byTarget(m.params.targetId)) {
      const t = byTarget(m.params.targetId);
      tabs.delete(t.id);
      if (t.session) chrome.debugger.onDetach.fire({ tabId: t.id }, "target_closed");
      chrome.tabs.onRemoved.fire(t.id);
    }
    return;
  }
  const from = sessions.get(m.sessionId);
  if (!from) return;
  if (m.method === "Page.windowOpen") popup = m.params.windowFeatures.some((f) => f.startsWith("width"));
  if (m.method === "Target.attachedToTarget") sessions.set(m.params.sessionId, { tabId: from.tabId, sessionId: m.params.sessionId });
  chrome.debugger.onEvent.fire(from, m.method, m.params);
};
await send("Target.setDiscoverTargets", { discover: true });

// ---- the extension

class Socket {
  static CONNECTING = 0;
  static OPEN = 1;
  constructor() {
    this.readyState = Socket.OPEN;
    setTimeout(() => this.onopen(), 0);
    readline.createInterface({ input: process.stdin }).on("line", (line) => this.onmessage({ data: line })).on("close", quit);
  }
  send(text) { process.stdout.write(`${text}\n`); }
  close() { quit(); }
}
vm.runInNewContext(fs.readFileSync(script, "utf8"), { chrome, WebSocket: Socket, setTimeout, setInterval, clearInterval, console: { log() {}, error: console.error } });
