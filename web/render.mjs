#!/usr/bin/env node
// Kingdom Village picture service: keeps the village loaded in a hidden Chrome and saves pictures of it, so that other
// devices only have to show a picture instead of building the whole scene themselves.
//
//   node web/render.mjs            # needs the web server (web/serve.py) running on 127.0.0.1:8770
//
// Writes data/view/: map-<t>.jpg (the whole kingdom), v-<id>-<t>.jpg (one close-up per village) and index.json
// (which picture is current, and where each village sits on the map). Only pictures and the village names and
// numbers the site already shows; nothing else.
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
// the scene on show is the one asked for, built, its ground fully painted
const ready = (c, m, k) => c.eval(`(() => typeof world !== "undefined" && !!world && !building && mode === ${JSON.stringify(m)} && villageKey === ${JSON.stringify(k)} && world.kind === mode && !world.fullGround)()`);

async function until(fn, ms) { const t = Date.now(); while (Date.now() - t < ms) { if (await fn()) return true; await sleep(250); } return false; }

// frame the whole scene at a size, paint everything (no time budget), and take the picture
async function shoot(c, maxZoom) {
  const d = await c.eval("({ w: world.w, h: world.h })");
  const bw = d.w - 180, bh = d.h - 180, z = Math.min(maxZoom, MAX_PX / Math.max(bw, bh));
  const W = Math.floor(bw * z), H = Math.floor(bh * z);
  await size(c, W, H);
  await c.eval(`(() => { cam.x = world.w / 2; cam.y = world.h / 2; cam.zoom = cam.target = ${z}; window.kvFull = true; return 1; })()`);
  await frames(c); await frames(c);
  await c.eval("window.kvFull = false");
  await frames(c);
  const tags = await c.eval(`(() => world.kind !== "overview" ? [] : world.settlements.map((s) => {
      const v = findVillage(s.key) || {};
      return { key: s.key, name: v.name || "", live: v.live | 0, x: (s.center.x - cam.x) * cam.zoom + ${W} / 2, y: (s.top - 6 - cam.y) * cam.zoom + ${H} / 2,
               cx: (s.center.x - cam.x) * cam.zoom + ${W} / 2, cy: (s.center.y - cam.y) * cam.zoom + ${H} / 2 };
    }))()`);
  const ctr = await c.eval(`(() => world.center ? [(world.center.x - cam.x) * cam.zoom + ${W} / 2, (world.center.y - 30 - cam.y) * cam.zoom + ${H} / 2] : null)()`);
  const shot = await c.send("Page.captureScreenshot", { format: "jpeg", quality: 84 }, 120e3);
  await size(c, 480, 300);   // small between pictures: little to paint while it waits
  return { jpg: Buffer.from(shot.data, "base64"), w: W, h: H, tags, ctr };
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
  const keep = new Set([idx.map?.img, ...Object.values(idx.villages).map((v) => v.img)]);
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
  if (!(await until(() => ready(c, "overview", "").catch(() => false), 300e3))) throw new Error("the map never finished loading");
  log("map loaded");
  if (idx.kingdom !== kid) { idx.kingdom = kid; idx.villages = {}; }
  const last = {}, drawn = {};   // village key -> when its picture was taken, and what it showed
  let sigs = {};                  // village key -> what it would show now
  let mapAt = 0;
  for (;;) {
    if (c.closed) throw new Error("lost Chrome");
    const now = Date.now();
    if (now - mapAt >= MAP_EVERY && (await newest()) !== kid) { log("a new kingdom: starting over"); process.exit(0); }
    if (now - mapAt >= MAP_EVERY) {
      if (await ready(c, "overview", "")) {
        const t0 = Date.now(), s = await shoot(c, 1);
        const name = `map-${Math.round(t0 / 1000)}.jpg`; save(name, s.jpg);
        idx.map = { img: name, w: s.w, h: s.h, tags: s.tags, t: t0 / 1000 };
        publish(); mapAt = now;
        sigs = await c.eval(`(() => { const o = {}; for (const s of world.settlements) o[s.key] = worldSignature("village", s.key); return o; })()`).catch(() => sigs);
        log(`map ${s.w}x${s.h} ${(s.jpg.length / 1e6).toFixed(1)} MB in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
      }
    }
    // the village most overdue for a close-up, if any is
    const tags = idx.map?.tags || [];
    let due = null, over = 0;
    for (const t of tags) { const every = t.live ? LIVE_EVERY : IDLE_EVERY, o = (now - (last[t.key] || 0)) / every + (sigs[t.key] !== drawn[t.key] ? 1 : 0); if (o >= 1 && o > over) { over = o; due = t; } }
    if (due) {
      const t0 = Date.now();
      await c.eval(`(goTo("village", ${JSON.stringify(due.key)}), 1)`);
      if (await until(() => ready(c, "village", due.key).catch(() => false), 180e3)) {
        await sleep(600);   // past the cross-fade
        const s = await shoot(c, 2);
        const name = `v-${vid(due.key)}-${Math.round(t0 / 1000)}.jpg`; save(name, s.jpg);
        idx.villages[due.key] = { img: name, w: s.w, h: s.h, ctr: s.ctr, name: due.name, t: t0 / 1000 };
        publish();
        log(`village ${vid(due.key)} ${s.w}x${s.h} in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
      } else log(`village ${vid(due.key)} did not finish`);
      last[due.key] = Date.now(); drawn[due.key] = sigs[due.key];
      await c.eval(`(goTo("overview", ""), 1)`);
      await until(() => ready(c, "overview", "").catch(() => false), 120e3);
      await sleep(600);
      continue;
    }
    await sleep(1000);
  }
}

run().catch((e) => { log("stopped:", e.message); process.exit(1); });
