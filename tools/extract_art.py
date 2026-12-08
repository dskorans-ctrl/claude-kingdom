#!/usr/bin/env python3
"""Cut the Kingdom Village art kit out of the old painted world (read-only source).

Source: a folder holding the original painting cut-outs (not included; assets/ is already built)
Output: assets/ in this project:
  buildings/<season>/<id>.png   painted buildings cut with the old building mask
  church/<season>/church_<1..4>.png  church construction stages
  forest/<season>/f<n>.png      irregular forest-canopy stamps
  villagers.png + villagers.json
  art.json                      sprite metadata and ground palettes per season
"""
import json
import math
import os
import random
import shutil

from PIL import Image, ImageFilter, ImageStat

SRC = os.environ.get("KV_ART_SRC") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "art-src")   # the source painting and masks
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets")
SEASONS = {"spring": "spring", "summer": "summer", "autumn": "autumn-mid", "winter": "winter"}

# components of mask/winter_bld.png (HD px), in the order the flood fill finds them
BUILDINGS = [
    # id, bbox, kind, tier
    ("cottage_red", (1178, 391, 1278, 490), "cottage", 2),
    ("townhouse_dark", (1073, 398, 1159, 519), "townhouse", 3),
    ("town_hall", (1446, 424, 1584, 605), "town_hall", 5),
    ("cottage_moss", (926, 473, 1008, 571), "cottage", 2),
    ("longhouse", (1150, 489, 1250, 587), "townhouse", 3),
    ("townhouse_blue", (1003, 546, 1084, 646), "townhouse", 3),
    ("cottage_thatch", (851, 587, 949, 686), "cottage", 2),
    ("bridge", (1219, 683, 1347, 760), "bridge", 0),
    ("tavern", (966, 711, 1121, 890), "tavern", 4),
    ("hut", (1156, 787, 1214, 833), "hut", 1),
]


def world(season_dir):
    w = Image.new("RGB", (7 * 360, 4 * 360))
    for c in range(7):
        for r in range(4):
            w.paste(Image.open(f"{SRC}/{season_dir}/hd/t_{c}_{r}.webp").convert("RGB"), (c * 360, r * 360))
    return w


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    worlds = {s: world(d) for s, d in SEASONS.items()}
    mask = Image.open(f"{SRC}/mask/winter_bld.png").convert("L").point(lambda v: 255 if v > 0 else 0)
    # close small holes and grow 1 px so the dark outline pixels come along
    mask = mask.filter(ImageFilter.MaxFilter(3))
    art = {"buildings": {}, "church": {}, "forest": [], "palettes": {}}

    for bid, (x0, y0, x1, y1), kind, tier in BUILDINGS:
        box = (x0 - 2, y0 - 2, x1 + 3, y1 + 3)
        a = largest_component(mask.crop(box))
        if bid == "town_hall":  # the mask takes in some forest behind the roof
            sw = worlds["summer"].crop(box).load()
            ap = a.load()
            for yy in range(a.height // 2):
                for xx in range(a.width):
                    r_, g_, b_ = sw[xx, yy]
                    if g_ > r_ + 6 and g_ > b_ + 6 and (r_ + g_ + b_) < 330:
                        ap[xx, yy] = 0
            a = largest_component(a)
        # keep only the pixels connected to this component's box (other buildings never overlap)
        for s, w in worlds.items():
            d = os.path.join(OUT, "buildings", s)
            os.makedirs(d, exist_ok=True)
            im = w.crop(box).convert("RGBA")
            im.putalpha(a)
            im.save(os.path.join(d, bid + ".png"))
        bw, bh = box[2] - box[0], box[3] - box[1]
        art["buildings"][bid] = {"kind": kind, "tier": tier, "w": bw, "h": bh,
                                 "anchor": [bw // 2, bh - 6]}

    for s, d in SEASONS.items():
        od = os.path.join(OUT, "church", s)
        os.makedirs(od, exist_ok=True)
        for i in range(1, 5):
            im = Image.open(f"{SRC}/{d.split('-')[0]}/church_{i}_hd.webp").convert("RGBA")
            im.save(os.path.join(od, f"church_{i}.png"))
            art["church"][str(i)] = {"w": im.width, "h": im.height, "anchor": [im.width // 2, im.height - 14]}

    # forest stamps: windows that are almost all dark canopy in summer
    summer = worlds["summer"]
    r, g, b = summer.split()
    dark = Image.merge("RGB", (r, g, b)).convert("L").point(lambda v: 255 if v < 92 else 0)
    greener = Image.eval(Image.merge("RGB", (r, g, b)).convert("HSV").split()[0],
                         lambda h: 255 if 40 <= h <= 130 else 0)
    canopy = Image.composite(dark, Image.new("L", dark.size, 0), greener)
    bmask = mask.filter(ImageFilter.MaxFilter(41))
    cands = []
    S = 150
    for y in range(0, summer.height - S, 30):
        for x in range(0, summer.width - S, 30):
            if ImageStat.Stat(bmask.crop((x, y, x + S, y + S))).mean[0] > 0:
                continue
            f = ImageStat.Stat(canopy.crop((x, y, x + S, y + S))).mean[0] / 255
            cands.append((f, x, y))
    cands.sort(reverse=True)
    picked = []
    for f, x, y in cands:
        if f < 0.35 or len(picked) >= 10:
            break
        if all(abs(x - px) > S or abs(y - py) > S for px, py in picked):
            picked.append((x, y))
    rng = random.Random(7)
    for n, (x, y) in enumerate(picked):
        sz = S
        # blob alpha: lumpy ellipse on a 3 px grid so the edge stays pixel-crisp
        blob = Image.new("L", (sz, sz), 0)
        bp = blob.load()
        lobes = [(rng.uniform(0, 6.28), rng.uniform(0.06, 0.14), rng.randint(2, 5)) for _ in range(4)]
        for yy in range(0, sz, 3):
            for xx in range(0, sz, 3):
                dx, dy = (xx - sz / 2) / (sz / 2), (yy - sz / 2) / (sz / 2.3)
                ang = math.atan2(dy, dx)
                rad = 0.86 + sum(a * math.sin(k * ang + p) for p, a, k in lobes)
                if math.hypot(dx, dy) < rad:
                    for j in range(3):
                        for i in range(3):
                            if xx + i < sz and yy + j < sz:
                                bp[xx + i, yy + j] = 255
        art["forest"].append({"n": n, "w": sz, "h": sz})
        for s, w in worlds.items():
            d = os.path.join(OUT, "forest", s)
            os.makedirs(d, exist_ok=True)
            im = w.crop((x, y, x + sz, y + sz)).convert("RGBA")
            im.putalpha(blob)
            im.save(os.path.join(d, f"f{n}.png"))
    print("forest windows", picked)

    # ground palettes: sample the same pixels in every season
    dirt = Image.open(f"{SRC}/mask/dirt.png").convert("L").resize(summer.size, Image.NEAREST)
    water = Image.open(f"{SRC}/mask/water.png").convert("L").resize(summer.size, Image.NEAREST)
    sp = summer.load()
    dp, wp, mp = dirt.load(), water.load(), bmask.load()
    grass_pts, dirt_pts = [], []
    for y in range(400, 1100, 3):
        for x in range(700, 1800, 3):
            if mp[x, y] or wp[x, y] > 0:
                continue
            rr, gg, bb = sp[x, y]
            lum = (rr + gg + bb) / 3
            if dp[x, y] > 128:
                dirt_pts.append((x, y))
            elif gg > rr + 4 and gg > bb + 10 and 85 < lum < 170:
                grass_pts.append((x, y))
    for s, w in worlds.items():
        p = w.load()
        art["palettes"][s] = {
            "grass": quantiles([p[x, y] for x, y in grass_pts]),
            "dirt": quantiles([p[x, y] for x, y in dirt_pts]),
        }
    for s in art["palettes"]:
        print(s, art["palettes"][s])

    shutil.copy(f"{SRC}/sprites_hd.png", os.path.join(OUT, "villagers.png"))
    shutil.copy(f"{SRC}/sprites_hd.json", os.path.join(OUT, "villagers.json"))
    with open(os.path.join(OUT, "art.json"), "w") as f:
        json.dump(art, f, indent=1)


def largest_component(a):
    w, h = a.size
    p = a.load()
    seen = set()
    best = []
    for y in range(h):
        for x in range(w):
            if p[x, y] == 0 or (x, y) in seen:
                continue
            comp, st = [], [(x, y)]
            seen.add((x, y))
            while st:
                u, v = st.pop()
                comp.append((u, v))
                for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    q = (u + du, v + dv)
                    if 0 <= q[0] < w and 0 <= q[1] < h and q not in seen and p[q] > 0:
                        seen.add(q)
                        st.append(q)
            if len(comp) > len(best):
                best = comp
    out = Image.new("L", a.size, 0)
    op = out.load()
    for q in best:
        op[q] = 255
    # fill pinholes: a transparent pixel with 3+ opaque 4-neighbours
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            if op[x, y] == 0 and sum(op[x + dx, y + dy] > 0 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))) >= 3:
                op[x, y] = 255
    return out


def quantiles(cols, n=5):
    cols = sorted(cols, key=lambda c: c[0] * 0.3 + c[1] * 0.59 + c[2] * 0.11)
    out = []
    for i in range(n):
        seg = cols[len(cols) * i // n: len(cols) * (i + 1) // n] or cols
        seg = sorted(seg)
        m = seg[len(seg) // 2]
        out.append("#%02x%02x%02x" % m)
    return out


if __name__ == "__main__":
    main()
