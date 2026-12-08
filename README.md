# Kingdom Village

A medieval kingdom that grows from your own Claude Code activity. Every Claude Code project you work in
becomes its **own village**, and the kingdom map shows them all, sized by activity. Click one to enter it.

It reads only metadata from your local `~/.claude/projects` logs (see below). Nothing is sent anywhere:
the page is served from your own machine. A fresh clone starts empty and fills in from your sessions.

- **Buildings** grow from each project's history. Every session adds a house. Houses grow from huts to cottages to
  townhouses as tokens per session rise. A tavern appears at 150 assistant turns and woodsheds for subagent work. A church rises in
  four stages at 20M, 60M, 150M and 400M tokens, and the town hall arrives at 250M. The rules are in `scripts/plan.gd`.
- **Villagers** are live work. One villager walks the streets for each Claude Code session active in the last 5 minutes,
  and each live subagent carries logs or stone to the building site.
- **Layout** is seeded by the project's folder name, so a village looks the same on every run.
- **Season** follows today's date, and **day and night** follow your local clock.

![A fresh kingdom before any projects](screenshots/empty-kingdom.jpg)

A simulated year (`?sim`): villages settle into the same fixed spots, oldest project first, and grow with the work done in them.

![A simulated year of projects](screenshots/simulated-year.jpg)

## Quick start (browser)

Needs Python 3 and nothing else.

```bash
git clone <this repo> kingdom-village && cd kingdom-village
```

```bash
python3 web/serve.py
```

Open **http://127.0.0.1:8770/**. On a fresh download the page first asks you to found your kingdom: give it a name,
pick the AI services it counts (Claude Code, Codex CLI, Gemini CLI, or a local model writing JSON lines to
`~/.kingdom-village/local/`; one for a kingdom of that service alone, several to count them all together), and choose
whether to use your prior sessions (the kingdom builds up from them over a minute, then keeps growing) or only new
sessions (it starts as blank land). The gear's **Kingdom** buttons found another kingdom later, or edit the current
one to rename it or connect another service, again with prior or new sessions. Only counts are read, never what was said.

The server runs the collector every 15 seconds, and the page reloads the feed every 3
seconds, so villages update live while you work in Claude Code.

- `--port 9000` changes the port.
- `--lan` opens it to other devices on your network, for example your phone on the same Wi-Fi (`http://<your-mac>.local:8770/`).
  Anyone on that network can then see your project names and session counts. Without `--lan` it only answers on this machine.
- `#v=<project key>` in the URL opens a village directly. The key is the folder name under `~/.claude/projects/`.
  The `?season`, `?zoom` and other options below are for the full page at `/live`.
- `?season=summer&hour=21.5` forces a season or time. F5 locks the next season and F6 steps through the times of day.
- The **gear** (top left) opens the settings, kept on each device: seasons match the real month, change daily or weekly,
  or stay locked on one; the day matches the real time, runs a full day and night every 90 minutes, or stays locked on
  morning, day, evening or night.
- `?zoom=1.3&cx=1354&cy=1000&ui=0` fixes the camera and hides the panels, for repeatable screenshots.
- **Painted art.** Ground, crops, cobbles, roof tiles, walls and trees use tileable textures and tree cutouts
  in `assets/gen/`, in a painted style. Without those files the page falls back to its code-drawn art.

Controls: drag to pan, scroll or pinch to zoom, arrow keys to pan. It is all one map: zoom in on a village (or click
it) to come into the town itself, and press Esc or **Kingdom map** to zoom back out.

### Start at login (macOS, optional)

`web/com.kingdomvillage.web.plist` is a launchd template. This fills in your paths, installs it and starts it:

```bash
sed -e "s#__REPO__#$PWD#g" -e "s#__HOME__#$HOME#g" -e "s#__PYTHON__#$(command -v python3)#g" web/com.kingdomvillage.web.plist > ~/Library/LaunchAgents/com.kingdomvillage.web.plist && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.kingdomvillage.web.plist
```

The log is `~/Library/Logs/kingdom-village-web.log`. To turn it off:

```bash
launchctl bootout gui/$(id -u)/com.kingdomvillage.web && rm ~/Library/LaunchAgents/com.kingdomvillage.web.plist
```

### Pictures for other devices (optional)

The front address opens the full page, which builds the whole scene on each device. Its loading screen stays up
until the map is built, the ground fully painted and the first frames drawn (about 12 seconds on a recent Mac); the
close-up detail keeps loading as you zoom in. For devices that should just look, run the picture service on the
machine that serves the site. It keeps the village loaded in a hidden Chrome and saves pictures to `data/view/`: the
whole map every 15 seconds, the map in squares at half size every 10 minutes, and each town at full size (every
minute while it has live work, else every 20 minutes or as soon as it changes). **`/view.html`** shows those pictures
at once as one map: zooming in brings the closer pictures in over it (drag, scroll or pinch to zoom, click a village
to fly in). Needs Google Chrome and Node 22 or newer.

`/view.html` also asks the service for a live view: the full page streamed from a hidden tab, with the device's
drags, clicks and zooms played into it. It lags, takes about a minute to start and needs about 1.5 GB of memory and
two cores per view on the serving machine (at most 2 at once), which is why the front address draws on the device.

```bash
node web/render.mjs
```

To start it at login, fill in the template as above:

```bash
sed -e "s#__REPO__#$PWD#g" -e "s#__HOME__#$HOME#g" -e "s#__NODE__#$(command -v node)#g" web/com.kingdomvillage.render.plist > ~/Library/LaunchAgents/com.kingdomvillage.render.plist && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.kingdomvillage.render.plist
```

Idle it uses a few percent of a core and about 1 GB of memory. In the pictures, people, smoke and water only move
when a new picture arrives. Its log is `~/Library/Logs/kingdom-village-render.log`.

## What the collector reads (metadata only)

`collector/collect.py` scans `~/.claude/projects/*/**.jsonl`. From each line it reads only `type`, `timestamp`,
`isSidechain`, `message.id` and the token counts in `message.usage`. It never copies message text, prompts, tool
output, titles (`customTitle`) or `lastPrompt`. Byte offsets are saved in `data/collector-state.json`, so later runs
read only new lines. The generated feed is `data/activity.json`. Both are git-ignored: never commit them.

- Git worktree folders (`…--claude-worktrees-…`) fold into their parent project.
- Scratch and tmp folders and `ssh-*` folders each become a **homestead** out in the wilds (one per session), with sizes only.
- "Tokens" means input + output + cache-creation tokens. Cache reads are left out.

Run it by hand with `python3 collector/collect.py` (once) or `python3 collector/collect.py --loop 15`.

## Configure (`config/projects.json`)

Keys are folder names under `~/.claude/projects/` (your project's path with every non-alphanumeric character as `-`).

```json
{
  "rename":  { "-Users-me-code-my-app": "My App" },
  "hide":    ["-Users-me-code-secret-thing", "outskirts"],
  "remotes": [{ "name": "Laptop", "host": "me@laptop.local" }],
  "fold":    { "Laptop:-Users-me-clients-": "Laptop:-Users-me-clients" }
}
```

- `rename` gives a village a display name.
- `hide` takes a folder key, a display name, or `"outskirts"` to drop the homesteads.
- `remotes` lists other machines to include over SSH (key login, `python3` on the far side). Their projects merge into
  same-named villages here.
- `fold` folds every remote folder that starts with a prefix into one village, so sub-folder names never show.

The next collector run (within 15 s) picks up changes. Start from the blank `config/projects.example.json`:
copy it to `config/projects.json`, which git ignores, since it holds your own project names.

## Desktop version (Summer Engine / Godot, optional)

The same kingdom also runs as a Godot 4 game made with Summer Engine. Open this folder in
Summer (`summer run .`) and press Play. It runs the collector itself every 15 seconds. The desktop art in `assets/` is
cut from a painted kingdom; the web page draws all of its own art in code and is the more complete version.

## The web kingdom

- **Town plan (web).** Each village is laid out on the isometric grid. Two main roads cross at a cobbled
  square, and the church, town hall and tavern face the square. Houses line parallel streets that bend
  more the further they get from the centre.
  - **Walls:** a village with 10 or more buildings walls its core in an irregular wall that follows the houses. The wall has towers at its corners and a gate where each main road leaves. The rest of the houses become suburbs along the roads outside. Villages start with a wooden palisade and watchtowers. They upgrade to stone walls at 22 buildings or once they have a town hall.
    Where a river only cuts across the edge of the walled area (no houses beyond it), the wall turns back and follows the near bank instead of crossing the water. It only crosses with water gates where the river runs through the town. A gate whose road runs straight out over the river gets a gatehouse, with a portcullis, and a timber drawbridge with lifting chains, which reaches across to a track on the far bank.
  - **Roads:** dirt in villages and between them. Cities get paved streets, and a road between two cities is paved too.
  - **Houses** stand beside their street, stepped out from it until they clear it. They are never placed on a street or the river.
  - **Countryside:** outside the walls are farms with crop rows, farmhouses and windmills: fields along the roads with more worked behind them, and a ring of fields up against the town's edge. Roads leaving town never wander back through it.
  - **Crowded centres:** above 100M tokens the town centre fills with terraces of narrow rowhouses along every street, from the square outwards. The infilled area grows with the tokens (it reaches most of the walled town by about 1.5B).
    From about 600M, lanes cut across between the streets, so the interior becomes blocks lined with rowhouses on all sides. Each rowhouse differs in height, colour, walls and roof (eaves or a gable to the street), and some on the main streets have shop fronts.
  - **River towns:** a village whose plot lies on one of the land's rivers is a river town: the river runs through the middle, with a bridge on the high street and water gates in the wall. Its own village view shows the same.
  - **Outer walls:** once a walled town's centre is full (its houses and terraces cover about as much of it as the streets and square leave room for) and so many houses have gone up outside the old wall that the suburbs are taking over the nearby farmland (12 or more; the biggest towns have about 13), it walls in those suburbs too, with a second, wider ring that bulges out along the roads where the suburbs run, gates where the main roads pass and market-garden plots in the band between the walls. It stops at a river that runs past.
  - **Keeps and castles:** a town builds a keep once it has walled itself in (an open village has none), standing in a ward of its own: a large walled enclosure with towers at its corners and a gatehouse, built of the same pieces as a town wall. A walled town builds it against its inner wall (its outer wall only if the inner one has no room), on the side away from the viewer where there is room: the ward bulges out of the town's circuit, its wall takes the place of the stretch of town wall it stands over, and its gate opens into the town. The ward and the very large building in it grow together: before 500M tokens a palisade round the building site (the keep's footings and first courses under scaffolding, stone and timber stacked, the masons' lodge); then stone walls round a great keep with its forebuilding and hall at 500M (string courses, buttresses and the lord's banner on the tower; a well, carts, barrels, crates and hay in the court, more with each stage); a castle with a great hall, chapel and lodgings round a court at 1.5B; a fortress with the keep roofed and taller, a chapel spire and a round tower at 4B; and a citadel with a second great tower at 10B.
  - **Inside the walls:** little green. The ground is beaten earth with old setts showing (setts from wall to wall in a busy, built-up town), the gardens, bushes and trees of the country give way to houses (a tree or two may stand by the square), and the streets are lined with rows of houses out to the wall. Farmsteads, fields and the overflow of houses stay outside.
  - **Docks and ports:** a town within reach of the sea builds a jetty on the shore at 30M tokens, a harbour with a quay, warehouse, crane and moored cog at 300M, and a port with a stone quay, two piers, warehouses, ships and a lighthouse at 1.2B. Its village view takes in the shore.
  - **Mines:** a town near the mountains digs into an outcrop on the mountain side of town: a timbered adit with rails and an ore cart at 30M tokens, a pithead with a headframe and winding house at 300M, and smelting works with a furnace chimney at 1.2B.
- **Kingdom map (web).** The land is fixed, and the villages settle into it. It is the same land whatever projects there are, made from a fixed seed in the land's own coordinates:
  a wall of mountains along the north, ranges in the open country, and rivers that rise at the foot of the northern mountains, find their way round the ranges and widen on their way to the sea along the south, which has bays, a sandy beach and surf. Streams from the hills join the rivers. Mountains, sea and rivers never move.
  - **Villages** settle in oldest first (by their first session), each on the best free plot nearest the middle of the land, clear of the mountains, the sea and the streams. Each plot is sized for the town as it stands (with room round it for its fields and keep), so the map can hold every town whole; a town that outgrows its plot, or a new village, can move the towns placed after it. Work that belongs to no project gets no village: each such session is a **homestead** out in the wilds, off a road with a track to it, clear of the towns and of the plots new towns would take. Size follows its tokens: a camp (under 15K), a hut (under 100K), a cottage (under 1M) or a farmstead with its field. Each keeps the spot drawn from its own number, so it never moves; camps that find no room pitch beside another camp. As more projects arrive the kingdom spreads east and west along the land, and the map shows the part of the land round the villages, from the mountains down into the sea.
  - **Livestock:** beside most fields out in the country graze a few cows (some pied), a flock of sheep (the odd black one) or a knot of goats, heads down at the grass or up and looking about; hens scratch about the barns and homesteads.
  - **Weather:** a new spell every three hours, the same on every screen (the settings, or `?weather=clear|wet|storm`, can keep one): clear, rain (snow in winter) or a storm. Under cloud the light greys and the sun's shadows fade; rain falls in slanted streaks with rings where it lands; a thunderstorm darkens the land further and now and then a bolt of lightning lights it white; a blizzard drives the snow sideways in gusts. The weather is named beside the season and the time.
  - **Graphics memory:** when a browser runs short of graphics memory it throws canvases away and they come back blank (the map showed as bare colour with only the lamps lit, after a few changes of season). The old season's big canvases are now emptied as soon as a new season is on show, the loading cover stays up until the new season's pictures are drawn, and if canvases are lost anyway the page draws them all again.
  - **Winter:** whiter snow under a cool, clear light; shade on the snow is blue and light, not grey-brown. While it snows, fresh snow piles up over minutes (faster in a blizzard): a veil that fills the paths and ruts in and drifts blown into long ridges with a blue lee, kept off open water; after the snow stops it settles back slowly. `?snow=0..1` holds the depth.
  - **The sun's course:** the cast shadows of houses, trees, people and carts turn and stretch through the day: long and to the west at sunrise, short and to the south-east in the early afternoon, long and to the east towards sunset. They move with the clock, so slowly that you notice it over an hour (in the 90-minute cycle you can watch it).
  - **Night lights:** after dark the window glass itself lights up warm (most panes, not all), the frames and glazing bars still showing, with a soft bloom round each window; every street lamp has a halo round its glass, a faint shaft of light down to the ground and a pool of light on it; campfires throw a wide, flickering ring of firelight with a glow hanging in the smoke. In rain or snow the halos grow and the shafts show more, as the wet air scatters the light.
  - **Mountains:** the faceted ranges now have a surface: rock scored by gullies that wander and branch down the slopes, banded by strata, with grit and patches of moss and lichen; grassy foothills take the meadow's own painted grass, so they blend into the land round them; snow is wind-rippled.
  - **Forest** covers the land on a fixed lattice, so each tree keeps its place. Villages, their farms and the roads between them clear it. Each town's fields and each road's course are seeded by the towns themselves, so they stay put when villages are added elsewhere.
  - **River towns:** a plot right on a river makes a river town. The river is bent locally to run in through the town's channel: it lines up with the channel before it flows in, so it never hooks back round the walls, and it rejoins its old course only out ahead of the town (or makes its own way to the sea).
  - The land is worked out once and kept in the browser's local storage, under a hash of the code that makes it.
  - **One map:** the map holds every town whole, so zooming in on a village simply comes close to it: no separate village view is loaded. Towns are spaced on the land by their full size. Once you are close, the ground on screen is painted again at full sharpness, square by square, and kept in the browser.
  Winding roads run gate to gate. Rivers wind in long, easy meanders with no sharp kinks. Every road that
  crosses water gets a bridge, in stone on paved roads. A road never crosses a river only to cross straight back: it follows the near bank instead. Where a road runs beside a river, its verge keeps clear of the water, so roads only meet rivers on bridges. Roads never cross each other: where a second road leaves the same gate it forks off the first a little way out, and a road that would cross another tries other courses and gates. Towns that stand close together get a road of their own, even where the network already joins them the long way round, unless it could only get there by crossing another road.
  Mountains are real low-poly terrain: each range is a heightfield of ridged noise, drawn as flat-shaded facets on the land's own grid, so a mountain looks the same however the map is cut. Snow lies on the gentler slopes, dark rock shows on the steep faces, the west faces catch the sun, and the peaks cast shadows across the slopes and the ground below. In summer the snow stays on the summits and grass covers the foothills. In winter the snow comes down to the valleys. Valleys are carved out where roads and rivers pass through, and around towns. Forest grows up the foothills to where the rock begins. Zoom goes out to 0.125× to see the whole kingdom.
- **Travellers and townsfolk:** merchants on foot and horse-drawn carts (with a canvas tilt, barrels or sacks) travel the roads between towns, stopping at the end of a road before taking the next one. Every town has a few townsfolk walking its streets even when nothing is going on, more in bigger towns.
- **Building work:** a town with a live session gets busier: more people about, builders carrying materials, and one thing at a time under construction in timber scaffolding (the newest house, a landmark such as the keep, dock or mine, or a stretch of the town wall), rising floor by floor over about 45 seconds before the work moves on to the next.
- **The town centre grows:** a new village is a building or two round a campfire where its roads meet. At 3 buildings the fire sits in a cleared, trodden square; at 6 it becomes a small market (a well and three stalls), at 10 a middle-sized one, at 18 a large market, at 40 a market round a fountain, and at 90 a garden market with flower beds, shrubs and benches round the fountain. Every building counts, rowhouses included. The square only widens into ground kept for it. A young village's first houses go up close by the fire, in the gaps between its roads; when the square widens over them (at the small market) they are pulled down, and each is built again on its own plot further out: a job on the town's build list like any other, so you see them go up one at a time in scaffolding, the ones still to come marked out. Growth can replace what stands nearby like this, but the rest of the town never moves.
- **Towns stay put:** each town is laid out once as it will be fully grown (every building it can have, its square, streets, terraces and walls), and what it has so far is put on that plan. A new building takes the next lot the grown town has for it, a house that grows grander is rebuilt on its own lot, terraces fill in from the centre out in a fixed order, and the town's edge and wall come in stages (round its first 6, 10, 15 or 20 central lots, then the whole grown centre), each staying put until the town outgrows it. A town's plot on the map is sized for the grown town, so towns no longer move as they grow. The towns that were already on the map keep the spots they had (`PINNED` in `village.js`, by a hash of the project's key).
- **Test kingdom:** `/test` opens a blank kingdom of made-up projects. Press **Start** and projects begin one after another and spend tokens; the buttons set its clock to real time, 10×, 1 minute, 10 minutes, 1 hour or 1 day a second, the **space bar** pauses everything (people, water and the clock) for pictures, and **New** starts again with other projects. Its day and night follow its own clock, from eight in the morning.
- **Building takes time:** a town puts up one thing at a time (a building, a church stage, a keep, dock or mine stage), each taking 20 minutes (of the test clock, in the test kingdom). More tokens only lengthen its list; the panel shows how far the current one is and how many are waiting, and the one going up stands in scaffolding. The collector keeps how each project's totals grew in `data/growth.json` (numbers only, a sample at most every 5 minutes, the last 100), and sends it in `activity.json`, so every device works out the same towns. Projects that were already there when the record began stand as they are.
- **Growth simulation:** open the page with `?sim` to replace your projects with a made-up year of them, started one after another and worked at their own pace, so you can watch a kingdom grow. `?sim=5` runs at 5 days a second (default 2), `&day=200` starts part way through, `?sim=0&day=365` holds the end of the year, and `&seed=2` shows another person's year. The seasons follow the simulated months. Every kingdom has the same village spots, filled oldest project first; only the sizes of the villages differ.
- **Look (web).** The look is painted and pre-rendered:
  a low sun from the north-west with crisp, cool, long shadows, a warm contrast grade by day with a soft vignette, amber dusk, lit windows and glows at night.
  - **Weathering:** roofs mix three tile tones with odd replaced tiles, ridge caps, rain streaks and moss low on the slope. Plaster walls have grime at the foot,
    streaks from the eaves and patches of fallen render showing stone, and windows have light frames. Wall feet sit in dark contact shade.
  - **Vegetation:** tree crowns are built from irregular leaf clusters, each with its own tint, lit from the top left with dark gaps and undersides. Pines have ragged tiers.
    Bushes stand round the houses.
  - **Art kit (`web/art3d.js`):** every building, tree, wall, tower, mill and prop is a small 3D model rendered in the page by a software rasterizer, once per season, then cached.
    Materials are drawn per pixel: plaster with timber frames and braces, stone courses, planks, logs, thatch, clay tile, slate and shingles, with windows, doors and a clock.
    The sun lights the west faces, and in winter snow settles on the roofs. Houses vary by position (colours, chimneys, door side) and turn to face the high street.
  - **Church and civic buildings:** a wooden chapel with a belfry, then a stone church with a bellcote, then a west tower, then a large church with a transept and a spire.
    The town hall has a clock tower, and the tavern has a stone wing and a hanging sign.
  - **Yards and props:** where there is room, houses get a fenced vegetable garden or a paddock with a haystack. Woodpiles, barrels, crates, carts and haystacks stand against the walls. None go on roads, water, walls or other houses.
  - **Bridges:** stone bridges have arches over the water (several on wide rivers), with parapets and voussoirs round each arch.
    Wooden bridges have a timber arch, posts and hand rails. Villagers walk up and over the deck.
  - **Ground:** painted per pixel from distance fields at full resolution in villages. Meadows roll in long, low swells and knolls, lit from the north-west and a little paler on the tops, with grain and tufts, pale dry patches,
    a broad drift of colour, and flowers in spring and summer. The earth is trodden bare round every house.
    Dirt roads have frayed verges, two wheel ruts with grass on the hump between, and pebbles. Paved roads and the square are cobbled with rounded stones and kerbs.
    Rivers have muddy banks with reeds and stones, and shallows that deepen to the middle. The water moves: slicks of sky, troughs and glints drift downstream all the time,
    faster in narrow streams. In winter they freeze from the banks and only the open channel moves.
    Where a river reaches the coast it cuts through the beach, widens into a mouth and its paler water fans out into the bay; the surf parts round it.
  - **Street lamps:** small iron lamps stand in step along paved city streets and round the square, and here and there beside a country road. They light up at dusk.
  - **Snow:** in winter snow lies on the roofs, banks up against the foot of every wall (deepest in the corners), and piles in lumpy drifts on the ground round each house.
  - **Smoke and fires:** in winter every chimney trails a wisp of smoke. Campfires with a ring of stones and log seats sit in clearings beside the roads outside towns, flickering and smoking, and glow at night.
  - **Shadows:** each model's shadow is its real shape pressed onto the ground along the sunlight and softened, with darker ground around the base, so buildings sit on the ground.
    Trees cast slightly shorter shadows, with the trunk's shadow joining the crown's. A mirrored tree casts its own shadow, so every shadow falls away from the sun. Mountains cast their shadows onto their own slopes and onto the ground to the east.
  - **Forest:** trees are kept back from walls and towers, so no crown hangs over a wall.

## Files

- `web/`: the browser version: `serve.py`, `index.html`, `village.js` (world, layout, ground, rendering) and `art3d.js` (code-drawn 3D art).
- `collector/collect.py`: the activity collector.
- `config/projects.json`: renames, hides, remotes and folds (copy `config/projects.example.json`; git ignores it).
- `data/`: generated feed and offsets (git-ignored).
- `scripts/`, `shaders/`, `main.tscn`, `project.godot`: the Godot desktop game. `assets/`: its art. `tools/extract_art.py` rebuilt it from the source painting (not included).
- `tests/autopilot/`: a Godot smoke test.

## Contributing

Fork it, point it at your own Claude Code history and build. Before you push, check that `data/` holds no
generated files and that `config/projects.json` and any screenshots don't show project names you'd rather keep private.
