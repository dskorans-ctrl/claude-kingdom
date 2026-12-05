extends RefCounted
class_name PathGraph
## The walkable path network of a settlement: points and links. Villagers
## route over it, and components() proves every path is connected.

var pts := PackedVector2Array()
var adj: Array = []        # Array[PackedInt32Array]
var doors: Array = []      # node indices of building doors
var yard_node := 0         # where carriers pick up material
var site_node := 0         # the building site they bring it to


func add(p: Vector2, link_to: int = -1) -> int:
	pts.append(p)
	adj.append(PackedInt32Array())
	var i := pts.size() - 1
	if link_to >= 0:
		link(i, link_to)
	return i


func link(a: int, b: int) -> void:
	adj[a].append(b)
	adj[b].append(a)


func nearest(p: Vector2) -> int:
	var best := -1
	var bd := INF
	for i in pts.size():
		var d := pts[i].distance_squared_to(p)
		if d < bd:
			bd = d
			best = i
	return best


func route(a: int, b: int) -> PackedVector2Array:
	var prev := PackedInt32Array()
	prev.resize(pts.size())
	prev.fill(-1)
	prev[a] = a
	var q := [a]
	while not q.is_empty():
		var cur: int = q.pop_front()
		if cur == b:
			break
		for nb in adj[cur]:
			if prev[nb] == -1:
				prev[nb] = cur
				q.append(nb)
	var out := PackedVector2Array()
	if prev[b] == -1:
		return out
	var cur := b
	while cur != a:
		out.append(pts[cur])
		cur = prev[cur]
	out.append(pts[a])
	out.reverse()
	return out


func components() -> int:
	var seen := PackedByteArray()
	seen.resize(pts.size())
	var comps := 0
	for s in pts.size():
		if seen[s]:
			continue
		comps += 1
		var st := [s]
		seen[s] = 1
		while not st.is_empty():
			var c: int = st.pop_back()
			for nb in adj[c]:
				if not seen[nb]:
					seen[nb] = 1
					st.append(nb)
	return comps
