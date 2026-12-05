extends Camera2D
## Drag to pan, wheel to zoom towards the cursor. Zoom glides smoothly and
## settles on integer steps (plus 0.5 for the wide view) so pixels stay crisp.

signal clicked(world_pos: Vector2)

const STEPS := [0.5, 1.0, 2.0, 3.0, 4.0]

var bounds := Rect2(0, 0, 1600, 1000)
var target_zoom := 1.0
var _drag := false
var _drag_from := Vector2.ZERO
var _moved := 0.0
var _zoom_anchor := Vector2.ZERO
var _anchor_world := Vector2.ZERO


func _ready() -> void:
	make_current()
	zoom = Vector2.ONE * target_zoom


func frame(rect: Rect2, z: float) -> void:
	bounds = rect
	target_zoom = z
	zoom = Vector2.ONE * z
	position = rect.get_center()
	_clamp()


func _unhandled_input(e: InputEvent) -> void:
	if e is InputEventMouseButton:
		if e.button_index == MOUSE_BUTTON_WHEEL_UP and e.pressed:
			_step_zoom(1, e.position)
		elif e.button_index == MOUSE_BUTTON_WHEEL_DOWN and e.pressed:
			_step_zoom(-1, e.position)
		elif e.button_index == MOUSE_BUTTON_LEFT or e.button_index == MOUSE_BUTTON_RIGHT:
			if e.pressed:
				_drag = true
				_drag_from = e.position
				_moved = 0.0
			else:
				if _drag and _moved < 6.0 and e.button_index == MOUSE_BUTTON_LEFT:
					clicked.emit(get_global_mouse_position())
				_drag = false
	elif e is InputEventMouseMotion and _drag:
		_moved += e.relative.length()
		position -= e.relative / zoom.x
		_clamp()
	elif e is InputEventMagnifyGesture:
		_step_zoom(1 if e.factor > 1.0 else -1, e.position)
	elif e is InputEventPanGesture:
		position += e.delta * 12.0 / zoom.x
		_clamp()


func _step_zoom(dir: int, screen_pos: Vector2) -> void:
	var i := STEPS.find(target_zoom)
	if i < 0:
		i = 1
	i = clampi(i + dir, 0, STEPS.size() - 1)
	if STEPS[i] == target_zoom:
		return
	target_zoom = STEPS[i]
	_zoom_anchor = screen_pos
	_anchor_world = get_global_mouse_position()


func _process(delta: float) -> void:
	var pan := Input.get_vector("ui_left", "ui_right", "ui_up", "ui_down")
	if pan != Vector2.ZERO:
		position += pan * 600.0 * delta / zoom.x
		_clamp()
	if absf(zoom.x - target_zoom) > 0.001:
		var z := lerpf(zoom.x, target_zoom, 1.0 - exp(-delta * 12.0))
		if absf(z - target_zoom) < 0.01:
			z = target_zoom
		zoom = Vector2.ONE * z
		# keep the world point under the cursor fixed while zooming
		var vp := get_viewport_rect().size
		position = _anchor_world - (_zoom_anchor - vp / 2) / z
		_clamp()
	if zoom.x == target_zoom:
		position = position.round()


func _clamp() -> void:
	var half := get_viewport_rect().size / 2 / zoom.x
	var mn := bounds.position + half
	var mx := bounds.end - half
	position.x = bounds.get_center().x if mn.x > mx.x else clampf(position.x, mn.x, mx.x)
	position.y = bounds.get_center().y if mn.y > mx.y else clampf(position.y, mn.y, mx.y)
