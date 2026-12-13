"""The Finance Post - brand system.

Two surfaces, one identity:
  CAROUSEL = "The Daily Edition"  - warm newsprint, masthead, condensed headlines, serif pull-quote, data strip.
  REEL     = "The Broadcast"      - ink black, animated lower-third, kinetic headline, live ticker, count-ups.

Grid: 1080 wide, 72px outer margin, 8px rhythm. Type:
  Anton          - display: headlines, numerals (always UPPERCASE, tight leading)
  Crimson Text   - editorial voice: masthead, pull quotes
  Inter          - UI / body / labels (labels letter-spaced, uppercase)
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .fmt import fmt_num
from .render import _shape, avatar, fit, font, hex2rgb, mix, wrap

# ---------------------------------------------------------------- tokens
W, M = 1080, 72
INK, INK_2, INK_3 = (11, 11, 13), (22, 22, 26), (44, 44, 50)
PAPER, PAPER_2, RULE = (243, 238, 228), (232, 225, 211), (28, 26, 24)
CREAM = (246, 241, 232)
MUTED_P, MUTED_D = (112, 104, 94), (150, 146, 140)
RED = (229, 55, 43)

ANTON, SERIF_B, SERIF_I, SERIF_SBI = "Anton-Regular.ttf", "CrimsonText-Bold.ttf", "CrimsonText-Italic.ttf", "CrimsonText-SemiBoldItalic.ttf"
SANS, SANS_M, SANS_SB = "Inter-Regular.otf", "Inter-Medium.otf", "Inter-SemiBold.otf"


class Theme:
    def __init__(self, ch):
        self.ch = ch
        self.acc = hex2rgb(ch.accent)                 # bright - on ink
        self.acc_ink = mix(self.acc, (0, 0, 0), 0.42)  # deep - on paper


def tracked(d: ImageDraw.ImageDraw, xy, text: str, f, fill, tracking: float = 0.12, anchor_right=False) -> float:
    """Letter-spaced label text. Returns width."""
    sp = f.size * tracking
    w = sum(f.getlength(ch) for ch in text) + sp * (len(text) - 1)
    x, y = xy
    if anchor_right:
        x -= w
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += f.getlength(ch) + sp
    return w


def grain(img: Image.Image, amount: int = 7, seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    a = np.asarray(img).astype(np.int16)
    n = rng.integers(-amount, amount + 1, size=a.shape[:2], dtype=np.int16)[..., None]
    return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8))


def cap_bottom(f) -> int:
    """Real bottom of an uppercase line drawn at y=0 (Anton's box is taller than its point size)."""
    return f.getbbox("HXJ")[3]


def lines_anton(d, x, y, lines, f, fill, lead=1.0) -> int:
    """Draws stacked caps lines; returns the y of the true visual bottom of the block."""
    step = int(cap_bottom(f) * lead)
    for i, ln in enumerate(lines):
        d.text((x, y + i * step), ln, font=f, fill=fill)
    return y + step * (len(lines) - 1) + cap_bottom(f) if lines else y


def block_h(f, n, lead=1.0) -> int:
    return int(cap_bottom(f) * lead) * (n - 1) + cap_bottom(f) if n else 0


def edition_no(state_history_len: int) -> int:
    return state_history_len + 1


def date_long(dt: datetime) -> str:
    return dt.strftime("%A %d %B %Y").upper()


# ============================================================ CAROUSEL - DAILY EDITION
H_C = 1350


def _paper() -> Image.Image:
    img = Image.new("RGB", (W, H_C), PAPER)
    return grain(img, 6)


def _masthead_small(d, th: Theme, right: str):
    d.text((M, 58), "The Finance Post", font=font(SERIF_B, 38), fill=RULE)
    tracked(d, (W - M, 70), right, font(SANS_SB, 19), MUTED_P, 0.14, anchor_right=True)
    d.line((M, 116, W - M, 116), fill=RULE, width=3)
    d.line((M, 123, W - M, 123), fill=RULE, width=1)


def carousel_cover(th: Theme, copy: dict, reels: list[dict], now: datetime, edition: int) -> Image.Image:
    img = _paper()
    d = ImageDraw.Draw(img)
    # masthead
    d.line((M, 70, W - M, 70), fill=RULE, width=1)
    d.line((M, 76, W - M, 76), fill=RULE, width=3)
    mf = font(SERIF_B, 104)
    d.text((W / 2, 150), "The Finance Post", font=mf, fill=RULE, anchor="mm")
    d.line((M, 222, W - M, 222), fill=RULE, width=3)
    d.line((M, 228, W - M, 228), fill=RULE, width=1)
    ef = font(SANS_SB, 18)
    left = f"EPISODE {edition:02d}  ·  THE EVENING EDITION"
    tracked(d, (M, 244), left, ef, MUTED_P, 0.14)
    tracked(d, (W - M, 244), date_long(now), ef, MUTED_P, 0.14, anchor_right=True)

    # kicker + headline
    y = 318
    _shape(img, (M, y + 6, M + 18, y + 24), RED)
    tracked(d, (M + 32, y), "TODAY'S LEAD", font(SANS_SB, 24), RED, 0.16)
    y += 62
    rows = reels[:3]
    row_h = 76
    top = H_C - 96 - 56 - len(rows) * row_h
    sub = copy.get("cover_subtitle") or ""
    sf = font(SANS, 33)
    _, sl = fit(sub, SANS, [33], W - 2 * M, 2) if sub else (None, [])
    sub_h = len(sl) * int(sf.size * 1.38) + (18 if sl else 0)
    room = top - 64 - y - sub_h
    title = (copy.get("cover_title") or f"Aaj ke Top {len(reels)} Reels").upper()
    for size in (176, 160, 146, 132, 118, 104, 92):
        hf, hl = fit(title, ANTON, [size], W - 2 * M, 4)
        if block_h(hf, len(hl), 1.02) <= room and fit(title, ANTON, [size], W - 2 * M, 4)[1][-1][-1] != "…":
            break
    y = lines_anton(d, M, y, hl, hf, RULE, 1.02) + 22
    for ln in sl:
        d.text((M, y), ln, font=sf, fill=(60, 56, 50))
        y += int(sf.size * 1.38)

    # "In this edition" index
    tracked(d, (M, top - 44), "IN THIS EDITION", font(SANS_SB, 20), RULE, 0.16)
    d.line((M, top - 10, W - M, top - 10), fill=RULE, width=2)
    for i, r in enumerate(rows):
        ry = top + i * row_h
        d.text((M, ry + 12), f"{r['rank']:02d}", font=font(ANTON, 42), fill=th.acc_ink)
        d.text((M + 78, ry + 8), f"@{r['username']}", font=font(SANS_SB, 22), fill=MUTED_P)
        tf, tl = fit(r.get("headline", ""), SANS_M, [27, 25], W - 2 * M - 78, 1)
        d.text((M + 78, ry + 36), tl[0], font=tf, fill=RULE)
        d.line((M, ry + row_h - 2, W - M, ry + row_h - 2), fill=PAPER_2, width=2)
    # swipe pill
    sf = font(SANS_SB, 26)
    label = "SWIPE FOR ALL " + str(len(reels))
    lw = sf.getlength(label) + 120
    _shape(img, (W - M - lw, H_C - 98, W - M, H_C - 38), RULE, radius=30)
    tracked(d, (W - M - lw + 32, H_C - 82), label, sf, PAPER, 0.08)
    d.polygon([(W - M - 44, H_C - 76), (W - M - 30, H_C - 68), (W - M - 44, H_C - 60)], fill=PAPER)
    d.text((M, H_C - 68), f"@{th.ch.ig_handle}", font=font(SANS_M, 24), fill=MUTED_P, anchor="lm")
    return img


def carousel_item(th: Theme, r: dict, idx: int, total_items: int) -> Image.Image:
    img = _paper()
    d = ImageDraw.Draw(img)
    _masthead_small(d, th, f"NO. {r['rank']:02d} OF {total_items:02d}")
    maxw = W - 2 * M

    # numeral + kicker/byline block
    nf = font(ANTON, 196)
    num = f"{r['rank']:02d}"
    d.text((M - 6, 146), num, font=nf, fill=th.acc_ink)
    num_bottom = 146 + cap_bottom(nf)
    nx = M + nf.getlength(num) + 30
    ky = 178
    tag = (r.get("tag") or "TRENDING").upper()
    _shape(img, (nx, ky + 6, nx + 16, ky + 22), RED)
    kw = tracked(d, (nx + 28, ky), tag, font(SANS_SB, 22), RED, 0.16)
    if r.get("breakout") and r["breakout"] >= 1.5:
        tracked(d, (nx + 28 + kw + 18, ky), f"·  {r['breakout']:.1f}X THEIR USUAL", font(SANS_SB, 22), th.acc_ink, 0.12)
    by = ky + 52
    av = 64
    a = avatar(r.get("avatar_url"), r["username"], av, th.acc)
    img.paste(a, (int(nx), by), a)
    d.text((nx + av + 16, by + 4), f"@{r['username']}", font=font(SANS_SB, 28), fill=RULE)
    age = int(r.get("age_h") or 1)
    d.text((nx + av + 16, by + 40), f"{fmt_num(r['followers'], th.ch.number_style)} followers  ·  {age}h ago",
           font=font(SANS, 21), fill=MUTED_P)

    # bottom-anchored: footer, data strip
    d.text((M, H_C - 56), f"Full reel  →  @{r['username']}", font=font(SANS_M, 22), fill=MUTED_P, anchor="lm")
    tracked(d, (W - M, H_C - 68), "THE FINANCE POST", font(SANS_SB, 18), MUTED_P, 0.16, anchor_right=True)
    sy1 = H_C - 100
    sy0 = sy1 - 150
    d.line((M, sy0, W - M, sy0), fill=RULE, width=3)
    d.line((M, sy1, W - M, sy1), fill=RULE, width=1)
    stats = [(fmt_num(r["views_eff"], th.ch.number_style), "VIEWS*" if r.get("views_estimated") else "VIEWS"),
             (f"{r['breakout']:.1f}X" if r.get("breakout") else "—", "VS THEIR USUAL"),
             (fmt_num(r["comments"], th.ch.number_style), "COMMENTS")]
    cw = maxw / 3
    vf = font(ANTON, 70)
    for i, (val, lab) in enumerate(stats):
        cx = M + cw * i
        if i:
            d.line((cx, sy0 + 22, cx, sy1 - 22), fill=(200, 192, 178), width=1)
        px = cx + (0 if i == 0 else 28)
        d.text((px, sy0 + 14), val, font=vf, fill=th.acc_ink if i == 0 else RULE)
        tracked(d, (px, sy0 + 14 + cap_bottom(vf) + 12), lab, font(SANS_SB, 17), MUTED_P, 0.14)

    # pull quote (key highlight)
    y_bottom = sy0 - 34
    if r.get("highlight"):
        qf, ql = fit(r["highlight"], SERIF_SBI, [46, 42, 38], maxw - 60, 3)
        lh = int(qf.size * 1.18)
        qh = 34 + lh * len(ql) + 46
        qy0 = y_bottom - qh
        d.rectangle((M, qy0 + 8, M + 6, qy0 + qh - 8), fill=th.acc_ink)
        d.text((M + 40, qy0 - 34), "“", font=font(SERIF_B, 150), fill=mix(PAPER, th.acc_ink, 0.55))
        yy = qy0 + 30
        for ln in ql:
            d.text((M + 40, yy), ln, font=qf, fill=RULE)
            yy += lh
        src = f"— @{r['username']}" + (", in the reel" if r.get("highlight_from_video") else "")
        d.text((M + 40, yy + 4), src, font=font(SANS_M, 22), fill=MUTED_P)
        y_bottom = qy0 - 30

    # headline + deck fill the middle
    y = max(by + av, num_bottom) + 40
    head = (r.get("headline") or "").upper()
    deck_need = (2 * int(31 * 1.4) + 20 if r.get("summary") else 0) + (2 * int(28 * 1.35) + 16 if r.get("why") else 0)
    room = y_bottom - y - deck_need
    for size in (132, 120, 108, 98, 88, 80, 72, 64, 58):
        hf, hl = fit(head, ANTON, [size], maxw, 3)
        if block_h(hf, len(hl), 1.03) <= room and not hl[-1].endswith("…"):
            break
    y = lines_anton(d, M, y, hl, hf, RULE, 1.03) + 22
    left = y_bottom - y
    if r.get("summary") and left > 50:
        sf = font(SANS, 31)
        n = max(1, min(3, int(left // (sf.size * 1.4))))
        _, sl = fit(r["summary"], SANS, [31, 29], maxw, n)
        why_lines = 2 if r.get("why") else 0
        n = max(1, min(3, int((left - why_lines * 38 - 16) // (sf.size * 1.4))))
        _, sl = fit(r["summary"], SANS, [31, 29], maxw, n)
        for ln in sl:
            d.text((M, y), ln, font=sf, fill=(62, 58, 52))
            y += int(sf.size * 1.4)
    if r.get("why") and y_bottom - y > 50:   # the "so what", set apart in the deep accent
        y += 12
        wf = font(SANS_SB, 28)
        _, wl = fit("→  " + r["why"], SANS_SB, [28, 26], maxw, 2)
        for ln in wl:
            d.text((M, y), ln, font=wf, fill=th.acc_ink)
            y += int(wf.size * 1.35)
    return img


def carousel_outro(th: Theme, reels: list[dict], edition: int) -> Image.Image:
    img = grain(Image.new("RGB", (W, H_C), INK), 5)
    d = ImageDraw.Draw(img)
    d.text((M, 58), "The Finance Post", font=font(SERIF_B, 38), fill=CREAM)
    d.line((M, 116, W - M, 116), fill=CREAM, width=3)
    d.line((M, 123, W - M, 123), fill=CREAM, width=1)
    tracked(d, (M, 190), f"END OF EPISODE {edition:02d}", font(SANS_SB, 22), th.acc, 0.16)
    hf, hl = fit(f"THAT'S EPISODE {edition:02d}.", ANTON, [150, 132], W - 2 * M, 2)
    y = lines_anton(d, M, 236, hl, hf, CREAM, 1.03) + 24
    d.text((M, y), f"Episode {edition + 1:02d} — kal shaam 7 baje.", font=font(SERIF_I, 48), fill=(210, 204, 194))
    y += 110
    f = font(SANS_SB, 38)
    label = f"Follow @{th.ch.ig_handle}"
    lw = f.getlength(label) + 88
    _shape(img, (M, y, M + lw, y + 96), th.acc, radius=48)
    d.text((M + lw / 2, y + 48), label, font=f, fill=INK, anchor="mm")
    y += 170
    tracked(d, (M, y), "CONTRIBUTORS TO THIS EDITION", font(SANS_SB, 20), MUTED_D, 0.16)
    y += 44
    cf, cl = fit("   ".join(f"@{r['username']}" for r in reels), SANS_M, [30, 27], W - 2 * M, 4)
    for ln in cl:
        d.text((M, y), ln, font=cf, fill=th.acc)
        y += int(cf.size * 1.5)
    if th.ch.disclaimer:
        df, dl = fit(th.ch.disclaimer, SANS, [22, 20], W - 2 * M, 4)
        yy = H_C - 64 - len(dl) * int(df.size * 1.45)
        d.line((M, yy - 22, W - M, yy - 22), fill=INK_3, width=1)
        for ln in dl:
            d.text((M, yy), ln, font=df, fill=MUTED_D)
            yy += int(df.size * 1.45)
    return img


def render_carousel(ch, copy, reels, now, edition, out) -> list:
    th = Theme(ch)
    out.mkdir(parents=True, exist_ok=True)
    pages = [carousel_cover(th, copy, reels, now, edition)]
    pages += [carousel_item(th, r, i, len(reels)) for i, r in enumerate(reels, 1)]
    pages.append(carousel_outro(th, reels, edition))
    paths = []
    for i, p in enumerate(pages):
        path = out / f"carousel_{i:02d}.jpg"
        p.save(path, "JPEG", quality=93, subsampling=0)
        paths.append(path)
    return paths
