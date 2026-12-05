extends Node
## The painted art kit (cut from the original Kingdom Village painting by
## tools/extract_art.py) plus the hand-tuned ground palettes per season.

var meta: Dictionary = {}
var _cache := {}

# ground palettes, dark -> light, picked from the painted world
const PALETTES := {
	"summer": {
		"grass": ["#465729", "#52652d", "#5e7232", "#6c8037", "#7c8d3d"],
		"dirt": ["#57422f", "#6a5038", "#7c5f41", "#8c6d4b", "#9a7a55"],
		"speck": ["#c9b95a", "#e2d6a0", "#9fb24c"],
		"field": ["#b0913f", "#c8a64b", "#8c7a33"],
	},
	"autumn": {
		"grass": ["#4a4a25", "#5c5a2a", "#6f6a30", "#857536", "#9a7d3a"],
		"dirt": ["#523829", "#664632", "#7c573b", "#906746", "#a27852"],
		"speck": ["#c0702f", "#d08a3a", "#a8452a"],
		"field": ["#a77a35", "#bf8f42", "#7d5a2a"],
	},
	"winter": {
		"grass": ["#c3d1e2", "#cfdbe9", "#dbe5f0", "#e6eef6", "#f1f6fb"],
		"dirt": ["#7d89a3", "#8b97b0", "#99a5bc", "#a8b3c8", "#b6c0d3"],
		"speck": ["#ffffff", "#b9c9dc", "#a9bbd1"],
		"field": ["#d9e4f0", "#eef4fa", "#b9c9db"],
	},
	"spring": {
		"grass": ["#466a2c", "#527a31", "#5f8936", "#6d973c", "#7da443"],
		"dirt": ["#5d4330", "#704f37", "#866241", "#9a754c", "#ab8758"],
		"speck": ["#f4a6c8", "#fff1f6", "#f2e27a"],
		"field": ["#6f9a3c", "#83ad46", "#5d8433"],
	},
}


func _ready() -> void:
	var f := FileAccess.open("res://assets/art.json", FileAccess.READ)
	meta = JSON.parse_string(f.get_as_text())


func tex(path: String) -> Texture2D:
	if not _cache.has(path):
		_cache[path] = load(path)
	return _cache[path]


func building(id: String, season: String) -> Texture2D:
	return tex("res://assets/buildings/%s/%s.png" % [season, id])


func church(stage: int, season: String) -> Texture2D:
	return tex("res://assets/church/%s/church_%d.png" % [season, stage])


func forest(n: int, season: String) -> Texture2D:
	return tex("res://assets/forest/%s/f%d.png" % [season, n])


func forest_count() -> int:
	return meta.forest.size()


func villagers() -> Texture2D:
	return tex("res://assets/villagers_1x.png")


func palette(season: String) -> Dictionary:
	return PALETTES.get(season, PALETTES.summer)
