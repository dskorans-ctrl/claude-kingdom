extends Node
## Season from the real date, day and night from the local clock.
## Overrides for captures: --season=winter --hour=21.5 on the command line
## (after "--"), or keys: F5 cycles season, F6 cycles day/dusk/night/auto.

signal changed

const SEASONS := ["spring", "summer", "autumn", "winter"]

var season := "summer"
var hour := 12.0
var forced_season := ""
var forced_hour := -1.0

var _t := 0.0


func _ready() -> void:
	for a in OS.get_cmdline_user_args() + OS.get_cmdline_args():
		if a.begins_with("--season="):
			forced_season = a.get_slice("=", 1)
		elif a.begins_with("--hour="):
			forced_hour = a.get_slice("=", 1).to_float()
	_update(true)


func _process(delta: float) -> void:
	_t += delta
	if _t > 5.0:
		_t = 0.0
		_update(false)


func _unhandled_key_input(e: InputEvent) -> void:
	if not (e is InputEventKey and e.pressed and not e.echo):
		return
	if e.keycode == KEY_F5:
		var i := SEASONS.find(season)
		forced_season = SEASONS[(i + 1) % 4]
		_update(false)
	elif e.keycode == KEY_F6:
		var steps := [-1.0, 12.0, 18.6, 22.0]
		var i := steps.find(forced_hour)
		forced_hour = steps[(i + 1) % steps.size()]
		_update(false)


func set_override(s: String, h: float) -> void:
	forced_season = s
	forced_hour = h
	_update(false)


func _update(first: bool) -> void:
	var d := Time.get_datetime_dict_from_system()
	var s: String = forced_season
	if s == "":
		var m: int = d.month
		s = "winter" if m == 12 or m <= 2 else ("spring" if m <= 5 else ("summer" if m <= 8 else "autumn"))
	var h: float = forced_hour if forced_hour >= 0.0 else d.hour + d.minute / 60.0
	var dirty := first or s != season or absf(h - hour) > 0.01
	season = s
	hour = h
	if dirty:
		changed.emit()


## 0 = full night, 1 = full day, with dawn 5-7.5 and dusk 17.5-20.
func daylight() -> float:
	var h := hour
	if h < 5.0 or h >= 20.0:
		return 0.0
	if h < 7.5:
		return smoothstep(5.0, 7.5, h)
	if h >= 17.5:
		return 1.0 - smoothstep(17.5, 20.0, h)
	return 1.0


func is_night() -> bool:
	return daylight() < 0.35


func ambient() -> Color:
	var day := Color(1, 1, 1)
	var dusk := Color(1.0, 0.78, 0.62)
	var night := Color(0.25, 0.31, 0.52) if season != "winter" else Color(0.32, 0.38, 0.62)
	var k := daylight()
	if k >= 1.0:
		return day
	if k <= 0.0:
		return night
	if k > 0.5:
		return dusk.lerp(day, (k - 0.5) * 2.0)
	return night.lerp(dusk, k * 2.0)


func clock_text() -> String:
	var hh := int(hour)
	var mm := int((hour - hh) * 60.0)
	return "%s  ·  %02d:%02d" % [season.capitalize(), hh, mm]
