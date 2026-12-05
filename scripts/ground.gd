extends Sprite2D
class_name Ground
## Pixel-art ground drawn by shaders/ground.gdshader. Paths, fields and
## plazas are painted into three small L8 masks (one texel per CELL world px),
## so paths stay crisp at integer zoom and connect exactly where they are drawn.

const CELL := 2

var cells := Vector2i.ZERO
var world_size := Vector2.ZERO
var _paths: Array = []      # [PackedVector2Array, width_px]
var _plazas: Array = []     # [center, rx, ry]
var _fields: Array = []     # PackedVector2Array polygons
var _seed := 0.0


func setup(size: Vector2, seed_value: int) -> void:
	world_size = size
	cells = Vector2i(ceili(size.x / CELL), ceili(size.y / CELL))
	_seed = float(seed_value % 1000) * 0.137
	centered = false
	texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	z_index = -100


func add_path(points: PackedVector2Array, width: float) -> void:
	_paths.append([points, width])


func add_plaza(center: Vector2, rx: float, ry: float) -> void:
	_plazas.append([center, rx, ry])


func add_field(poly: PackedVector2Array) -> void:
	_fields.append(poly)


func commit(season: String) -> void:
	var path_img := Image.create(cells.x, cells.y, false, Image.FORMAT_L8)
	var field_img := Image.create(cells.x, cells.y, false, Image.FORMAT_L8)
	var plaza_img := Image.create(cells.x, cells.y, false, Image.FORMAT_L8)
	# edges first, then cores, so a core is never overwritten by an edge
	for pass_i in 2:
		var col := Color(0.5, 0.5, 0.5) if pass_i == 0 else Color(1, 1, 1)
		for p in _paths:
			var pts: PackedVector2Array = p[0]
			var r: float = p[1] / 2.0 / CELL + (1.0 if pass_i == 0 else 0.0)
			for i in pts.size() - 1:
				var a: Vector2 = pts[i] / CELL
				var b: Vector2 = pts[i + 1] / CELL
				var n := maxi(1, int(a.distance_to(b)))
				for k in n + 1:
					_disc(path_img, a.lerp(b, float(k) / n), r, col)
	for pz in _plazas:
		var c: Vector2 = pz[0] / CELL
		var rx: float = pz[1] / CELL
		var ry: float = pz[2] / CELL
		for dy in range(-int(ry), int(ry) + 1):
			var w := rx * sqrt(maxf(0.0, 1.0 - pow(dy / ry, 2)))
			plaza_img.fill_rect(Rect2i(int(c.x - w), int(c.y + dy), int(2 * w) + 1, 1), Color.WHITE)
	for poly in _fields:
		var cp := PackedVector2Array()
		for q in poly:
			cp.append(q / CELL)
		var bb := Rect2(cp[0], Vector2.ZERO)
		for q in cp:
			bb = bb.expand(q)
		for y in range(int(bb.position.y), int(bb.end.y) + 1):
			for x in range(int(bb.position.x), int(bb.end.x) + 1):
				if x >= 0 and y >= 0 and x < cells.x and y < cells.y \
						and Geometry2D.is_point_in_polygon(Vector2(x, y), cp):
					field_img.set_pixel(x, y, Color.WHITE)
	texture = ImageTexture.create_from_image(path_img)
	scale = Vector2(CELL, CELL)
	var mat := ShaderMaterial.new()
	mat.shader = load("res://shaders/ground.gdshader")
	mat.set_shader_parameter("path_mask", texture)
	mat.set_shader_parameter("field_mask", ImageTexture.create_from_image(field_img))
	mat.set_shader_parameter("plaza_mask", ImageTexture.create_from_image(plaza_img))
	mat.set_shader_parameter("cells", Vector2(cells))
	mat.set_shader_parameter("seed", _seed)
	material = mat
	set_season(season)


func set_season(season: String) -> void:
	var pal: Dictionary = Art.palette(season)
	var mat := material as ShaderMaterial
	for key in ["grass", "dirt", "speck", "field"]:
		var arr := PackedColorArray()
		for h in pal[key]:
			arr.append(Color(h))
		mat.set_shader_parameter(key, arr)
	mat.set_shader_parameter("winter", 1.0 if season == "winter" else 0.0)


func _disc(img: Image, c: Vector2, r: float, col: Color) -> void:
	var ri := int(ceil(r))
	for dy in range(-ri, ri + 1):
		var w := sqrt(maxf(0.0, r * r - dy * dy))
		if w <= 0.0 and dy != 0:
			continue
		var y := int(round(c.y)) + dy
		if y < 0 or y >= cells.y:
			continue
		var x0 := maxi(0, int(round(c.x - w)))
		var x1 := mini(cells.x - 1, int(round(c.x + w)))
		if x1 >= x0:
			img.fill_rect(Rect2i(x0, y, x1 - x0 + 1, 1), col)
