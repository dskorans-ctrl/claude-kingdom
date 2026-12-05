#!/usr/bin/env python3
"""Kingdom Village web: a local web address for the village.

Serves web/index.html, the art kit in assets/, and the live activity feed at
/activity.json, and runs the metadata-only collector every 15 seconds.

  python3 web/serve.py                 # http://127.0.0.1:8770
  python3 web/serve.py --port 9000
  python3 web/serve.py --lan           # also reachable from other devices on your network
"""
import argparse
import os
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "collector"))
import collect  # noqa: E402

COLLECT_EVERY = 15


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def translate_path(self, path):
        p = path.split("?", 1)[0].split("#", 1)[0]
        if p in ("/", "/index.html"):
            return os.path.join(ROOT, "web", "index.html")
        if p in ("/village.js", "/art3d.js"):
            return os.path.join(ROOT, "web", p.lstrip("/"))
        if p == "/activity.json":
            return os.path.join(ROOT, "data", "activity.json")
        if p.startswith("/assets/") and ".." not in p:
            return os.path.join(ROOT, p.lstrip("/"))
        return os.path.join(ROOT, "web", "__missing__")

    def end_headers(self):
        if self.path.startswith("/activity.json") or self.path in ("/", "/index.html", "/village.js", "/art3d.js"):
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
