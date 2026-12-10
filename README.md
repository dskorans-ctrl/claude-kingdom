# Kingdom Village

A medieval kingdom that grows from your own Claude Code activity. Every Claude Code project you work in
becomes its **own village**, and the kingdom map shows them all, sized by activity. Click one to enter it.

It reads only metadata from your local `~/.claude/projects` logs (see below). Nothing is sent anywhere:
the page is served from your own machine. A fresh clone starts empty and fills in from your sessions.

- **Buildings** grow from each project's history. Every session adds a house (up to 28), and houses grow from huts to
  cottages to townhouses as tokens per session rise. A tavern appears at 150 assistant turns, and a workshop for every
  40 subagent runs. Tokens bring the rest: a chapel at 20M that grows into a cathedral, trades, a town hall, walls, a
  keep and, for the biggest cities, guild halls, parks and fountains (see [Towns](#towns)).
- **People** fill every town, more of them in bigger ones. A town with a live session (active in the last 5 minutes)
  gets busier, and builders carry timber and stone to whatever is going up, more of them for each live subagent.
- **Layout** is seeded by the project's folder name, so a town looks the same on every run and never moves as it grows.
- **Season** follows today's date, **day and night** follow your local clock, and the weather changes every three hours.

## Gallery

All pictures are of the made-up test kingdom (`?test&seed=5&built`), not of real projects.

The same walled city at noon in each season:

<table>
  <tr>
    <td width="50%"><img src="screenshots/gallery-spring.jpg" alt="A walled city in spring"><br>Spring</td>
    <td width="50%"><img src="screenshots/gallery-summer.jpg" alt="The same city in summer"><br>Summer</td>
  </tr>
  <tr>
    <td width="50%"><img src="screenshots/gallery-autumn.jpg" alt="The same city in autumn"><br>Autumn</td>
    <td width="50%"><img src="screenshots/gallery-winter.jpg" alt="The same city in winter"><br>Winter</td>
  </tr>
</table>

How a town grows, from a first house to the biggest city:

<table>
  <tr>
    <td width="20%"><img src="screenshots/gallery-size-1.jpg" alt="A lone first house"><br>A first house (about 2 buildings)</td>
    <td width="20%"><img src="screenshots/gallery-size-2.jpg" alt="A palisaded village"><br>A palisaded village (about 84)</td>
    <td width="20%"><img src="screenshots/gallery-size-3.jpg" alt="A walled town"><br>A walled town (about 209)</td>
    <td width="20%"><img src="screenshots/gallery-size-4.jpg" alt="A large town"><br>A large town (about 386)</td>
    <td width="20%"><img src="screenshots/gallery-size-5.jpg" alt="The biggest city"><br>The biggest city (about 582)</td>
  </tr>
</table>

<table>
  <tr>
    <td width="33%"><img src="screenshots/gallery-port.jpg" alt="A port city"><br>A port city, its harbour inside the walls</td>
    <td width="33%"><img src="screenshots/gallery-mountain.jpg" alt="A mountain town"><br>A mountain town with its keep</td>
    <td width="33%"><img src="screenshots/gallery-dusk.jpg" alt="A city at dusk"><br>A city at dusk, windows lit</td>
  </tr>
</table>

The kingdom map, zoomed out:

<table>
  <tr>
    <td width="50%"><img src="screenshots/gallery-kingdom-summer.jpg" alt="The kingdom map in summer"><br>Summer</td>
    <td width="50%"><img src="screenshots/gallery-kingdom-winter.jpg" alt="The kingdom map in winter"><br>Winter</td>
  </tr>
</table>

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
whether to use your prior sessions (the kingdom builds up from them over a minute and a half, then keeps growing) or
only new sessions (it starts as blank land). The gear's **Kingdom** buttons found another kingdom later, or edit the
current one to rename it or connect another service, again with prior or new sessions. The box beside the gear
switches between kingdoms. Only counts are read, never what was said.

The server runs the collector every 15 seconds, and the page reloads the feed every 3
seconds, so villages update live while you work in Claude Code.

- `--port 9000` changes the port.
- `--lan` opens it to other devices on your network, for example your phone on the same Wi-Fi (`http://<your-mac>.local:8770/`).
  Anyone on that network can then see your project names and session counts. Without `--lan` it only answers on this machine.
- `--tailscale` also opens it to your own devices on your [Tailscale](https://tailscale.com) network (tailnet), from
  anywhere, and to no one else: it listens on this machine's Tailscale address as well as on this machine. Install
  Tailscale on this machine and on your phone or laptop, sign both in to the same account, then open
  `http://<this-machine>:8770/` (its MagicDNS name, e.g. `http://my-mac.tail1234.ts.net:8770/`, or its `100.x.y.z`
  address; the server prints both). If Tailscale isn't connected yet when the server starts (at login, say), it waits
  for it and starts listening once it connects. Tailscale's access rules decide which of your devices get in.
  - For HTTPS instead, leave the server as it is and let Tailscale pass it on: `tailscale serve --bg 8770` gives
    `https://<this-machine>.<tailnet>.ts.net/` (HTTPS certificates must be turned on in the Tailscale admin console).
    `tailscale serve reset` stops it.
  - To start it with `--tailscale` at login, add `<string>--tailscale</string>` after the `serve.py` line in the
    launchd template below before installing it.
- `#v=<project key>` in the URL opens a town directly. The key is the folder name under `~/.claude/projects/`.
  `#p=1` opens a province (see [Provinces](#provinces)); the address keeps both up to date as you move.
- `?season=summer&hour=21.5` forces a season or time. `?season=winter>spring&tday=2` holds a day of the turn between
  two seasons (`tday` 1 to 3; 0 and 4 are the old and the new season whole). F5 locks the next season and F6 steps
  through the times of day.
- `?weather=clear|wet|storm`, `?snow=0..1` and `?fog=0..1` hold the weather, the depth of fresh snow and the morning mist.
- The **gear** (top left) opens the settings, kept on each device: seasons match the real month, change daily or weekly,
  or stay locked on one; the day matches the real time, runs a full day and night every 90 minutes, or stays locked on
  morning, day, evening or night; the weather changes by itself or stays clear, wet or stormy.
- `?zoom=1.3&cx=1354&cy=1000&ui=0` fixes the camera and hides the panels, for repeatable screenshots.
- **Painted art.** Ground, crops, cobbles, roof tiles, walls, trees and animals use tileable textures and cutouts
  in `assets/gen/`, in a painted style. Without those files the page falls back to its code-drawn art.

Controls: drag to pan, scroll or pinch to zoom, arrow keys to pan, PageUp and PageDown to change province. It is all
one map: zoom in on a town (or click it) to come into the town itself, and press Esc or **Kingdom map** to zoom back out.

### Loading

The page builds the whole scene on your device behind a loading screen (surveying, painting the ground, raising the
houses, planting the woods, lighting the lamps), which stays up until the first frames are drawn. On a recent Mac the
first load takes roughly 20 seconds and a later load roughly 14. The difference is the ground: once painted it is kept
in the browser (IndexedDB), square by square, and only squares that changed are painted again. The land itself (its
mountains, rivers and town plots) is worked out once and kept in the browser's local storage. The half of the map
beyond the mountains, and the close-up detail, load in the background after the map is on show.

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

The front address opens the full page, which builds the whole scene on each device (see [Loading](#loading)). For
devices that should just look, run the picture service on the machine that serves the site. It keeps the kingdom
loaded in a hidden Chrome and saves pictures to `data/view/`: the whole map every 15 seconds, the map in squares at
half size every 10 minutes, and each town at full size (every minute while it has live work, else every 20 minutes or
as soon as it changes). **`/view.html`** shows those pictures at once as one map: zooming in brings the closer
pictures in over it (drag, scroll or pinch to zoom, click a village to fly in). Needs Google Chrome and Node 22 or newer.

`/view.html` also asks the service for a live view: the full page streamed from a hidden tab, with the device's
drags, clicks and zooms played into it. It lags, takes as long to start as the page takes to load, and needs about
1.5 GB of memory and two cores per view on the serving machine (at most 2 at once), which is why the front address
draws on the device.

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
`isSidechain`, `cwd` (the working folder, to tell which project a session belongs to), the message's id and the token
counts in `message.usage`. It never copies message text, prompts, tool output, titles (`customTitle`) or `lastPrompt`.
Byte offsets are saved in `data/collector-state.json`, so later runs read only new lines. The generated feed is
`data/activity.json`, and `data/growth.json` keeps how each project's totals grew (numbers only: a sample at most
every 5 minutes, the last 100). All of `data/` is git-ignored: never commit it.

- Git worktree folders (`…--claude-worktrees-…`) fold into their parent project.
- Scratch and tmp folders and `ssh-*` folders each become a **homestead** out in the wilds (one per session), with sizes only.
- "Tokens" means input + output + cache-creation tokens. Cache reads are left out.
- Other services, if a kingdom counts them, are read the same way (times, working folder and token counts only):
  Codex CLI from `~/.codex/sessions`, Gemini CLI from `~/.gemini/tmp`, and a local model from
  `~/.kingdom-village/local/*.jsonl`, one file per session with lines like
  `{"timestamp": ..., "cwd": ..., "input_tokens": ..., "output_tokens": ...}` (Ollama's `prompt_eval_count` and
  `eval_count` work too). Their work joins the village of the project folder it was done in.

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
cut from a painted kingdom; the web page renders its own models and is the more complete version. Everything below
describes the web page.

## The web kingdom

### Towns

- **One plan, built up.** Each town is laid out once as it will be fully grown (every building, the square, streets,
  terraces and walls), and what it has so far is put on that plan. A new building takes the next lot, and streets,
  walls and houses are only ever added to, so nothing moves as the town grows.
- **Street plans.** Each town gets one of five plans, so neighbours differ: a market cross with a ring road, a long
  high street, a crescent round a green, winding lanes, or a planned grid inside a four-square wall. About one town in
  six is a **port** on the shore and one in six a **mountain town** under the peaks, if such a plot is free, and a town
  whose plot lies on a river is a **river town** with the river through its middle, a bridge and water gates.
- **Milestones.** Tokens bring, in order: a chapel (20M), pigsty (25M), lumber camp (40M), sheepfold (50M), bakery and
  bigger church (60M), dairy (70M), smithy (80M), hunting lodge (100M), a shop (120M, up to four by 480M), tannery and
  stone church (150M), town hall (250M), school (300M), cathedral (400M), tree-lined boulevards (550M), parks (650M,
  1B, 2.5B, 6B), a guild hall (1.25B), market hall (2B), college (3B), playhouse (5B), mint (7B) and fountains in the
  parks (8B). A town by a river adds a watermill (70M). A town only gets what its ground has room for.
- **The panel.** A town's info panel shows its counts, how far the current building is and how many are waiting, and
  **Next** and **Then**: the next two things its tokens will bring, with a progress bar. **Also** names what does not
  come with tokens (the tavern, the next house or workshop, the ten buildings a wall needs).
- **Walls.** A town with ten buildings and 50M tokens walls its core in a timber palisade with towers and a gate where
  each main road leaves. The wall turns to stone at 500M (in a town with a town hall or 22 buildings). A second, outer
  ring comes at 1B in timber and 2.5B in stone, and a taller fortress wall at 6B. Where a river only clips the edge,
  the wall follows the near bank; a gate that opens straight onto water gets a gatehouse and a timber drawbridge.
- **Keeps.** A walled town builds a keep in a walled ward of its own, bulging out of the town wall with its gate
  opening into the town. It starts as a palisaded building site, then a great keep with forebuilding and hall (500M),
  a castle round a court (1.5B), a fortress with a taller roofed keep, chapel spire and round tower (4B), and the high
  castle on its rock, with round towers, high curtain walls and a trestle bridge to its gate (10B).
- **Pennants.** A walled town flies pennants from its gatehouses and its keep only. The colour is the town's own;
  pick another from the 16 swatches in its info panel. The choice is saved by the server (in `data/kingdoms.json`),
  or in the browser's local storage where the server cannot keep it.
- **Port cities** keep their harbour inside the walls: the walls come down to the shore and end in sea towers, with
  no wall along the water. The harbour grows in four stages: timber docks and a fishing jetty (30M), a stone quay
  with a crane and warehouses (300M), basins with long quays and a customs house (1.2B), and a mole with a great
  lighthouse (3.5B). More ships lie at the berths the more sessions the town has seen.
- **Docks and mines.** Any other town near the sea builds a dock on the shore at the same four totals (jetty,
  harbour, port with a lighthouse, great lighthouse), with a sea gate toward it if the town is walled. A town near the
  mountains digs a mine (30M), then a pithead (300M) and smelting works (1.2B).
- **The square** grows with the building count: a campfire, a trodden square (3), a small market with a well and
  stalls (6), bigger markets (10, 18), a market round a fountain (40) and a garden market (90). Squares differ:
  cobbles, flagstones, a village green or beaten earth.
- **Crowded centres.** Above 100M tokens (sooner inside walls) the centre fills with terraces of narrow rowhouses
  from the square outwards, and later lanes cut the interior into blocks. It is packed by about 1.5B.
- **Green inside the walls.** The ground inside a wall is beaten earth or setts, and gardens and paddocks stay
  outside. Trees still stand where there is room, clear of streets and houses (more in a young town than a packed
  one), with a few bushes under the wall, and a big city plants its own along its boulevards and in its parks.
- **Outside the walls** are farms with crop rows, farmhouses and windmills, and what the town has earned: pens for
  pigs, sheep and cows on the grass by the town, and the lumber camp and hunting lodge in clearings toward the nearest
  woods, each with a track to the road.
- **Building takes time.** A town puts up one thing at a time, each taking 20 minutes; more tokens only lengthen its
  list. With a live session the thing going up stands in scaffolding and rises as builders bring materials. A finished
  building gets a puff of dust and a flag, and the town's name flashes.
- **Wear.** Buildings weather as a town ages and, faster, while it is left unworked. They are never ruined.

### The land

- **Fixed land.** The land comes from a fixed seed, the same whatever projects there are: mountains, rivers and sea
  never move. Towns settle in oldest first, each on the best free plot nearest the middle, sized for the town fully
  grown, so a new town never moves an old one.
- **Two halves.** A band of mountains crosses the land. South of it a lowland runs down to the southern sea; north
  of it lies a second lowland with its own ranges, rivers, woods and sea. Two or three passes to a province cut through
  the mountains, each with a road. Towns fill the south first. One zoom step beyond the usual widest view shows both
  halves at once.
- **Rivers** rise at the foot of the mountains and run to the sea in long, easy bends, finding their way round the
  ranges. Streams from the hills and open country join them as tributaries. A river is bent locally to run through a
  river town. At the coast it cuts the beach and fans out into the bay.
- **Roads** run gate to gate between neighbouring towns, paved between two cities. A road leaves its gate square to
  the wall and turns only out in the open, joins an older road at a fork instead of running beside it, and crosses
  water as seldom as it can, always on a bridge (stone on paved roads). No road ends nowhere or in a river, and
  nothing stands on a road: a house in the way is left unbuilt, and a lane is led round a building.
- **Tracks and paths.** Cart tracks leave the roads for fields and woodcutters' clearings, and footpaths go on to
  the water's edge.
- **Homesteads.** Work that belongs to no project gets no village: each such session is a homestead in the wilds,
  off a road with a track to it. Size follows its tokens: a camp (under 15K), a hut (under 100K), a cottage (under
  1M) or a farmstead with its field. Each keeps its spot.
- **Forest** covers the land on a fixed lattice, so each tree keeps its place. Towns, farms and roads clear it, and
  it climbs the foothills to where the rock begins.
- **Mountains** are low-poly terrain with gullied, banded rock. Snow sits on the summits in summer and comes down
  to the valleys in winter, and the peaks cast shadows across the slopes. Valleys are carved where roads, rivers and
  passes go through.
- **One map.** The map holds every town whole, so zooming in simply comes close: no separate village view is loaded.
  Once you are close, the ground on screen is painted again at full sharpness.

### Provinces

The kingdom is shown a province at a time. The home province is in the middle. Each province holds as many towns as
have a free plot wholly inside it, so no town spans a border. When no plot is left, the next province opens, east
first, then west, turn about. Arrows at the screen's edges (and PageUp and PageDown) travel to the next province that
has a town; they show how many towns lie that way and list them on hover, and clicking a name goes to that town. The
address keeps the province as `#p=1`, `#p=-1` and so on. A road with a signpost leads off the map's edge toward the
next province, and travellers leave and arrive by it.

### People and traffic

- **Townsfolk** walk the streets of every town, more in bigger ones. They go in at doors, to the square by day and to
  the tavern from noon (busy from five), and home at night. Fewer are out late or in bad weather.
- **Walking.** Walkers pass walls only through gates and go round buildings, fountains, wells, stalls and benches
  instead of through them. They walk up and over bridges.
- **The square crowd** does not stand still: each person strolls a few paces, goes over to chat, sits on a bench,
  looks over a stall, draws water at the well or fountain, or walks off down a lane while another comes in.
- **Travellers.** Merchants on foot and horse-drawn carts travel the roads between towns and on through them. Carts
  keep to the lanes and off fountains and stalls.
- **Trades.** Woodcutters fell their camp's trees and haul the wood home (the stand grows back), miners carry ore to
  the smithy, the smith hammers, the tanner scrapes hides, hunters go after deer and ducks, and a swineherd, a
  shepherd with his dog and a milkmaid keep the pens.
- **Animals.** Cows, sheep and goats graze by the fields and hens scratch round the farms. Deer graze the woods,
  wolves and bears keep to the deep woods, ducks paddle on the rivers and flocks of birds drift over.

### Seasons, weather and time

- **Seasons blend.** A change of season takes three days: the last day of the old month a quarter turned, then half,
  then three quarters. Through the turn the snowline moves day by day, trees turn, and fields change one after another.
- **Weather.** A new spell every three hours, the same on every screen: clear, rain (snow in winter) or a storm
  (a thunderstorm with lightning; a blizzard in winter). Cloud greys the light and fades the shadows. The weather is
  named beside the season and the time.
- **Fog.** Some mornings a mist lies over the land at dawn and burns off by mid-morning, most often in autumn.
- **Winter.** Snow lies on roofs and against walls, rivers freeze from the banks, and chimneys smoke. While it snows,
  fresh snow piles up over minutes into a veil and drifts, kept off open water, and settles back after.
- **The sun's course.** Cast shadows turn and stretch through the day: long and to the west at sunrise, short in the
  early afternoon, long and to the east towards sunset.
- **Night.** Windows light up warm, each house keeping its own hours. Street lamps and campfires throw pools of
  light, with bigger halos in rain or snow. Each season has its own moonlight.

### Look

- **Style.** A painted, pre-rendered look: a low sun from the north-west with crisp shadows, a warm grade by day, amber dusk and lit windows at night.
- **Art kit (`web/art3d.js`).** Every building, tree, wall, tower, mill and prop is a small 3D model rendered in the
  page by a software rasterizer, once per season, then cached. Materials are drawn per pixel: plaster with timber
  frames, stone courses, planks, logs, thatch, clay tile and slate.
- **Ground.** Painted per pixel from distance fields: rolling meadow with flowers in spring and summer, dirt roads
  with ruts and frayed verges, cobbled streets and squares, rivers with muddy banks, reeds and moving water.
- **Bridges.** Stone bridges have arches over the water; wooden ones have a timber arch and hand rails.
- **Shadows.** Each model's shadow is its real shape pressed onto the ground along the sunlight.

### Test kingdom and simulation

- **Test kingdom.** `/test` (or `?test`) opens a blank kingdom of made-up projects. Press **Start** and projects begin
  one after another and spend tokens. The buttons set its clock to real time, 10×, 1 minute, 10 minutes, 1 hour or
  1 day a second, **Built** jumps to the end of the year, **New** starts again with other projects, and the
  **space bar** pauses everything for pictures.
- **A fully grown kingdom.** `?test&seed=5&built` opens seed 5 already built. `&towns=45` sets the number of towns
  (1 to 120; the default is 12 to 16), enough at 45 for several provinces.
- **Street plans side by side.** `?layouts` shows one city of each street plan, river, mountain and port included.
- **Growth simulation.** `?sim` replaces your projects with a made-up year of them. `?sim=5` runs at 5 days a second
  (default 2), `&day=200` starts part way through, `?sim=0&day=365` holds the end of the year, and `&seed=2` shows
  another year. The seasons follow the simulated months.

## Files

- `web/`: the browser version: `serve.py`, `index.html`, `village.js` (world, layout, ground, rendering) and `art3d.js`
  (the 3D art kit); `render.mjs` and `view.html` are the picture service and its viewer.
- `collector/collect.py`: the activity collector.
- `config/projects.json`: renames, hides, remotes and folds (copy `config/projects.example.json`; git ignores it).
- `data/`: generated feed, offsets, kingdoms and pictures (git-ignored).
- `scripts/`, `shaders/`, `main.tscn`, `project.godot`: the Godot desktop game. `assets/`: its art, and the web page's
  painted textures in `assets/gen/`. `tools/extract_art.py` rebuilt the desktop art from the source painting (not included).
- `tests/autopilot/`: a Godot smoke test.

## Contributing

Fork it, point it at your own Claude Code history and build. Before you push, check that `data/` holds no
generated files and that `config/projects.json` and any screenshots don't show project names you'd rather keep private.
