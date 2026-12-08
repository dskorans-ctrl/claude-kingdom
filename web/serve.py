#!/usr/bin/env python3
"""Kingdom Village web: a local web address for the village.

Serves web/index.html, the art kit in assets/, and the live activity feed at
/activity.json, and runs the metadata-only collector every 15 seconds.

  python3 web/serve.py                 # http://127.0.0.1:8770
  python3 web/serve.py --port 9000
  python3 web/serve.py --lan           # also reachable from other devices on your network

/ shows the pictures that web/render.mjs keeps of the village (nothing to build on the device); /live is the full page.
"""
import argparse
import http.client
import json
import os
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


def load_kingdoms():
    try:
        with open(KINGDOMS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"kingdoms": [{"id": 1, "name": "Kingdom 1", "created": 0, "baseline": None}]}


def new_kingdom():
    """A new kingdom counts only what happens from now on: it keeps today's totals (numbers only) to subtract."""
    with _klock:
        ks = load_kingdoms()
        try:
            with open(os.path.join(ROOT, "data", "activity.json")) as f:
                act = json.load(f)
        except (OSError, ValueError):
            act = {"villages": [], "outskirts": None}
        base = {v["key"]: {c: v.get(c, 0) for c in COUNTERS} for v in act.get("villages", [])}
        o = act.get("outskirts")
        if o:
            base["__outskirts__"] = {"tokens": o.get("tokens", 0), "sessions": o.get("sessions", 0)}
        nid = max(k["id"] for k in ks["kingdoms"]) + 1
        ks["kingdoms"].append({"id": nid, "name": f"Kingdom {nid}", "created": time.time(), "baseline": base})
        tmp = KINGDOMS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(ks, f)
        os.replace(tmp, KINGDOMS)
        return ks, nid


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
        if p == "/activity.json":
            return os.path.join(ROOT, "data", "activity.json")
        if p.startswith("/assets/") and ".." not in p:
            return os.path.join(ROOT, p.lstrip("/"))
        return os.path.join(ROOT, "web", "__missing__")

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/kingdoms.json":
            return self._json(load_kingdoms())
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
        if self.path.split("?", 1)[0] == "/kingdoms/new":
            ks, nid = new_kingdom()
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--lan", action="store_true", help="listen on all interfaces, not just this Mac")
    args = ap.parse_args()
    threading.Thread(target=collector_loop, daemon=True).start()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    srv = ThreadingHTTPServer((host, args.port), Handler)
    print(f"Kingdom Village: http://127.0.0.1:{args.port}/", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
