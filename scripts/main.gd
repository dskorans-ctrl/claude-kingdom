extends Node2D
## Kingdom Village: the kingdom map (one settlement per Claude Code project)
## and each project's own village. Esc or the Back button returns to the map.

const OverviewScript := preload("res://scripts/overview.gd")
const VillageScript := preload("res://scripts/village.gd")
const PARCH := Color("2a2118e0")
const GOLD := Color("d9b56a")
const INK := Color("f3e6c8")
const LIVE := Color("8fe07a")

var cam: Camera2D
var world: Node2D
var mode := "overview"
var village_key := ""
var ui: CanvasLayer
var title: Label
var subtitle: Label
var clock: Label
var info: Label
var info_panel: PanelContainer
var back_btn: Button
var hint: Label
var labels_root: Control
var _labels := {}          # key -> PanelContainer
var _theme: Theme
var _cam_memory := {}      # key -> [pos, zoom]


func _ready() -> void:
	get_window().title = "Kingdom Village"
	cam = Camera2D.new()
	cam.set_script(load("res://scripts/cam.gd"))
	add_child(cam)
	cam.clicked.connect(_on_click)
	_build_ui()
	Activity.changed.connect(_refresh_ui)
	Clock.changed.connect(_refresh_ui)
	for a in OS.get_cmdline_user_args():
		if a.begins_with("--village="):
			call_deferred("enter_village", a.get_slice("=", 1))
			return
	show_overview()


func _unhandled_key_input(e: InputEvent) -> void:
	if e is InputEventKey and e.pressed and e.keycode == KEY_ESCAPE and mode == "village":
		show_overview()


func show_overview() -> void:
	if mode == "village" and village_key != "":
		_cam_memory[village_key] = [cam.position, cam.target_zoom]
	mode = "overview"
	village_key = ""
	if world:
		world.queue_free()
	world = Node2D.new()
	world.set_script(OverviewScript)
	add_child(world)
	move_child(world, 0)
	var mem: Array = _cam_memory.get("__overview__", [])
	cam.frame(Rect2(Vector2.ZERO, world.world_size).grow(-90), 0.5)
	if mem.size() == 2:
		cam.position = mem[0]
		cam.target_zoom = mem[1]
		cam.zoom = Vector2.ONE * mem[1]
	_refresh_ui()


func enter_village(key: String) -> void:
	if Activity.find(key).is_empty():
		return
	if mode == "overview":
		_cam_memory["__overview__"] = [cam.position, cam.target_zoom]
	mode = "village"
	village_key = key
	if world:
		world.queue_free()
	world = Node2D.new()
	world.set_script(VillageScript)
	add_child(world)
	move_child(world, 0)
	world.open(key)
	var small: bool = world.stats().buildings <= 4
	cam.frame(Rect2(Vector2.ZERO, world.world_size).grow(-90), 2.0 if small else 1.0)
	cam.position = world.center + Vector2(0, -30)
	var mem: Array = _cam_memory.get(key, [])
	if mem.size() == 2:
		cam.position = mem[0]
		cam.target_zoom = mem[1]
		cam.zoom = Vector2.ONE * mem[1]
	_refresh_ui()


func _main_settlement_center() -> Vector2:
	if world and world.settlements.size() > 0:
		return world.settlements[0].center + Vector2(0, -20)
	return Vector2(800, 500)


func _on_click(p: Vector2) -> void:
	if mode != "overview":
		return
	var k: String = world.hit(p)
	if k != "":
		enter_village(k)


# ---------------------------------------------------------------- UI

func _build_ui() -> void:
	_theme = Theme.new()
	var f := SystemFont.new()
	f.font_names = PackedStringArray(["Palatino", "Georgia", "Times New Roman"])
	_theme.default_font = f
	_theme.default_font_size = 16
	var sb := StyleBoxFlat.new()
	sb.bg_color = PARCH
	sb.border_color = Color("8a6a3a")
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(3)
	sb.content_margin_left = 14
	sb.content_margin_right = 14
	sb.content_margin_top = 8
	sb.content_margin_bottom = 8
	_theme.set_stylebox("panel", "PanelContainer", sb)
	_theme.set_color("font_color", "Label", INK)
	_theme.set_color("font_outline_color", "Label", Color(0, 0, 0, 0.8))
	_theme.set_constant("outline_size", "Label", 0)
	var bsb := sb.duplicate()
	bsb.bg_color = Color("3b2d1ce8")
	_theme.set_stylebox("normal", "Button", bsb)
	var bh := sb.duplicate()
	bh.bg_color = Color("5a4426f0")
	_theme.set_stylebox("hover", "Button", bh)
	_theme.set_stylebox("pressed", "Button", bh)
	_theme.set_color("font_color", "Button", INK)
	_theme.set_color("font_hover_color", "Button", GOLD)

	ui = CanvasLayer.new()
	ui.layer = 10
	add_child(ui)
	var root := Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.theme = _theme
	ui.add_child(root)

	labels_root = Control.new()
	labels_root.set_anchors_preset(Control.PRESET_FULL_RECT)
	labels_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.add_child(labels_root)

	var tp := PanelContainer.new()
	tp.position = Vector2(16, 14)
	root.add_child(tp)
	var tv := VBoxContainer.new()
	tv.add_theme_constant_override("separation", 0)
	tp.add_child(tv)
	title = Label.new()
	title.add_theme_font_size_override("font_size", 26)
	title.add_theme_color_override("font_color", GOLD)
	tv.add_child(title)
	subtitle = Label.new()
	subtitle.add_theme_font_size_override("font_size", 14)
	tv.add_child(subtitle)
	clock = Label.new()
	clock.add_theme_font_size_override("font_size", 14)
	clock.add_theme_color_override("font_color", Color("c9b48a"))
	tv.add_child(clock)

	info_panel = PanelContainer.new()
	info_panel.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	info_panel.position = Vector2(-16, 14)
	info_panel.grow_horizontal = Control.GROW_DIRECTION_BEGIN
	root.add_child(info_panel)
	info = Label.new()
	info.add_theme_font_size_override("font_size", 15)
	info_panel.add_child(info)

	back_btn = Button.new()
	back_btn.text = "◀  Kingdom map"
	back_btn.add_theme_font_size_override("font_size", 16)
	back_btn.set_anchors_preset(Control.PRESET_BOTTOM_LEFT)
	back_btn.position = Vector2(16, -56)
	back_btn.pressed.connect(show_overview)
	root.add_child(back_btn)

	hint = Label.new()
	hint.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
	hint.grow_horizontal = Control.GROW_DIRECTION_BEGIN
	hint.grow_vertical = Control.GROW_DIRECTION_BEGIN
	hint.position = Vector2(-16, -12)
	hint.add_theme_font_size_override("font_size", 13)
	hint.add_theme_color_override("font_color", Color(1, 1, 1, 0.85))
	hint.add_theme_color_override("font_outline_color", Color(0, 0, 0, 0.9))
	hint.add_theme_constant_override("outline_size", 4)
	root.add_child(hint)


func _refresh_ui() -> void:
	if title == null:
		return
	clock.text = Clock.clock_text() + "   ·   updated " + Activity.fmt_ago(float(Activity.data.get("generated_at", 0)))
	var live_total := 0
	for v in Activity.villages:
		live_total += int(v.live)
	if mode == "overview":
		title.text = "The Kingdom of Claude"
		subtitle.text = "%d villages  ·  %d live session%s" % [Activity.villages.size(), live_total, "" if live_total == 1 else "s"]
		subtitle.add_theme_color_override("font_color", LIVE if live_total > 0 else INK)
		info_panel.visible = false
		back_btn.visible = false
		hint.text = "Click a village to enter  ·  drag to pan  ·  scroll to zoom  ·  F5 season  ·  F6 time of day"
		_sync_labels()
	else:
		for k in _labels:
			_labels[k].queue_free()
		_labels = {}
		var v := Activity.find(village_key)
		title.text = String(v.get("name", "?"))
		var live := int(v.get("live", 0))
		subtitle.text = ("● %d live session%s" % [live, "" if live == 1 else "s"]) if live > 0 else "Quiet  ·  last active " + Activity.fmt_ago(float(v.get("last_active", 0)))
		subtitle.add_theme_color_override("font_color", LIVE if live > 0 else INK)
		info_panel.visible = true
		back_btn.visible = true
		var lines := PackedStringArray()
		lines.append("Sessions          %d" % int(v.get("sessions", 0)))
		lines.append("Tokens            %s" % Activity.fmt_tokens(float(v.get("tokens", 0))))
		if not v.get("outskirts", false):
			lines.append("Assistant turns   %d" % int(v.get("turns", 0)))
			lines.append("Subagent runs     %d" % int(v.get("subagent_runs", 0)))
			if int(v.get("worktrees", 0)) > 0:
				lines.append("Worktrees         %d" % int(v.worktrees))
		else:
			lines.append("Scratch folders   %d" % int(v.get("folders", 0)))
		lines.append("Live subagents    %d" % int(v.get("live_subagents", 0)))
		lines.append("Last active       %s" % Activity.fmt_ago(float(v.get("last_active", 0))))
		if world and world.has_method("stats"):
			lines.append("Buildings         %d" % int(world.stats().buildings))
		info.text = "\n".join(lines)
		hint.text = "Esc for the kingdom map  ·  drag to pan  ·  scroll to zoom  ·  F5 season  ·  F6 time of day"


func _sync_labels() -> void:
	if world == null or not ("settlements" in world):
		return
	var keep := {}
	for st in world.settlements:
		keep[st.key] = true
		var p: PanelContainer = _labels.get(st.key)
		if p == null:
			p = PanelContainer.new()
			p.mouse_filter = Control.MOUSE_FILTER_IGNORE
			var vb := VBoxContainer.new()
			vb.add_theme_constant_override("separation", -2)
			p.add_child(vb)
			var n := Label.new()
			n.name = "N"
			n.add_theme_font_size_override("font_size", 16)
			n.add_theme_color_override("font_color", GOLD)
			n.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
			vb.add_child(n)
			var s := Label.new()
			s.name = "S"
			s.add_theme_font_size_override("font_size", 12)
			s.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
			vb.add_child(s)
			labels_root.add_child(p)
			_labels[st.key] = p
		var v: Dictionary = st.v
		var live := int(v.get("live", 0))
		p.get_child(0).get_node("N").text = String(st.name)
		var s: Label = p.get_child(0).get_node("S")
		if live > 0:
			s.text = "● %d live  ·  %s tokens" % [live, Activity.fmt_tokens(float(v.tokens))]
			s.add_theme_color_override("font_color", LIVE)
		else:
			s.text = "%d sessions  ·  %s" % [int(v.sessions), Activity.fmt_ago(float(v.last_active))]
			s.add_theme_color_override("font_color", INK)
	for k in _labels.keys():
		if not keep.has(k):
			_labels[k].queue_free()
			_labels.erase(k)


## Optional view control for captures: data/view.json with any of
## {"season": "summer", "hour": 21.5, "village": "<key>" or "", "zoom": 2}.
var _view_t := 0.0
var _view_mtime := 0


func _check_view_file() -> void:
	var path := Activity.root_dir + "/data/view.json"
	if not FileAccess.file_exists(path):
		return
	var m := FileAccess.get_modified_time(path)
	if m == _view_mtime:
		return
	_view_mtime = m
	var d = JSON.parse_string(FileAccess.get_file_as_string(path))
	if typeof(d) != TYPE_DICTIONARY:
		return
	if d.has("season") or d.has("hour"):
		Clock.set_override(String(d.get("season", "")), float(d.get("hour", -1.0)))
	if d.has("village"):
		if String(d.village) == "":
			show_overview()
		else:
			enter_village(String(d.village))
	if d.has("zoom"):
		cam.target_zoom = float(d.zoom)
		cam.zoom = Vector2.ONE * cam.target_zoom
		cam._clamp()
	if d.has("center") and d.center is Array:
		cam.position = Vector2(d.center[0], d.center[1])
		cam._clamp()


func _process(d: float) -> void:
	_view_t += d
	if _view_t > 1.0:
		_view_t = 0.0
		_check_view_file()
	if mode != "overview" or world == null or not ("settlements" in world):
		return
	var vp := get_viewport_rect().size
	var z := cam.zoom.x
	for st in world.settlements:
		var p: PanelContainer = _labels.get(st.key)
		if p == null:
			continue
		var world_p: Vector2 = Vector2(st.center.x, st.top - 6)
		var sp := (world_p - cam.position) * z + vp / 2
		p.reset_size()
		p.position = (sp - Vector2(p.size.x / 2, p.size.y)).round()
		p.modulate.a = 1.0 if z >= 0.5 else 0.0
