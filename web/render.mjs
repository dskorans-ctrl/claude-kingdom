#!/usr/bin/env node
// Kingdom of Claude picture service: keeps the village loaded in a hidden Chrome and saves pictures of it, so that other
// devices only have to show a picture instead of building the whole scene themselves.
//
//   node web/render.mjs            # needs the web server (web/serve.py) running on 127.0.0.1:8770
//
// The page holds the whole kingdom as one map, so every picture is a part of that one map at some scale, and the
// viewer lays them over each other where they belong: zooming in goes from the whole map to the countryside to a town
// without leaving the map. Writes data/view/:
//   map-<t>.jpg        the whole kingdom, small;
//   m-<i>-<t>.jpg      the map in squares at half size (the countryside, close);
//   v-<id>-<t>.jpg     each town at full size (its streets and houses, closer still);
//   index.json         which pictures are current, and where each lies on the land (x, y, w, h in land units).
// Only pictures and the village names and numbers the site already shows; nothing else.
import { spawn } from "node:child_process";
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const OUT = path.join(ROOT, "data", "view");
const SITE = process.env.KV_SITE || "http://127.0.0.1:8770";
const PORT = 9333;
const WIN = process.platform === "win32", MAC = process.platform === "darwin";
// Chrome, or Microsoft Edge (the same engine), wherever this system keeps it; KV_CHROME names another
const CHROME = process.env.KV_CHROME || (() => {
  const pf = [process.env.ProgramFiles, process.env["ProgramFiles(x86)"], process.env.LOCALAPPDATA].filter(Boolean);
  const cands = WIN ? [...pf.map((d) => path.join(d, "Google", "Chrome", "Application", "chrome.exe")),
                       ...pf.map((d) => path.join(d, "Microsoft", "Edge", "Application", "msedge.exe"))]
    : MAC ? ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
             "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    : ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/microsoft-edge"];
  return cands.find((c) => { try { return fs.statSync(c).isFile(); } catch { return false; } }) || cands[0];
})();
const PROFILE = WIN ? path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "KingdomOfClaude", "render-chrome")
  : MAC ? path.join(os.homedir(), "Library", "Application Support", "KingdomOfClaude", "render-chrome")
  : path.join(os.homedir(), ".cache", "kingdom-of-claude", "render-chrome");
const MAP_EVERY = 15e3;          // the map is looked at every 15 s, and its picture taken again if anything on it has changed
const MAP_STILL = 30 * 60e3;     // with nothing changed, a new picture of it this often all the same
const MID_EVERY = 10 * 60e3;     // the countryside squares, every 10 minutes (one at a time, between the rest)
const MID_Z = 0.5, MID_PX = 2048;   // their scale (screen pixels per land unit) and size
const TOWN_Z = 2, TOWN_PAD = 360;   // a town's picture: its scale, and how far round it
const LIVE_EVERY = 60e3;         // a village with work going on, every minute
const IDLE_EVERY = 20 * 60e3;    // a quiet one, every 20 minutes (for the light), or as soon as it changes
const MAX_PX = 4096;             // longest side of a picture
const STUCK_MS = 10 * 60e3;      // the map not ready for this long: stop, and be started afresh

// the web server's password (Settings > Password) is not asked of this service: it shows the token the server keeps in
// data/auth-local.token (readable by this user only), on its own requests and on those of the pages it loads in Chrome
const TOKEN_FILE = path.join(ROOT, "data", "auth-local.token"), TOKEN_HEADER = "X-Kingdom-Local";
const localToken = () => { try { const t = fs.readFileSync(TOKEN_FILE, "utf8").trim(); return /^[0-9a-f]{64}$/.test(t) ? t : ""; } catch { return ""; } };
const siteHeaders = () => { const t = localToken(); return t ? { [TOKEN_HEADER]: t } : {}; };
// (only ever sent to the site: a tab is given the header just before it is pointed there, and loads nothing else)
async function showToken(c) { await c.send("Network.enable").catch(() => {}); await c.send("Network.setExtraHTTPHeaders", { headers: siteHeaders() }).catch(() => {}); }

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

// ---- a minimal DevTools client (Node's own WebSocket)
class CDP {
  constructor(url) { this.id = 0; this.wait = new Map(); this.on = new Map(); this.ws = new WebSocket(url); }
  open() {
    return new Promise((res, rej) => {
      this.ws.onopen = res; this.ws.onerror = rej;
      this.ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.method) { const f = this.on.get(m.method); if (f) f(m.params); return; }
        const w = m.id && this.wait.get(m.id); if (w) { this.wait.delete(m.id); m.error ? w.rej(new Error(m.error.message)) : w.res(m.result); }
      };
      this.ws.onclose = () => { for (const w of this.wait.values()) w.rej(new Error("closed")); this.wait.clear(); this.closed = true; };
    });
  }
  send(method, params = {}, ms = 120e3) {
    const id = ++this.id;
    if (this.closed) return Promise.reject(new Error("closed"));
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => { this.wait.set(id, { res, rej }); setTimeout(() => { if (this.wait.delete(id)) rej(new Error(method + " timed out")); }, ms); });
  }
  async eval(expr, ms) {
    const r = await this.send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }, ms);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  }
}

async function startChrome() {
  fs.mkdirSync(PROFILE, { recursive: true });
  const ch = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`, "--hide-scrollbars",
    "--window-size=480,300", "--no-first-run",
    // several tabs draw at once (the pictures and the live views): none of them is ever treated as in the background
    "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows", "--no-default-browser-check", "--mute-audio", "about:blank"], { stdio: "ignore" });
  for (let i = 0; i < 60; i++) {
    await sleep(500);
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const pg = list.find((t) => t.type === "page");
      if (pg) { const c = new CDP(pg.webSocketDebuggerUrl); await c.open(); return { ch, c }; }
    } catch { /* not up yet */ }
  }
  ch.kill(); throw new Error("Chrome did not start");
}

const size = (c, w, h) => c.send("Emulation.setDeviceMetricsOverride", { width: Math.round(w), height: Math.round(h), deviceScaleFactor: 1, mobile: false });
const frames = (c) => c.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(1))))", 60e3);
// the map is built and its ground fully painted
const ready = (c) => c.eval(`(() => typeof world !== "undefined" && !!world && !building && world.kind === "overview" && !world.fullGround)()`);

async function until(fn, ms) { const t = Date.now(); while (Date.now() - t < ms) { if (await fn()) return true; await sleep(250); } return false; }

// one part of the map (r: x, y, w, h in the map's units) at scale z: everything painted (no time budget), sharp ground
// first where z is close enough to want it; returns the picture and where it really lies on the land
async function shoot(c, r, z, sharpen) {
  const W = Math.max(16, Math.floor(r.w * z)), H = Math.max(16, Math.floor(r.h * z));
  await size(c, W, H);
  if (sharpen) await c.eval(`kvSharpen(${JSON.stringify(r)})`, 600e3);
  const at = await c.eval(`(() => { cam.x = ${r.x + r.w / 2}; cam.y = ${r.y + r.h / 2}; cam.zoom = cam.target = ${z}; clampCam(); window.kvFull = true; window.kvPlain = true;
      return { x: cam.x - ${W / 2 / z} + world.origin.x, y: cam.y - ${H / 2 / z} + world.origin.y }; })()`);
  await frames(c); await frames(c);
  await c.eval("window.kvFull = false");
  await frames(c);
  const shot = await c.send("Page.captureScreenshot", { format: "jpeg", quality: 84 }, 120e3);
  await size(c, 480, 300);   // small between pictures: little to paint while it waits
  return { jpg: Buffer.from(shot.data, "base64"), pw: W, ph: H, x: at.x, y: at.y, w: W / z, h: H / z };
}

// ---- live views: a device that wants to watch the village moving gets a tab of its own in this Chrome, running the
// full page at the device's screen size; its frames are sent to the device as a stream of JPEGs (through the web
// server, /stream/...), and the device's drags, clicks and zooms are played into the tab. A tab is opened only while
// someone watches (it takes the page's usual load time) and closed soon after they leave; LIVE_MAX at once.
const LIVE_MAX = 2, LIVE_PORT = 8771, LIVE_IDLE = 20e3, LIVE_PX = 1.2e6, LIVE_GAP = 40;   // LIVE_GAP: at most 25 frames a second
const streams = new Map();   // id -> { c, targetId, w, h, frame, clients, last, ready }
let liveKid = 1;
async function openStream(w, h, dpr, at) {
  const sc = Math.max(1, Math.min(2, dpr, Math.sqrt(LIVE_PX / (w * h))));   // sharp, but never more than LIVE_PX pixels
  const id = crypto.randomBytes(9).toString("hex");
  const S = { id, w, h, sc, frame: null, seq: 0, clients: new Set(), last: Date.now(), ready: false, c: null, targetId: null };
  streams.set(id, S);
  const t = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json();
  S.targetId = t.id; S.c = new CDP(t.webSocketDebuggerUrl); await S.c.open();
  const c = S.c;
  await c.send("Page.enable");
  await c.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: sc, mobile: false });
  await c.send("Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});
  await c.send("Page.setWebLifecycleState", { state: "active" }).catch(() => {});
  await showToken(c);
  const hash = at && at.key ? "#v=" + encodeURIComponent(at.key) : "";
  await c.send("Page.navigate", { url: `${SITE}/live?k=${liveKid}${hash}` });
  c.on.set("Page.screencastFrame", (p) => {
    c.send("Page.screencastFrameAck", { sessionId: p.sessionId }).catch(() => {});
    S.frame = Buffer.from(p.data, "base64"); S.seq++;
    const now = Date.now(); if (now - (S.sent || 0) < LIVE_GAP) return; S.sent = now;
    for (const res of S.clients) sendFrame(res, S.frame);
  });
  (async () => {
    if (!(await until(() => c.eval(`(() => typeof world !== "undefined" && !!world && !building)()`).catch(() => false), 300e3))) return closeStream(S);
    if (at && at.x != null) await c.eval(`(() => { cam.x = ${+at.x} - world.origin.x; cam.y = ${+at.y} - world.origin.y; cam.zoom = cam.target = ${+at.k}; clampCam(); return 1; })()`).catch(() => {});
    await c.send("Page.startScreencast", { format: "jpeg", quality: 58, everyNthFrame: 1 });
    S.ready = true; log(`live view opened (${streams.size} watching)`);
  })().catch(() => closeStream(S));
  return S;
}
function closeStream(S) {
  if (!streams.has(S.id)) return;
  streams.delete(S.id);
  for (const res of S.clients) res.end();
  if (S.targetId) fetch(`http://127.0.0.1:${PORT}/json/close/${S.targetId}`).catch(() => {});
  log(`live view closed (${streams.size} watching)`);
}
function sendFrame(res, buf) {
  if (res.writableLength > 2 * buf.length) return;   // a slow connection skips frames rather than falling behind
  res.write(`--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ${buf.length}\r\n\r\n`); res.write(buf); res.write("\r\n");
}
// the device's input, played into its tab: pointer down/move/up, wheel, keys and a new screen size
async function input(S, evs) {
  const c = S.c; if (!c || !S.ready) return;
  for (const e of evs) {
    const x = Math.max(0, Math.min(S.w - 1, +e.x || 0)), y = Math.max(0, Math.min(S.h - 1, +e.y || 0));
    if (e.t === "down" || e.t === "up") await c.send("Input.dispatchMouseEvent", { type: e.t === "down" ? "mousePressed" : "mouseReleased", x, y, button: "left", buttons: e.t === "down" ? 1 : 0, clickCount: 1 });
    else if (e.t === "move") await c.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y, button: e.b ? "left" : "none", buttons: e.b ? 1 : 0 });
    else if (e.t === "wheel") await c.send("Input.dispatchMouseEvent", { type: "mouseWheel", x, y, deltaX: 0, deltaY: Math.sign(+e.dy || 0) * 100 });
    else if (e.t === "key" && ["Escape", "F5", "F6"].includes(e.key)) for (const type of ["rawKeyDown", "keyUp"]) await c.send("Input.dispatchKeyEvent", { type, key: e.key, code: e.key, windowsVirtualKeyCode: { Escape: 27, F5: 116, F6: 117 }[e.key] });
    else if (e.t === "size") {
      const w = Math.max(200, Math.min(3000, +e.w | 0)), h = Math.max(200, Math.min(3000, +e.h | 0));
      S.w = w; S.h = h; S.sc = Math.max(1, Math.min(2, +e.dpr || 1, Math.sqrt(LIVE_PX / (w * h))));
      await c.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: S.sc, mobile: false });
    }
  }
}
function liveServer() {
  const body = (req) => new Promise((res) => { let b = ""; req.on("data", (d) => { b += d; if (b.length > 1e5) req.destroy(); }); req.on("end", () => { try { res(JSON.parse(b || "{}")); } catch { res({}); } }); });
  const json = (res, code, o) => { res.writeHead(code, { "Content-Type": "application/json", "Cache-Control": "no-store" }); res.end(JSON.stringify(o)); };
  http.createServer(async (req, res) => {
    // only the web server on this machine asks here (it passes the page's requests on): never a web page itself
    if (req.headers.host !== `127.0.0.1:${LIVE_PORT}` || req.headers.origin) return json(res, 403, {});
    const m = req.url.match(/^\/stream\/(new|([0-9a-f]{18})\/(mjpeg|in|state|close))$/);
    if (!m) return json(res, 404, {});
    if (m[1] === "new") {
      if (req.method !== "POST") return json(res, 405, {});
      const b = await body(req);
      if (streams.size >= LIVE_MAX) return json(res, 503, { error: "busy" });
      const w = Math.max(200, Math.min(3000, +b.w | 0)), h = Math.max(200, Math.min(3000, +b.h | 0));
      try { const S = await openStream(w, h, +b.dpr || 1, b.at); return json(res, 200, { id: S.id }); } catch (e) { return json(res, 500, { error: "could not open" }); }
    }
    const S = streams.get(m[2]); if (!S) return json(res, 404, { error: "gone" });
    S.last = Date.now();
    if (m[3] === "state") return json(res, 200, { ready: S.ready, frames: S.seq });
    if (m[3] === "close") { closeStream(S); return json(res, 200, {}); }
    if (m[3] === "in") { const b = await body(req); await input(S, Array.isArray(b.ev) ? b.ev.slice(0, 200) : []).catch(() => {}); return json(res, 200, {}); }
    res.writeHead(200, { "Content-Type": "multipart/x-mixed-replace; boundary=frame", "Cache-Control": "no-store", Connection: "close" });
    S.clients.add(res); if (S.frame) sendFrame(res, S.frame);
    req.on("close", () => { S.clients.delete(res); S.last = Date.now(); });
  }).listen(LIVE_PORT, "127.0.0.1");
  // a view nobody has watched or touched for a while is closed
  setInterval(() => { for (const S of [...streams.values()]) if (!S.clients.size && Date.now() - S.last > LIVE_IDLE) closeStream(S); }, 5e3);
}

// ---- the index other devices read
const idx = { generated_at: 0, kingdom: 0, map: null, villages: {} };
function save(name, buf) {
  const tmp = path.join(OUT, "." + name + ".tmp"); fs.writeFileSync(tmp, buf); fs.renameSync(tmp, path.join(OUT, name));
}
function publish() {
  idx.generated_at = Date.now() / 1000;
  save("index.json", JSON.stringify(idx));
  // keep only the pictures the index names (a viewer still fetching an older one has a minute's grace)
  const keep = new Set([idx.map?.img, ...Object.values(idx.villages).map((v) => v.img), ...(idx.mid || []).map((m) => m.img)]);
  for (const f of fs.readdirSync(OUT)) {
    if (!f.endsWith(".jpg") || keep.has(f)) continue;
    const p = path.join(OUT, f); try { if (Date.now() - fs.statSync(p).mtimeMs > 60e3) fs.unlinkSync(p); } catch { /* gone */ }
  }
}
const vid = (k) => crypto.createHash("sha1").update(k).digest("hex").slice(0, 10);

async function run() {
  fs.mkdirSync(OUT, { recursive: true });
  try { Object.assign(idx, JSON.parse(fs.readFileSync(path.join(OUT, "index.json"), "utf8"))); } catch { /* first run */ }
  const { ch, c } = await startChrome();
  const stop = () => { try { ch.kill("SIGKILL"); } catch { /* gone */ } };
  process.on("exit", stop); for (const sg of ["SIGTERM", "SIGINT", "SIGHUP"]) process.on(sg, () => process.exit(0));
  ch.on("exit", () => { log("Chrome exited"); process.exit(1); });   // launchd starts the service again
  await c.send("Page.enable");
  await c.send("Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});
  await size(c, 480, 300);
  // the newest kingdom's number, or null if the web server did not say (it is restarting, say): never a guess
  const newest = async () => {
    try {
      const r = await fetch(`${SITE}/kingdoms.json`, { headers: siteHeaders(), signal: AbortSignal.timeout(10e3) });
      if (!r.ok) return null;
      const ids = ((await r.json()).kingdoms || []).map((k) => k && k.id).filter((n) => Number.isInteger(n));
      return ids.length ? Math.max(...ids) : null;
    } catch { return null; }
  };
  let kid = await newest();   // the newest kingdom, as the site shows after "found a new kingdom"
  for (let i = 0; kid === null; i++) { if (i % 20 === 0) log("waiting for the web server"); await sleep(3000); kid = await newest(); }
  liveKid = kid; liveServer();
  let token = localToken();
  await showToken(c);
  const liveUrl = `${SITE}/live?ui=0&still=1&k=${kid}`;
  await c.send("Page.navigate", { url: liveUrl });
  if (!(await until(() => ready(c).catch(() => false), 300e3))) throw new Error("the map never finished loading");
  log("map loaded");
  if (idx.kingdom !== kid || idx.v !== 2) { idx.kingdom = kid; idx.v = 2; idx.villages = {}; idx.mid = []; }
  const last = {}, drawn = {};   // village key -> when its picture was taken, and what it showed
  let sigs = {};                  // village key -> what it would show now
  let mapAt = 0, wsig = "", mapSig = null, shotAt = 0;   // mapSig: what the map's last picture showed
  const midAt = new Map();        // countryside square -> when it was taken
  let waitingSince = 0;           // since when the map has not been ready
  for (;;) {
    if (c.closed) throw new Error("lost Chrome");
    const now = Date.now();
    if (now - mapAt >= MAP_EVERY) {
      const nk = await newest();   // (no answer: the web server is away for a moment; carry on with what we have)
      if (nk !== null && nk !== kid) { log("a new kingdom: starting over"); process.exit(0); }
      if (localToken() !== token) { token = localToken(); await showToken(c); }   // the web server made a new token
    }
    if (!(await ready(c))) {   // the map is being built again (new data): wait for it
      waitingSince = waitingSince || now;
      // ...or the tab has been sent to the sign-in page (the web server made a new token while a password is set):
      // the token is read again and the map opened again. Not ready for too long, whatever the reason: stop (launchd
      // starts the service afresh)
      if (now - waitingSince > STUCK_MS) throw new Error("the map has not been ready for " + Math.round(STUCK_MS / 60e3) + " minutes");
      if ((await c.eval("location.pathname").catch(() => "")) === "/login") {
        log("sent to the sign-in page: showing the token again");
        token = localToken(); await showToken(c);
        await c.send("Page.navigate", { url: liveUrl }); await sleep(3000);
      }
      await sleep(1000); continue;
    }
    waitingSince = 0;
    const d = await c.eval(`({ w: world.w, h: world.h, sig: world.sig, ox: world.origin.x, oy: world.origin.y })`);
    if (d.sig !== wsig) { wsig = d.sig; midAt.clear(); }   // the map has changed: the countryside again too, square by square
    if (now - mapAt >= MAP_EVERY) {
      const t0 = Date.now(), r = { x: 90, y: 90, w: d.w - 180, h: d.h - 180 }, z = MAX_PX / Math.max(r.w, r.h);
      const tags = await c.eval(`(() => world.settlements.map((s) => {
          const v = findVillage(s.key) || {}, b = s.bbox;
          return { key: s.key, name: v.name || "", live: v.live | 0, x: s.center.x + world.origin.x, y: s.top - 6 + world.origin.y, cx: s.center.x + world.origin.x, cy: s.center.y + world.origin.y,
                   r: { x: b.x - ${TOWN_PAD} + world.origin.x, y: b.y - ${TOWN_PAD} + world.origin.y, w: b.w + ${2 * TOWN_PAD}, h: b.h + ${2 * TOWN_PAD} } };
        }))()`);
      // a town no longer on the map (hidden, removed, renamed away) is no longer published: neither its name nor its picture
      const onMap = new Set(tags.map((t) => t.key));
      let gone = 0;
      for (const k of Object.keys(idx.villages)) if (!onMap.has(k)) { delete idx.villages[k]; delete last[k]; delete drawn[k]; gone++; }
      // what the map's picture shows: the land and its towns, the season, the light and the hour. The same as last
      // time: no new picture (only the index, if the towns' names or live counts have changed)
      const look = await c.eval(`(() => [world.sig, seasonKey(), Math.round(daylight() * 16), Math.floor(hour())].join("|"))()`).catch(() => String(now));
      const sig = [look, d.w, d.h, d.ox, d.oy, tags.map((t) => t.key).join(",")].join("|");
      mapAt = now;
      if (idx.map && sig === mapSig && now - shotAt < MAP_STILL && fs.existsSync(path.join(OUT, idx.map.img))) {
        if (gone || JSON.stringify(tags) !== JSON.stringify(idx.map.tags)) { idx.map = { ...idx.map, tags }; publish(); }
      } else {
        const s = await shoot(c, r, z, false);
        const name = `map-${Math.round(t0 / 1000)}.jpg`; save(name, s.jpg);
        idx.map = { img: name, pw: s.pw, ph: s.ph, x: s.x, y: s.y, w: s.w, h: s.h, tags, t: t0 / 1000 };
        publish(); mapSig = sig; shotAt = now;
        log(`map ${s.pw}x${s.ph} ${(s.jpg.length / 1e6).toFixed(1)} MB in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
      }
      sigs = await c.eval(`(() => { const o = {}; for (const s of world.settlements) o[s.key] = worldSignature("village", s.key); return o; })()`).catch(() => sigs);
      continue;
    }
    // the town most overdue for its picture, if any is
    const tags = idx.map?.tags || [];
    let due = null, over = 0;
    for (const t of tags) { const every = t.live ? LIVE_EVERY : IDLE_EVERY, o = (now - (last[t.key] || 0)) / every + (sigs[t.key] !== drawn[t.key] ? 1 : 0); if (o >= 1 && o > over) { over = o; due = t; } }
    if (due) {
      const t0 = Date.now(), r0 = due.r, r = { x: Math.max(0, r0.x - d.ox), y: Math.max(0, r0.y - d.oy) };
      r.w = Math.min(d.w, r0.x - d.ox + r0.w) - r.x; r.h = Math.min(d.h, r0.y - d.oy + r0.h) - r.y;
      const s = await shoot(c, r, Math.min(TOWN_Z, MAX_PX / Math.max(r.w, r.h)), true);
      const name = `v-${vid(due.key)}-${Math.round(t0 / 1000)}.jpg`; save(name, s.jpg);
      idx.villages[due.key] = { img: name, pw: s.pw, ph: s.ph, x: s.x, y: s.y, w: s.w, h: s.h, cx: due.cx, cy: due.cy, name: due.name, t: t0 / 1000 };
      publish();
      log(`town ${vid(due.key)} ${s.pw}x${s.ph} in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
      last[due.key] = Date.now(); drawn[due.key] = sigs[due.key];
      continue;
    }
    // else one square of the countryside, the oldest
    const TW = MID_PX / MID_Z, nx = Math.ceil((d.w - 180) / TW), ny = Math.ceil((d.h - 180) / TW);
    let sq = null, sa = Infinity;
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) { const k = j * nx + i, a = midAt.get(k) || 0; if (now - a >= MID_EVERY && a < sa) { sa = a; sq = { k, i, j }; } }
    if (sq) {
      const t0 = Date.now(), x = 90 + sq.i * TW, y = 90 + sq.j * TW, r = { x, y, w: Math.min(TW, d.w - 90 - x), h: Math.min(TW, d.h - 90 - y) };
      const s = await shoot(c, r, MID_Z, false);
      const name = `m-${sq.k}-${Math.round(t0 / 1000)}.jpg`; save(name, s.jpg);
      idx.mid = (idx.mid || []).filter((m) => m.k !== sq.k && m.n === nx * ny).concat([{ k: sq.k, n: nx * ny, img: name, pw: s.pw, ph: s.ph, x: s.x, y: s.y, w: s.w, h: s.h, t: t0 / 1000 }]);
      publish(); midAt.set(sq.k, Date.now());
      log(`square ${sq.k} ${s.pw}x${s.ph} in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
      continue;
    }
    await sleep(1000);
  }
}

run().catch((e) => { log("stopped:", e.message); process.exit(1); });
