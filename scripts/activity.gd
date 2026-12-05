extends Node
## Live activity feed. Runs the metadata-only collector every COLLECT_EVERY
## seconds (python3 collector/collect.py) and reloads data/activity.json when it
## changes. Emits `changed` after a reload.

signal changed

const COLLECT_EVERY := 15.0
const POLL_EVERY := 2.0

var data: Dictionary = {}
var villages: Array = []          # Array of Dictionary, as written by the collector
var outskirts: Dictionary = {}
var root_dir := ""
var json_path := ""
var _mtime := 0
var _poll := 0.0
var _collect := 0.0
var _pid := -1
var _python := ""


func _ready() -> void:
	root_dir = ProjectSettings.globalize_path("res://").trim_suffix("/")
	if OS.has_feature("template"):  # exported app: look next to the binary's project dir
		root_dir = OS.get_executable_path().get_base_dir()
	json_path = root_dir + "/data/activity.json"
	for p in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]:
		if FileAccess.file_exists(p):
			_python = p
			break
	_reload(true)
	_run_collector()


func _process(delta: float) -> void:
	_poll += delta
	_collect += delta
	if _poll >= POLL_EVERY:
		_poll = 0.0
		_reload(false)
	if _collect >= COLLECT_EVERY:
		_collect = 0.0
		_run_collector()


func _run_collector() -> void:
	if _python == "" or "--no-collector" in OS.get_cmdline_user_args():
		return
	if _pid > 0 and OS.is_process_running(_pid):
		return
	_pid = OS.create_process(_python, [root_dir + "/collector/collect.py"])


func _reload(force: bool) -> void:
	if not FileAccess.file_exists(json_path):
		return
	var m := FileAccess.get_modified_time(json_path)
	if m == _mtime and not force:
		return
	var txt := FileAccess.get_file_as_string(json_path)
	var parsed = JSON.parse_string(txt)
	if typeof(parsed) != TYPE_DICTIONARY:
		return  # half-written file: try again next poll
	_mtime = m
	data = parsed
	villages = data.get("villages", [])
	var o = data.get("outskirts")
	outskirts = o if typeof(o) == TYPE_DICTIONARY else {}
	changed.emit()


func find(key: String) -> Dictionary:
	if key == "__outskirts__":
		return outskirts_as_village()
	for v in villages:
		if v.key == key:
			return v
	return {}


func outskirts_as_village() -> Dictionary:
	if outskirts.is_empty():
		return {}
	return {
		"key": "__outskirts__", "name": "Outskirts", "sessions": int(outskirts.get("sessions", 0)),
		"tokens": float(outskirts.get("tokens", 0)), "live": int(outskirts.get("live", 0)),
		"live_subagents": int(outskirts.get("subagents_live", 0)),
		"last_active": float(outskirts.get("last_active", 0)), "subagent_runs": 0, "prompts": 0,
		"turns": 0, "worktrees": 0, "folders": int(outskirts.get("folders", 0)), "outskirts": true,
	}


static func fmt_tokens(t: float) -> String:
	if t >= 1e9:
		return "%.2fB" % (t / 1e9)
	if t >= 1e6:
		return "%.1fM" % (t / 1e6)
	if t >= 1e3:
		return "%.0fk" % (t / 1e3)
	return str(int(t))


static func fmt_ago(ts: float) -> String:
	if ts <= 0:
		return "never"
	var s := Time.get_unix_time_from_system() - ts
	if s < 90:
		return "just now"
	if s < 3600:
		return "%d min ago" % int(s / 60)
	if s < 86400 * 2:
		return "%d h ago" % int(s / 3600)
	return "%d days ago" % int(s / 86400)
