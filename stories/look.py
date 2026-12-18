"""Once Upon a Lesson reel look: "Raat ki Kahani" (a story told at night).

Warm ink-brown backdrop with a lamp glow, film grain and a vignette; a quiet masthead
(brand, series title in serif italic, part chip, 4 progress segments); spoken words as big
captions. Each part = hook card -> (recap) -> story scenes -> cliffhanger or moral -> end card.
Instagram hides ~the bottom 400px and the right ~110px, so text stays above SAFE_BOTTOM.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from bot.design import ANTON, SANS_SB, SERIF_B, SERIF_I, grain, tracked
from bot.render import fit, font, hex2rgb, mix

W, H = 1080, 1920
SAFE_BOTTOM = H - 400
M = 84
CREAM = (246, 238, 224)
MUTED = (176, 160, 140)
BG_TOP, BG_BOT = (20, 14, 11), (8, 6, 6)
CAPTION_ZONE = (1020, 1400)


def _layer(img: Image.Image, x, y, anim="up", delay=0.0, dur=0.45) -> dict:
    return {"img": np.asarray(img), "x": int(x), "y": int(y), "anim": anim, "delay": delay, "dur": dur}


def _rgba(w, h):
    img = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


@lru_cache(maxsize=16)
def _base(accent: tuple, glow_y: float, seed: int) -> Image.Image:
    col = Image.new("RGB", (1, H))
    for y in range(H):
        col.putpixel((0, y), mix(BG_TOP, BG_BOT, y / H))
    bg = col.resize((W, H))
    q = Image.new("RGB", (W // 4, H // 4), (0, 0, 0))
    qd = ImageDraw.Draw(q)
    cy = int(H // 4 * glow_y)
    qd.ellipse((W // 8 - 150, cy - 150, W // 8 + 150, cy + 150), fill=mix((0, 0, 0), accent, 0.34))
    qd.ellipse((W // 4 - 40, cy + 60, W // 4 + 160, cy + 260), fill=mix((0, 0, 0), accent, 0.12))
    q = q.filter(ImageFilter.GaussianBlur(46)).resize((W, H), Image.BILINEAR)
    a = np.clip(np.asarray(bg).astype(np.int16) + np.asarray(q).astype(np.int16), 0, 255).astype(np.uint8)
    yy, xx = np.mgrid[0:H, 0:W]
    v = 1 - 0.55 * (((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H * 0.45) / (H * 0.7)) ** 2)
    a = (a * np.clip(v, 0.35, 1)[..., None]).astype(np.uint8)
    return grain(Image.fromarray(a), amount=9, seed=seed)


def _masthead(img: Image.Image, title: str, part: int, total: int, accent: tuple) -> None:
    d = ImageDraw.Draw(img)
    y = 150
    tracked(d, (M, y), "ONCE UPON A LESSON", font(SANS_SB, 26), MUTED, 0.32)
    chip = f"PART {part}/{total}"
    cf = font(SANS_SB, 26)
    cw = sum(cf.getlength(c) for c in chip) + 26 * 0.18 * (len(chip) - 1)
    x1 = W - 110
    d.rounded_rectangle((x1 - cw - 36, y - 12, x1, y + 44), radius=28, outline=accent, width=3)
    tracked(d, (x1 - 18, y), chip, cf, accent, 0.18, anchor_right=True)
    tf, tl = fit(title, SERIF_I, [64, 56, 50], W - 2 * M - 110, 2)
    yy = y + 70
    for line in tl:
        d.text((M, yy), line, font=tf, fill=CREAM)
        yy += int(tf.size * 1.12)
    seg_w = (W - 2 * M - 110 - 3 * 14) / 4
    for i in range(4):
        x0 = M + i * (seg_w + 14)
        d.rounded_rectangle((x0, yy + 18, x0 + seg_w, yy + 26), radius=4,
                            fill=accent if i < part else mix(BG_TOP, CREAM, 0.16))


def _ornament(img: Image.Image, glyph: str, accent: tuple, size=900, y=520, alpha=0.10) -> None:
    lay, d = _rgba(W, H)
    f = font(SERIF_B, size)
    d.text((W // 2, y), glyph, font=f, fill=mix((0, 0, 0), accent, 1.0) + (int(255 * alpha),), anchor="mm")
    img.paste(lay, (0, 0), lay)


def _diya(img: Image.Image, accent: tuple, cx=W // 2, cy=700, scale=1.0) -> None:
    """A small oil lamp with a soft flame glow: the page's signature motif for story scenes."""
    k = scale
    glow = Image.new("RGB", (W // 4, H // 4), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gx, gy = cx // 4, int(cy - 95 * k) // 4
    gd.ellipse((gx - 70 * k, gy - 80 * k, gx + 70 * k, gy + 60 * k), fill=mix((0, 0, 0), accent, 0.55))
    glow = glow.filter(ImageFilter.GaussianBlur(28)).resize((W, H), Image.BILINEAR)
    a = np.clip(np.asarray(img).astype(np.int16) + np.asarray(glow).astype(np.int16), 0, 255).astype(np.uint8)
    img.paste(Image.fromarray(a))
    lay, d = _rgba(W, H)
    body = mix((40, 26, 18), accent, 0.35)
    d.chord((cx - 120 * k, cy - 70 * k, cx + 120 * k, cy + 70 * k), 0, 180, fill=body + (255,))
    d.polygon([(cx + 110 * k, cy), (cx + 175 * k, cy - 22 * k), (cx + 150 * k, cy + 12 * k)], fill=body + (255,))
    d.ellipse((cx - 120 * k, cy - 14 * k, cx + 120 * k, cy + 14 * k), fill=mix(body, (0, 0, 0), 0.35) + (255,))
    fx, fy = cx + 140 * k, cy - 30 * k
    d.polygon([(fx, fy - 120 * k), (fx - 28 * k, fy - 30 * k), (fx, fy), (fx + 28 * k, fy - 30 * k)],
              fill=mix(accent, (255, 240, 200), 0.45) + (255,))
    d.ellipse((fx - 28 * k, fy - 58 * k, fx + 28 * k, fy + 2 * k), fill=mix(accent, (255, 240, 200), 0.45) + (255,))
    d.ellipse((fx - 12 * k, fy - 40 * k, fx + 12 * k, fy - 4 * k), fill=(255, 248, 228, 255))
    lay = lay.filter(ImageFilter.GaussianBlur(1.2))
    img.paste(lay, (0, 0), lay)


def _text_block(text: str, face: str, sizes: list[int], max_w: int, max_lines: int, fill, spacing=1.14,
                align="left") -> Image.Image:
    f, lines = fit(text, face, sizes, max_w, max_lines)
    lh = int(f.size * spacing)
    img, d = _rgba(max_w + 20, lh * len(lines) + f.size // 3)
    for i, line in enumerate(lines):
        x = 0 if align == "left" else (max_w - f.getlength(line)) / 2
        d.text((x, i * lh), line, font=f, fill=fill + (255,))
    return img


def scene(kind: str, series: dict, part: int, total: int, cap: str = "", say: str = "", text: str = "",
          next_part: int | None = None) -> dict:
    """kind: hook | recap | story | cliff | moral | end."""
    acc = hex2rgb(series.get("accent", "#E8B04B"))
    seed = (hash(series["id"]) + part * 7 + len(kind)) % 997
    bg = _base(acc, 0.30 if kind in ("hook", "end") else 0.42, seed).copy()
    _masthead(bg, series["title"], part, total, acc)
    layers, zone, caption = [], CAPTION_ZONE, cap

    if kind == "hook":
        # the cover / thumbnail: the hook in big serif, no running captions
        block = _text_block(text or cap, SERIF_B, [96, 88, 80, 72, 64], W - 2 * M - 40, 6, CREAM, 1.12)
        y = max(560, (SAFE_BOTTOM + 420 - block.height) // 2 - 60)
        d = ImageDraw.Draw(bg)
        d.rectangle((M, y - 40, M + 90, y - 32), fill=acc)
        bg.paste(block, (M, y), block)  # static, so frame 0 (the thumbnail) is complete
        caption = ""
    elif kind == "recap":
        lay = _text_block("PICHHLE PART MEIN", SANS_SB, [30], 600, 1, acc)
        layers.append(_layer(lay, M, 640, "fade", 0.05, 0.3))
        _ornament(bg, "\u201c", acc, 700, 760, 0.08)
    elif kind == "story":
        _diya(bg, acc, W // 2 - 60, 760, 1.0)
    elif kind == "cliff":
        _ornament(bg, "?", acc, 1100, 700, 0.12)
        lay = _text_block("AB AAGE KYA?", SANS_SB, [30], 600, 1, acc)
        layers.append(_layer(lay, M, 640, "fade", 0.1, 0.3))
    elif kind == "moral":
        lab = _text_block("KAHANI KI SEEKH", SANS_SB, [30], 600, 1, acc)
        layers.append(_layer(lab, M, 600, "fade", 0.05, 0.3))
        block = _text_block(text or cap, SERIF_I, [84, 76, 68, 60], W - 2 * M - 40, 5, CREAM, 1.12)
        layers.append(_layer(block, M, 680, "up", 0.15, 0.6))
        zone = (680 + block.height + 120, SAFE_BOTTOM - 20)
        caption = ""
    elif kind == "end":
        d = ImageDraw.Draw(bg)
        if next_part:
            big, sub = f"PART {next_part}", "kal shaam 7 baje"
        else:
            big, sub = "NAYI KAHANI", "kal shaam 7 baje"
        bf = font(ANTON, 200 if next_part else 150)
        d.text((W // 2, 820), big, font=bf, fill=acc, anchor="mm")
        d.text((W // 2, 990), sub, font=font(SERIF_I, 72), fill=CREAM, anchor="mm")
        tracked(d, (W // 2 - 230, 1110), "FOLLOW KARO, MISS NA HO", font(SANS_SB, 30), MUTED, 0.2)
        caption = ""
    return {"bg": bg, "layers": layers, "zone": zone, "vo": say, "caption": caption}


def build_scenes(series: dict, part_idx: int) -> list[dict]:
    parts = series["parts"]
    total = len(parts)
    p = parts[part_idx]
    n = part_idx + 1
    sc = [scene("hook", series, n, total, p["hook"]["cap"], p["hook"]["say"])]
    if p.get("recap"):
        sc.append(scene("recap", series, n, total, p["recap"]["cap"], p["recap"]["say"]))
    for s in p["scenes"]:
        sc.append(scene("story", series, n, total, s["cap"], s["say"]))
    if p.get("moral"):
        sc.append(scene("moral", series, n, total, p["moral"]["cap"], p["moral"]["say"]))
    if p.get("cliff"):
        sc.append(scene("cliff", series, n, total, p["cliff"]["cap"], p["cliff"]["say"]))
    nxt = n + 1 if n < total else None
    end_say = (f"पार्ट {['', 'एक', 'दो', 'तीन', 'चार', 'पाँच'][nxt]}, कल शाम सात बजे। फ़ॉलो कर लो, ताकि छूटे नहीं।"
               if nxt else "नई कहानी, कल शाम सात बजे। फ़ॉलो कर लो, ताकि छूटे नहीं।")
    sc.append(scene("end", series, n, total, "", end_say, next_part=nxt))
    return sc
