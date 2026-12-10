#!/usr/bin/env python3
"""Kingdom of Claude web: a local web address for the village.

Serves web/index.html, the art kit in assets/, and the live activity feed at
/activity.json, and runs the metadata-only collector every 15 seconds.

  python3 web/serve.py                 # http://127.0.0.1:8770
  python3 web/serve.py --port 9000
  python3 web/serve.py --lan           # also reachable from other devices on your network
  python3 web/serve.py --tailscale     # also reachable from your own devices on your tailnet (and nowhere else)

/ shows the pictures that web/render.mjs keeps of the village (nothing to build on the device); /live is the full page.
"""
import argparse
import http.client
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "collector"))
import collect  # noqa: E402

COLLECT_EVERY = 15
LIVE_PORT = 8771
KINGDOMS = os.path.join(ROOT, "data", "kingdoms.json")
COUNTERS = ("tokens", "output_tokens", "sessions", "turns", "prompts", "subagent_runs", "subagent_tokens")
_klock = threading.Lock()


SERVICES = ("claude", "codex", "gemini", "local")


def load_kingdoms():
    try:
        with open(KINGDOMS) as f:
            ks = json.load(f)
        ks.setdefault("setup", True)   # a kingdom file from before the first-run setup: already set up
        return ks
    except (OSError, ValueError):
        # no kingdoms file: an install from before kingdoms, which keeps showing Claude's work (see mark_fresh_install)
        return {"kingdoms": [{"id": 1, "name": "Kingdom 1", "created": 0, "baseline": None}], "setup": True}


def mark_fresh_install():
    """At start-up, before the first collection: with nothing collected yet this is a fresh download, so note that
    the page should ask to found the first kingdom (kept until it is answered, across restarts)."""
    if not os.path.exists(KINGDOMS) and not os.path.exists(os.path.join(ROOT, "data", "growth.json")):
        os.makedirs(os.path.dirname(KINGDOMS), exist_ok=True)
        _save({"kingdoms": [{"id": 1, "name": "Kingdom 1", "created": 0, "baseline": None}], "setup": False})


def _activity():
    try:
        with open(os.path.join(ROOT, "data", "activity.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"villages": [], "outskirts": None}


def _save(ks):
    tmp = KINGDOMS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(ks, f)
    os.replace(tmp, KINGDOMS)


def _baseline_for(act, srcs, base):
    """Today's totals for the given services (numbers only), to subtract: those services count from now on."""
    for v in act.get("villages", []):
        for s in srcs:
            c = (v.get("by_src") or {}).get(s)
            if c is None and s == "claude" and "by_src" not in v:
                c = v
            if c:
                base.setdefault(v["key"], {})[s] = {k: c.get(k, 0) for k in COUNTERS}
    o = act.get("outskirts")
    if o and "claude" in srcs:
        base["__outskirts__"] = {"tokens": o.get("tokens", 0), "sessions": o.get("sessions", 0)}
    return base


def _services(raw):
    out = {}
    for s, mode in (raw or {}).items():
        if s in SERVICES and mode in ("prior", "new"):
            out[s] = mode
    return out


def new_kingdom(body=None):
    """Found a kingdom. body: {name, services: {claude|codex|gemini|local: "prior"|"new"}}. A service counted "prior"
    brings all its past work (the town then builds up from nothing, quickly); "new" counts only what happens from now on.
    With no body: the old behaviour, every service, from now on."""
    body = body or {}
    with _klock:
        ks = load_kingdoms()
        act, now = _activity(), time.time()
        svc = _services(body.get("services")) or {s: "new" for s in SERVICES}
        first = not ks.get("setup", True)
        nid = 1 if first else max(k["id"] for k in ks["kingdoms"]) + 1
        name = str(body.get("name") or "").strip()[:40] or f"Kingdom {nid}"
        k = {"id": nid, "name": name, "created": now, "baseline": None,
             "services": {s: {"mode": m, "since": now} for s, m in svc.items()},
             "baseline_src": _baseline_for(act, [s for s, m in svc.items() if m == "new"], {}),
             "replay": any(m == "prior" for m in svc.values())}
        if first:   # the first kingdom of a fresh install takes the place of the stand-in
            ks["kingdoms"] = [k]
        else:
            ks["kingdoms"].append(k)
        ks["setup"] = True
        _save(ks)
        return ks, nid


def edit_kingdom(body):
    """Rename a kingdom, or connect another service to it ("prior": its past work too, built up over a while; "new": from now on).
    Or, with body {pennant: {key, colour}}: keep the colour a town flies (its place in the page's palette; anything
    else forgets the choice). Kept here with the kingdoms, in the owner's own data, for every kingdom the town is in."""
    with _klock:
        ks = load_kingdoms()
        pen = body.get("pennant")
        if isinstance(pen, dict):
            key, c = pen.get("key"), pen.get("colour")
            if isinstance(key, str) and 0 < len(key) <= 400:
                picks = ks.setdefault("pennants", {})
                if isinstance(c, int) and not isinstance(c, bool) and 0 <= c < 64:
                    picks[key] = c
                else:
                    picks.pop(key, None)
                _save(ks)
            return ks, None
        k = next((x for x in ks["kingdoms"] if x["id"] == body.get("id")), None)
        if not k:
            return ks, None
        if body.get("name"):
            k["name"] = str(body["name"]).strip()[:40] or k["name"]
        add = _services(body.get("add"))
        if add:
            now, act = time.time(), _activity()
            if "services" not in k:   # an old kingdom: it counted Claude, from its founding (its own baseline)
                k["services"] = {"claude": {"mode": "new" if k.get("baseline") else "prior", "since": k.get("created", 0)}}
                k.setdefault("baseline_src", {})
                for key, b in (k.get("baseline") or {}).items():
                    k["baseline_src"].setdefault(key, {})["claude"] = b
                k["baseline"] = None
            for s, m in add.items():
                if s in k["services"]:
                    continue
                k["services"][s] = {"mode": m, "since": now}
                if m == "new":
                    _baseline_for(act, [s], k.setdefault("baseline_src", {}))
                else:
                    k["replay_src"] = {**k.get("replay_src", {}), s: now}   # its past work goes up over a while
        _save(ks)
        return ks, k["id"]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def translate_path(self, path):
        p = path.split("?", 1)[0].split("#", 1)[0]
        if p == "/view.html":   # the pictures the render service keeps (web/render.mjs), and its streamed live view
            return os.path.join(ROOT, "web", "view.html")
        if p in ("/", "/live", "/index.html", "/test"):   # the full page, drawn on the device itself (at /test, a blank test kingdom)
            return os.path.join(ROOT, "web", "index.html")
        if p.startswith("/view/") and "/" not in p[6:] and not p[6:].startswith("."):
            return os.path.join(ROOT, "data", "view", p[6:])
        if p in ("/village.js", "/art3d.js"):
            return os.path.join(ROOT, "web", p.lstrip("/"))
        if p == "/layout.json":   # this install's own hand-laid layout, if it has one (never published)
            return os.path.join(ROOT, "data", "layout.json")
        if p == "/activity.json":
            return os.path.join(ROOT, "data", "activity.json")
        if p.startswith("/assets/") and ".." not in p:
            return os.path.join(ROOT, p.lstrip("/"))
        return os.path.join(ROOT, "web", "__missing__")

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/kingdoms.json":
            return self._json(load_kingdoms())
        if self.path.split("?", 1)[0] == "/sources.json":   # which AI services this machine has, and which have work in them
            return self._json(_activity().get("sources") or {"claude": {"found": True, "used": True}})
        if self.path.startswith("/stream/"):
            return self._stream("GET")
        return super().do_GET()

    def _stream(self, method):
        """Live views come from the picture service (web/render.mjs) on 127.0.0.1:8771: passed straight through,
        the picture stream piece by piece as it comes."""
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(n, 100000)) if n else None
        try:
            up = http.client.HTTPConnection("127.0.0.1", LIVE_PORT, timeout=330)
            up.request(method, self.path.split("?", 1)[0], body=body, headers={"Content-Type": "application/json"} if body else {})
            r = up.getresponse()
        except OSError:
            return self._json({"error": "no live service"}, 503)
        self.send_response(r.status)
        for k in ("Content-Type", "Content-Length"):
            if r.getheader(k):
                self.send_header(k, r.getheader(k))
        self.send_header("Cache-Control", "no-store")
        self._nocache = True
        self.end_headers()
        try:
            while True:
                chunk = r.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError:
            pass  # the device went away
        finally:
            up.close()

    def do_POST(self):
        if self.path.startswith("/stream/"):
            return self._stream("POST")
        route = self.path.split("?", 1)[0]
        if route in ("/kingdoms/new", "/kingdoms/edit"):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(min(n, 20000)) or b"{}") if n else {}
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            ks, nid = new_kingdom(body) if route == "/kingdoms/new" else edit_kingdom(body)
            return self._json({**ks, "new": nid})
        self.send_error(404)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        p = self.path.split("?", 1)[0]
        if getattr(self, "_nocache", False):
            pass  # set already
        elif p.startswith("/activity.json") or p.startswith("/kingdoms") or p in ("/", "/view.html", "/live", "/test", "/index.html", "/village.js", "/art3d.js", "/view/index.json"):
            self.send_header("Cache-Control", "no-store")
        else:
            self.send_header("Cache-Control", "max-age=3600")
        super().end_headers()

    def log_message(self, *a):
        pass


def collector_loop():
    while True:
        t = time.time()
        try:
            collect.run_once()
        except Exception as e:  # keep serving even if one pass fails
            print("collector error:", e, file=sys.stderr)
        time.sleep(max(1.0, COLLECT_EVERY - (time.time() - t)))


TAILSCALE_CLI = ("tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale")
TAILNET = ipaddress.ip_network("100.64.0.0/10")


def _tailscale(*args):
    """Run the Tailscale CLI, wherever it is installed; None if it isn't or it fails."""
    for c in TAILSCALE_CLI:
        exe = shutil.which(c) or (c if os.path.isfile(c) and os.access(c, os.X_OK) else None)
        if not exe:
            continue
        try:
            r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0:
            return r.stdout
    return None


def tailnet_address():
    """This machine's Tailscale IPv4 address (100.64.0.0/10), or None while Tailscale is not up."""
    out = _tailscale("ip", "-4")
    cands = (out or "").split()
    if not cands:  # no CLI on the PATH: look for the address on the network interfaces
        try:
            cands = re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout)
        except (OSError, subprocess.TimeoutExpired):
            cands = []
    for a in cands:
        try:
            if ipaddress.ip_address(a) in TAILNET:
                return a
        except ValueError:
            pass
    return None


def tailnet_name():
    """This machine's MagicDNS name (e.g. my-mac.tail1234.ts.net), if Tailscale can tell us."""
    try:
        return (json.loads(_tailscale("status", "--json") or "{}").get("Self") or {}).get("DNSName", "").rstrip(".") or None
    except ValueError:
        return None


def serve_tailnet(port):
    """Listen on this machine's Tailscale address as well, so only devices on your tailnet can reach it. Tailscale
    may come up after the server starts (at login, say), so keep looking for the address; if it changes, follow it."""
    srv, bound = None, None
    while True:
        ip = tailnet_address()
        if ip != bound:
            if srv:
                srv.shutdown(); srv.server_close(); srv = None
                print("Tailscale address gone; no longer listening on the tailnet", flush=True)
            if ip:
                try:
                    srv = ThreadingHTTPServer((ip, port), Handler)
                except OSError as e:
                    print(f"Tailscale: could not listen on {ip}:{port}: {e}", file=sys.stderr, flush=True)
                    ip = None
                else:
                    threading.Thread(target=srv.serve_forever, daemon=True).start()
                    name = tailnet_name()
                    print(f"Kingdom of Claude on your tailnet: http://{ip}:{port}/" + (f" or http://{name}:{port}/" if name else ""), flush=True)
            bound = ip
        elif not ip and bound is None and not getattr(serve_tailnet, "warned", False):
            serve_tailnet.warned = True
            print("Tailscale isn't connected yet; waiting for it (the page still works on this machine)", flush=True)
        time.sleep(15)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--lan", action="store_true", help="listen on all interfaces, not just this Mac")
    ap.add_argument("--tailscale", action="store_true",
                    help="also listen on this machine's Tailscale address, for your own devices on your tailnet only")
    args = ap.parse_args()
    mark_fresh_install()
    threading.Thread(target=collector_loop, daemon=True).start()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    srv = ThreadingHTTPServer((host, args.port), Handler)
    print(f"Kingdom of Claude: http://127.0.0.1:{args.port}/", flush=True)
    if args.tailscale and not args.lan:  # (--lan already listens on every interface, the tailnet's included)
        threading.Thread(target=serve_tailnet, args=(args.port,), daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
