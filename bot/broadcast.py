"""REEL = "The Broadcast". Each scene is a static background + animated layers, composed per frame in video.py.

Layer anims: "up" (rise + fade), "left" (slide in from left), "fade", "scale" (pop).
Scene extras: ticker (scrolling news band), counter (number counting up).
Instagram covers ~bottom 380px and right ~120px of a reel, so everything lives above SAFE_BOTTOM.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from .design import (ANTON, CREAM, INK, INK_2, INK_3, MUTED_D, RED, SANS, SANS_M, SANS_SB, SERIF_B, SERIF_I, M, Theme,
                     W, block_h, cap_bottom, grain, tracked)
from .fmt import fmt_num
from .render import _shape, avatar, fit, font, mix

H = 1920
SAFE_BOTTOM = H - 400
TICKER_Y, TICKER_H = SAFE_BOTTOM - 70, 66
RIGHT = W - 110          # keep clear of Instagram's right-hand action rail


def _rgba(w, h) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _layer(img: Image.Image, x, y, anim="up", delay=0.0, dur=0.38) -> dict:
    return {"img": np.asarray(img), "x": int(x), "y": int(y), "anim": anim, "delay": delay, "dur": dur}


def _bg(th: Theme, idx: int, total: int, numeral: str | None, solid=False) -> Image.Image:
    img = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(img)
    if numeral:  # giant numeral bleeding off the right edge - the scene's signature graphic
        nf = font(ANTON, 1150 if len(numeral) <= 2 else 900)
        nw = nf.getlength(numeral)
        x, y = W - nw * 0.78, 360
        if solid:
            d.text((x, y), numeral, font=nf, fill=mix(INK, th.acc, 0.16))
        else:
            d.text((x, y), numeral, font=nf, fill=INK, stroke_width=4, stroke_fill=mix(INK, th.acc, 0.34))
    # soft vignette glow top-left
    glow = Image.new("RGB", (W // 4, H // 4), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-80, -60, 160, 140), fill=mix((0, 0, 0), th.acc, 0.22))
    from PIL import ImageFilter
    glow = glow.filter(ImageFilter.GaussianBlur(30)).resize((W, H))
    img = Image.fromarray(np.clip(np.asarray(img, np.int16) + np.asarray(glow, np.int16), 0, 255).astype(np.uint8))
    img = grain(img, 5, seed=idx + 3)
    d = ImageDraw.Draw(img)
    # progress segments
    gap = 8
    seg = (RIGHT - M - gap * (total - 1)) / total
    for i in range(total):
        sx = M + i * (seg + gap)
        _shape(img, (sx, 132, sx + seg, 140), th.acc if i <= idx else INK_3, radius=4)
    # broadcast bug
    _shape(img, (M, 184, M + 14, 198), RED, kind="ellipse")
    tracked(d, (M + 26, 178), "LIVE", font(SANS_SB, 22), RED, 0.16)
    d.text((M + 100, 170), "The Finance Post", font=font(SERIF_B, 38), fill=CREAM)
    d.line((M, 238, RIGHT, 238), fill=INK_3, width=2)
    # ticker base: LIVE block
    _shape(img, (M, TICKER_Y, RIGHT, TICKER_Y + TICKER_H), INK_2, radius=14)
    _shape(img, (M, TICKER_Y, M + 150, TICKER_Y + TICKER_H), th.acc, radius=14)
    d.rectangle((M + 136, TICKER_Y, M + 150, TICKER_Y + TICKER_H), fill=th.acc)
    tracked(d, (M + 26, TICKER_Y + 18), "TODAY", font(SANS_SB, 24), INK, 0.12)
    return img


def _ticker(items: list[str], th: Theme) -> dict:
    f = font(SANS_SB, 28)
    text = "     ●     ".join(items) + "     ●     "
    w = int(f.getlength(text)) + 4
    img, d = _rgba(w * 2, TICKER_H)
    for k in range(2):
        d.text((k * w, TICKER_H / 2), text, font=f, fill=CREAM, anchor="lm")
    return {"img": np.asarray(img), "period": w, "y": TICKER_Y, "x0": M + 166, "x1": RIGHT - 16, "speed": 120}


def _headline_layers(text: str, x: int, y: int, maxw: int, sizes, max_lines: int, delay0: float, fill=CREAM):
    for size in sizes:
        f, lines = fit(text.upper(), ANTON, [size], maxw, max_lines)
        if not lines[-1].endswith("…"):
            break
    step = int(cap_bottom(f) * 1.04)
    layers = []
    for i, ln in enumerate(lines):
        img, d = _rgba(f.getlength(ln) + 10, cap_bottom(f) + 12)
        d.text((0, 0), ln, font=f, fill=fill)
        layers.append(_layer(img, x, y + i * step, "up", delay0 + 0.07 * i))
    return layers, y + block_h(f, len(lines), 1.04)


def _strap(th: Theme, r: dict) -> Image.Image:
    """Broadcast lower-third: accent name block + dark meta block."""
    av = 76
    nf, mf = font(SANS_SB, 36), font(SANS_SB, 22)
    handle = f"@{r['username']}"
    meta = f"{fmt_num(r['followers'], th.ch.number_style)} FOLLOWERS"
    w1 = av + 40 + nf.getlength(handle) + 30
    w2 = mf.getlength(meta) + mf.size * 0.14 * len(meta) + 56
    img, d = _rgba(min(w1 + w2, RIGHT - M), 96)
    _shape(img, (0, 0, img.width, 96), INK_2, radius=18)
    _shape(img, (0, 0, w1 + 18, 96), th.acc, radius=18)
    a = avatar(r.get("avatar_url"), r["username"], av, th.acc)
    img.paste(a, (10, 10), a)
    d.text((av + 26, 48), handle, font=nf, fill=INK, anchor="lm")
    tracked(d, (w1 + 26, 36), meta, mf, CREAM, 0.14)
    return img


def scene_item(th: Theme, r: dict, idx: int, total: int) -> dict:
    bg = _bg(th, idx, total, f"{r['rank']:02d}")
    layers = []
    y = 300
    strap = _strap(th, r)
    layers.append(_layer(strap, M, y, "left", 0.0, 0.42))
    y += 96 + 46
    kick_parts = [f"NO. {r['rank']:02d}", (r.get("tag") or "TRENDING").upper(), f"{int(r.get('age_h') or 1)}H AGO"]
    kf = font(SANS_SB, 26)
    kimg, kd = _rgba(RIGHT - M, 40)
    tracked(kd, (0, 4), "  ·  ".join(kick_parts), kf, th.acc, 0.14)
    layers.append(_layer(kimg, M, y, "up", 0.12))
    y += 58
    hl, y = _headline_layers(r.get("headline") or "", M, y, RIGHT - M, (128, 116, 104, 94, 84, 76), 3, 0.2)
    layers += hl
    y += 26
    if r.get("why"):  # the "so what" line, in the editorial serif
        wf, wl = fit(r["why"], SERIF_I, [46, 42, 38], RIGHT - M - 36, 2)
        wimg, wd = _rgba(RIGHT - M, int(wf.size * 1.25) * len(wl) + 10)
        wd.rectangle((0, 6, 6, wimg.height - 6), fill=th.acc)
        for k, ln in enumerate(wl):
            wd.text((30, k * int(wf.size * 1.25)), ln, font=wf, fill=(226, 220, 210))
        layers.append(_layer(wimg, M, y, "up", 0.42))
        y += wimg.height + 26
    else:
        y += 18
    counter = {"value": float(r["views_eff"]), "x": M, "y": y, "delay": 0.5, "dur": 0.9,
               "font": ANTON, "size": 120, "fill": th.acc, "label": "VIEWS", "style": th.ch.number_style}
    cf = font(ANTON, 120)
    vw = cf.getlength(fmt_num(r["views_eff"], th.ch.number_style))
    if r.get("breakout") and r["breakout"] >= 1.5:
        chip_t = f"{r['breakout']:.1f}X THEIR USUAL"
        f2 = font(SANS_SB, 26)
        cw_ = f2.getlength(chip_t) + f2.size * 0.12 * len(chip_t) + 48
        cimg, cd = _rgba(cw_, 58)
        _shape(cimg, (0, 0, cw_, 58), RED, radius=29)
        tracked(cd, (24, 15), chip_t, f2, CREAM, 0.12)
        lab_w = sum(font(SANS_SB, 28).getlength(c_) + 4 for c_ in "VIEWS")   # matches _counter_img label
        cx = min(M + vw + 22 + lab_w + 28, RIGHT - cw_)
        layers.append(_layer(cimg, cx, y + 14, "scale", 1.25, 0.3))
    y += cap_bottom(cf) + 40
    ticker = _ticker([f"{fmt_num(r['views_eff'], th.ch.number_style)} VIEWS",
                      f"{fmt_num(r['likes'], th.ch.number_style)} LIKES" if r.get("likes") is not None else "LIKES HIDDEN",
                      f"{fmt_num(r['comments'], th.ch.number_style)} COMMENTS",
                      f"POSTED {int(r.get('age_h') or 1)}H AGO", f"@{r['username'].upper()}"], th)
    return {"bg": bg, "layers": layers, "counter": counter, "ticker": ticker, "zone": (y, TICKER_Y - 30)}


def scene_cover(th: Theme, copy: dict, reels: list[dict], date_label: str, total: int, edition: int = 1) -> dict:
    bg = _bg(th, 0, total, None)
    layers = []
    y = 300
    kimg, kd = _rgba(RIGHT - M, 40)
    tracked(kd, (0, 4), f"EP {edition:02d}  ·  {date_label}  ·  TODAY'S LEAD", font(SANS_SB, 28), th.acc, 0.14)
    layers.append(_layer(kimg, M, y, "fade", 0.0))
    y += 70
    title = copy.get("cover_title") or f"Aaj ke Top {len(reels)} Reels"
    hl, y = _headline_layers(title, M, y, RIGHT - M, (176, 156, 140, 124, 110), 4, 0.08)
    layers += hl
    y += 48
    # avatar stack
    av, ov = 96, 62
    simg, sd = _rgba(ov * min(len(reels), 6) + av + 320, av + 8)
    ax = 0
    for r in reels[:6]:
        _shape(simg, (ax, 0, ax + av + 8, av + 8), INK, kind="ellipse")
        a = avatar(r.get("avatar_url"), r["username"], av, th.acc)
        simg.paste(a, (ax + 4, 4), a)
        ax += ov
    sd.text((ax + av - ov + 34, (av + 8) / 2), f"{len(reels)} stories inside", font=font(SANS_SB, 34), fill=CREAM, anchor="lm")
    layers.append(_layer(simg, M, y, "left", 0.45, 0.45))
    y += av + 60
    ticker = _ticker([f"@{r['username'].upper()}" for r in reels], th)
    return {"bg": bg, "layers": layers, "counter": None, "ticker": ticker, "zone": (y, TICKER_Y - 30)}


def scene_outro(th: Theme, reels: list[dict], total: int, edition: int = 1) -> dict:
    bg = _bg(th, total - 1, total, None)
    layers = []
    y = 300
    hl, y = _headline_layers(f"That's episode {edition:02d}.", M, y, RIGHT - M, (150, 136), 2, 0.0)
    layers += hl
    y += 30
    simg, sd = _rgba(RIGHT - M, 70)
    sd.text((0, 0), f"Episode {edition + 1:02d} — kal shaam 7 baje.", font=font(SERIF_I, 50), fill=(214, 208, 198))
    layers.append(_layer(simg, M, y, "up", 0.25))
    y += 110
    f = font(SANS_SB, 40)
    label = f"Follow @{th.ch.ig_handle}"
    lw = f.getlength(label) + 96
    pimg, pd = _rgba(lw, 104)
    _shape(pimg, (0, 0, lw, 104), th.acc, radius=52)
    pd.text((lw / 2, 52), label, font=f, fill=INK, anchor="mm")
    layers.append(_layer(pimg, M, y, "scale", 0.5, 0.35))
    y += 104 + 60
    ticker = _ticker(["CONTRIBUTORS"] + [f"@{r['username'].upper()}" for r in reels], th)
    return {"bg": bg, "layers": layers, "counter": None, "ticker": ticker, "zone": (y, TICKER_Y - 30)}
