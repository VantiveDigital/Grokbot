"""Colour heatmap PNG for a map_grid scan.

Cells: smooth red->amber->yellow->green gradient by position (1 deep green, 20+/not
found red), grey for no_results, dashed outline + '!' for error. Drawn over a
soft OpenStreetMap basemap (with attribution) when tiles load; otherwise a clean
styled grid. Pure Pillow.
"""
import io
import math
import os

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
TILE_CACHE = "/home/box/vantive/data/_tiles"
UA = "VANTIVE-report-heatmap/1.0 (contact: hello@vantive.digital)"

STOPS = [(1, (0, 122, 61)), (2, (26, 152, 80)), (3, (102, 189, 99)), (5, (166, 217, 106)),
         (7, (254, 224, 99)), (10, (253, 174, 64)), (14, (244, 109, 67)), (20, (215, 48, 39))]
GREY = (176, 184, 194)
INK = (17, 24, 39)
MUTED = (100, 116, 139)
BRAND = (15, 23, 42)
ACCENT = (16, 185, 129)
BADGE_RED = (215, 48, 39)
BADGE_AMBER = (230, 145, 20)


def badge_colour(top3, points):
    """Badge follows the result: red under 20% of points in the top 3, amber up to 50%, green above."""
    share = (top3 / points) if points else 0
    if share < 0.20:
        return BADGE_RED
    if share <= 0.50:
        return BADGE_AMBER
    return ACCENT


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, name), size)
    except Exception:
        return ImageFont.load_default()


def colour_for(position):
    if position is None or position >= 20:
        return STOPS[-1][1]
    for (p0, c0), (p1, c1) in zip(STOPS, STOPS[1:]):
        if p0 <= position <= p1:
            t = (position - p0) / (p1 - p0)
            return tuple(round(a + (b - a) * t) for a, b in zip(c0, c1))
    return STOPS[0][1]


def _lum(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


# --- Web Mercator helpers -------------------------------------------------
def _px(lat, lng, z):
    n = 256 * 2 ** z
    x = (lng + 180) / 360 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def _tile(z, x, y):
    os.makedirs(TILE_CACHE, exist_ok=True)
    path = os.path.join(TILE_CACHE, f"{z}_{x}_{y}.png")
    if os.path.exists(path):
        return Image.open(path).convert("RGB")
    r = requests.get(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png", headers={"User-Agent": UA}, timeout=15)
    r.raise_for_status()
    with open(path, "wb") as f:
        f.write(r.content)
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def basemap(min_lat, min_lng, max_lat, max_lng, size_px):
    """Return (image size_px x size_px, project(lat,lng)->(x,y)) or (None, None)."""
    for z in range(15, 8, -1):
        x0, y1 = _px(min_lat, min_lng, z)
        x1, y0 = _px(max_lat, max_lng, z)
        if max(x1 - x0, y1 - y0) <= size_px * 1.15:
            break
    try:
        tx0, ty0, tx1, ty1 = int(x0 // 256), int(y0 // 256), int(x1 // 256), int(y1 // 256)
        if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 30:
            return None, None
        mosaic = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256), (240, 240, 240))
        for tx in range(tx0, tx1 + 1):
            for ty in range(ty0, ty1 + 1):
                mosaic.paste(_tile(z, tx, ty), ((tx - tx0) * 256, (ty - ty0) * 256))
        crop = mosaic.crop((round(x0 - tx0 * 256), round(y0 - ty0 * 256), round(x1 - tx0 * 256), round(y1 - ty0 * 256)))
        sx, sy = size_px / crop.width, size_px / crop.height
        img = crop.resize((size_px, size_px), Image.LANCZOS)
        img = ImageEnhance.Color(img).enhance(0.35)
        img = Image.blend(img, Image.new("RGB", img.size, (248, 250, 252)), 0.35)

        def project(lat, lng):
            px, py = _px(lat, lng, z)
            return (px - x0) * sx, (py - y0) * sy
        return img, project
    except Exception:
        return None, None


def render(scan, out_path, title=None, subtitle=None):
    cells = scan["cells"]
    size = scan["grid"]["size"]
    W, MAP, PAD = 1100, 900, 100
    H = 1300
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)

    lats = [c["lat"] for c in cells]
    lngs = [c["lng"] for c in cells]
    dlat = (max(lats) - min(lats)) / (size - 1)
    dlng = (max(lngs) - min(lngs)) / (size - 1)
    bbox = (min(lats) - dlat * 0.7, min(lngs) - dlng * 0.7, max(lats) + dlat * 0.7, max(lngs) + dlng * 0.7)
    base, project = basemap(*bbox, MAP)
    on_map = base is not None
    if not on_map:
        base = Image.new("RGB", (MAP, MAP), (241, 245, 249))
        bd = ImageDraw.Draw(base)
        for i in range(size + 1):
            p = MAP * i / size
            bd.line([(p, 0), (p, MAP)], fill=(226, 232, 240), width=1)
            bd.line([(0, p), (MAP, p)], fill=(226, 232, 240), width=1)

        def project(lat, lng):
            x = (lng - bbox[1]) / (bbox[3] - bbox[1]) * MAP
            y = (bbox[2] - lat) / (bbox[2] - bbox[0]) * MAP
            return x, y
    # rounded map frame
    mask = Image.new("L", (MAP, MAP), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, MAP - 1, MAP - 1), radius=28, fill=255)
    img.paste(base, (PAD, 190), mask)
    d.rounded_rectangle((PAD, 190, PAD + MAP - 1, 190 + MAP - 1), radius=28, outline=(226, 232, 240), width=2)

    # header
    d.text((PAD, 40), title or scan.get("name", ""), font=font(40, True), fill=INK)
    d.text((PAD, 96), subtitle or f'"{scan["keyword"]}"  ·  {scan["scanned_on"]}', font=font(24), fill=MUTED)
    s = scan["summary"]
    badge = f'Top 3 at {s["top3"]} of {s["points"]}'
    bw = d.textlength(badge, font=font(28, True)) + 44
    d.rounded_rectangle((W - PAD - bw, 44, W - PAD, 98), radius=27, fill=badge_colour(s["top3"], s["points"]))
    d.text((W - PAD - bw + 22, 54), badge, font=font(28, True), fill=(255, 255, 255))
    d.text((PAD, 140), f'Found at {s["found"]} of {s["points"]} points  ·  best position {s["best"] or "-"}  ·  map visibility {s["visibility"]}/100',
           font=font(20), fill=MUTED)

    # cells
    r = min(MAP / size * 0.36, 46)
    f_num = font(int(r * 0.78), True)
    f_small = font(int(r * 0.52), True)
    for c in cells:
        x, y = project(c["lat"], c["lng"])
        x += PAD
        y += 190
        src = c["source"]
        if src == "error":
            for k in range(0, 360, 30):
                a0, a1 = k, k + 18
                d.arc((x - r, y - r, x + r, y + r), a0, a1, fill=(100, 116, 139), width=4)
            d.ellipse((x - r + 4, y - r + 4, x + r - 4, y + r - 4), fill=(241, 245, 249))
            t, col = "!", (100, 116, 139)
        elif src == "no_results":
            d.ellipse((x - r, y - r, x + r, y + r), fill=GREY, outline=(255, 255, 255), width=4)
            t, col = "–", (255, 255, 255)
        else:
            pos = c["position"]
            fill = colour_for(pos)
            d.ellipse((x - r + 2, y - r + 4, x + r + 2, y + r + 4), fill=(203, 213, 225))
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=(255, 255, 255), width=4)
            t = str(pos) if pos is not None and pos < 20 else "20+"
            col = INK if _lum(fill) > 165 else (255, 255, 255)
        fz = f_num if len(t) <= 2 else f_small
        tw = d.textlength(t, font=fz)
        d.text((x - tw / 2, y - (r * 0.47 if len(t) <= 2 else r * 0.33)), t, font=fz, fill=col)

    # centre pin
    cx, cy = project(scan["grid"]["lat"], scan["grid"]["lng"])
    cx += PAD
    cy += 190

    # legend
    ly = 190 + MAP + 36
    d.text((PAD, ly), "Position on Google", font=font(20, True), fill=INK)
    bx0, bx1, by = PAD + 220, W - PAD - 270, ly + 4
    for i in range(int(bx1 - bx0)):
        pos = 1 + 19 * i / (bx1 - bx0)
        d.line([(bx0 + i, by), (bx0 + i, by + 18)], fill=colour_for(pos))
    d.rounded_rectangle((bx0, by, bx1, by + 18), radius=9, outline=(255, 255, 255), width=2)
    for p, lab in ((1, "1st"), (5, "5th"), (10, "10th"), (20, "20+ / not found")):
        x = bx0 + (bx1 - bx0) * (p - 1) / 19
        d.line([(x, by + 20), (x, by + 26)], fill=MUTED)
        lw = d.textlength(lab, font=font(16))
        d.text((x - (0 if p == 1 else lw if p == 20 else lw / 2), by + 30), lab, font=font(16), fill=MUTED)
    gx = W - PAD - 220
    d.ellipse((gx, by - 2, gx + 22, by + 20), fill=GREY)
    d.text((gx + 30, by), "no local results", font=font(16), fill=MUTED)
    d.arc((gx, by + 30, gx + 22, by + 52), 0, 360, fill=(100, 116, 139), width=3)
    d.text((gx + 30, by + 32), "check failed (not a loss)", font=font(16), fill=MUTED)
    foot = "Top 3 = Google's map box on the results page. 4+ comes from the Google Maps list."
    d.text((PAD, H - 80), foot, font=font(16), fill=MUTED)
    if on_map:
        d.text((PAD, H - 44), "Map data © OpenStreetMap contributors", font=font(14), fill=MUTED)
    d.text((W - PAD - d.textlength("VANTIVE", font=font(22, True)), H - 56), "VANTIVE", font=font(22, True), fill=BRAND)
    img.save(out_path, "PNG", optimize=True)
    return out_path, on_map
