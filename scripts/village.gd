extends Node2D
## One project's own village, grown from its activity. Layout is seeded by the
## project key, so the same data always gives the same village.

signal built

const VillagerScript := preload("res://scripts/villager.gd")

var key := ""
var v: Dictionary = {}
var world_size := Vector2(1600, 1100)
var center := Vector2.ZERO
var graph := PathGraph.new()
var _sig := ""
var _season := ""

var ground: Ground
var objects: Node2D
var lights_layer: CanvasLayer
var lights: Node2D
var villagers: Node2D
var snow: CPUParticles2D
var _building_sprites: Array = []   # [Sprite2D, id, stage]
var _forest_sprites: Array = []     # [Sprite2D, n]


func open(project_key: String) -> void:
	key = project_key
	v = Activity.find(key)
	_build()
	Activity.changed.connect(_on_data)
	Clock.changed.connect(_on_sky)


func _signature(d: Dictionary) -> String:
	var s := ""
	for b in VillagePlan.buildings(d):
		s += "%s%s," % [b.id, b.get("stage", "")]
	return s


func _on_data() -> void:
	var nv := Activity.find(key)
	if nv.is_empty():
		return
	v = nv
	if _signature(v) != _sig:
		_build()
	else:
		_sync_villagers()


func _on_sky() -> void:
	if Clock.season != _season:
		_apply_season()
	_apply_light()


func _clear() -> void:
	for c in get_children():
		c.queue_free()
	graph = PathGraph.new()
	_building_sprites = []
	_forest_sprites = []


func _build() -> void:
	_clear()
	_sig = _signature(v)
	var rng := RandomNumberGenerator.new()
	rng.seed = hash(key)
	var plan := VillagePlan.buildings(v)
	var n := plan.size()
	var rbase := 170.0 + 62.0 * sqrt(float(n))
	world_size = Vector2(roundf(rbase * 2.5 + 1000), roundf(rbase * 1.7 + 820))
	center = (world_size / 2).round()

	ground = Ground.new()
	ground.name = "Ground"
	ground.setup(world_size, hash(key))
	add_child(ground)
	objects = Node2D.new()
	objects.name = "Objects"
	objects.y_sort_enabled = true
	add_child(objects)
	villagers = Node2D.new()
	villagers.name = "Villagers"
	villagers.y_sort_enabled = true
	objects.add_child(villagers)
	var mod := CanvasModulate.new()
	mod.name = "Daylight"
	add_child(mod)
	lights_layer = CanvasLayer.new()
	lights_layer.follow_viewport_enabled = true
	lights_layer.layer = 1
	add_child(lights_layer)
	lights = Node2D.new()
	lights_layer.add_child(lights)

	# --- plaza and the road out to the kingdom
	var outskirts: bool = v.get("outskirts", false)
	var prx := 52.0 + 5.0 * minf(n, 12)
	var pry := prx * 0.56
	if not outskirts and n >= 3:
		ground.add_plaza(center, prx, pry)
	else:
		prx *= 0.6
		pry *= 0.6
		ground.add_path(PackedVector2Array([center - Vector2(prx * 0.5, 0), center + Vector2(prx * 0.5, 0)]), pry * 1.6)
	var hub := graph.add(center)
	var ring: Array = []
	for k in 8:
		var a := TAU * k / 8.0
		var idx := graph.add(center + Vector2(cos(a) * prx * 0.8, sin(a) * pry * 0.8), hub)
		ring.append(idx)
	for k in 8:
		graph.link(ring[k], ring[(k + 1) % 8])
	graph.yard_node = ring[2]
	var road_end := Vector2(center.x + rng.randf_range(-200, 200), world_size.y + 40)
	var road := _curve(graph.pts[ring[2]], road_end, rng, 0.25)
	_path_into_graph(road, ring[2], 22.0)

	# --- buildings (landmarks first, nearest the plaza)
	var placed: Array = []   # Rect2 footprints
	var plaza_rect := Rect2(center - Vector2(prx, pry) - Vector2(10, 10), Vector2(prx, pry) * 2 + Vector2(20, 20))
	var road_rects := _rects_along(road, 26.0)
	var house_i := 0
	var site_idx := -1
	for b in plan:
		var tex: Texture2D
		var anchor: Vector2
		if b.id == "church":
			tex = Art.church(b.stage, "summer")
			var m: Dictionary = Art.meta.church[str(b.stage)]
			anchor = Vector2(m.anchor[0], m.anchor[1])
		else:
			tex = Art.building(b.id, "summer")
			var m: Dictionary = Art.meta.buildings[b.id]
			anchor = Vector2(m.anchor[0], m.anchor[1])
		var sz := tex.get_size()
		var pos := Vector2.ZERO
		var foot := Rect2()
		var ok := false
		var big: bool = b.kind in ["church", "town_hall", "tavern"]
		for attempt in 600:
			var a := rng.randf() * TAU
			var rmin := prx + 30.0 + (0.0 if big else 40.0)
			var rmax := rmin + (90.0 if big else rbase) + attempt * 0.8
			var rad := rng.randf_range(rmin, rmax)
			pos = (center + Vector2(cos(a) * rad * 1.15, sin(a) * rad * 0.66) + Vector2(0, anchor.y * 0.35)).round()
			foot = Rect2(pos.x - sz.x * 0.46, pos.y - sz.y * 0.62, sz.x * 0.92, sz.y * 0.62 + 18)
			if foot.position.x < 140 or foot.end.x > world_size.x - 140 or foot.position.y < 140 or foot.end.y > world_size.y - 160:
				continue
			if foot.intersects(plaza_rect):
				continue
			var clash := false
			for r in placed + road_rects:
				if foot.grow(10).intersects(r):
					clash = true
					break
			if not clash:
				ok = true
				break
		if not ok:
			continue
		placed.append(foot)
		var spr := Sprite2D.new()
		spr.texture = tex
		spr.centered = false
		spr.offset = -anchor
		spr.position = pos
		objects.add_child(spr)
		_building_sprites.append([spr, b.id, b.get("stage", 0)])
		# path from the door to the network
		var door := pos + Vector2(0, 10)
		var stub := door + Vector2(0, 16)
		var target := graph.nearest(stub)
		var pts := PackedVector2Array([door, stub])
		pts.append_array(_curve(stub, graph.pts[target], rng, 0.18).slice(1))
		var d0 := graph.add(door)
		var last := _path_into_graph(pts.slice(1), d0, 16.0 if not big else 20.0, target)
		ground.add_path(PackedVector2Array([door, stub]), 14.0)
		graph.doors.append(d0)
		if b.id == "church" or (site_idx < 0 and big):
			site_idx = d0
		_add_window_glows(pos, anchor, sz, b, house_i)
		house_i += 1
	graph.site_node = site_idx if site_idx >= 0 else (graph.doors[0] if graph.doors.size() > 0 else 0)

	# --- fields at the edge of the clearing
	var fields := 0
	for attempt in 200:
		if fields >= clampi(n / 4, 1, 5):
			break
		var a := rng.randf() * TAU
		var rad := rbase + rng.randf_range(80, 190)
		var c := center + Vector2(cos(a) * rad * 1.2, sin(a) * rad * 0.7)
		var fw := rng.randf_range(90, 160)
		var fh := fw * 0.5
		var poly := PackedVector2Array([c + Vector2(-fw, 0), c + Vector2(0, -fh), c + Vector2(fw, 0), c + Vector2(0, fh)])
		var fr := Rect2(c - Vector2(fw, fh), Vector2(fw, fh) * 2)
		if fr.position.x < 60 or fr.end.x > world_size.x - 60 or fr.position.y < 60 or fr.end.y > world_size.y - 60:
			continue
		var clash := false
		for r in placed + road_rects + [plaza_rect]:
			if fr.grow(16).intersects(r):
				clash = true
				break
		if clash:
			continue
		ground.add_field(poly)
		placed.append(fr)
		fields += 1

	# --- forest everywhere outside the clearing
	var keep_clear: Array = placed.duplicate()
	keep_clear.append(plaza_rect)
	var path_pts: Array = []
	for i in graph.pts.size():
		path_pts.append(graph.pts[i])
	var step := 92.0
	var y := -40.0
	var row := 0
	while y < world_size.y + 60:
		var x := -60.0 + (step * 0.5 if row % 2 else 0.0)
		while x < world_size.x + 60:
			var p := Vector2(x + rng.randf_range(-26, 26), y + rng.randf_range(-20, 20))
			var e := (p - center) / Vector2(1.18, 0.7)
			var inside := e.length() < rbase + 110 + rng.randf_range(-30, 30)
			var r := Rect2(p - Vector2(64, 64), Vector2(128, 120))
			var clash := inside
			if not clash:
				for q in keep_clear:
					if r.grow(-8).intersects(q):
						clash = true
						break
			if not clash:
				for q in path_pts:
					if r.grow(-28).has_point(q):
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
				_forest_sprites.append([spr, fn])
			x += step
		y += step * 0.62
		row += 1

	# lanterns around the plaza
	for k in 8:
		if k % 2 == 0 and n >= 3 and not outskirts:
			_glow(graph.pts[ring[k]] + Vector2(0, -4), 0.8, Color(1.0, 0.72, 0.38))

	snow = CPUParticles2D.new()
	snow.amount = 260
	snow.lifetime = 9.0
	snow.preprocess = 9.0
	snow.emission_shape = CPUParticles2D.EMISSION_SHAPE_RECTANGLE
	snow.emission_rect_extents = Vector2(world_size.x / 2, 10)
	snow.position = Vector2(world_size.x / 2, -20)
	snow.direction = Vector2(0.15, 1)
	snow.spread = 8
	snow.gravity = Vector2(0, 0)
	snow.initial_velocity_min = world_size.y / 9.0
	snow.initial_velocity_max = world_size.y / 7.0
	snow.scale_amount_min = 2.0
	snow.scale_amount_max = 3.0
	snow.color = Color(1, 1, 1, 0.85)
	snow.z_index = 50
	add_child(snow)

	ground.commit(Clock.season)
	_season = ""
	_apply_season()
	_apply_light()
	_sync_villagers()
	built.emit()


## A gently bent polyline from a to b, sampled every ~14 px.
func _curve(a: Vector2, b: Vector2, rng: RandomNumberGenerator, bend: float) -> PackedVector2Array:
	var mid := (a + b) / 2
	var perp := (b - a).orthogonal().normalized()
	var ctrl := mid + perp * a.distance_to(b) * rng.randf_range(-bend, bend)
	var n := maxi(2, int(a.distance_to(b) / 14.0))
	var out := PackedVector2Array()
	for i in n + 1:
		var t := float(i) / n
		out.append(a.lerp(ctrl, t).lerp(ctrl.lerp(b, t), t).round())
	return out


## Adds a polyline to the graph (first point linked to `from`, last to `to`)
## and paints it. Returns the last node.
func _path_into_graph(pts: PackedVector2Array, from: int, width: float, to: int = -1) -> int:
	var prev := from
	var draw := PackedVector2Array([graph.pts[from]])
	for i in pts.size():
		if to >= 0 and i == pts.size() - 1:
			break
		prev = graph.add(pts[i], prev)
		draw.append(pts[i])
	if to >= 0:
		graph.link(prev, to)
		draw.append(graph.pts[to])
	ground.add_path(draw, width)
	return prev


func _rects_along(pts: PackedVector2Array, r: float) -> Array:
	var out: Array = []
	for i in range(0, pts.size(), 2):
		out.append(Rect2(pts[i] - Vector2(r, r), Vector2(r, r) * 2))
	return out


func _add_window_glows(pos: Vector2, anchor: Vector2, sz: Vector2, b: Dictionary, i: int) -> void:
	if b.id == "church" and int(b.get("stage", 0)) < 4:
		return
	var top := pos - anchor
	var spots := 1 if sz.x < 70 else (2 if sz.x < 120 else 3)
	for k in spots:
		var fx := 0.3 + 0.4 * (float(k) / maxf(1, spots - 1)) if spots > 1 else 0.5
		var p := top + Vector2(sz.x * fx, sz.y * 0.68)
		_glow(p, 0.55 + 0.1 * (i % 3), Color(1.0, 0.75, 0.42))


var _glow_tex: Texture2D


func _glow(p: Vector2, s: float, c: Color) -> void:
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
	spr.modulate = c
	var mat := CanvasItemMaterial.new()
	mat.blend_mode = CanvasItemMaterial.BLEND_MODE_ADD
	spr.material = mat
	lights.add_child(spr)


func _apply_season() -> void:
	_season = Clock.season
	for e in _building_sprites:
		var spr: Sprite2D = e[0]
		spr.texture = Art.church(e[2], _season) if e[1] == "church" else Art.building(e[1], _season)
	for e in _forest_sprites:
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


func _sync_villagers() -> void:
	var want_walkers := int(v.get("live", 0))
	var want_carriers := int(v.get("live_subagents", 0))
	var walkers: Array = []
	var carriers: Array = []
	for c in villagers.get_children():
		if c.is_queued_for_deletion():
			continue
		(carriers if c.carrier else walkers).append(c)
	_fit(walkers, mini(want_walkers, 24), false)
	_fit(carriers, mini(want_carriers, 24), true)


func _fit(have: Array, want: int, carrier: bool) -> void:
	while have.size() > want:
		have.pop_back().queue_free()
	var rng := RandomNumberGenerator.new()
	rng.seed = hash(key) + have.size() * 31 + (7 if carrier else 0)
	while have.size() < want:
		var vil = VillagerScript.new()
		vil.setup(graph, carrier, rng.randi())
		villagers.add_child(vil)
		have.append(vil)


func stats() -> Dictionary:
	return {"buildings": _building_sprites.size(), "forest": _forest_sprites.size(),
		"villagers": villagers.get_child_count(), "components": graph.components(), "world": world_size}
