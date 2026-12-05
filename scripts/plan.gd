extends RefCounted
class_name VillagePlan
## Turns one project's activity into a list of buildings (catalogue types and
## tiers from village-watch/building-catalog.md). Pure function of the data.
##
## Rules (cumulative, so a village only grows):
##   houses      one per session (max 28); tier hut -> cottage -> townhouse by
##               the project's tokens per session
##   woodsheds   one per 40 subagent runs (max 6): the subagents' workshops
##   tavern      from 150 assistant turns
##   church      landmark that rises with tokens: stage 1 at 20M, 2 at 60M,
##               3 at 150M, finished at 400M
##   town hall   from 250M tokens
##   bridge      only where a path crosses the village stream (layout adds it)

const COTTAGES := ["cottage_thatch", "cottage_red", "cottage_moss"]
const TOWNHOUSES := ["townhouse_blue", "townhouse_dark", "longhouse"]


static func buildings(v: Dictionary) -> Array:
	var out: Array = []
	var tokens: float = float(v.get("tokens", 0))
	var sessions: int = int(v.get("sessions", 0))
	var turns: int = int(v.get("turns", 0))
	var subs: int = int(v.get("subagent_runs", 0))
	var outskirts: bool = v.get("outskirts", false)
	var seed: int = hash(String(v.get("key", "")))

	if not outskirts:
		var stage := 0
		for t in [20e6, 60e6, 150e6, 400e6]:
			if tokens >= t:
				stage += 1
		if stage > 0:
			out.append({"id": "church", "stage": stage, "kind": "church", "label": "Church" + ("" if stage == 4 else " (building)")})
		if tokens >= 250e6:
			out.append({"id": "town_hall", "kind": "town_hall", "label": "Town hall"})
		if turns >= 150:
			out.append({"id": "tavern", "kind": "tavern", "label": "Tavern"})

	var per_session := tokens / maxf(1.0, float(sessions))
	var n_houses := clampi(sessions, 1, 28)
	if outskirts:
		n_houses = clampi(int(ceil(sessions / 8.0)), 1, 9)
	for i in n_houses:
		var r := absi(hash(seed + i * 7919))
		var id := "hut"
		if not outskirts:
			# the bigger the project's sessions, the more houses are upgraded
			var tier_score := per_session / 1.5e6 - float(i) * 0.15
			if tier_score >= 4.0 or (i < 3 and per_session > 8e6):
				id = TOWNHOUSES[r % 3]
			elif tier_score >= 0.6 or i < 2:
				id = COTTAGES[r % 3]
		out.append({"id": id, "kind": "house", "label": "House"})

	if not outskirts:
		for i in clampi(subs / 40, 0, 6):
			out.append({"id": "hut", "kind": "workshop", "label": "Woodshed"})
	return out


## How many buildings a settlement shows on the kingdom map.
static func overview_count(v: Dictionary) -> int:
	var t: float = maxf(1e4, float(v.get("tokens", 0)))
	return clampi(1 + int(floor(log(t / 1e4) / log(10.0) * 1.6)), 1, 9)
