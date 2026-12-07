#!/usr/bin/env node
// Kingdom Village picture service: keeps the village loaded in a hidden Chrome and saves pictures of it, so that other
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
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import crypto from "node:crypto";

const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname));
const OUT = path.join(ROOT, "data", "view");
const SITE = process.env.KV_SITE || "http://127.0.0.1:8770";
const PORT = 9333;
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const PROFILE = path.join(os.homedir(), "Library", "Application Support", "KingdomVillage", "render-chrome");
const MAP_EVERY = 15e3;          // the map, every 15 s
const MID_EVERY = 10 * 60e3;     // the countryside squares, every 10 minutes (one at a time, between the rest)
const MID_Z = 0.5, MID_PX = 2048;   // their scale (screen pixels per land unit) and size
const TOWN_Z = 2, TOWN_PAD = 360;   // a town's picture: its scale, and how far round it
const LIVE_EVERY = 60e3;         // a village with work going on, every minute
const IDLE_EVERY = 20 * 60e3;    // a quiet one, every 20 minutes (for the light), or as soon as it changes
const MAX_PX = 4096;             // longest side of a picture

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

// ---- a minimal DevTools client (Node's own WebSocket)
class CDP {
  constructor(url) { this.id = 0; this.wait = new Map(); this.ws = new WebSocket(url); }
  open() {
    return new Promise((res, rej) => {
      this.ws.onopen = res; this.ws.onerror = rej;
      this.ws.onmessage = (e) => { const m = JSON.parse(e.data); const w = m.id && this.wait.get(m.id); if (w) { this.wait.delete(m.id); m.error ? w.rej(new Error(m.error.message)) : w.res(m.result); } };
      this.ws.onclose = () => { for (const w of this.wait.values()) w.rej(new Error("closed")); this.wait.clear(); this.closed = true; };
    });
  }
  send(method, params = {}, ms = 120e3) {
    const id = ++this.id;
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
    "--window-size=480,300", "--no-first-run", "--no-default-browser-check", "--mute-audio", "about:blank"], { stdio: "ignore" });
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
  const at = await c.eval(`(() => { cam.x = ${r.x + r.w / 2}; cam.y = ${r.y + r.h / 2}; cam.zoom = cam.target = ${z}; clampCam(); window.kvFull = true;
      return { x: cam.x - ${W / 2 / z} + world.origin.x, y: cam.y - ${H / 2 / z} + world.origin.y }; })()`);
  await frames(c); await frames(c);
  await c.eval("window.kvFull = false");
  await frames(c);
  const shot = await c.send("Page.captureScreenshot", { format: "jpeg", quality: 84 }, 120e3);
  await size(c, 480, 300);   // small between pictures: little to paint while it waits
  return { jpg: Buffer.from(shot.data, "base64"), pw: W, ph: H, x: at.x, y: at.y, w: W / z, h: H / z };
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
  await size(c, 480, 300);
  const newest = async () => { try { return Math.max(...(await (await fetch(`${SITE}/kingdoms.json`)).json()).kingdoms.map((k) => k.id)); } catch { return 1; } };
  const kid = await newest();   // the newest kingdom, as the site shows after "found a new kingdom"
  await c.send("Page.navigate", { url: `${SITE}/live?ui=0&still=1&k=${kid}` });
  if (!(await until(() => ready(c).catch(() => false), 300e3))) throw new Error("the map never finished loading");
  log("map loaded");
  if (idx.kingdom !== kid || idx.v !== 2) { idx.kingdom = kid; idx.v = 2; idx.villages = {}; idx.mid = []; }
  const last = {}, drawn = {};   // village key -> when its picture was taken, and what it showed
  let sigs = {};                  // village key -> what it would show now
  let mapAt = 0, wsig = "";
  const midAt = new Map();        // countryside square -> when it was taken
  for (;;) {
    if (c.closed) throw new Error("lost Chrome");
    const now = Date.now();
    if (now - mapAt >= MAP_EVERY && (await newest()) !== kid) { log("a new kingdom: starting over"); process.exit(0); }
    if (!(await ready(c))) { await sleep(1000); continue; }   // the map is being built again (new data): wait for it
    const d = await c.eval(`({ w: world.w, h: world.h, sig: world.sig, ox: world.origin.x, oy: world.origin.y })`);
    if (d.sig !== wsig) { wsig = d.sig; midAt.clear(); }   // the map has changed: the countryside again too, square by square
    if (now - mapAt >= MAP_EVERY) {
      const t0 = Date.now(), r = { x: 90, y: 90, w: d.w - 180, h: d.h - 180 }, z = MAX_PX / Math.max(r.w, r.h);
      const s = await shoot(c, r, z, false);
      const tags = await c.eval(`(() => world.settlements.map((s) => {
          const v = findVillage(s.key) || {}, b = s.bbox;
          return { key: s.key, name: v.name || "", live: v.live | 0, x: s.center.x + world.origin.x, y: s.top - 6 + world.origin.y, cx: s.center.x + world.origin.x, cy: s.center.y + world.origin.y,
                   r: { x: b.x - ${TOWN_PAD} + world.origin.x, y: b.y - ${TOWN_PAD} + world.origin.y, w: b.w + ${2 * TOWN_PAD}, h: b.h + ${2 * TOWN_PAD} } };
        }))()`);
      const name = `map-${Math.round(t0 / 1000)}.jpg`; save(name, s.jpg);
      idx.map = { img: name, pw: s.pw, ph: s.ph, x: s.x, y: s.y, w: s.w, h: s.h, tags, t: t0 / 1000 };
      publish(); mapAt = now;
      sigs = await c.eval(`(() => { const o = {}; for (const s of world.settlements) o[s.key] = worldSignature("village", s.key); return o; })()`).catch(() => sigs);
      log(`map ${s.pw}x${s.ph} ${(s.jpg.length / 1e6).toFixed(1)} MB in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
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
