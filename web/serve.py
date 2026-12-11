#!/usr/bin/env python3
"""Kingdom of Claude web: a local web address for the village.

Serves web/index.html, the art kit in assets/, and the live activity feed at
/activity.json, and runs the metadata-only collector every 15 seconds.

  python3 web/serve.py                 # http://127.0.0.1:8770
  python3 web/serve.py --port 9000
  python3 web/serve.py --lan           # also reachable from other devices on your network
  python3 web/serve.py --tailscale     # also reachable from your own devices on your tailnet (and nowhere else)
  python3 web/serve.py --allow-host my-mac.lan   # one more name this machine is reached by (see the Host check below)
  python3 web/serve.py --trust-proxy   # behind tailscale serve: wrong passwords are counted by the address it passes on

Who may ask: every request must name this machine in its Host header (127.0.0.1, localhost, this machine's own names,
or the address the request arrived on), and a request that changes anything must be JSON from the page's own address.
So no other web page, and no outside name pointed at this machine, can read or change anything.

A password (Settings > Password) is kept only as a salted hash in data/auth.json. Lost it? Stop the server, delete
data/auth.json, start it again.

/ shows the pictures that web/render.mjs keeps of the village (nothing to build on the device); /live is the full page.
"""
import argparse
import email.utils
import gzip
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "collector"))
import collect  # noqa: E402

if os.name == "nt":   # (on Windows that socket option would let another program take over the port while this one has it)
    ThreadingHTTPServer.allow_reuse_address = False

COLLECT_EVERY = 15
LIVE_PORT = 8771
KINGDOMS = os.path.join(ROOT, "data", "kingdoms.json")
COUNTERS = ("tokens", "output_tokens", "sessions", "turns", "prompts", "subagent_runs", "subagent_tokens")
_klock = threading.Lock()


SERVICES = ("claude", "codex", "gemini", "local")
MAX_BODY = 20000       # a request's JSON, at most
PENNANT_MAX = 500      # pennant colours kept, at most


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _kingdoms_ok(ks):
    """The kingdoms file as the rest of this server expects it, or None: a list of kingdoms, each with a whole-number
    id (entries that aren't are dropped; a part of the wrong kind is taken out)."""
    if not isinstance(ks, dict) or not isinstance(ks.get("kingdoms"), list):
        return None
    good = [k for k in ks["kingdoms"] if isinstance(k, dict) and _is_int(k.get("id"))]
    if not good:
        return None
    if len(good) != len(ks["kingdoms"]):
        ks["kingdoms"] = good
    for k in good:
        if not isinstance(k.get("name"), str):
            k["name"] = f"Kingdom {k['id']}"
        for part in ("services", "baseline_src", "replay_src"):
            if part in k and not isinstance(k[part], dict):
                del k[part]
        if k.get("baseline") is not None and not isinstance(k["baseline"], dict):
            k["baseline"] = None
    if "pennants" in ks and not isinstance(ks["pennants"], dict):
        del ks["pennants"]
    return ks


def load_kingdoms():
    try:
        with open(KINGDOMS, encoding="utf-8") as f:
            ks = _kingdoms_ok(json.load(f))
        if ks is None:
            raise ValueError("not a kingdoms file")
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
        with open(os.path.join(ROOT, "data", "activity.json"), encoding="utf-8") as f:
            act = json.load(f)
        if isinstance(act, dict) and isinstance(act.get("villages"), list):
            return act
    except (OSError, ValueError):
        pass
    return {"villages": [], "outskirts": None}


def _save(ks):
    tmp = KINGDOMS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(ks, f, separators=(",", ":"))
    os.replace(tmp, KINGDOMS)


def _baseline_for(act, srcs, base):
    """Today's totals for the given services (numbers only), to subtract: those services count from now on."""
    for v in act.get("villages", []):
        if not isinstance(v, dict) or not isinstance(v.get("key"), str):
            continue
        for s in srcs:
            c = v["by_src"].get(s) if isinstance(v.get("by_src"), dict) else None
            if c is None and s == "claude" and "by_src" not in v:
                c = v
            if isinstance(c, dict) and c:
                base.setdefault(v["key"], {})[s] = {k: c.get(k, 0) for k in COUNTERS}
    o = act.get("outskirts")
    if isinstance(o, dict) and o and "claude" in srcs:
        base["__outskirts__"] = {"tokens": o.get("tokens", 0), "sessions": o.get("sessions", 0)}
    return base


def _services(raw):
    out = {}
    for s, mode in (raw if isinstance(raw, dict) else {}).items():
        if s in SERVICES and mode in ("prior", "new"):
            out[s] = mode
    return out


def check_new(body):
    """What is wrong with a request to found a kingdom, or None: it must name at least one service to count."""
    if "name" in body and not isinstance(body["name"], str):
        return "name must be text"
    if not isinstance(body.get("services"), dict):
        return "services must be an object"
    if not _services(body["services"]):
        return "choose at least one service"
    return None


def check_edit(body):
    """What is wrong with a request to change a kingdom, or None."""
    if "pennant" in body:
        pen = body["pennant"]
        if not isinstance(pen, dict) or not isinstance(pen.get("key"), str) or not 0 < len(pen["key"]) <= 400:
            return "pennant must be {key, colour}"
        return None
    if not _is_int(body.get("id")):
        return "id must be a number"
    if "name" in body and not isinstance(body["name"], str):
        return "name must be text"
    if "add" in body and (not isinstance(body["add"], dict) or (body["add"] and not _services(body["add"]))):
        return "add must be an object of services"
    return None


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
                    picks.pop(key, None)
                    while len(picks) >= PENNANT_MAX:   # only so many are kept: the oldest choice goes
                        del picks[next(iter(picks))]
                    picks[key] = c
                else:
                    picks.pop(key, None)
                _save(ks)
            return ks, None
        k = next((x for x in ks["kingdoms"] if x["id"] == body.get("id")), None)
        if not k:
            return ks, None
        if isinstance(body.get("name"), str) and body["name"].strip():
            k["name"] = body["name"].strip()[:40]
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


# ---- who may ask. A browser will send a request here for any page that asks it to, and a name on the internet can be
# pointed at this machine ("DNS rebinding"), so: the Host header must be one of this machine's own names or the address
# the request arrived on, and anything that changes something must be JSON sent by a page of this same address.
ALLOW_HOSTS = {"localhost", "127.0.0.1", "::1"}   # and those given with --allow-host
_names = {"at": 0.0, "set": frozenset()}
_names_lock = threading.Lock()


def _host_of(h):
    """(name, port) from a Host header or the like: lower case, no dot at the end, an IPv6 address without its
    brackets. ("", "") for anything that isn't one."""
    h = (h or "").strip().lower()
    m = re.fullmatch(r"\[([0-9a-f:.]+)\](?::(\d{1,5}))?|([a-z0-9._-]+)(?::(\d{1,5}))?", h)
    if not m:
        return "", ""
    return (m.group(1) or m.group(3)).rstrip("."), m.group(2) or m.group(4) or ""


def _machine_names():
    """The names this machine goes by: its host name, its Bonjour (.local) name and its Tailscale name."""
    found = []
    try:
        found.append(socket.gethostname())
    except OSError:
        pass
    try:
        r = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            found.append(r.stdout.strip() + ".local")
    except (OSError, subprocess.TimeoutExpired):
        pass
    found.append(tailnet_name() or "")
    names = set()
    for n in found:
        n = _host_of(n)[0]
        if n:
            first = n.split(".")[0]
            names.update((n, first, first + ".local"))
    return frozenset(names)


def host_allowed(name, arrived_on):
    """May a request be addressed to this name? Yes to the fixed names, to an IP address only if it is the one the
    request arrived on (so the LAN address with --lan, the tailnet's with --tailscale), and to this machine's names."""
    if not name:
        return False
    if name in ALLOW_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        with _names_lock:
            if name not in _names["set"] and time.time() - _names["at"] > 10:   # (a name may be new: look again, now and then)
                _names["set"], _names["at"] = _machine_names(), time.time()
            return name in _names["set"]
    try:
        there = ipaddress.ip_address(arrived_on)
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip) == (getattr(there, "ipv4_mapped", None) or there)


# ---- the password (Settings > Password): off until one is set. Kept only as a salted hash in data/auth.json, with
# the sessions signed in (their tokens hashed too). To reset a lost one: stop the server and delete data/auth.json.
AUTH = os.path.join(ROOT, "data", "auth.json")
TOKEN = os.path.join(ROOT, "data", "auth-local.token")
PBKDF_ITER = 240000
SESSION_S = 30 * 86400      # a session lasts 30 days
SHORT_S = 86400             # one not asked to be kept: until the browser closes, a day at most
PW_MIN, PW_MAX = 8, 200
COOKIE = "kc_session"
LOCAL_HEADER = "X-Kingdom-Local"   # the picture service (web/render.mjs) on this machine shows the token in data/auth-local.token
FAIL_DELAY, FAIL_MAX, FAIL_LOCK = 1.0, 10, 60   # a wrong password costs a second; ten of them, a minute's wait
OPEN_ROUTES = ("/login", "/auth/login")          # all that is answered without a session once a password is set
_alock = threading.RLock()
_auth = {"sig": "?", "d": None}   # sig: the file as last read (None: no file; "?": not read yet)
_fails = {}   # client address -> [wrong passwords so far, locked until]
_local = [None]
TRUST_PROXY = [False]   # --trust-proxy: believe X-Forwarded-For from a proxy on this machine (tailscale serve)


def _write_private(path, text):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _auth_load():
    """The password record, or None when the page is not protected. (Read again whenever the file changes.)"""
    with _alock:
        try:
            st = os.stat(AUTH)
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        if sig != _auth["sig"]:
            d = None
            if sig:
                try:
                    with open(AUTH, encoding="utf-8") as f:
                        d = json.load(f)
                    bytes.fromhex(d["salt"]), bytes.fromhex(d["hash"])
                    if not _is_int(d["iter"]) or d["iter"] < 1:
                        raise ValueError
                    if not isinstance(d.get("sessions"), dict):
                        d["sessions"] = {}
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    # a file that is there but can't be read protects the page all the same: nobody gets in (delete it to reset)
                    d = {"salt": "", "hash": "", "iter": 1, "sessions": {}, "broken": True}
            _auth["sig"], _auth["d"] = sig, d
        return _auth["d"]


def _auth_save(d):
    with _alock:
        if d is None:
            try:
                os.remove(AUTH)
            except OSError:
                pass
        else:
            os.makedirs(os.path.dirname(AUTH), exist_ok=True)
            _write_private(AUTH, json.dumps(d, separators=(",", ":")))
        _auth["sig"] = "?"   # read it back


def auth_enabled():
    return _auth_load() is not None


def _pw_hash(pw, salt, n):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, n).hex()


def check_password(pw):
    d = _auth_load()
    if not d or d.get("broken") or not isinstance(pw, str) or len(pw) > PW_MAX:
        return False
    return hmac.compare_digest(_pw_hash(pw, bytes.fromhex(d["salt"]), d["iter"]), d["hash"])


def set_password(pw):
    """Set or change the password. Every session signed in under the old one ends."""
    salt = secrets.token_bytes(16)
    _auth_save({"salt": salt.hex(), "hash": _pw_hash(pw, salt, PBKDF_ITER), "iter": PBKDF_ITER, "sessions": {}})


def _tok_hash(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def new_session(keep):
    with _alock:
        d = _auth_load()
        if not d or d.get("broken"):
            return None
        now, token = time.time(), secrets.token_urlsafe(32)
        d["sessions"] = {h: t for h, t in d["sessions"].items() if isinstance(t, (int, float)) and t > now}
        d["sessions"][_tok_hash(token)] = round(now + (SESSION_S if keep else SHORT_S))
        _auth_save(d)
        return token


def session_ok(token):
    d = _auth_load()
    if not d or not token:
        return False
    t = d["sessions"].get(_tok_hash(token))
    return isinstance(t, (int, float)) and t > time.time()


def end_session(token):
    with _alock:
        d = _auth_load()
        if d and token and d["sessions"].pop(_tok_hash(token), None) is not None:
            _auth_save(d)


def local_token():
    """The token this machine's own picture service shows in place of a session: random, in a file only this user
    can read, made at start-up if it isn't there."""
    with _alock:
        if _local[0] is None:
            try:
                with open(TOKEN, encoding="utf-8") as f:
                    tok = f.read().strip()
            except OSError:
                tok = ""
            if not re.fullmatch(r"[0-9a-f]{64}", tok):
                tok = secrets.token_hex(32)
                os.makedirs(os.path.dirname(TOKEN), exist_ok=True)
                _write_private(TOKEN, tok + "\n")
            try:
                os.chmod(TOKEN, 0o600)
            except OSError:
                pass
            _local[0] = tok
        return _local[0]


def locked_for(ip):
    """Seconds this client must still wait after too many wrong passwords (0: it may try)."""
    with _alock:
        e = _fails.get(ip)
        return max(0, e[1] - time.time()) if e else 0


def take_try(ip):
    """Count one try at the password against this client, before the password is looked at: 0 if it may be looked at,
    else the seconds the client must still wait. The count and the lock are taken in one step, so however many tries
    arrive at once, no more than FAIL_MAX of them are looked at before the wait. (A right password forgets the count.)"""
    with _alock:
        now = time.time()
        if len(_fails) > 5000:   # (never more than a few thousand remembered)
            for k in [k for k, e in _fails.items() if e[1] < now]:
                del _fails[k]
        e = _fails.setdefault(ip, [0, 0])
        if e[1] > now:
            return e[1] - now
        e[0] += 1
        if e[0] >= FAIL_MAX:   # the last one looked at: after it, the wait
            e[0], e[1] = 0, now + FAIL_LOCK
        return 0


LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kingdom of Claude</title>
<link rel="icon" href="data:,">
<style>
  html, body { margin: 0; height: 100%; background: #1f2a1a; }
  body { display: flex; align-items: center; justify-content: center; font-family: Palatino, "Palatino Linotype", Georgia, serif; color: #f3e6c8; }
  form { width: 300px; max-width: calc(100vw - 60px); background: rgba(42,33,24,.9); border: 2px solid #8a6a3a; border-radius: 3px; padding: 14px 20px 18px; }
  h1 { margin: 0 0 12px; font-weight: normal; font-size: 26px; color: #d9b56a; }
  label { display: block; font-size: 14px; margin: 8px 0 4px; }
  input[type=password] { box-sizing: border-box; width: 100%; font: inherit; font-size: 16px; color: #f3e6c8; background: rgba(20,16,10,.6); border: 1px solid #8a6a3a; border-radius: 3px; padding: 5px 8px; }
  .keep { display: flex; align-items: center; gap: 6px; margin-top: 10px; color: #c9b48a; }
  button { margin-top: 14px; font: inherit; font-size: 15px; color: #fff6dc; background: #8a6a3a; border: 1px solid #d9b56a; border-radius: 3px; padding: 4px 16px; cursor: pointer; }
  #err { min-height: 18px; margin-top: 10px; font-size: 13px; color: #e8a08a; }
</style></head>
<body><form id="f">
  <h1>Kingdom of Claude</h1>
  <label for="p">Password</label><input type="password" id="p" autocomplete="current-password" autofocus required>
  <label class="keep"><input type="checkbox" id="k"> Keep me signed in</label>
  <button>Enter</button><div id="err" role="alert"></div>
</form>
<script>
const f = document.getElementById("f"), err = document.getElementById("err");
// (the #part of the address asked for never reaches the server: the browser keeps it through the way here, and it is put back)
function next() { const n = new URLSearchParams(location.search).get("next") || "/", ok = /^\\/(?![\\/\\\\])[^\\\\\\x00-\\x1f]*$/.test(n) ? n : "/"; return ok.includes("#") ? ok : ok + location.hash; }
// signed in already (a link from another site arrives without the cookie, a request from this page carries it): go on
fetch("/auth/status", { cache: "no-store" }).then((r) => { if (r.ok) location.replace(next()); }).catch(() => {});
f.onsubmit = async (e) => {
  e.preventDefault(); err.textContent = "";
  try {
    const r = await fetch("/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: document.getElementById("p").value, keep: document.getElementById("k").checked }) });
    if (r.ok) return location.replace(next());
    err.textContent = r.status === 429 ? "Too many wrong passwords. Wait a minute, then try again." : r.status === 403 && (await r.json().catch(() => ({}))).error === "wrong password" ? "That is not the password." : "Could not sign in (" + r.status + ").";
  } catch (x) { err.textContent = "The village server did not answer."; }
};
</script></body></html>
"""

FRESH = ("/", "/live", "/index.html", "/test", "/view.html", "/village.js", "/art3d.js", "/auth.js", "/debug.js", "/activity.json",
         "/layout.json", "/view/index.json")   # files that change: the browser asks each time, and is told "not modified" if so
GZIP_EXT = (".js", ".mjs", ".json", ".html", ".css", ".svg", ".txt")
_gz = {}   # path -> (signature, gzipped bytes): the few text files served, squeezed once per change
_gz_lock = threading.Lock()
MISSING = os.path.join(ROOT, "web", "__missing__")
NEXT_OK = re.compile(r"/(?![/\\])[^\\\x00-\x1f\x7f]*")   # a path of this site: one slash, then no second slash or backslash


def _next_path(raw):
    """Where to go after signing in: the page asked for, if it is a path of this site, else "/". Whatever it holds,
    the answer is plain ASCII, fit for a Location header (anything else in it is %-quoted; what is quoted already stays)."""
    if not isinstance(raw, str) or len(raw) > 2000 or not NEXT_OK.fullmatch(raw):
        return "/"
    return urllib.parse.quote(raw, safe="/?&=#%:@!$'()*+,;~-._")
DEBUG_JS = os.path.join(ROOT, "web", "debug.js")   # the debug tools, kept only in the owner's own copy


def _gzip_ok(headers):
    for part in (headers.get("Accept-Encoding") or "").lower().split(","):
        name, _, q = part.strip().partition(";")
        if name.strip() == "gzip":
            return q.replace(" ", "") not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
    return False


class Handler(SimpleHTTPRequestHandler):
    timeout = 60   # a request that never finishes arriving does not keep its thread for good

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    # ---- every request, whatever its method, comes through here first
    def parse_request(self):
        self._cc, self._route, self._in = None, "", None
        if not super().parse_request():
            return False
        self._route = self.path.split("?", 1)[0].split("#", 1)[0]
        try:
            arrived_on = self.connection.getsockname()[0]
        except (OSError, IndexError):
            arrived_on = ""
        if not host_allowed(_host_of(self.headers.get("Host"))[0], arrived_on):
            self._refuse(403, "This server is not known by that name. Open the page at 127.0.0.1, localhost, this "
                              "machine's own name or its IP address, or start the server with --allow-host NAME.")
            return False
        if self._route not in OPEN_ROUTES and auth_enabled() and not self._signed_in():
            if self.command in ("GET", "HEAD") and "text/html" in (self.headers.get("Accept") or ""):
                self._redirect("/login?next=" + urllib.parse.quote(_next_path(self.path), safe="/"))
            else:
                self._refuse(401, "sign in")
            return False
        return True

    def _session_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return ""

    def _has_token(self):
        tok = self.headers.get(LOCAL_HEADER)
        return bool(tok and hmac.compare_digest(tok.encode("utf-8", "replace"), local_token().encode()))

    def _signed_in(self):
        if self._in is None:
            self._in = self._has_token() or session_ok(self._session_token())
        return self._in

    def _at_this_machine(self):
        """Is this request made on the computer that runs the server, directly? From a loopback address, to
        127.0.0.1 or localhost, and not passed on by a proxy (tailscale serve and the like arrive from 127.0.0.1 too,
        but say so in their headers); or one that shows this machine's own token. Only such a request may set the
        first password: otherwise anyone on the network could set one and lock the owner out."""
        if self._has_token():
            return True
        try:
            if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                return False
        except (ValueError, IndexError, TypeError):
            return False
        if _host_of(self.headers.get("Host"))[0] not in ("127.0.0.1", "localhost", "::1"):
            return False
        return not any(k.lower() == "forwarded" or k.lower().startswith("x-forwarded-") for k in self.headers.keys())

    def _client(self):
        """Who is asking, for counting wrong passwords: the address the request came from. Anything on this machine
        can write an X-Forwarded-For header, so it is believed only when the server was started with --trust-proxy
        (behind tailscale serve, say), and then the address the proxy itself added, the last. Without it, everything
        that arrives through this machine is counted together."""
        ip = self.client_address[0]
        if TRUST_PROXY[0] and ip in ("127.0.0.1", "::1"):
            last = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(last))
            except ValueError:
                pass
        return ip

    def _same_origin(self):
        """Was this sent by a page of this server's own address (or by no web page at all)?"""
        o = self.headers.get("Origin")
        if o is not None:
            u = urllib.parse.urlsplit(o.strip().lower())
            return u.scheme in ("http", "https") and bool(u.netloc) and _host_of(u.netloc) == _host_of(self.headers.get("Host"))
        site = self.headers.get("Sec-Fetch-Site")
        return site is None or site.strip().lower() in ("same-origin", "none")

    def _cookie(self, token, keep):
        c = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict"
        if not token:
            c += "; Max-Age=0"
        elif keep:
            c += f"; Max-Age={SESSION_S}"
        if (self.headers.get("X-Forwarded-Proto") or "").strip().lower() == "https":   # (behind tailscale serve)
            c += "; Secure"
        return ("Set-Cookie", c)

    # ---- files
    def translate_path(self, path):
        p = path.split("?", 1)[0].split("#", 1)[0]
        try:
            p = urllib.parse.unquote(p, errors="strict")
        except UnicodeDecodeError:
            return MISSING
        if "\x00" in p or "\\" in p or ":" in p:   # (a colon could name a drive on Windows)
            return MISSING
        if p == "/view.html":   # the pictures the render service keeps (web/render.mjs), and its streamed live view
            return os.path.join(ROOT, "web", "view.html")
        if p in ("/", "/live", "/index.html"):   # the full page, drawn on the device itself
            return os.path.join(ROOT, "web", "index.html")
        if p in ("/test", "/debug.js"):   # the debug tools (at /test, a blank test kingdom): only where their file is kept
            if not os.path.isfile(DEBUG_JS):
                return MISSING
            return DEBUG_JS if p == "/debug.js" else os.path.join(ROOT, "web", "index.html")
        if p.startswith("/view/") and p[6:] and "/" not in p[6:] and not p[6:].startswith("."):
            return os.path.join(ROOT, "data", "view", p[6:])
        if p in ("/village.js", "/art3d.js", "/auth.js"):
            return os.path.join(ROOT, "web", p.lstrip("/"))
        if p == "/layout.json":   # this install's own hand-laid layout, if it has one (never published)
            return os.path.join(ROOT, "data", "layout.json")
        if p == "/activity.json":
            return os.path.join(ROOT, "data", "activity.json")
        if p.startswith("/assets/") and all(seg and not seg.startswith(".") for seg in p.split("/")[1:]):
            return os.path.join(ROOT, *p.split("/")[1:])
        return MISSING

    def send_head(self):
        """A file: never a folder's listing; "not modified" to a browser that has it already; text squeezed (gzip)."""
        path = self.translate_path(self.path)
        route = urllib.parse.unquote(self._route, errors="replace")
        try:
            f = open(path, "rb")
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                f.close()
                raise OSError
        except OSError:
            self.send_error(404, "File not found")
            return None
        try:
            zip_it = path.endswith(GZIP_EXT) and 1024 <= st.st_size <= 16 << 20
            etag = '"%x-%x"' % (st.st_mtime_ns, st.st_size)
            inm, same = self.headers.get("If-None-Match"), False
            if inm is not None:
                same = any(t.strip().removeprefix("W/").replace('-gz"', '"') in (etag, "*") for t in inm.split(","))
            elif self.headers.get("If-Modified-Since"):
                try:
                    same = int(st.st_mtime) <= email.utils.parsedate_to_datetime(self.headers["If-Modified-Since"]).timestamp()
                except (TypeError, ValueError, OverflowError):
                    same = False
            body = None
            if zip_it and _gzip_ok(self.headers):
                etag = etag[:-1] + '-gz"'
                if not same:
                    sig = (st.st_mtime_ns, st.st_size)
                    with _gz_lock:
                        got = _gz.get(path)
                    if got and got[0] == sig:
                        body = got[1]
                    else:
                        body = gzip.compress(f.read(), 6, mtime=0)
                        with _gz_lock:
                            if len(_gz) >= 32:
                                _gz.clear()
                            _gz[path] = (sig, body)
            self._cc = "no-cache" if route in FRESH else "max-age=3600"
            self.send_response(304 if same else 200)
            self.send_header("ETag", etag)
            self.send_header("Last-Modified", self.date_time_string(st.st_mtime))
            if zip_it:
                self.send_header("Vary", "Accept-Encoding")
            if same:
                self.end_headers()
                f.close()
                return None
            self.send_header("Content-Type", self.guess_type(path))
            if body is not None:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                f.close()
                return io.BytesIO(body)
            self.send_header("Content-Length", str(st.st_size))
            self.end_headers()
            return f
        except BaseException:
            f.close()
            raise

    # ---- answers
    def do_GET(self):
        route, head = self._route, self.command == "HEAD"
        if route == "/login":
            if not auth_enabled() or self._signed_in():
                nxt = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query, errors="replace").get("next", ["/"])[0]
                return self._redirect(_next_path(nxt))
            return self._send(200, LOGIN_PAGE.encode(), "text/html; charset=utf-8")
        if route == "/auth/status":
            on = auth_enabled()   # can_set: may this request set the first password (see _at_this_machine)
            return self._json({"enabled": on, "min": PW_MIN, "can_set": on or self._at_this_machine()})
        if route == "/kingdoms.json":
            return self._json(load_kingdoms())
        if route == "/sources.json":   # which AI services this machine has, and which have work in them
            src = _activity().get("sources")
            return self._json(src if isinstance(src, dict) and src else {"claude": {"found": True, "used": True}})
        if route.startswith("/stream/"):
            return self._refuse(405, "GET or POST") if head else self._stream("GET", None)
        if route.startswith("/auth/") or route.startswith("/kingdoms/"):
            return self._refuse(404, "not found")
        if route == "/debug.json":   # are the debug tools kept here? (the page asks before it asks for them)
            return self._json({"debug": os.path.isfile(DEBUG_JS)})
        if route == "/layout.json" and not os.path.isfile(os.path.join(ROOT, "data", "layout.json")):
            return self._json({})   # no hand-laid layout (a new install has none): an empty one, not an error
        f = self.send_head()
        if f:
            try:
                if not head:
                    self.copyfile(f, self.wfile)
            finally:
                f.close()

    def do_HEAD(self):
        return self.do_GET()

    def _stream(self, method, body):
        """Live views come from the picture service (web/render.mjs) on 127.0.0.1:8771: passed straight through,
        the picture stream piece by piece as it comes."""
        try:
            up = http.client.HTTPConnection("127.0.0.1", LIVE_PORT, timeout=330)
            up.request(method, self._route, body=body or None, headers={"Content-Type": "application/json"} if body else {})
            r = up.getresponse()
        except OSError:
            return self._refuse(503, "no live service")
        self._cc = "no-store"
        self.send_response(r.status)
        for k in ("Content-Type", "Content-Length"):
            if r.getheader(k):
                self.send_header(k, r.getheader(k))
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

    def _body(self, limit, need_json):
        """The request's body, read whole, or None with the refusal already sent: a length that isn't a whole number,
        one too long, a body cut short, or (where JSON is wanted) anything but application/json."""
        raw = self.headers.get("Content-Length")
        raw = "0" if raw is None else raw.strip()
        if not re.fullmatch(r"[0-9]{1,12}", raw):   # (str.isdigit says yes to "²" and the like, which int() refuses)
            return self._refuse(400, "bad Content-Length")
        n = int(raw)
        if n > limit:
            return self._refuse(413, "too long")
        if (need_json or n) and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self._refuse(415, "send application/json")
        data = self.rfile.read(n) if n else b""
        if len(data) < n:
            return self._refuse(400, "body cut short")
        return data

    def _json_body(self):
        """The request's JSON object, or None with the refusal already sent."""
        data = self._body(MAX_BODY, True)
        if data is None:
            return None
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            return self._refuse(400, "not JSON")
        if not isinstance(body, dict) or not body:
            return self._refuse(400, "send a JSON object")
        return body

    def do_POST(self):
        route = self._route
        stream = route.startswith("/stream/")
        if not stream and route not in ("/kingdoms/new", "/kingdoms/edit", "/auth/login", "/auth/logout", "/auth/password"):
            return self._refuse(404, "not found")
        if not self._same_origin():
            return self._refuse(403, "a request from another site")
        if stream:   # (the page's parting "close" has no body, and is sent as it is)
            data = self._body(100000, False)
            return None if data is None else self._stream("POST", data)
        if route == "/auth/logout":
            if self._body(MAX_BODY, False) is None:
                return None
            end_session(self._session_token())
            return self._json({"ok": True}, extra=[self._cookie("", False)])
        body = self._json_body()
        if body is None:
            return None
        if route == "/auth/login":
            return self._login(body)
        if route == "/auth/password":
            return self._password(body)
        bad = check_new(body) if route == "/kingdoms/new" else check_edit(body)
        if bad:
            return self._refuse(400, bad)
        ks, nid = new_kingdom(body) if route == "/kingdoms/new" else edit_kingdom(body)
        if route == "/kingdoms/edit" and nid is None and "pennant" not in body:
            return self._refuse(404, "no such kingdom")
        return self._json({**ks, "new": nid})

    def _wrong(self, ip):
        """A wrong password (counted against this client already, see take_try): answered a second late."""
        time.sleep(FAIL_DELAY)
        if locked_for(ip):
            return self._refuse(429, "too many wrong passwords", extra=[("Retry-After", str(FAIL_LOCK))])
        return self._refuse(403, "wrong password")

    def _login(self, body):
        if not auth_enabled():
            return self._json({"ok": True})
        ip = self._client()
        wait = take_try(ip)
        if wait:
            return self._refuse(429, "too many wrong passwords", extra=[("Retry-After", str(int(wait) + 1))])
        if not check_password(body.get("password")):
            return self._wrong(ip)
        with _alock:
            _fails.pop(ip, None)
        keep = body.get("keep") is True
        token = new_session(keep)
        if not token:
            return self._refuse(500, "could not sign in")
        return self._json({"ok": True}, extra=[self._cookie(token, keep)])

    def _password(self, body):
        """Set the password ({new}), change it ({current, new}) or take it off ({current, remove: true}). Changing or
        removing it ends every session; the one that did it is signed in again."""
        on, ip = auth_enabled(), self._client()
        if on:
            wait = take_try(ip)
            if wait:
                return self._refuse(429, "too many wrong passwords", extra=[("Retry-After", str(int(wait) + 1))])
            if not check_password(body.get("current")):
                return self._wrong(ip)
            with _alock:
                _fails.pop(ip, None)
        elif not self._at_this_machine():
            return self._refuse(403, "set the password on the computer that runs the server")
        if body.get("remove") is True:
            _auth_save(None)
            return self._json({"ok": True, "enabled": False}, extra=[self._cookie("", False)])
        new = body.get("new")
        if not isinstance(new, str) or not PW_MIN <= len(new) <= PW_MAX:
            return self._refuse(400, f"a password of {PW_MIN} to {PW_MAX} characters")
        with _alock:
            set_password(new)
            token = new_session(True)
        return self._json({"ok": True, "enabled": True}, extra=[self._cookie(token, True)])

    def _send(self, code, body, ctype, extra=()):
        """An answer made here (never kept by the browser)."""
        self._cc = "no-store"
        zipped = len(body) >= 1024 and _gzip_ok(self.headers)
        if zipped:
            body = gzip.compress(body, 6, mtime=0)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if zipped:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200, extra=()):
        self._send(code, json.dumps(obj, separators=(",", ":")).encode(), "application/json", extra)

    def _refuse(self, code, why, extra=()):
        self.close_connection = True   # (whatever of the request is unread is not waited for)
        self._json({"error": why}, code, extra)
        return None

    def _redirect(self, to):
        self._cc = "no-store"
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_error(self, *a, **kw):
        self._cc = "no-store"
        super().send_error(*a, **kw)

    def end_headers(self):
        self.send_header("Cache-Control", getattr(self, "_cc", None) or "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")   # no other site may show these pages in a frame
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        super().end_headers()

    def log_message(self, *a):
        pass


def collector_loop():
    collect.start_remotes()   # the other Macs are asked on a thread of their own, so they never hold up this one's pass
    while True:
        t = time.time()
        try:
            collect.run_once()
        except Exception as e:  # keep serving even if one pass fails
            print("collector error:", e, file=sys.stderr)
        time.sleep(max(1.0, COLLECT_EVERY - (time.time() - t)))


TAILSCALE_CLI = ("tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale",
                 r"C:\Program Files\Tailscale\tailscale.exe")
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


def _utun_addresses(text=None):
    """IPv4 addresses on this machine's tunnel interfaces (utun* on a Mac, tailscale* elsewhere), from ifconfig."""
    if text is None:
        try:
            text = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
    out, iface = [], ""
    for line in text.splitlines():
        m = re.match(r"(\S+?):? ", line) if line[:1] not in (" ", "\t", "") else None
        if m:
            iface = m.group(1)
        m = re.match(r"\s+inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", line)
        if m and (iface.startswith("utun") or iface.startswith("tailscale")):
            out.append(m.group(1))
    return out


def _has_tailscale_cli():
    return any(shutil.which(c) or (os.path.isfile(c) and os.access(c, os.X_OK)) for c in TAILSCALE_CLI)


def tailnet_address():
    """This machine's Tailscale IPv4 address (100.64.0.0/10), or None while Tailscale is not up. Tailscale's own
    answer is the one trusted: other networks (some carriers, some VPNs) use the same range, and listening on one of
    those would open the page to strangers. Only with no Tailscale command at all do we look at the interfaces, and
    then only at tunnels."""
    if _has_tailscale_cli():
        cands = (_tailscale("ip", "-4") or "").split()
    else:
        cands = _utun_addresses()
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
        me = json.loads(_tailscale("status", "--json") or "{}")
        name = me["Self"]["DNSName"] if isinstance(me, dict) and isinstance(me.get("Self"), dict) else None
        return name.rstrip(".") or None if isinstance(name, str) else None
    except (ValueError, KeyError):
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
    ap.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="another name this machine is reached by (a router's name for it, a proxy's); may be repeated")
    ap.add_argument("--trust-proxy", action="store_true",
                    help="behind a proxy on this machine that adds X-Forwarded-For (tailscale serve): count wrong "
                         "passwords by the address it gives. Only where nothing else on this machine can reach the port")
    args = ap.parse_args()
    TRUST_PROXY[0] = args.trust_proxy
    for h in args.allow_host:
        ALLOW_HOSTS.add(_host_of(h)[0])
    mark_fresh_install()
    local_token()
    threading.Thread(target=collector_loop, daemon=True).start()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    srv = ThreadingHTTPServer((host, args.port), Handler)
    print(f"Kingdom of Claude: http://127.0.0.1:{args.port}/", flush=True)
    if args.tailscale and not args.lan:  # (--lan already listens on every interface, the tailnet's included)
        threading.Thread(target=serve_tailnet, args=(args.port,), daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
