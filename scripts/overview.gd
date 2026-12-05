extends Node2D
## The kingdom map: one settlement per Claude Code project, sized by its
## activity, joined by roads. Live settlements get walking villagers.

const VillagerScript := preload("res://scripts/villager.gd")

var world_size := Vector2(2400, 1600)
var settlements: Array = []   # {key, name, v, center, radius, graph, villagers: Node2D}
var _sig := ""
var _season := ""
var ground: Ground
var objects: Node2D
var lights: Node2D
var snow: CPUParticles2D
var _sprites: Array = []      # [Sprite2D, id, stage]
var _forest: Array = []
var _glow_tex: Texture2D


func _ready() -> void:
	_build()
	Activity.changed.connect(_on_data)
	Clock.changed.connect(_on_sky)


func _list() -> Array:
	var out: Array = []
	for v in Activity.villages:
		out.append(v)
	var o := Activity.outskirts_as_village()
	if not o.is_empty() and int(o.sessions) > 0:
		out.append(o)
	return out


func _signature() -> String:
	var s := ""
	for v in _list():
		s += "%s:%d:%s;" % [v.key, VillagePlan.overview_count(v), v.name]
	return s


func _on_data() -> void:
	if _signature() != _sig:
		_build()
	else:
		for st in settlements:
			st.v = Activity.find(st.key)
		_sync_live()


func _on_sky() -> void:
	if Clock.season != _season:
		_apply_season()
	_apply_light()


func _build() -> void:
	for c in get_children():
		c.queue_free()
	settlements = []
	_sprites = []
	_forest = []
	_sig = _signature()
	var list := _list()
	var rng := RandomNumberGenerator.new()
	rng.seed = 20261204

	# --- settlement positions: biggest at the centre, the rest on a golden
	# spiral, then pushed apart until no two clearings touch
	var n := list.size()
	var positions: Array = []
	var radii: Array = []
	var main_i := 0
	for i in n:
		var k := VillagePlan.overview_count(list[i])
		radii.append(_cluster_radius(k) + 70.0)
		if list[i].get("outskirts", false):
			positions.append(Vector2.ZERO)
			continue
		var a := float(main_i) * 2.39996 + 0.6
		var r := 420.0 * sqrt(float(main_i))
		positions.append(Vector2(cos(a) * r * 1.2, sin(a) * r * 0.72))
		main_i += 1
	for it in 300:
		var moved := false
		for i in n:
			for j in range(i + 1, n):
				var d: Vector2 = (positions[j] - positions[i]) / Vector2(1.2, 0.72)
				var need: float = radii[i] + radii[j] + 330.0
				var l := d.length()
				if l < need:
					var push := (d.normalized() if l > 0.1 else Vector2(1, 0)) * (need - l) * 0.5
					push *= Vector2(1.2, 0.72)
					if i != 0:
						positions[i] -= push
					positions[j] += push * (2.0 if i == 0 else 1.0)
					moved = true
		if not moved:
			break
	var bb := Rect2(positions[0], Vector2.ZERO)
	for i in n:
		if not list[i].get("outskirts", false):
			bb = bb.expand(positions[i] - Vector2(radii[i], radii[i]) * Vector2(1.2, 0.72))
			bb = bb.expand(positions[i] + Vector2(radii[i], radii[i]) * Vector2(1.2, 0.72))
	for i in n:
		if list[i].get("outskirts", false):
			positions[i] = Vector2(bb.end.x + 120, bb.end.y)
			bb = bb.expand(positions[i] + Vector2(radii[i], radii[i]))
	var margin := Vector2(380, 300)
	world_size = (bb.size + margin * 2).round()
	var offset := margin - bb.position

	ground = Ground.new()
	ground.setup(world_size, 77)
	add_child(ground)
	objects = Node2D.new()
	objects.y_sort_enabled = true
	add_child(objects)
	var mod := CanvasModulate.new()
	mod.name = "Daylight"
	add_child(mod)
	var layer := CanvasLayer.new()
	layer.follow_viewport_enabled = true
	layer.layer = 1
	add_child(layer)
	lights = Node2D.new()
	layer.add_child(lights)

	var clear_rects: Array = []
	for i in n:
		var v: Dictionary = list[i]
		var c: Vector2 = (positions[i] + offset).round()
		var st := {"key": v.key, "name": v.name, "v": v, "center": c, "radius": 60.0, "top": c.y - 60.0, "graph": PathGraph.new()}
		settlements.append(st)
		_build_settlement(st, rng, clear_rects)

	# --- roads: minimum spanning tree over settlement centres (all connected)
	var in_tree := [0]
	var roads: Array = []
	while in_tree.size() < n:
		var best := [INF, -1, -1]
		for a in in_tree:
			for b in n:
				if b in in_tree:
					continue
				var d: float = settlements[a].center.distance_to(settlements[b].center)
				if d < best[0]:
					best = [d, a, b]
		in_tree.append(best[2])
		roads.append([best[1], best[2]])
	var road_pts: Array = []
	for r in roads:
		var a: Vector2 = settlements[r[0]].center
		var b: Vector2 = settlements[r[1]].center
		var mid := (a + b) / 2 + (b - a).orthogonal().normalized() * a.distance_to(b) * rng.randf_range(-0.15, 0.15)
		var pts := PackedVector2Array()
		var steps := maxi(4, int(a.distance_to(b) / 16))
		for k in steps + 1:
			var t := float(k) / steps
			pts.append(a.lerp(mid, t).lerp(mid.lerp(b, t), t).round())
		ground.add_path(pts, 18.0)
		for q in pts:
			road_pts.append(q)

	# --- forest
	var step := 96.0
	var y := -40.0
	var row := 0
	while y < world_size.y + 60:
		var x := -60.0 + (step * 0.5 if row % 2 else 0.0)
		while x < world_size.x + 60:
			var p := Vector2(x + rng.randf_range(-28, 28), y + rng.randf_range(-22, 22))
			var r := Rect2(p - Vector2(60, 70), Vector2(120, 110))
			var clash := false
			for st in settlements:
				var e: Vector2 = (p - st.center) / Vector2(1.2, 0.72)
				if e.length() < st.radius + 30:
					clash = true
					break
			if not clash:
				for q in road_pts:
					if r.grow(-30).has_point(q):
						clash = true
						break
			if not clash:
				var fn := rng.randi() % Art.forest_count()
				var spr := Sprite2D.new()
				spr.texture = Art.forest(fn, "summer")
				spr.centered = false
				spr.offset = Vector2(-75, -110)
				spr.position = p.round()
				spr.flip_h = rng.randf() < 0.5
				objects.add_child(spr)
				_forest.append([spr, fn])
			x += step
		y += step * 0.62
		row += 1

	snow = CPUParticles2D.new()
	snow.amount = 500
	snow.lifetime = 12.0
	snow.preprocess = 12.0
	snow.emission_shape = CPUParticles2D.EMISSION_SHAPE_RECTANGLE
	snow.emission_rect_extents = Vector2(world_size.x / 2, 10)
	snow.position = Vector2(world_size.x / 2, -20)
	snow.direction = Vector2(0.15, 1)
	snow.spread = 8
	snow.gravity = Vector2.ZERO
	snow.initial_velocity_min = world_size.y / 12.0
	snow.initial_velocity_max = world_size.y / 9.0
	snow.scale_amount_min = 2.0
	snow.scale_amount_max = 4.0
	snow.color = Color(1, 1, 1, 0.85)
	snow.z_index = 50
	add_child(snow)

	ground.commit(Clock.season)
	_season = ""
	_apply_season()
	_apply_light()
	_sync_live()


func _build_settlement(st: Dictionary, rng: RandomNumberGenerator, clear_rects: Array) -> void:
	var v: Dictionary = st.v
	var plan := VillagePlan.buildings(v)
	var k := mini(VillagePlan.overview_count(v), plan.size())
	var c: Vector2 = st.center
	var g: PathGraph = st.graph
	var rc := _cluster_radius(k)
	st.radius = rc + 40.0
	var hub := g.add(c)
	if k >= 4:
		ground.add_plaza(c, 34 + 4 * k, (34 + 4 * k) * 0.56)
	else:
		ground.add_path(PackedVector2Array([c - Vector2(18, 0), c + Vector2(18, 0)]), 22)
	var placed: Array = [Rect2(c - Vector2(30, 18), Vector2(60, 36))]
	var lrng := RandomNumberGenerator.new()
	lrng.seed = hash(st.key)
	for i in k:
		var b: Dictionary = plan[i]
		var tex: Texture2D
		var anchor: Vector2
		if b.id == "church":
			tex = Art.church(b.stage, "summer")
			anchor = Vector2(Art.meta.church[str(b.stage)].anchor[0], Art.meta.church[str(b.stage)].anchor[1])
		else:
			tex = Art.building(b.id, "summer")
			anchor = Vector2(Art.meta.buildings[b.id].anchor[0], Art.meta.buildings[b.id].anchor[1])
		var sz := tex.get_size()
		var pos := c
		var ok := false
		for attempt in 300:
			var a := lrng.randf() * TAU
			var rad := lrng.randf_range(40, rc + attempt * 0.8)
			pos = (c + Vector2(cos(a) * rad * 1.2, sin(a) * rad * 0.7) + Vector2(0, sz.y * 0.25)).round()
			var foot := Rect2(pos.x - sz.x * 0.48, pos.y - sz.y * 0.8, sz.x * 0.96, sz.y * 0.8 + 12)
			var clash := false
			for r in placed:
				if foot.grow(6).intersects(r):
					clash = true
					break
			if not clash:
				placed.append(foot)
				ok = true
				break
		if not ok:
			continue
		var spr := Sprite2D.new()
		spr.texture = tex
		spr.centered = false
		spr.offset = -anchor
		spr.position = pos
		objects.add_child(spr)
		_sprites.append([spr, b.id, b.get("stage", 0)])
		st.top = minf(st.top, pos.y - anchor.y)
		var door := pos + Vector2(0, 10)
		var d := g.add(door)
		var mid := g.add(((door + c) / 2 + Vector2(0, 8)).round(), d)
		g.link(mid, hub)
		g.doors.append(d)
		ground.add_path(PackedVector2Array([door, door + Vector2(0, 10), g.pts[mid], c]), 12)
		st.radius = maxf(st.radius, (Vector2(pos - c) / Vector2(1.2, 0.72)).length() + sz.x * 0.5)
		_glow(pos + Vector2(0, -sz.y * 0.3), 0.5, Color(1.0, 0.75, 0.42))
	g.yard_node = hub
	g.site_node = g.doors[0] if g.doors.size() > 0 else hub
	var vil := Node2D.new()
	vil.y_sort_enabled = true
	objects.add_child(vil)
	st.villagers = vil


func _cluster_radius(k: int) -> float:
	return 50.0 + 42.0 * sqrt(float(k))


func _glow(p: Vector2, s: float, col: Color) -> void:
	if _glow_tex == null:
		var g := GradientTexture2D.new()
		g.width = 64
		g.height = 64
		g.fill = GradientTexture2D.FILL_RADIAL
		g.fill_from = Vector2(0.5, 0.5)
		g.fill_to = Vector2(0.5, 0.0)
		var gr := Gradient.new()
		gr.set_color(0, Color(1, 1, 1, 0.9))
		gr.set_color(1, Color(1, 1, 1, 0.0))
		gr.add_point(0.25, Color(1, 1, 1, 0.45))
		g.gradient = gr
		_glow_tex = g
	var spr := Sprite2D.new()
	spr.texture = _glow_tex
	spr.position = p
	spr.scale = Vector2(s, s * 0.8)
	spr.modulate = col
	var mat := CanvasItemMaterial.new()
	mat.blend_mode = CanvasItemMaterial.BLEND_MODE_ADD
	spr.material = mat
	lights.add_child(spr)


func _sync_live() -> void:
	for st in settlements:
		var want := mini(int(st.v.get("live", 0)) * 2 + int(st.v.get("live_subagents", 0)), 12)
		var vil: Node2D = st.villagers
		var have := vil.get_child_count()
		for i in range(have - 1, want - 1, -1):
			vil.get_child(i).queue_free()
		for i in range(have, want):
			var w = VillagerScript.new()
			w.setup(st.graph, i % 3 == 2, hash(st.key) + i)
			vil.add_child(w)


func _apply_season() -> void:
	_season = Clock.season
	for e in _sprites:
		e[0].texture = Art.church(e[2], _season) if e[1] == "church" else Art.building(e[1], _season)
	for e in _forest:
		e[0].texture = Art.forest(e[1], _season)
	ground.set_season(_season)
	snow.emitting = _season == "winter"
	snow.visible = _season == "winter"


func _apply_light() -> void:
	var mod := get_node_or_null("Daylight") as CanvasModulate
	if mod:
		mod.color = Clock.ambient()
	var k := 1.0 - Clock.daylight()
	lights.modulate = Color(1, 1, 1, clampf(k * 1.3, 0.0, 1.0))
	lights.visible = k > 0.05


func hit(world_pos: Vector2) -> String:
	var best := ""
	var bd := INF
	for st in settlements:
		var d: float = ((world_pos - st.center) / Vector2(1.2, 0.72)).length()
		if d < st.radius + 20 and d < bd:
			bd = d
			best = st.key
	return best
