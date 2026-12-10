# Kingdom of Claude

A medieval kingdom that grows from your own Claude Code activity. Every Claude Code project you work in
becomes its **own village**, and the kingdom map shows them all, sized by activity. Click one to enter it.

It reads only metadata from your local `~/.claude/projects` logs (see below). Nothing is sent anywhere:
the page is served from your own machine. A fresh clone starts empty and fills in from your sessions.

- **Buildings** grow from each project's history. Every session adds a house (up to 28), and houses grow from huts to
  cottages to townhouses as tokens per session rise. A tavern appears at 150 assistant turns, and a workshop for every
  40 subagent runs. Tokens bring the rest: a chapel at 20M that grows into a cathedral, trades, a town hall, walls, a
  keep and, for the biggest cities, guild halls, parks and fountains (see [The web kingdom](#the-web-kingdom)).
- **People** fill every town, more of them in bigger ones. A town with a live session (active in the last 5 minutes)
  gets busier, and builders carry timber and stone to whatever is going up, more of them for each live subagent.
- **Layout** is seeded by the project's folder name, so a town looks the same on every run and never moves as it grows.
- **Season** follows today's date, **day and night** follow your local clock, and the weather changes every three hours.

## Gallery

All pictures are of a made-up kingdom, not of real projects.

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
git clone <this repo> kingdom-of-claude && cd kingdom-of-claude
```

```bash
python3 web/serve.py
```

Open **http://127.0.0.1:8770/**. On a fresh download the page first asks you to found your kingdom: give it a name,
pick the AI services it counts (Claude Code, Codex CLI, Gemini CLI, or a local model writing JSON lines to
`~/.kingdom-of-claude/local/`; one for a kingdom of that service alone, several to count them all together), and choose
whether to use your prior sessions (the kingdom builds up from them over a minute and a half, then keeps growing) or
only new sessions (it starts as blank land). The gear's **Kingdom** buttons found another kingdom later, or edit the
current one to rename it or connect another service, again with prior or new sessions. The box beside the gear
switches between kingdoms. Only counts are read, never what was said.

The server runs the collector every 15 seconds, and the page checks the feed every 3 seconds (a tiny "not
changed" reply when nothing has), so villages update live while you work in Claude Code. Local projects are read
every pass; other machines (see below) once a minute over one kept SSH connection.

- `--port 9000` changes the port.
- `--lan` opens it to other devices on your network, for example your phone on the same Wi-Fi (`http://<your-mac>.local:8770/`).
  Anyone on that network can then see your project names and session counts. Without `--lan` it only answers on this
  machine. To reach it from your own devices, `--tailscale` (below) is the safer choice: it stays off your local
  network. Either way, a password (below) keeps everyone else out.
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
- `--allow-host NAME` lets the page be opened under a name the server does not know, such as a router's name for
  the machine or a reverse proxy. The server only answers requests addressed to its own names, and only takes
  changes from its own page, so other websites cannot reach it through your browser.
- **Password (optional).** Settings (the gear) → **Password** → "Protect this page with a password". Once set, every
  device that opens the page, this one included, must sign in; "Keep me signed in" lasts 30 days. The first password
  can only be set on the machine that runs the server (open `http://127.0.0.1:8770/` there); after that it can be
  changed or removed from any signed-in device with the current password. The server keeps only a salted hash, in
  `data/auth.json`, and ten wrong passwords lock that device out for a minute. The picture service on the same
  machine needs no password: it uses a local key in `data/auth-local.token`. Over plain `http://` (as with `--lan`)
  the password and sign-in travel unencrypted across your network; with Tailscale they are encrypted by the tailnet,
  and `tailscale serve` adds HTTPS. **Lost the password?** Stop the server,
  delete `data/auth.json`, and start it again.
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
  in `assets/gen/`, in a painted style (each as a `.webp`, with a `.png` beside it for a browser that cannot read
  WebP). Without those files the page falls back to its code-drawn art.

Controls: drag to pan, scroll or pinch to zoom, arrow keys to pan, PageUp and PageDown to change province. It is all
one map: zoom in on a town (or click it) to come into the town itself, and press Esc or **Kingdom map** to zoom back out.

### Loading

The page builds the whole scene on your device behind a loading screen (surveying, painting the ground, raising the
houses, planting the woods, lighting the lamps), which stays up until the first frames are drawn. On a recent Mac the
first load takes roughly 20 seconds and a later load roughly 12. The difference is the ground: once painted it is kept
in the browser (IndexedDB), square by square, and only squares that changed are painted again. The land itself (its
mountains, rivers and town plots) and each town's size are worked out once and kept in the browser's local storage.
A first visit downloads about 4 MB of pictures, only the current season's trees among them. The half of the map
beyond the mountains, and the close-up detail, load in the background after the map is on show.

### Start at login (macOS, optional)

`web/com.kingdomofclaude.web.plist` is a launchd template. This fills in your paths, installs it and starts it:

```bash
sed -e "s#__REPO__#$PWD#g" -e "s#__HOME__#$HOME#g" -e "s#__PYTHON__#$(command -v python3)#g" web/com.kingdomofclaude.web.plist > ~/Library/LaunchAgents/com.kingdomofclaude.web.plist && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.kingdomofclaude.web.plist
```

The log is `~/Library/Logs/kingdom-of-claude-web.log`. To turn it off:

```bash
launchctl bootout gui/$(id -u)/com.kingdomofclaude.web && rm ~/Library/LaunchAgents/com.kingdomofclaude.web.plist
```

### Pictures for other devices (optional)

The front address opens the full page, which builds the whole scene on each device (see [Loading](#loading)). For
devices that should just look, run the picture service on the machine that serves the site. It keeps the kingdom
loaded in a hidden Chrome and saves pictures to `data/view/`: the whole map whenever it changes (checked every 15 seconds), the map in squares at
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
sed -e "s#__REPO__#$PWD#g" -e "s#__HOME__#$HOME#g" -e "s#__NODE__#$(command -v node)#g" web/com.kingdomofclaude.render.plist > ~/Library/LaunchAgents/com.kingdomofclaude.render.plist && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.kingdomofclaude.render.plist
```

Idle it uses a few percent of a core and about 1 GB of memory. In the pictures, people, smoke and water only move
when a new picture arrives. Its log is `~/Library/Logs/kingdom-of-claude-render.log`.

## What the collector reads (metadata only)

`collector/collect.py` scans `~/.claude/projects/*/**.jsonl`. From each line it reads only `type`, `timestamp`,
`isSidechain`, `cwd` (the working folder, to tell which project a session belongs to), the message's id, the token
counts in `message.usage`, and whether a user line is a tool result (so that only real prompts are counted). It never copies message text, prompts, tool output, titles (`customTitle`) or `lastPrompt`.
Byte offsets are saved in `data/collector-state.json`, so later runs read only new lines. The generated feed is
`data/activity.json`, and `data/growth.json` keeps how each project's totals grew (numbers only: a sample at most
every 5 minutes, the last 100). All of `data/` is git-ignored: never commit it.

- Git worktree folders (`…--claude-worktrees-…`) fold into their parent project.
- Scratch and tmp folders and `ssh-*` folders each become a **homestead** out in the wilds (one per session), with sizes only.
- "Tokens" means input + output + cache-creation tokens. Cache reads are left out.
- Other services, if a kingdom counts them, are read the same way (times, working folder and token counts only):
  Codex CLI from `~/.codex/sessions`, Gemini CLI from `~/.gemini/tmp`, and a local model from
  `~/.kingdom-of-claude/local/*.jsonl`, one file per session with lines like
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

## The web kingdom

- **Towns grow with your tokens.** A campfire becomes a hamlet, a village, a walled town and finally a great city,
  with a church that grows into a cathedral, a town hall, trades, parks, guild halls and fountains along the way.
  The info panel shows what the next milestones bring. Each town is planned once as it will be fully grown, so
  nothing moves as it grows.
- **Every town is different.** Five street plans, plus port, river and mountain towns. Walls go from a timber
  palisade to stone to a second outer ring, and a keep grows from a building site into a castle on its rock. Ports
  grow from a jetty to a harbour with a great lighthouse.
- **Pennants** fly from each walled town's gatehouses and keep, in a colour you pick in its info panel.
- **One fixed land.** Mountains, rivers and sea never move. Towns settle oldest first, the south first and then the
  north beyond the mountain passes. When a province is full, the next one opens beside it, with arrows to travel
  between them.
- **Roads and rivers.** Roads run gate to gate and cross rivers on bridges. Rivers gather their tributaries on the
  way to the sea. Forest, farms and homesteads fill the country in between.
- **People.** Townsfolk go about their day, crowds mill round the square, merchants and carts travel between towns,
  and woodcutters, miners, hunters and herders work. A town with a live session gets busier, with builders raising
  its next building in scaffolding.
- **Seasons, weather and time.** Seasons blend over a few days, weather changes every few hours (rain, storms,
  snow, morning mist), shadows follow the sun, and at night windows, lamps and campfires light up.
- **Look.** Every building, tree and prop is a small 3D model drawn in the page itself, over hand-painted ground.

## Files

- `web/`: the browser version: `serve.py`, `index.html`, `village.js` (world, layout, ground, rendering) and `art3d.js`
  (the 3D art kit); `auth.js` is the optional password's settings and sign-out; `render.mjs` and `view.html` are the
  picture service and its viewer.
- `collector/collect.py`: the activity collector.
- `config/projects.json`: renames, hides, remotes and folds (copy `config/projects.example.json`; git ignores it).
- `data/`: generated feed, offsets, kingdoms and pictures (git-ignored).
- `assets/`: the painted textures, trees, animals and props in `assets/gen/`, and the villager sprite sheet.

## Contributing

Fork it, point it at your own Claude Code history and build. Before you push, check that `data/` holds no
generated files and that `config/projects.json` and any screenshots don't show project names you'd rather keep private.
