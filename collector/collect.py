#!/usr/bin/env python3
"""Kingdom of Claude collector.

Scans ~/.claude/projects/*/ transcripts and writes data/activity.json.

METADATA ONLY. From each JSON line it reads just: type, timestamp,
isSidechain, message.id and message.usage token counts. It never copies
message text, prompts, tool output, titles or any other content.

Reads incrementally: per-file byte offsets live in data/collector-state.json,
so a run after the first only reads lines appended since the last run.

Usage:
  python3 collect.py            # one pass
  python3 collect.py --loop 15  # a pass every 15 seconds
"""
import json
import os
import re
import sys
import time
import zlib
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(globals().get("__file__", "."))))  # no __file__ when piped over SSH
PROJECTS = os.path.expanduser("~/.claude/projects")
OUT = os.path.join(ROOT, "data", "activity.json")
STATE = os.path.join(ROOT, "data", "collector-state.json")
CONFIG = os.path.join(ROOT, "config", "projects.json")
LIVE_WINDOW = 5 * 60  # seconds
STATE_VERSION = 3
GROWTH = os.path.join(ROOT, "data", "growth.json")
GROWTH_FIELDS = ("tokens", "sessions", "turns", "subagent_runs", "prompts", "output_tokens", "subagent_tokens")
GROWTH_GAP = 5 * 60  # samples at least 5 minutes apart; the newest is brought up to date in between
GROWTH_KEEP = 100    # samples kept per project


def record_growth(villages, now):
    """How each project's totals have grown, in samples of [time, *GROWTH_FIELDS] (numbers only). The page builds a
    town at a steady pace from these, so the same town stands on every device however fast the tokens came."""
    g = load_json(GROWTH, {})
    g.setdefault("since", now)
    log = g.setdefault("v", {})
    for p in villages:
        row = [round(now)] + [int(p.get(f, 0) or 0) for f in GROWTH_FIELDS]
        s = log.setdefault(p["key"], [])
        if s and s[-1][1:] == row[1:]:
            continue
        if len(s) >= 2 and s[-1][0] - s[-2][0] < GROWTH_GAP:   # the newest sample is kept up to date until it is GROWTH_GAP after the one before
            s[-1] = [s[-1][0]] + row[1:]   # keeping the time of its first change: one building at a time, the schedule comes out the same
        else:
            s.append(row)
        del s[:-GROWTH_KEEP]
    tmp = GROWTH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(g, f, separators=(",", ":"))
    os.replace(tmp, GROWTH)
    return g


HOME_PREFIX = "-" + os.path.expanduser("~").strip("/").replace("/", "-")  # -Users-name
STRIP_PREFIXES = ["Documents-Claude-Projects-", "Documents-", "Downloads-", "Desktop-", "Projects-"]


def classify(folder):
    """Return (kind, key) for a ~/.claude/projects folder name.

    kind is 'project' or 'outskirts'. Worktree folders fold into their parent.
    """
    if folder.startswith("ssh-"):
        return "outskirts", "ssh"
    if "-private-tmp" in folder or folder.startswith("-private-") or folder.startswith("-tmp-") \
            or "Application-Support-Claude" in folder or "-var-folders-" in folder:
        return "outskirts", "scratch"
    key = folder
    for marker in ("--claude-worktrees-", "-.claude-worktrees-"):
        if marker in key:
            key = key.split(marker)[0]
    return "project", key


def short_name(key):
    if key == HOME_PREFIX:
        return "Home"
    s = key
    if s.startswith(HOME_PREFIX + "-"):
        s = s[len(HOME_PREFIX) + 1:]
    elif s.startswith("-"):
        s = s[1:]
    for p in STRIP_PREFIXES:
        if s.startswith(p) and len(s) > len(p):
            s = s[len(p):]
    s = re.sub(r"[-_]+", " ", s).strip()
    return s[:28] or key[-20:]


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def scan_file(path, st):
    """Advance one transcript from st['off']; update st in place (metadata only)."""
    size = os.path.getsize(path)
    if size < st.get("off", 0):  # file was rewritten: start over
        st.clear()
    off = st.get("off", 0)
    if size == off:
        return
    with open(path, "rb") as f:
        f.seek(off)
        data = f.read(size - off)
    end = data.rfind(b"\n")
    if end < 0:
        return  # no complete line yet
    chunk = data[: end + 1]
    st["off"] = off + end + 1
    last_mid = st.get("mid")
    recent = list(st.get("mids") or [])
    for raw in chunk.split(b"\n"):
        if not raw.strip():
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        ts = parse_ts(d.get("timestamp"))
        if ts:
            st["first"] = min(st.get("first", ts), ts)
            st["last"] = max(st.get("last", 0), ts)
        cwd = d.get("cwd")
        if isinstance(cwd, str) and cwd:
            cw = st.setdefault("cw", {})
            cw[cwd] = cw.get(cwd, 0) + 1
        t = d.get("type")
        if t == "assistant":
            msg = d.get("message") or {}
            mid = msg.get("id") or d.get("requestId")
            if mid and (mid == last_mid or mid in recent):
                continue  # same API message split over several lines (now and then with another line between)
            last_mid = mid
            if mid:
                recent.append(mid)
                if len(recent) > 64:
                    del recent[0]
            u = msg.get("usage") or {}
            tok = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
            st["tok"] = st.get("tok", 0) + tok
            st["out"] = st.get("out", 0) + int(u.get("output_tokens") or 0)
            st["turns"] = st.get("turns", 0) + 1
            if ts:
                day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                days = st.setdefault("days", {})
                days[day] = days.get(day, 0) + tok
        elif t == "user" and not d.get("isSidechain"):
            st["prompts"] = st.get("prompts", 0) + 1  # a count only
    st["mid"] = last_mid
    st["mids"] = recent[-64:]


def enc(path):
    """Claude Code's folder encoding of a path: every non-alphanumeric becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def session_key(st, known, default):
    """Project a session belongs to: its main working folder, if that (or a parent of it)
    is a known project folder on this machine. Otherwise the folder it was filed under.
    Sessions launched from the home folder that then worked in a project move there."""
    cw = st.get("cw")
    if not cw:
        return default
    cwd = max(cw.items(), key=lambda kv: kv[1])[0].rstrip("/")
    cwd = cwd.split("/.claude/worktrees/")[0]
    home = os.path.expanduser("~")
    p = cwd
    while p and p != home and p != "/":
        k = enc(p)
        if k in known:
            return k
        p = os.path.dirname(p)
    return default


def new_project(key):
    return {"key": key, "folders": 0, "sessions": 0, "tokens": 0, "output_tokens": 0,
            "turns": 0, "prompts": 0, "subagent_runs": 0, "subagent_tokens": 0,
            "first_active": 0, "last_active": 0, "live": 0, "live_subagents": 0,
            "worktrees": 0, "days": {}}


def scan(state):
    """Scan this machine's transcripts. Returns (projects, outskirts), metadata only."""
    if state.get("v") != STATE_VERSION:
        state.clear()
        state.update({"v": STATE_VERSION, "files": {}})
    files = state["files"]
    now = time.time()
    seen = set()

    projects = {}
    outskirts = {"sessions": 0, "tokens": 0, "live": 0, "subagents_live": 0, "last_active": 0, "folders": 0}
    loose = {}  # each session that belongs to no project (with its subagents): numbers only, under a short hash

    try:
        folders = sorted(os.listdir(PROJECTS))
    except OSError:
        folders = []
    known = {classify(f)[1] for f in folders if classify(f)[0] == "project"}
    for folder in folders:
        fdir = os.path.join(PROJECTS, folder)
        if not os.path.isdir(fdir):
            continue
        kind, key = classify(folder)
        if kind == "project":
            p0 = projects.setdefault(key, new_project(key))
            p0["folders"] += 1
            if key != folder:
                p0["worktrees"] += 1
        else:
            outskirts["folders"] += 1
            p0 = None
        # top-level sessions and their subagents
        for dirpath, dirnames, filenames in os.walk(fdir):
            dirnames[:] = [d for d in dirnames if d != "memory"]
            for fn in filenames:
                if not fn.endswith(".jsonl"):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, PROJECTS)
                seen.add(rel)
                st = files.setdefault(rel, {})
                try:
                    scan_file(path, st)
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                sub = os.sep + "subagents" + os.sep in path
                last = max(st.get("last", 0), 0)
                live = (now - mtime) < LIVE_WINDOW and st.get("turns", 0) > 0
                p = p0
                if p is not None:
                    k2 = session_key(st, known, key)
                    if k2 != key:
                        p = projects.setdefault(k2, new_project(k2))
                if p is None:
                    if not sub:
                        outskirts["sessions"] += 1
                        outskirts["live"] += int(live)
                    else:
                        outskirts["subagents_live"] += int(live)
                    outskirts["tokens"] += st.get("tok", 0)
                    outskirts["last_active"] = max(outskirts["last_active"], last)
                    parts = rel.split(os.sep)
                    sid = parts[0] + "/" + (parts[1][:-6] if len(parts) == 2 else parts[1])
                    e = loose.setdefault(sid, {"first": 0, "last": 0, "tok": 0, "live": 0, "turns": 0})
                    e["tok"] += st.get("tok", 0)
                    e["turns"] += st.get("turns", 0)
                    e["last"] = max(e["last"], last)
                    e["live"] = max(e["live"], int(live))
                    if st.get("first"):
                        e["first"] = min(e["first"] or st["first"], st["first"])
                    continue
                p["tokens"] += st.get("tok", 0)
                p["output_tokens"] += st.get("out", 0)
                p["turns"] += st.get("turns", 0)
                if sub:
                    p["subagent_runs"] += 1
                    p["subagent_tokens"] += st.get("tok", 0)
                    p["live_subagents"] += int(live)
                else:
                    if st.get("turns", 0) == 0 and st.get("prompts", 0) == 0:
                        continue  # empty or metadata-only session file
                    p["sessions"] += 1
                    p["prompts"] += st.get("prompts", 0)
                    p["live"] += int(live)
                if st.get("first"):
                    p["first_active"] = min(p["first_active"] or st["first"], st["first"])
                p["last_active"] = max(p["last_active"], last)
                for day, tok in st.get("days", {}).items():
                    p["days"][day] = p["days"].get(day, 0) + tok

    for rel in list(files):
        if rel not in seen:
            del files[rel]
    for key, p in projects.items():
        p["name"] = short_name(key)
    # [id, first, last, tokens, live]: the page sets each down in the wilds as a camp, a hut, a house or a farmstead
    rows = [[zlib.crc32(sid.encode()) % 1000000007, round(e["first"] or e["last"]), round(e["last"]), e["tok"], e["live"]]
            for sid, e in loose.items() if e["turns"] > 0]
    outskirts["loose"] = sorted(rows, key=lambda r: (r[1], r[0]))[-300:]
    return projects, outskirts


# ---- other AI services: Codex, Gemini and local models, read the same way (metadata only: timestamps, the working
# folder a session ran in, and token counts; never a prompt, a reply or a tool's output)
CODEX = os.path.expanduser("~/.codex/sessions")
GEMINI = os.path.expanduser("~/.gemini/tmp")
LOCAL = os.path.expanduser("~/.kingdom-of-claude/local")   # any local model: one JSONL per session, see README
SRC_FIELDS = ("tokens", "output_tokens", "sessions", "turns", "prompts", "subagent_runs", "subagent_tokens", "live")


def key_for_cwd(cwd, known):
    """The project a working folder belongs to: the nearest Claude project folder above it, or its own folder name."""
    cwd = (cwd or "").rstrip("/")
    home = os.path.expanduser("~")
    p = cwd
    while p and p != "/":
        k = enc(p)
        if k in known:
            return k
        if p == home:
            break
        p = os.path.dirname(p)
    return enc(cwd) if cwd else None


def _codex_file(path, st):
    """Advance one Codex rollout file (metadata only)."""
    size = os.path.getsize(path)
    if size < st.get("off", 0):
        st.clear()
    off = st.get("off", 0)
    if size == off:
        return
    with open(path, "rb") as f:
        f.seek(off)
        data = f.read(size - off)
    end = data.rfind(b"\n")
    if end < 0:
        return
    st["off"] = off + end + 1
    for raw in data[: end + 1].split(b"\n"):
        if not raw.strip():
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        ts = parse_ts(d.get("timestamp"))
        if ts:
            st["first"] = min(st.get("first", ts), ts)
            st["last"] = max(st.get("last", 0), ts)
        t, pl = d.get("type"), d.get("payload") if isinstance(d.get("payload"), dict) else {}
        if t in ("session_meta", "turn_context") and isinstance(pl.get("cwd"), str):
            cw = st.setdefault("cw", {})
            cw[pl["cwd"]] = cw.get(pl["cwd"], 0) + 1
        elif t == "event_msg" and pl.get("type") == "task_started":
            st["prompts"] = st.get("prompts", 0) + 1
        elif t == "event_msg" and pl.get("type") == "token_count":
            u = ((pl.get("info") or {}).get("last_token_usage")) or {}
            if not u:
                continue
            inp, cached, out = int(u.get("input_tokens") or 0), int(u.get("cached_input_tokens") or 0), int(u.get("output_tokens") or 0)
            tok = max(0, inp - cached) + out + int(u.get("cache_write_input_tokens") or 0)
            st["tok"] = st.get("tok", 0) + tok
            st["out"] = st.get("out", 0) + out
            st["turns"] = st.get("turns", 0) + 1
            if ts:
                day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                days = st.setdefault("days", {})
                days[day] = days.get(day, 0) + tok


def _gemini_file(path, st):
    """Re-read one Gemini CLI chat record when it changes (it is rewritten whole): token counts and times only."""
    mt = os.path.getmtime(path)
    if st.get("mt") == mt:
        return
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    st.clear()
    st["mt"] = mt
    for m in (d.get("messages") or []) if isinstance(d, dict) else []:
        if not isinstance(m, dict):
            continue
        ts = parse_ts(m.get("timestamp"))
        if ts:
            st["first"] = min(st.get("first", ts), ts)
            st["last"] = max(st.get("last", 0), ts)
        if m.get("type") == "user":
            st["prompts"] = st.get("prompts", 0) + 1
        tk = m.get("tokens")
        if isinstance(tk, dict):
            out = int(tk.get("output") or 0) + int(tk.get("thoughts") or 0)
            tok = max(0, int(tk.get("input") or 0) - int(tk.get("cached") or 0)) + out
            st["tok"] = st.get("tok", 0) + tok
            st["out"] = st.get("out", 0) + out
            st["turns"] = st.get("turns", 0) + 1
            if ts:
                day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                days = st.setdefault("days", {})
                days[day] = days.get(day, 0) + tok


def _local_file(path, st):
    """Advance one local-model session log: JSONL lines of {timestamp, cwd, input_tokens, output_tokens}
    (or Ollama's prompt_eval_count / eval_count)."""
    size = os.path.getsize(path)
    if size < st.get("off", 0):
        st.clear()
    off = st.get("off", 0)
    if size == off:
        return
    with open(path, "rb") as f:
        f.seek(off)
        data = f.read(size - off)
    end = data.rfind(b"\n")
    if end < 0:
        return
    st["off"] = off + end + 1
    for raw in data[: end + 1].split(b"\n"):
        try:
            d = json.loads(raw) if raw.strip() else None
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        ts = parse_ts(d.get("timestamp")) if isinstance(d.get("timestamp"), str) else (float(d["timestamp"]) if isinstance(d.get("timestamp"), (int, float)) else None)
        if ts:
            st["first"] = min(st.get("first", ts), ts)
            st["last"] = max(st.get("last", 0), ts)
        if isinstance(d.get("cwd"), str):
            cw = st.setdefault("cw", {})
            cw[d["cwd"]] = cw.get(d["cwd"], 0) + 1
        inp = int(d.get("input_tokens") or d.get("prompt_eval_count") or 0)
        out = int(d.get("output_tokens") or d.get("eval_count") or 0)
        if inp or out:
            st["tok"] = st.get("tok", 0) + inp + out
            st["out"] = st.get("out", 0) + out
            st["turns"] = st.get("turns", 0) + 1
            st["prompts"] = st.get("prompts", 0) + 1
            if ts:
                day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                days = st.setdefault("days", {})
                days[day] = days.get(day, 0) + inp + out


def scan_other(state, known):
    """Each other service's sessions, gathered by project: {src: {key: counts}}, and which services are on this machine."""
    out, found = {}, {}
    now = time.time()
    plans = (("codex", CODEX, ".jsonl", _codex_file), ("gemini", GEMINI, ".json", _gemini_file), ("local", LOCAL, ".jsonl", _local_file))
    for src, root, ext, reader in plans:
        found[src] = os.path.isdir(root)
        files = state.setdefault("other", {}).setdefault(src, {})
        seen, projs = set(), {}
        if not found[src]:
            files.clear()
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if src == "gemini" and os.sep + "chats" not in dirpath + os.sep:
                continue
            for fn in filenames:
                if not fn.endswith(ext):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, root)
                seen.add(rel)
                st = files.setdefault(rel, {})
                try:
                    reader(path, st)
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if not st.get("turns"):
                    continue
                if src == "gemini":   # the project a Gemini chat belongs to: the folder recorded beside its chats, if any
                    pr = os.path.join(os.path.dirname(dirpath), ".project_root")
                    try:
                        with open(pr) as f:
                            cwd = f.read().strip()
                    except OSError:
                        cwd = ""
                    key = key_for_cwd(cwd, known) if cwd else "gemini-" + os.path.basename(os.path.dirname(dirpath))[:12]
                else:
                    cw = st.get("cw")
                    key = key_for_cwd(max(cw.items(), key=lambda kv: kv[1])[0], known) if cw else None
                if not key or classify(key)[0] != "project":   # scratch and temporary folders are no village
                    continue
                p = projs.setdefault(key, {f: 0 for f in SRC_FIELDS} | {"first_active": 0, "last_active": 0, "days": {}})
                p["tokens"] += st.get("tok", 0)
                p["output_tokens"] += st.get("out", 0)
                p["turns"] += st.get("turns", 0)
                p["prompts"] += st.get("prompts", 0)
                p["sessions"] += 1
                p["live"] += int((now - mtime) < LIVE_WINDOW)
                if st.get("first"):
                    p["first_active"] = min(p["first_active"] or st["first"], st["first"])
                p["last_active"] = max(p["last_active"], st.get("last", 0))
                for day, tok in st.get("days", {}).items():
                    p["days"][day] = p["days"].get(day, 0) + tok
        for rel in list(files):
            if rel not in seen:
                del files[rel]
        out[src] = projs
    return out, found


SUM_FIELDS = ("folders", "sessions", "tokens", "output_tokens", "turns", "prompts", "subagent_runs",
              "subagent_tokens", "live", "live_subagents", "worktrees")


def merge_into(dst, src):
    for f in SUM_FIELDS:
        dst[f] = dst.get(f, 0) + src.get(f, 0)
    if src.get("first_active"):
        dst["first_active"] = min(dst.get("first_active") or src["first_active"], src["first_active"])
    dst["last_active"] = max(dst.get("last_active", 0), src.get("last_active", 0))
    for day, tok in src.get("days", {}).items():
        dst["days"][day] = dst["days"].get(day, 0) + tok


def fetch_remote(remote):
    """Run this collector on another Mac over SSH (metadata only) and return its projects.
    The remote keeps its own byte offsets in ~/.cache/kingdom-of-claude/. The last good answer is
    cached in data/, so a sleeping or unreachable Mac keeps its villages (with no live villagers)."""
    import subprocess
    name = remote["name"]
    cache = os.path.join(ROOT, "data", "remote-%s.json" % re.sub(r"[^A-Za-z0-9]", "_", name))
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            src = f.read()
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", remote["host"],
                            "python3 - --emit"], input=src, capture_output=True, timeout=600)
        out = json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        out = None
    if out is not None:
        out["fetched_at"] = time.time()
        tmp = cache + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f)
        os.replace(tmp, cache)
        out["online"] = True
        return out
    out = load_json(cache, None)
    if out is None:
        return None
    out["online"] = False
    if time.time() - out.get("fetched_at", 0) > LIVE_WINDOW:
        for p in out["projects"].values():
            p["live"] = p["live_subagents"] = 0
        out["outskirts"]["live"] = out["outskirts"]["subagents_live"] = 0
    return out


def run_once():
    state = load_json(STATE, {})
    cfg = load_json(CONFIG, {})
    rename = cfg.get("rename", {})
    hide = set(cfg.get("hide", []))
    fold = cfg.get("fold", {})
    now = time.time()
    projects, outskirts = scan(state)

    # other Macs: same-named projects merge into one village; the rest become their own
    remotes_seen = []
    for remote in cfg.get("remotes", []):
        got = fetch_remote(remote)
        if got is None:
            remotes_seen.append({"name": remote["name"], "online": False})
            continue
        remotes_seen.append({"name": remote["name"], "online": got["online"]})
        by_name = {short_name(k).lower(): k for k in projects if k != HOME_PREFIX}
        for rkey, rp in got["projects"].items():
            key = remote["name"] + ":" + rkey
            folded = False
            for prefix, target in fold.items():
                if key.startswith(prefix) and key != target:
                    key, folded = target, True
            rname = rp.get("name") or rkey
            if not folded and rname != "Home" and rname.lower() in by_name:
                key = by_name[rname.lower()]
            if key not in projects:
                projects[key] = new_project(key)
                if folded:  # never show a folded sub-folder's own name
                    projects[key]["name"] = rename.get(key) or remote["name"] + " work"
                else:
                    projects[key]["name"] = (remote["name"] + " " + rname) if rname == "Home" else rname
            merge_into(projects[key], rp)
        for f in ("sessions", "tokens", "live", "subagents_live", "folders"):
            outskirts[f] += got["outskirts"].get(f, 0)
        outskirts["loose"] = sorted(outskirts.get("loose", []) + got["outskirts"].get("loose", []), key=lambda r: (r[1], r[0]))[-300:]
        outskirts["last_active"] = max(outskirts["last_active"], got["outskirts"].get("last_active", 0))

    # every project keeps what each service gave it, so a kingdom can count one service, some, or all of them
    for key, p in projects.items():
        p["by_src"] = {"claude": {f: p.get(f, 0) for f in SRC_FIELDS} | {"first_active": p.get("first_active", 0), "last_active": p.get("last_active", 0)}}
    known = {k for k in projects}
    others, found = scan_other(state, known)
    found["claude"] = os.path.isdir(PROJECTS)
    for src, projs in others.items():
        for key, q in projs.items():
            if key not in projects:
                projects[key] = new_project(key)
                projects[key]["name"] = short_name(key)
                projects[key]["by_src"] = {}
            p = projects[key]
            for f in SRC_FIELDS:
                p[f] = p.get(f, 0) + q[f]
            if q["first_active"]:
                p["first_active"] = min(p["first_active"] or q["first_active"], q["first_active"])
            p["last_active"] = max(p["last_active"], q["last_active"])
            for day, tok in q["days"].items():
                p["days"][day] = p["days"].get(day, 0) + tok
            p["by_src"][src] = {f: q[f] for f in SRC_FIELDS} | {"first_active": q["first_active"], "last_active": q["last_active"]}
    used = {s: any(s in p.get("by_src", {}) and p["by_src"][s].get("tokens") for p in projects.values()) for s in ("claude", "codex", "gemini", "local")}

    villages = []
    for key, p in projects.items():
        if key in hide or p["sessions"] == 0:
            continue
        name = rename.get(key) or p.get("name") or short_name(key)
        if name in hide:
            continue
        days = sorted(p.pop("days").items())[-30:]
        p["name"] = name
        p["recent_tokens"] = [[d, t] for d, t in days]
        villages.append(p)
    villages.sort(key=lambda v: -v["tokens"])
    # the growth record (which paces the building) follows Claude's own totals, as it always has: a kingdom that counts
    # other services builds from their totals directly
    os.makedirs(os.path.dirname(GROWTH), exist_ok=True)   # (a fresh copy may have no data/ folder yet)
    growth = record_growth([{"key": v["key"], **v["by_src"]["claude"]} for v in villages if v.get("by_src", {}).get("claude", {}).get("tokens")], now)

    out = {
        "generated_at": now,
        "generated_iso": datetime.now(timezone.utc).isoformat(),
        "live_window_s": LIVE_WINDOW,
        "villages": villages,
        "outskirts": None if "outskirts" in hide else outskirts,
        "remotes": remotes_seen,
        "growth": growth,
        "sources": {s: {"found": bool(found.get(s)), "used": bool(used.get(s))} for s in ("claude", "codex", "gemini", "local")},
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, indent=1)
    os.replace(tmp, OUT)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, separators=(",", ":"))
    os.replace(tmp, STATE)
    return out


def emit():
    """Remote mode: scan this machine and print the summary as JSON on stdout."""
    path = os.path.expanduser("~/.cache/kingdom-of-claude/state.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    state = load_json(path, {})
    projects, outskirts = scan(state)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, separators=(",", ":"))
    os.replace(tmp, path)
    json.dump({"projects": projects, "outskirts": outskirts}, sys.stdout)


def main():
    if "--emit" in sys.argv:
        emit()
        return
    if len(sys.argv) > 2 and sys.argv[1] == "--loop":
        period = float(sys.argv[2])
        while True:
            t = time.time()
            run_once()
            time.sleep(max(1.0, period - (time.time() - t)))
    else:
        t = time.time()
        out = run_once()
        print(f"{len(out['villages'])} villages, {time.time() - t:.1f}s -> {OUT}")


if __name__ == "__main__":
    main()
