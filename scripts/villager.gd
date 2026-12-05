extends Node2D
## A villager walking the village path network. Walkers are live Claude Code
## sessions; carriers (logs and stone) are live subagents bringing material to
## the building site. Sprite sheet: 6 poses x 18 rows (3 bodies x 6 tones),
## 34 px cells, feet at (17, 32).

const CELL := 34
const POSE_WALK0 := 0
const POSE_WALK1 := 1
const POSE_SIT := 2
const POSE_WORK := 3
const POSE_LOG := 4
const POSE_STONE := 5
const SPEED := 26.0

var carrier := false
var g: PathGraph
var spr: Sprite2D
var row := 0
var pose_load := POSE_LOG
var path := PackedVector2Array()
var wait := 0.0
var at := -1
var _anim := 0.0
var _rng := RandomNumberGenerator.new()


func setup(graph: PathGraph, is_carrier: bool, seed_value: int) -> void:
	g = graph
	carrier = is_carrier
	_rng.seed = seed_value
	row = _rng.randi() % 18
	pose_load = POSE_LOG if _rng.randf() < 0.5 else POSE_STONE


func _ready() -> void:
	spr = Sprite2D.new()
	spr.texture = Art.villagers()
	spr.region_enabled = true
	spr.centered = false
	spr.offset = Vector2(-17, -32)
	add_child(spr)
	var n: int = g.pts.size()
	at = g.yard_node if carrier else (_rng.randi() % n)
	position = g.pts[at]
	wait = _rng.randf_range(0.0, 2.0)
	_set_pose(POSE_WALK0)


func _set_pose(p: int) -> void:
	spr.region_rect = Rect2(p * CELL, row * CELL, CELL, CELL)


func _process(delta: float) -> void:
	if wait > 0.0:
		wait -= delta
		if wait <= 0.0:
			_next()
		return
	if path.is_empty():
		_next()
		return
	var target := path[0]
	var d := position.distance_to(target)
	var step := SPEED * delta
	if d <= step:
		position = target
		path.remove_at(0)
		if path.is_empty():
			_arrive()
		return
	var dir := (target - position) / d
	position += dir * step
	spr.flip_h = dir.x < 0
	_anim += delta
	if carrier:
		_set_pose(pose_load)
		spr.position.y = -1.0 if int(_anim * 6) % 2 == 0 else 0.0
	else:
		_set_pose(POSE_WALK0 if int(_anim * 5) % 2 == 0 else POSE_WALK1)


func _arrive() -> void:
	spr.position.y = 0
	if carrier:
		_set_pose(POSE_WORK if at == g.site_node else POSE_WALK0)
		wait = _rng.randf_range(1.5, 3.5)
	else:
		var sit: bool = _rng.randf() < 0.35
		_set_pose(POSE_SIT if sit else POSE_WALK0)
		wait = _rng.randf_range(1.0, 5.0) if sit else _rng.randf_range(0.3, 1.5)


func _next() -> void:
	var goal: int
	if carrier:
		goal = g.yard_node if at == g.site_node else g.site_node
	else:
		var pool: Array = g.doors + [g.yard_node, 0]
		goal = pool[_rng.randi() % pool.size()]
		if goal == at:
			goal = 0
	path = g.route(at, goal)
	if path.size() > 0:
		path.remove_at(0)
	at = goal
	if path.is_empty():
		wait = 1.0
