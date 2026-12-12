"""News-style cards: 1080x1350 (carousel, 4:5) and 1080x1920 (reel frames, 9:16)."""
from __future__ import annotations

import hashlib
import io
import logging
from functools import lru_cache
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import ROOT, Channel
from .fmt import fmt_num

log = logging.getLogger(__name__)
FONTS = ROOT / "assets" / "fonts"
W = 1080
SS = 4  # supersample factor for antialiased shape masks only

BG_TOP, BG_BOT = (9, 12, 18), (17, 22, 34)
WHITE, BODY, MUTED, PANEL, LINE = (248, 250, 252), (203, 213, 225), (138, 150, 170), (22, 29, 42), (40, 49, 66)


# ----------------------------------------------------------------- helpers
@lru_cache(maxsize=64)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


H1, H2, BODYF, BODYM, BODYS = "Poppins-Bold.ttf", "Poppins-Medium.ttf", "Inter-Regular.otf", "Inter-Medium.otf", "Inter-SemiBold.otf"


def hex2rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _shape(img: Image.Image, box, fill, kind="rrect", radius=0, outline=None, width=0):
    """Antialiased rounded-rect / ellipse: draw a mask at SSx for just this box, downsample, paste."""
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return

    def mask_for(inset):
        m = Image.new("L", (w * SS, h * SS), 0)
        d = ImageDraw.Draw(m)
        b = (inset * SS, inset * SS, (w - inset) * SS - 1, (h - inset) * SS - 1)
        if kind == "ellipse":
            d.ellipse(b, fill=255)
        else:
            d.rounded_rectangle(b, radius=max(radius - inset, 0) * SS, fill=255)
        return m.resize((w, h), Image.LANCZOS)

    if outline and width:
        img.paste(Image.new("RGB", (w, h), outline), (x0, y0), mask_for(0))
        if fill is not None:
            img.paste(Image.new("RGB", (w, h), fill), (x0, y0), mask_for(width))
    elif fill is not None:
        img.paste(Image.new("RGB", (w, h), fill), (x0, y0), mask_for(0))


def wrap(text: str, f: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        trial = f"{cur} {w_}".strip()
        if f.getlength(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def fit(text: str, face: str, sizes: list[int], max_w: int, max_lines: int):
    for s in sizes:
        f = font(face, s)
        lines = wrap(text, f, max_w)
        if len(lines) <= max_lines:
            return f, lines
    f = font(face, sizes[-1])
    lines = wrap(text, f, max_w)[:max_lines]
    while lines and f.getlength(lines[-1] + "…") > max_w:
        lines[-1] = lines[-1].rsplit(" ", 1)[0] if " " in lines[-1] else lines[-1][:-1]
    lines[-1] = lines[-1].rstrip(",;:-") + "…"
    return f, lines


def draw_lines(d: ImageDraw.ImageDraw, x, y, lines, f, fill, spacing=1.2) -> int:
    lh = int(f.size * spacing)
    for ln in lines:
        d.text((x, y), ln, font=f, fill=fill)
        y += lh
    return y


@lru_cache(maxsize=8)
def background(h: int, accent: tuple, accent2: tuple) -> Image.Image:
    # vertical gradient drawn as a 1px column then stretched
    col = Image.new("RGB", (1, h))
    for y in range(h):
        col.putpixel((0, y), mix(BG_TOP, BG_BOT, y / h))
    bg = col.resize((W, h))
    # soft glows at quarter size, blurred, upscaled
    q = Image.new("RGB", (W // 4, h // 4), (0, 0, 0))
    qd = ImageDraw.Draw(q)
    qd.ellipse((W // 4 - 150, -110, W // 4 + 90, 120), fill=mix((0, 0, 0), accent, 0.30))
    qd.ellipse((-110, h // 4 - 120, 100, h // 4 + 90), fill=mix((0, 0, 0), accent2, 0.28))
    q = q.filter(ImageFilter.GaussianBlur(40)).resize((W, h), Image.BILINEAR)
    return Image.fromarray(_add(bg, q))


def _add(a: Image.Image, b: Image.Image):
    import numpy as np
    return np.clip(np.asarray(a, dtype=np.uint16) + np.asarray(b, dtype=np.uint16), 0, 255).astype("uint8")


_avatar_cache: dict[str, Image.Image | None] = {}


def avatar(url: str | None, username: str, size: int, accent) -> Image.Image:
    img = None
    if url:
        if url not in _avatar_cache:
            try:
                r = requests.get(url, timeout=15)
                r.raise_for_status()
                _avatar_cache[url] = Image.open(io.BytesIO(r.content)).convert("RGB")
            except Exception as e:
                log.debug("avatar fetch failed for %s: %s", username, e)
                _avatar_cache[url] = None
        img = _avatar_cache[url]
    if img is None:  # initials on a deterministic colour
        hue = int(hashlib.md5(username.encode()).hexdigest()[:6], 16)
        base = mix(((hue >> 16) & 255, (hue >> 8) & 255, hue & 255), accent, 0.45)
        img = Image.new("RGB", (size, size), mix(base, (20, 20, 30), 0.35))
        d = ImageDraw.Draw(img)
        initials = "".join(p[0] for p in username.replace(".", "_").split("_") if p)[:2].upper() or "?"
        f = font(H1, int(size * 0.38))
        d.text((size / 2, size / 2), initials, font=f, fill=WHITE, anchor="mm")
    else:
        s = min(img.size)
        img = img.crop(((img.width - s) // 2, (img.height - s) // 2, (img.width + s) // 2, (img.height + s) // 2))
        img = img.resize((size, size), Image.LANCZOS)
    m = Image.new("L", (size * SS, size * SS), 0)
    ImageDraw.Draw(m).ellipse((0, 0, size * SS - 1, size * SS - 1), fill=255)
    out = Image.new("RGBA", (size, size))
    out.paste(img, (0, 0), m.resize((size, size), Image.LANCZOS))
    return out


# ------------------------------------------------------------------ layout
class Card:
    def __init__(self, ch: Channel, h: int, date_label: str, idx: int, total: int):
        self.ch, self.h, self.idx, self.total = ch, h, idx, total
        self.reel = h > 1500
        self.acc, self.acc2 = hex2rgb(ch.accent), hex2rgb(ch.accent_2)
        self.img = background(h, self.acc, self.acc2).copy()
        self.d = ImageDraw.Draw(self.img)
        # Reels: keep clear of Instagram's top bar and bottom caption/buttons + right action rail
        self.top = 210 if self.reel else 72
        self.bottom = h - (360 if self.reel else 72)
        self.x0, self.x1 = 76, (W - 150 if self.reel else W - 76)
        self.date_label = date_label
        self.y = self.top

    def header(self):
        d, x = self.d, self.x0
        if self.reel:  # story-style progress segments
            n, gap = self.total, 8
            seg = (self.x1 - x - gap * (n - 1)) / n
            for i in range(n):
                sx = x + i * (seg + gap)
                _shape(self.img, (sx, self.top - 70, sx + seg, self.top - 62), self.acc if i <= self.idx else LINE, radius=4)
        _shape(self.img, (x, self.y + 14, x + 20, self.y + 34), self.acc, kind="ellipse")
        d.text((x + 34, self.y), self.ch.display_name, font=font(H1, 34), fill=WHITE)
        d.text((x + 34, self.y + 46), self.ch.tagline.upper(), font=font(BODYS, 22), fill=MUTED)
        f = font(BODYS, 26)
        tw = f.getlength(self.date_label)
        _shape(self.img, (self.x1 - tw - 44, self.y + 4, self.x1, self.y + 58), mix(PANEL, self.acc, 0.18), radius=27,
               outline=mix(PANEL, self.acc, 0.6), width=2)
        d.text((self.x1 - tw / 2 - 22, self.y + 31), self.date_label, font=f, fill=WHITE, anchor="mm")
        self.y += 100
        d.line((x, self.y, self.x1, self.y), fill=LINE, width=2)
        self.y += 44 if not self.reel else 70

    def footer(self, left: str, right: str):
        f = font(BODYM, 26)
        yb = self.bottom - 30
        self.d.text((self.x0, yb), left, font=f, fill=MUTED, anchor="ls")
        self.d.text((self.x1, yb), right, font=f, fill=MUTED, anchor="rs")
        return yb - 50

    def save(self, path: Path):
        self.img.save(path, "JPEG", quality=92, subsampling=0)
        return path


def item_card(ch, r: dict, h, date_label, idx, total, path: Path) -> Path:
    c = Card(ch, h, date_label, idx, total)
    c.header()
    d, x, maxw = c.d, c.x0, c.x1 - c.x0

    # rank + tag
    tight = bool(r.get("highlight"))
    rf = font(H1, (140 if tight else 170) if c.reel else (124 if tight else 150))
    rank_txt = f"#{r['rank']}"
    d.text((x - 6, c.y - 40), rank_txt, font=rf, fill=c.acc)
    rw = rf.getlength(rank_txt)
    tf = font(BODYS, 24)
    tag = r.get("tag") or "TRENDING"
    tw = tf.getlength(tag)
    ty = c.y + (18 if tight else 30)
    _shape(c.img, (x + rw + 26, ty, x + rw + 26 + tw + 40, ty + 50), None, radius=25, outline=c.acc, width=2)
    _shape(c.img, (x + rw + 28, ty + 2, x + rw + 24 + tw + 40, ty + 48), PANEL, radius=23)
    d.text((x + rw + 46 + tw / 2, ty + 25), tag, font=tf, fill=c.acc, anchor="mm")
    if r.get("breakout") and r["breakout"] >= 1.5:
        bt = f"{r['breakout']:.1f}x their usual"
        bf = font(BODYS, 24)
        bx = x + rw + 26 + tw + 56
        bw = bf.getlength(bt) + 40
        if bx + bw <= c.x1:
            _shape(c.img, (bx, ty, bx + bw, ty + 50), mix(PANEL, c.acc, 0.85), radius=25)
            d.text((bx + bw / 2, ty + 25), bt, font=bf, fill=BG_TOP, anchor="mm")
    c.y += (145 if tight else 175) if c.reel else (124 if tight else 150)

    # creator row
    av = 104
    if ch.show_avatars:
        _shape(c.img, (x - 4, c.y - 4, x + av + 4, c.y + av + 4), c.acc, kind="ellipse")
        c.img.paste(a := avatar(r.get("avatar_url"), r["username"], av, c.acc), (x, c.y), a)
        tx = x + av + 26
    else:
        tx = x
    hf, _ = fit(f"@{r['username']}", H1, [40, 34, 30], c.x1 - tx, 1)
    d.text((tx, c.y + 8), f"@{r['username']}", font=hf, fill=WHITE)
    sub = f"{r['name']}  ·  {fmt_num(r['followers'], ch.number_style)} followers"
    sf, sl = fit(sub, BODYF, [28, 25], c.x1 - tx, 1)
    d.text((tx, c.y + 60), sl[0], font=sf, fill=MUTED)
    c.y += av + ((44 if tight else 70) if c.reel else (34 if tight else 48))

    # stats panel + footer anchored to bottom
    page = f"{idx + 1} / {total}" if not c.reel else ""
    stats_bottom = c.footer(f"Full reel: @{r['username']} ki profile", page)
    ph = 150
    py0 = stats_bottom - ph
    _shape(c.img, (x, py0, c.x1, stats_bottom), PANEL, radius=28, outline=LINE, width=2)
    views_label = "VIEWS*" if r.get("views_estimated") else "VIEWS"
    stats = [(fmt_num(r["views_eff"], ch.number_style), views_label),
             (fmt_num(r["likes"], ch.number_style) if r.get("likes") is not None else "hidden", "LIKES"),
             (fmt_num(r["comments"], ch.number_style), "COMMENTS")]
    cw = (c.x1 - x) / 3
    for i, (val, lab) in enumerate(stats):
        cx = x + cw * i + cw / 2
        d.text((cx, py0 + 62), val, font=font(H1, 52), fill=WHITE if i else c.acc, anchor="mm")
        d.text((cx, py0 + 112), lab, font=font(BODYS, 22), fill=MUTED, anchor="mm")
        if i:
            d.line((x + cw * i, py0 + 30, x + cw * i, stats_bottom - 30), fill=LINE, width=2)

    # "why it's hot" pulse row
    age = r.get("age_h") or 1
    vel = r["views_eff"] / max(age, 1)
    age_txt = f"{int(age)} ghante pehle" if age >= 1 else "abhi abhi"
    pulse = f"Posted {age_txt}   ·   {fmt_num(vel, ch.number_style)} views / ghanta"
    pf = font(BODYM, 27)
    py_pulse = py0 - 62
    _shape(c.img, (x, py_pulse + 8, x + 16, py_pulse + 24), c.acc, kind="ellipse")
    d.text((x + 30, py_pulse), pulse, font=pf, fill=BODY)
    py0 = py_pulse - 10

    # KEY HIGHLIGHT box (from the reel's transcript when we have it, else caption)
    if r.get("highlight"):
        pad, bar = 30, 8
        qf_size = 40 if c.reel else 35
        qfnt, qlines = fit(r["highlight"], H2, [qf_size, qf_size - 4] if c.reel else [35, 32, 30],
                           maxw - pad * 2 - bar, 3 if c.reel else 2)
        lh = int(qfnt.size * 1.3)
        bh = pad + 30 + 16 + lh * len(qlines) + pad - 6
        by1 = py0 - 18
        by0 = by1 - bh
        _shape(c.img, (x, by0, c.x1, by1), mix(PANEL, c.acc, 0.10), radius=24, outline=mix(PANEL, c.acc, 0.45), width=2)
        _shape(c.img, (x + 14, by0 + 22, x + 14 + bar, by1 - 22), c.acc, radius=4)
        label = "KEY HIGHLIGHT" + ("  ·  REEL SE" if r.get("highlight_from_video") else "")
        lx = x + 14 + bar + 24
        d.text((lx, by0 + pad - 4), label, font=font(BODYS, 22), fill=c.acc)
        # oversized faded quote mark, top-right
        d.text((c.x1 - 30, by0 - 6), "”", font=font(H1, 120), fill=mix(PANEL, c.acc, 0.35), anchor="ra")
        draw_lines(d, lx, by0 + pad + 30 + 10, qlines, qfnt, WHITE, 1.3)
        py0 = by0 - 6

    # headline + summary in the remaining space
    avail = py0 - (26 if tight else 50) - c.y
    hl_sizes = [76, 68, 60, 54] if c.reel else [74, 66, 58, 52]
    if r.get("highlight") and not c.reel:  # carousel is tighter once the highlight box is in
        hl_sizes = [66, 60, 54, 50]
    max_hl = 3 if avail > 330 else 2
    hfnt, hlines = fit(r.get("headline") or "", H1, hl_sizes, maxw, max_hl)
    yy = draw_lines(d, x, c.y, hlines, hfnt, WHITE, 1.16)
    yy += 20
    bsize = (42 if c.reel else 38) if r.get("highlight") else (42 if c.reel else 40)
    max_body = int((avail - (yy - c.y)) / (bsize * 1.42))
    if max_body >= 1:
        sfnt, blines = fit(r.get("summary") or "", BODYF, [bsize, bsize - 4], maxw, min(max_body, 6))
        draw_lines(d, x, yy, blines, sfnt, BODY, 1.42)
    return c.save(path)


def cover_card(ch, copy: dict, reels: list[dict], h, date_label, total, path: Path) -> Path:
    c = Card(ch, h, date_label, 0, total)
    c.header()
    d, x, maxw = c.d, c.x0, c.x1 - c.x0
    d.text((x, c.y), f"TOP {len(reels)} REELS  ·  {date_label}", font=font(BODYS, 28), fill=c.acc)
    c.y += 60
    tf, tl = fit(copy.get("cover_title", ""), H1, [108, 96, 86, 76], maxw, 3)
    c.y = draw_lines(d, x, c.y, tl, tf, WHITE, 1.08) + 18
    if copy.get("cover_subtitle"):
        sf, sl = fit(copy["cover_subtitle"], BODYF, [40, 36], maxw, 2)
        c.y = draw_lines(d, x, c.y, sl, sf, BODY, 1.35) + 10

    cta = "Swipe karo  →" if not c.reel else "Poora din, ek reel mein"
    list_bottom = c.bottom - 30
    f = font(BODYS, 34)
    _shape(c.img, (x, list_bottom - 76, x + f.getlength(cta) + 64, list_bottom), c.acc, radius=38)
    d.text((x + 32, list_bottom - 38), cta, font=f, fill=BG_TOP, anchor="lm")

    # teaser rows (top 3)
    rows = reels[:3]
    row_h, gap = 132, 18
    y = list_bottom - 76 - 46 - len(rows) * (row_h + gap) + gap
    y = max(y, c.y + 30)
    for r in rows:
        _shape(c.img, (x, y, c.x1, y + row_h), PANEL, radius=26, outline=LINE, width=2)
        _shape(c.img, (x + 26, y + 31, x + 96, y + 101), c.acc, kind="ellipse")
        d.text((x + 61, y + 67), str(r["rank"]), font=font(H1, 36), fill=BG_TOP, anchor="mm")
        tx = x + 122
        d.text((tx, y + 22), f"@{r['username']}", font=font(BODYS, 26), fill=c.acc)
        hf, hl = fit(r.get("headline", ""), H2, [34, 30], c.x1 - tx - 28, 1)
        d.text((tx, y + 62), hl[0], font=hf, fill=WHITE)
        y += row_h + gap
    return c.save(path)


def outro_card(ch, reels: list[dict], h, date_label, total, path: Path) -> Path:
    c = Card(ch, h, date_label, total - 1, total)
    c.header()
    d, x, maxw = c.d, c.x0, c.x1 - c.x0
    c.y += 40 if not c.reel else 120
    tf, tl = fit("Kal phir milte hain.", H1, [104, 92], maxw, 2)
    c.y = draw_lines(d, x, c.y, tl, tf, WHITE, 1.08) + 20
    sf, sl = fit(f"Har roz {ch.tagline.lower()} - top reels, ek swipe mein.", BODYF, [40, 36], maxw, 3)
    c.y = draw_lines(d, x, c.y, sl, sf, BODY, 1.35) + 40
    f = font(H1, 40)
    label = f"Follow @{ch.ig_handle}"
    lw = min(f.getlength(label) + 70, maxw)
    _shape(c.img, (x, c.y, x + lw, c.y + 92), c.acc, radius=46)
    d.text((x + lw / 2, c.y + 46), label, font=f, fill=BG_TOP, anchor="mm")
    c.y += 150
    d.text((x, c.y), "AAJ KE CREATORS", font=font(BODYS, 24), fill=MUTED)
    c.y += 44
    handles = "   ".join(f"@{r['username']}" for r in reels)
    cf, cl = fit(handles, BODYM, [30, 27], maxw, 4)
    c.y = draw_lines(d, x, c.y, cl, cf, c.acc, 1.5)
    if ch.disclaimer:
        df, dl = fit(ch.disclaimer, BODYF, [24, 22], maxw, 4)
        draw_lines(d, x, c.bottom - 30 - len(dl) * int(df.size * 1.4), dl, df, MUTED, 1.4)
    return c.save(path)


def render_all(ch: Channel, copy: dict, reels: list[dict], date_label: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    res = {}
    for kind, h in (("carousel", 1350),):   # reel scenes come from reel_scene_* (video v2)
        total = len(reels) + 2
        paths = [cover_card(ch, copy, reels, h, date_label, total, out / f"{kind}_00_cover.jpg")]
        for i, r in enumerate(reels, 1):
            paths.append(item_card(ch, r, h, date_label, i, total, out / f"{kind}_{i:02d}.jpg"))
        paths.append(outro_card(ch, reels, h, date_label, total, out / f"{kind}_{total - 1:02d}_outro.jpg"))
        res[kind] = paths
    return res


# ====================================================================== reel v2 scenes
# 1080x1920 frames for the motion reel. Text-light on purpose: the spoken voiceover is shown as
# big word-by-word captions inside CAPTION ZONE, the way trending explainer reels look.
# Instagram's UI covers roughly the bottom 360px and the right 120px, so content stays clear of them.
RH = 1920
SAFE_BOTTOM = RH - 380


def _stat_pills(c: Card, items: list[tuple[str, str]], y: int, highlight_first=True):
    x = c.x0
    for i, (val, lab) in enumerate(items):
        vf, lf = font(H1, 40), font(BODYS, 22)
        w = vf.getlength(val) + lf.getlength(lab) + 64
        if x + w > c.x1:
            break
        fill = c.acc if (i == 0 and highlight_first) else PANEL
        _shape(c.img, (x, y, x + w, y + 76), fill, radius=38, outline=None if fill == c.acc else LINE, width=2)
        col = BG_TOP if fill == c.acc else WHITE
        c.d.text((x + 26, y + 38), val, font=vf, fill=col, anchor="lm")
        c.d.text((x + 26 + vf.getlength(val) + 12, y + 40), lab, font=lf, fill=col if fill == c.acc else MUTED, anchor="lm")
        x += w + 14


def reel_scene_item(ch, r, date_label, idx, total) -> tuple[Image.Image, tuple[int, int]]:
    c = Card(ch, RH, date_label, idx, total)
    c.header()
    d, x, maxw = c.d, c.x0, c.x1 - c.x0
    rf = font(H1, 150)
    rank_txt = f"#{r['rank']}"
    d.text((x - 6, c.y - 36), rank_txt, font=rf, fill=c.acc)
    rw = rf.getlength(rank_txt)
    tag = r.get("tag") or "TRENDING"
    tf = font(BODYS, 24)
    tw = tf.getlength(tag)
    ty = c.y + 24
    _shape(c.img, (x + rw + 26, ty, x + rw + 66 + tw, ty + 50), PANEL, radius=25, outline=c.acc, width=2)
    d.text((x + rw + 46 + tw / 2, ty + 25), tag, font=tf, fill=c.acc, anchor="mm")
    c.y += 150
    av = 96
    if ch.show_avatars:
        _shape(c.img, (x - 4, c.y - 4, x + av + 4, c.y + av + 4), c.acc, kind="ellipse")
        a = avatar(r.get("avatar_url"), r["username"], av, c.acc)
        c.img.paste(a, (x, c.y), a)
        tx = x + av + 24
    else:
        tx = x
    hf, _ = fit(f"@{r['username']}", H1, [40, 34], c.x1 - tx, 1)
    d.text((tx, c.y + 6), f"@{r['username']}", font=hf, fill=WHITE)
    d.text((tx, c.y + 56), f"{fmt_num(r['followers'], ch.number_style)} followers", font=font(BODYF, 28), fill=MUTED)
    c.y += av + 44
    hfnt, hl = fit(r.get("headline") or "", H1, [70, 62, 56], maxw, 3)
    c.y = draw_lines(d, x, c.y, hl, hfnt, WHITE, 1.14)
    # stats pills pinned above Instagram's UI
    pills = [(fmt_num(r["views_eff"], ch.number_style), "views")]
    if r.get("breakout") and r["breakout"] >= 1.5:
        pills.append((f"{r['breakout']:.1f}x", "usual"))
    pills.append((fmt_num(r["comments"], ch.number_style), "comments"))
    _stat_pills(c, pills, SAFE_BOTTOM - 80)
    return c.img, (c.y + 40, SAFE_BOTTOM - 110)


def reel_scene_cover(ch, copy, reels, date_label, total) -> tuple[Image.Image, tuple[int, int]]:
    c = Card(ch, RH, date_label, 0, total)
    c.header()
    d, x, maxw = c.d, c.x0, c.x1 - c.x0
    d.text((x, c.y), f"TOP {len(reels)}  ·  {date_label}", font=font(BODYS, 32), fill=c.acc)
    c.y += 64
    tf, tl = fit(copy.get("cover_title", ""), H1, [116, 104, 92], maxw, 3)
    c.y = draw_lines(d, x, c.y, tl, tf, WHITE, 1.06)
    # avatar stack of today's creators - instant "who's in it" signal
    av, ov = 92, 58
    ax = x
    for r in reels[:6]:
        _shape(c.img, (ax - 4, SAFE_BOTTOM - av - 4, ax + av + 4, SAFE_BOTTOM + 4), BG_BOT, kind="ellipse")
        a = avatar(r.get("avatar_url"), r["username"], av, c.acc)
        c.img.paste(a, (ax, SAFE_BOTTOM - av), a)
        ax += ov
    d.text((ax + 50, SAFE_BOTTOM - av / 2), f"+ {len(reels)} creators", font=font(BODYM, 30), fill=BODY, anchor="lm")
    return c.img, (c.y + 50, SAFE_BOTTOM - av - 40)


def reel_scene_outro(ch, reels, date_label, total) -> tuple[Image.Image, tuple[int, int]]:
    c = Card(ch, RH, date_label, total - 1, total)
    c.header()
    d, x, maxw = c.d, c.x0, c.x1 - c.x0
    f = font(H1, 46)
    label = f"Follow @{ch.ig_handle}"
    lw = min(f.getlength(label) + 80, maxw)
    _shape(c.img, (x, c.y, x + lw, c.y + 104), c.acc, radius=52)
    d.text((x + lw / 2, c.y + 52), label, font=f, fill=BG_TOP, anchor="mm")
    c.y += 150
    d.text((x, c.y), "AAJ KE CREATORS", font=font(BODYS, 24), fill=MUTED)
    c.y += 44
    cf, cl = fit("   ".join(f"@{r['username']}" for r in reels), BODYM, [32, 28], maxw, 3)
    c.y = draw_lines(d, x, c.y, cl, cf, c.acc, 1.45)
    if ch.disclaimer:
        df, dl = fit(ch.disclaimer, BODYF, [24, 22], maxw, 3)
        draw_lines(d, x, SAFE_BOTTOM - len(dl) * int(df.size * 1.4), dl, df, MUTED, 1.4)
    return c.img, (c.y + 50, SAFE_BOTTOM - 150)
