#!/usr/bin/env python3
"""Kingdom of Claude collector.

Scans ~/.claude/projects/*/ transcripts and writes data/activity.json.

METADATA ONLY. From each JSON line it reads just: type, timestamp,
isSidechain, message.id and message.usage token counts (and, on a user line,
whether its content parts are tool results: their "type" only). It never copies
message text, prompts, tool output, titles or any other content.

Reads incrementally: per-file byte offsets live in data/collector-state.json,
so a run after the first only reads lines appended since the last run.

Usage:
  python3 collect.py            # one pass
  python3 collect.py --loop 15  # a pass every 15 seconds
"""
import hashlib
import json
import os
import re
import sys
import threading
import time
import zlib
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(globals().get("__file__", "."))))  # no __file__ when piped over SSH
PROJECTS = os.path.expanduser("~/.claude/projects")
OUT = os.path.join(ROOT, "data", "activity.json")
STATE = os.path.join(ROOT, "data", "collector-state.json")
CONFIG = os.path.join(ROOT, "config", "projects.json")
LIVE_WINDOW = 5 * 60  # seconds
STATE_VERSION = 4   # 4: prompts no longer count tool results
GROWTH = os.path.join(ROOT, "data", "growth.json")
GROWTH_FIELDS = ("tokens", "sessions", "turns", "subagent_runs", "prompts", "output_tokens", "subagent_tokens")
GROWTH_GAP = 5 * 60  # samples at least 5 minutes apart; the newest is brought up to date in between
GROWTH_KEEP = 100    # samples kept per project
STATE_EVERY = 60     # the byte offsets are saved at most this often (a restart re-reads at most that much)
ACTIVITY_BEAT = 60   # with nothing new, activity.json is still written this often (the page shows how fresh it is)
REMOTE_EVERY = 60    # other Macs are asked this often, each on a thread of its own
REMOTE_TIMEOUT = 120  # and given this long to answer


def _digest(text):
    return hashlib.md5(text.encode()).hexdigest()


_written = {}   # path -> digest of what this process last wrote there (or found there)


def write_if_changed(path, text):
    """Write text to path (whole, through a temporary file) unless the file already holds it. True if written."""
    d = _digest(text)
    if path not in _written:
        try:
            with open(path, encoding="utf-8") as f:
                _written[path] = _digest(f.read())
        except (OSError, ValueError):
            _written[path] = None
    if _written[path] == d:
        return False
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    _written[path] = d
    return True


def record_growth(villages, now):
    """How each project's totals have grown, in samples of [time, *GROWTH_FIELDS] (numbers only). The page builds a
    town at a steady pace from these, so the same town stands on every device however fast the tokens came."""
    g = load_json(GROWTH, {})
    if not isinstance(g, dict):
        g = {}
    g.setdefault("since", now)
    if not isinstance(g.get("v"), dict):
        g["v"] = {}
    log = g["v"]
    for p in villages:
        row = [round(now)] + [int(p.get(f, 0) or 0) for f in GROWTH_FIELDS]
        s = log.get(p["key"])
        if not isinstance(s, list) or not all(isinstance(r, list) and len(r) == len(row) for r in s):
            s = log[p["key"]] = []
        if s and s[-1][1:] == row[1:]:
            continue
        if len(s) >= 2 and 0 <= now - s[-1][0] < GROWTH_GAP:   # the newest sample is kept up to date for GROWTH_GAP from its own time
            s[-1] = [s[-1][0]] + row[1:]   # keeping the time of its first change: one building at a time, the schedule comes out the same
        else:   # (the first sample is where the record starts, and is never changed)
            s.append(row)
        del s[:-GROWTH_KEEP]
    write_if_changed(GROWTH, json.dumps(g, separators=(",", ":")))
    return g


HOME_PREFIX = re.sub(r"[^A-Za-z0-9]", "-", os.path.expanduser("~").rstrip("/\\"))  # -Users-name on a Mac, C--Users-name on Windows
STRIP_PREFIXES = ["Documents-Claude-Projects-", "Documents-", "Downloads-", "Desktop-", "Projects-"]


def classify(folder):
    """Return (kind, key) for a ~/.claude/projects folder name.

    kind is 'project' or 'outskirts'. Worktree folders fold into their parent.
    """
    if folder.startswith("ssh-"):
        return "outskirts", "ssh"
    if "-private-tmp" in folder or folder.startswith("-private-") or folder.startswith("-tmp-") \
            or "Application-Support-Claude" in folder or "-var-folders-" in folder \
            or "-AppData-Local-Temp" in folder or "-AppData-Roaming-Claude" in folder:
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
    elif re.match(r"[A-Za-z]--", s):   # (Windows: a folder on another drive, D--work-site)
        s = s[3:]
    for p in STRIP_PREFIXES:
        if s.startswith(p) and len(s) > len(p):
            s = s[len(p):]
    s = re.sub(r"[-_]+", " ", s).strip()
    return s[:28] or key[-20:]


TS_MIN, TS_MAX = 946684800.0, 4102444800.0   # 2000 to 2100: anything else is no time of ours


def parse_ts(s):
    """A line's time in seconds: from an ISO string, or a number of seconds or milliseconds. None for anything else."""
    try:
        if isinstance(s, str) and s:
            ts = datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        elif isinstance(s, (int, float)) and not isinstance(s, bool):
            ts = float(s)
            if ts > 1e11:   # milliseconds
                ts /= 1000.0
        else:
            return None
    except (ValueError, OverflowError, OSError):
        return None
    return ts if TS_MIN <= ts <= TS_MAX else None


def _int(x):
    """A count read from a log line: a whole number, 0 or more; 0 for anything that isn't one."""
    if isinstance(x, bool):
        return 0
    if isinstance(x, str) and re.fullmatch(r"[0-9]{1,15}", x):   # (str.isdigit says yes to "²", which int() refuses)
        return int(x)
    if isinstance(x, (int, float)) and 0 <= x < 1e15:   # (never true of a NaN)
        return int(x)
    return 0


def _dict(x):
    return x if isinstance(x, dict) else {}


def _add_day(st, ts, tok):
    if ts:
        day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        days = st.setdefault("days", {})
        days[day] = days.get(day, 0) + tok


def _tool_result(d):
    """Is this user line a tool's answer and not something the person sent? (Looks at the parts' types only.)"""
    if "toolUseResult" in d:
        return True
    c = _dict(d.get("message")).get("content")
    return isinstance(c, list) and any(isinstance(i, dict) and i.get("type") == "tool_result" for i in c)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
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
        try:   # a line that isn't what we expect is passed over: it must never stop the collector
            d = json.loads(raw)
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
                msg = _dict(d.get("message"))
                mid = msg.get("id") or d.get("requestId")
                if not isinstance(mid, str):
                    mid = None
                if mid and (mid == last_mid or mid in recent):
                    continue  # same API message split over several lines (now and then with another line between)
                u = _dict(msg.get("usage"))
                out = _int(u.get("output_tokens"))
                tok = _int(u.get("input_tokens")) + out + _int(u.get("cache_creation_input_tokens"))
                last_mid = mid
                if mid:
                    recent.append(mid)
                    if len(recent) > 64:
                        del recent[0]
                st["tok"] = st.get("tok", 0) + tok
                st["out"] = st.get("out", 0) + out
                st["turns"] = st.get("turns", 0) + 1
                _add_day(st, ts, tok)
            elif t == "user" and not d.get("isSidechain") and not _tool_result(d):
                st["prompts"] = st.get("prompts", 0) + 1  # a count only
        except Exception:
            continue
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
    cwd = max(cw.items(), key=lambda kv: kv[1])[0].rstrip("/\\")
    cwd = re.split(r"[/\\]\.claude[/\\]worktrees[/\\]", cwd)[0]
    home = os.path.expanduser("~")
    p = cwd
    while p and p != home:
        k = enc(p)
        if k in known:
            return k
        up = os.path.dirname(p)
        if up == p:   # (the top: / on a Mac, C:\ on Windows)
            break
        p = up
    return default


def new_project(key):
    return {"key": key, "folders": 0, "sessions": 0, "tokens": 0, "output_tokens": 0,
            "turns": 0, "prompts": 0, "subagent_runs": 0, "subagent_tokens": 0,
            "first_active": 0, "last_active": 0, "live": 0, "live_subagents": 0,
            "worktrees": 0, "days": {}}


def scan(state):
    """Scan this machine's transcripts. Returns (projects, outskirts), metadata only."""
    if state.get("v") != STATE_VERSION or not isinstance(state.get("files"), dict):   # another version's, or not a state at all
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
                except Exception:   # unreadable, or not a transcript at all: leave this one file out
                    continue
                if now - mtime > 3600:   # (a transcript long since finished: no need to keep the ids that guard against a message's lines read twice)
                    st.pop("mids", None)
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
    cwd = (cwd or "").rstrip("/\\")
    home = os.path.expanduser("~")
    p = cwd
    while p:
        k = enc(p)
        if k in known:
            return k
        up = os.path.dirname(p)
        if p == home or up == p:   # (stop at home, or at the top: / on a Mac, C:\ on Windows)
            break
        p = up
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
        try:   # (a line that isn't what we expect is passed over)
            d = json.loads(raw)
            if not isinstance(d, dict):
                continue
            ts = parse_ts(d.get("timestamp"))
            if ts:
                st["first"] = min(st.get("first", ts), ts)
                st["last"] = max(st.get("last", 0), ts)
            t, pl = d.get("type"), _dict(d.get("payload"))
            if t in ("session_meta", "turn_context") and isinstance(pl.get("cwd"), str):
                cw = st.setdefault("cw", {})
                cw[pl["cwd"]] = cw.get(pl["cwd"], 0) + 1
            elif t == "event_msg" and pl.get("type") == "task_started":
                st["prompts"] = st.get("prompts", 0) + 1
            elif t == "event_msg" and pl.get("type") == "token_count":
                u = _dict(_dict(pl.get("info")).get("last_token_usage"))
                if not u:
                    continue
                inp, cached, out = _int(u.get("input_tokens")), _int(u.get("cached_input_tokens")), _int(u.get("output_tokens"))
                tok = max(0, inp - cached) + out + _int(u.get("cache_write_input_tokens"))
                st["tok"] = st.get("tok", 0) + tok
                st["out"] = st.get("out", 0) + out
                st["turns"] = st.get("turns", 0) + 1
                _add_day(st, ts, tok)
        except Exception:
            continue


def _gemini_file(path, st):
    """Re-read one Gemini CLI chat record when it changes (it is rewritten whole): token counts and times only."""
    mt = os.path.getmtime(path)
    if st.get("mt") == mt:
        return
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return
    st.clear()
    st["mt"] = mt
    msgs = _dict(d).get("messages")
    for m in msgs if isinstance(msgs, list) else []:
        try:   # (a message that isn't what we expect is passed over)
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
                out = _int(tk.get("output")) + _int(tk.get("thoughts"))
                tok = max(0, _int(tk.get("input")) - _int(tk.get("cached"))) + out
                st["tok"] = st.get("tok", 0) + tok
                st["out"] = st.get("out", 0) + out
                st["turns"] = st.get("turns", 0) + 1
                _add_day(st, ts, tok)
        except Exception:
            continue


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
        try:   # (a line that isn't what we expect is passed over)
            d = json.loads(raw) if raw.strip() else None
            if not isinstance(d, dict):
                continue
            ts = parse_ts(d.get("timestamp"))   # an ISO time, or a number of seconds or of milliseconds
            if ts:
                st["first"] = min(st.get("first", ts), ts)
                st["last"] = max(st.get("last", 0), ts)
            if isinstance(d.get("cwd"), str):
                cw = st.setdefault("cw", {})
                cw[d["cwd"]] = cw.get(d["cwd"], 0) + 1
            inp = _int(d.get("input_tokens")) or _int(d.get("prompt_eval_count"))
            out = _int(d.get("output_tokens")) or _int(d.get("eval_count"))
            if inp or out:
                st["tok"] = st.get("tok", 0) + inp + out
                st["out"] = st.get("out", 0) + out
                st["turns"] = st.get("turns", 0) + 1
                st["prompts"] = st.get("prompts", 0) + 1
                _add_day(st, ts, inp + out)
        except Exception:
            continue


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
                except Exception:   # unreadable, or not a session log at all: leave this one file out
                    continue
                if not st.get("turns"):
                    continue
                if src == "gemini":   # the project a Gemini chat belongs to: the folder recorded beside its chats, if any
                    pr = os.path.join(os.path.dirname(dirpath), ".project_root")
                    try:
                        with open(pr, encoding="utf-8") as f:
                            cwd = f.read().strip()
                    except OSError:
                        cwd = ""
                    key = key_for_cwd(cwd, known) if cwd else "gemini-" + os.path.basename(os.path.dirname(dirpath))[:12]
                else:
                    cw = st.get("cw")
                    key = key_for_cwd(max(cw.items(), key=lambda kv: kv[1])[0], known) if isinstance(cw, dict) and cw else None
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


def _remote_cache(name):
    return os.path.join(ROOT, "data", "remote-%s.json" % re.sub(r"[^A-Za-z0-9]", "_", name))


def remotes_of(cfg):
    """The other Macs named in the config: [{name, host}], leaving out any entry that isn't one."""
    out = []
    for r in cfg.get("remotes") or [] if isinstance(cfg, dict) else []:
        if isinstance(r, dict) and isinstance(r.get("name"), str) and r["name"] and isinstance(r.get("host"), str) \
                and r["host"] and not r["host"].startswith("-"):
            out.append(r)
    return out


def _ssh_keep():
    """SSH options that keep one connection to each Mac open between passes, so a pass does not log in again."""
    if os.name == "nt":   # (Windows' own ssh cannot share a connection)
        return []
    d = os.path.expanduser("~/.cache/kingdom-of-claude/ssh")
    if len(d) + 42 > 100:   # (a socket's path can only be so long; %C is 40 characters)
        return []
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        st = os.lstat(d)
        if st.st_uid != os.getuid() or (st.st_mode & 0o077) or not os.path.isdir(d) or os.path.islink(d):
            return []
    except OSError:
        return []
    return ["-o", "ControlMaster=auto", "-o", "ControlPath=" + d + "/%C", "-o", "ControlPersist=600"]


# a Mac that has gone to sleep with its connection still open says nothing at all: after 20 seconds of that, ssh gives up
SSH_ALIVE = ["-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2"]


def _remote_ok(out):
    return isinstance(out, dict) and isinstance(out.get("outskirts"), dict) and isinstance(out.get("projects"), dict) \
        and all(isinstance(p, dict) for p in out["projects"].values())


_remote_tried = {}   # name -> [when it was last asked, whether it answered]
_remote_thread = None


def fetch_remote(remote):
    """Run this collector on another Mac over SSH (metadata only) and return its projects.
    The remote keeps its own byte offsets in ~/.cache/kingdom-of-claude/. The last good answer is
    cached in data/, so a sleeping or unreachable Mac keeps its villages (with no live villagers)."""
    import subprocess
    import tempfile
    name = remote["name"]
    cache = _remote_cache(name)
    out = None
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            src = f.read()
        # (the answer goes to a file, not a pipe: the connection ssh keeps open afterwards must hold nothing of ours)
        with tempfile.TemporaryFile() as got:
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", *SSH_ALIVE, *_ssh_keep(), remote["host"],
                                "python3 - --emit"], input=src, stdout=got, stderr=subprocess.DEVNULL, timeout=REMOTE_TIMEOUT)
            if r.returncode == 0:
                got.seek(0)
                out = json.loads(got.read().decode("utf-8"))
    except (OSError, ValueError, subprocess.SubprocessError):
        out = None
    if not _remote_ok(out):
        out = None
    _remote_tried[name] = [time.time(), out is not None]
    if out is not None:
        out["fetched_at"] = time.time()
        tmp = cache + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, separators=(",", ":"))
        os.replace(tmp, cache)
    return read_remote(remote)


def read_remote(remote):
    """A Mac's last good answer, from the cache. One not heard from within LIVE_WINDOW has nobody live: not in its
    villages, and not in its camps out in the wilds either."""
    name = remote["name"]
    out = load_json(_remote_cache(name), None)
    if not _remote_ok(out):
        return None
    age = time.time() - (out.get("fetched_at") or 0 if isinstance(out.get("fetched_at"), (int, float)) else 0)
    tried = _remote_tried.get(name)
    out["online"] = tried[1] if tried else age < LIVE_WINDOW
    if age > LIVE_WINDOW:
        for p in out["projects"].values():
            p["live"] = p["live_subagents"] = 0
        o = out["outskirts"]
        o["live"] = o["subagents_live"] = 0
        for row in o.get("loose") or [] if isinstance(o.get("loose"), list) else []:
            if isinstance(row, list) and len(row) >= 5:
                row[4] = 0
    return out


def remote_latest(remote):
    """What a pass shows of another Mac: its cached answer while the remotes thread is asking (see start_remotes);
    without that thread (a single pass from the command line), asked here, REMOTE_EVERY apart at most."""
    tried = _remote_tried.get(remote["name"])
    if (_remote_thread is not None and _remote_thread.is_alive()) or (tried and time.time() - tried[0] < REMOTE_EVERY):
        return read_remote(remote)
    return fetch_remote(remote)


_remote_asking = {}   # name -> the thread asking that Mac now


def _ask_remote(remote):
    try:
        fetch_remote(remote)
    except Exception as e:   # (the others are asked all the same)
        print("remote error:", e, file=sys.stderr)


def remote_loop(every=REMOTE_EVERY):
    """Each Mac is asked on a thread of its own, with its own time to answer in (REMOTE_TIMEOUT), so one that is slow
    or asleep holds up none of the others; one still being asked is not asked again until that is over."""
    while True:
        t = time.time()
        for remote in remotes_of(load_json(CONFIG, {})):
            th = _remote_asking.get(remote["name"])
            if th is not None and th.is_alive():
                continue
            th = _remote_asking[remote["name"]] = threading.Thread(target=_ask_remote, args=(remote,), daemon=True)
            th.start()
        time.sleep(max(1.0, every - (time.time() - t)))


def start_remotes():
    """Ask the other Macs on a thread of their own, every REMOTE_EVERY seconds, so a slow or sleeping Mac never
    holds up this machine's own pass."""
    global _remote_thread
    if _remote_thread is None or not _remote_thread.is_alive():
        _remote_thread = threading.Thread(target=remote_loop, daemon=True)
        _remote_thread.start()


_state = None        # the byte offsets and per-file totals, kept between passes
_state_saved = 0.0   # when they were last saved
_activity = [None, 0.0]   # what activity.json last said (but for its time), and when it was written


def save_state(state, now, force=False):
    global _state_saved
    if force or now - _state_saved >= STATE_EVERY:
        _state_saved = now
        write_if_changed(STATE, json.dumps(state, separators=(",", ":")))


def run_once():
    global _state
    if _state is None:
        _state = load_json(STATE, {})
        if not isinstance(_state, dict):
            _state = {}
    state = _state
    cfg = load_json(CONFIG, {})
    if not isinstance(cfg, dict):
        cfg = {}
    rename = cfg.get("rename") if isinstance(cfg.get("rename"), dict) else {}
    hide = set(h for h in cfg.get("hide") or [] if isinstance(h, str)) if isinstance(cfg.get("hide"), list) else set()
    fold = cfg.get("fold") if isinstance(cfg.get("fold"), dict) else {}
    now = time.time()
    projects, outskirts = scan(state)

    # other Macs: same-named projects merge into one village; the rest become their own
    remotes_seen = []
    for remote in remotes_of(cfg):
        got = remote_latest(remote)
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
            outskirts[f] += _int(got["outskirts"].get(f))
        rloose = [r for r in got["outskirts"].get("loose") or [] if isinstance(r, list) and len(r) >= 5 and all(isinstance(x, (int, float)) for x in r[:5])]
        outskirts["loose"] = sorted(outskirts.get("loose", []) + rloose, key=lambda r: (r[1], r[0]))[-300:]
        outskirts["last_active"] = max(outskirts["last_active"], parse_ts(got["outskirts"].get("last_active")) or 0)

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
        "live_window_s": LIVE_WINDOW,
        "villages": villages,
        "outskirts": None if "outskirts" in hide else outskirts,
        "remotes": remotes_seen,
        "growth": growth,
        "sources": {s: {"found": bool(found.get(s)), "used": bool(used.get(s))} for s in ("claude", "codex", "gemini", "local")},
    }
    # written only when something in it has changed (or ACTIVITY_BEAT has passed, so the page can tell it is fresh),
    # and on one line: the page fetches this file every few seconds
    body = json.dumps(out, separators=(",", ":"))
    out = {"generated_at": now, "generated_iso": datetime.now(timezone.utc).isoformat(), **out}
    if body != _activity[0] or now - _activity[1] >= ACTIVITY_BEAT or not os.path.exists(OUT):
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, separators=(",", ":"))
        os.replace(tmp, OUT)
        _activity[0], _activity[1] = body, now
    save_state(state, now)
    return out


def emit():
    """Remote mode: scan this machine and print the summary as JSON on stdout."""
    path = os.path.expanduser("~/.cache/kingdom-of-claude/state.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    state = load_json(path, {})
    if not isinstance(state, dict):
        state = {}
    projects, outskirts = scan(state)
    write_if_changed(path, json.dumps(state, separators=(",", ":")))
    json.dump({"projects": projects, "outskirts": outskirts}, sys.stdout, separators=(",", ":"))


def main():
    if "--emit" in sys.argv:
        emit()
        return
    if len(sys.argv) > 2 and sys.argv[1] == "--loop":
        period = float(sys.argv[2])
        start_remotes()
        while True:
            t = time.time()
            try:
                run_once()
            except Exception as e:   # one bad pass must not end the loop
                print("collector error:", e, file=sys.stderr)
            time.sleep(max(1.0, period - (time.time() - t)))
    else:
        t = time.time()
        out = run_once()
        print(f"{len(out['villages'])} villages, {time.time() - t:.1f}s -> {OUT}")


if __name__ == "__main__":
    main()
