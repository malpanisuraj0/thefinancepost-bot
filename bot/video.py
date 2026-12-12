"""Reel v2: trending-explainer style video.

  * every scene slowly zooms (constant motion), scenes slide in with a whoosh
  * the voiceover is shown as big word-by-word captions, the spoken word lit in the accent colour
  * first frame is the hook (cover title) - also used as the reel thumbnail

Frames are composed with numpy/OpenCV and piped straight into ffmpeg (no temp frames on disk).
"""
from __future__ import annotations

import logging
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .config import ROOT, Channel
from .design import ANTON
from .render import H1, W, font, hex2rgb
from .tts import Voice

log = logging.getLogger(__name__)
FPS = 30
T_SLIDE = 0.32          # scene transition length (s)
ZOOM = 0.045            # slow push-in over a scene
VOICE_LEAD = 0.15       # voice starts this long after a scene starts
TAIL = 0.5              # breathing room after each voice line
CAP_SIZE = 78


# ------------------------------------------------------------------ captions
def _chunks(text: str) -> list[list[str]]:
    """Split into 1-3 word chunks, never across sentence punctuation."""
    out, cur = [], []
    for w in text.split():
        cur.append(w)
        if len(cur) == 3 or sum(len(x) for x in cur) > 16 or re.search(r"[.,!?:;]$", w):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _word_times(words: list[str], t0: float, t1: float) -> list[tuple[float, float]]:
    weights = [len(w.strip(".,!?:;")) + 2 + (3 if re.search(r"[.,!?]$", w) else 0) for w in words]
    total = sum(weights) or 1
    t, out = t0, []
    for wt in weights:
        dt = (t1 - t0) * wt / total
        out.append((t, t + dt))
        t += dt
    return out


@lru_cache(maxsize=4096)
def _caption_img(words: tuple[str, ...], active: int, accent: tuple, max_w: int) -> np.ndarray:
    """RGBA caption block, centred lines, active word in accent colour."""
    f = font(H1, CAP_SIZE)
    sw = 7
    space = f.getlength(" ") + 26   # room for the active-word pill so layout never shifts
    lines, cur, cur_w = [], [], 0.0
    for i, w in enumerate(words):
        ww = f.getlength(w)
        if cur and cur_w + space + ww > max_w:
            lines.append(cur)
            cur, cur_w = [], 0.0
        cur_w += (space if cur else 0) + ww
        cur.append((i, w, ww))
    if cur:
        lines.append(cur)
    lh = int(CAP_SIZE * 1.18)
    h = lh * len(lines) + sw * 2 + 10
    img = Image.new("RGBA", (max_w + sw * 2, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for li, line in enumerate(lines):
        lw = sum(ww for _, _, ww in line) + space * (len(line) - 1)
        x = (max_w - lw) / 2 + sw
        y = li * lh + sw
        for i, w, ww in line:
            if i == active:
                pad = 14
                bb = f.getbbox(w)
                d.rounded_rectangle((x - pad, y + bb[1] - pad + 2, x + ww + pad, y + bb[3] + pad - 2),
                                    radius=18, fill=accent + (255,))
                d.text((x, y), w, font=f, fill=(11, 11, 13, 255))
            else:
                d.text((x, y), w, font=f, fill=(246, 241, 232, 255), stroke_width=sw, stroke_fill=(8, 10, 16, 255))
            x += ww + space
    return np.asarray(img)


def _blend(frame: np.ndarray, rgba: np.ndarray, cx: int, cy: int, scale: float = 1.0, alpha: float = 1.0,
           topleft: bool = False) -> None:
    if alpha <= 0.01:
        return
    if scale != 1.0:
        rgba = cv2.resize(rgba, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    h, w = rgba.shape[:2]
    x0, y0 = (int(cx), int(cy)) if topleft else (int(cx - w / 2), int(cy - h / 2))
    fx0, fy0 = max(x0, 0), max(y0, 0)
    fx1, fy1 = min(x0 + w, frame.shape[1]), min(y0 + h, frame.shape[0])
    if fx1 <= fx0 or fy1 <= fy0:
        return
    ov = rgba[fy0 - y0:fy1 - y0, fx0 - x0:fx1 - x0]
    a = ov[..., 3:4].astype(np.uint16)
    if alpha < 0.999:
        a = (a * int(alpha * 255)) // 255
    roi = frame[fy0:fy1, fx0:fx1]
    roi[:] = ((ov[..., :3].astype(np.uint16) * a + roi.astype(np.uint16) * (255 - a)) // 255).astype(np.uint8)


# ------------------------------------------------------------------ audio
def _whoosh(path: Path) -> Path:
    if not path.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "anoisesrc=d=0.42:c=pink:a=0.6,highpass=f=500,lowpass=f=6000,"
                        "afade=t=in:d=0.18,afade=t=out:st=0.18:d=0.24,volume=0.5",
                        "-ac", "2", "-ar", "44100", str(path)], check=True)
    return path


def _music_track() -> Path | None:
    files = sorted(p for p in (ROOT / "assets" / "music").glob("*") if p.suffix in (".mp3", ".m4a", ".wav"))
    return files[0] if files else None


def _build_audio(voices, starts, total, ch: Channel, work: Path, with_music: bool) -> Path:
    cmd = ["ffmpeg", "-v", "error", "-y"]
    fl, labels, idx = [], [], 0
    for v, s in zip(voices, starts):
        if v:
            cmd += ["-i", str(v)]
            ms = int((s + VOICE_LEAD) * 1000)
            fl.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,volume=1.5,adelay={ms}|{ms}[a{idx}]")
            labels.append(f"[a{idx}]")
            idx += 1
    wh = _whoosh(work / "whoosh.wav")
    for s in starts[1:]:
        cmd += ["-i", str(wh)]
        ms = max(int((s - 0.08) * 1000), 0)
        fl.append(f"[{idx}:a]adelay={ms}|{ms}[a{idx}]")
        labels.append(f"[a{idx}]")
        idx += 1
    music = _music_track() if with_music else None
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        vol = ch.music_volume if any(voices) else min(ch.music_volume * 3, 0.6)
        fl.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,volume={vol},"
                  f"afade=t=out:st={max(total - 1.5, 0):.2f}:d=1.5[a{idx}]")
        labels.append(f"[a{idx}]")
        idx += 1
    cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
    labels.append(f"[{idx}:a]")
    fl.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,"
              f"atrim=0:{total:.3f},alimiter=limit=0.95[out]")
    out = work / "audio.wav"
    cmd += ["-filter_complex", ";".join(fl), "-map", "[out]", "-ar", "44100", str(out)]
    subprocess.run(cmd, check=True)
    return out


# ------------------------------------------------------------------ main
def _ease(x: float) -> float:
    return 1 - (1 - x) ** 3


@lru_cache(maxsize=512)
def _counter_img(text: str, size: int, fill: tuple, label: str) -> np.ndarray:
    f = font(ANTON, size)
    lf = font("Inter-SemiBold.otf", 28)
    w = int(f.getlength(text) + 30 + lf.getlength(label) * 1.2 + 20)
    h = int(f.getbbox("H")[3] + 10)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((0, 0), text, font=f, fill=fill + (255,))
    x = f.getlength(text) + 22
    for ch_ in label:
        d.text((x, h - 44), ch_, font=lf, fill=(150, 146, 140, 255))
        x += lf.getlength(ch_) + 4
    return np.asarray(img)


def _anim(layer: dict, lt: float) -> tuple[float, float, float, float]:
    """-> (dx, dy, scale, alpha) for a layer at local scene time lt."""
    p = min(max((lt - layer["delay"]) / layer["dur"], 0.0), 1.0)
    e = _ease(p)
    kind = layer["anim"]
    if kind == "up":
        return 0, (1 - e) * 70, 1.0, e
    if kind == "left":
        return -(1 - e) * (layer["img"].shape[1] + 80), 0, 1.0, min(1.0, p * 3)
    if kind == "scale":
        back = 1 + 0.12 * np.sin(np.pi * p) if p < 1 else 1.0  # slight overshoot
        return 0, 0, (0.7 + 0.3 * e) * back, e
    return 0, 0, 1.0, e  # fade


def _compose(scene: dict, lt: float, dur: float, accent_style: str) -> np.ndarray:
    H_, W_ = scene["bg_arr"].shape[:2]
    s = 1 + ZOOM * min(lt / dur, 1.0)            # slow push on the background only
    m = cv2.getRotationMatrix2D((W_ * 0.7, H_ * 0.45), 0, s)
    frame = cv2.warpAffine(scene["bg_arr"], m, (W_, H_), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    tk = scene.get("ticker")
    if tk:
        off = int(lt * tk["speed"]) % tk["period"]
        win = tk["img"][:, off:off + (tk["x1"] - tk["x0"])].copy()
        ramp = np.ones(win.shape[1], np.float32)
        n = min(48, win.shape[1] // 4)
        ramp[:n] = np.linspace(0, 1, n)
        ramp[-n:] = np.linspace(1, 0, n)
        win[..., 3] = (win[..., 3] * ramp[None, :]).astype(np.uint8)   # soft fade at both ends
        _blend(frame, win, tk["x0"], tk["y"], topleft=True)
    for L in scene["layers"]:
        dx, dy, sc, al = _anim(L, lt)
        if sc != 1.0:
            h, w = L["img"].shape[:2]
            _blend(frame, L["img"], L["x"] + dx + w / 2, L["y"] + dy + h / 2, sc, al)
        else:
            _blend(frame, L["img"], L["x"] + dx, L["y"] + dy, 1.0, al, topleft=True)
    c = scene.get("counter")
    if c:
        p = min(max((lt - c["delay"]) / c["dur"], 0.0), 1.0)
        if p > 0:
            val = c["value"] * _ease(p)
            from .fmt import fmt_num
            _blend(frame, _counter_img(fmt_num(val, c["style"]), c["size"], tuple(c["fill"]), c["label"]),
                   c["x"], c["y"], 1.0, min(1.0, p * 4), topleft=True)
    return frame


def build_reel(scenes: list[dict], ch: Channel, out: Path, use_tts: bool = True, with_music: bool = True) -> Path:
    """scenes: broadcast scene dicts (bg, layers, ticker, counter, zone) + "vo" + "caption"."""
    work = out.parent / "vo"
    work.mkdir(parents=True, exist_ok=True)
    voice = Voice(ch, enabled=use_tts)
    accent = hex2rgb(ch.accent)

    lengths = [voice.say(s["vo"], work / f"vo_{i:02d}.mp3") for i, s in enumerate(scenes)]
    if len(voice.used) > 1:  # a provider died mid-reel: re-record every line with the one still working
        log.info("re-recording all lines with %s so the reel has one consistent voice", voice.providers[0])
        voice.used = set()
        lengths = [voice.say(s["vo"], work / f"vo_{i:02d}.mp3") for i, s in enumerate(scenes)]
    voices, durs = [], []
    for i, s in enumerate(scenes):
        length = lengths[i]
        voices.append(work / f"vo_{i:02d}.mp3" if length else None)
        n_words = len((s.get("caption") or "").split())
        speak = length if length else max(1.6, n_words * 0.34)
        s["speak"] = speak
        # leave time for the entrance animations on item scenes
        durs.append(max(VOICE_LEAD + speak + TAIL, 3.0))
        s["bg_arr"] = np.asarray(s["bg"].convert("RGB"))
    starts = [sum(durs[:i]) for i in range(len(durs))]
    total = sum(durs)

    timeline = []
    for i, s in enumerate(scenes):
        words = (s.get("caption") or "").split()
        if not words:
            continue
        t0 = starts[i] + VOICE_LEAD
        times = _word_times(words, t0, t0 + s["speak"])
        k = 0
        for chunk in _chunks(" ".join(words)):
            ct = times[k:k + len(chunk)]
            c0, c1 = ct[0][0], ct[-1][1]
            for j, (a, b) in enumerate(ct):
                timeline.append((a, b if j < len(ct) - 1 else c1 + 0.12, tuple(chunk), j, c0, i))
            k += len(chunk)

    H_ = scenes[0]["bg_arr"].shape[0]
    max_w = W - 2 * 100
    audio = _build_audio(voices, starts, total, ch, work, with_music)
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H_}", "-r", str(FPS),
         "-i", "-", "-i", str(audio), "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", str(out)],
        stdin=subprocess.PIPE)

    prev_last, cur_i, last = None, 0, None
    tl_i = 0
    for fno in range(int(round(total * FPS))):
        t = fno / FPS
        i = max(k for k in range(len(starts)) if starts[k] <= t + 1e-9)
        if i != cur_i:
            prev_last, cur_i = last, i
        lt = t - starts[i]
        frame = _compose(scenes[i], lt, durs[i], "pill")
        # captions
        while tl_i < len(timeline) and timeline[tl_i][1] <= t:
            tl_i += 1
        cur = next((e for e in timeline[tl_i:tl_i + 4] if e[0] <= t < e[1]), None)
        if cur and cur[5] == i:
            a, b, words, active, c0, si = cur
            y0, y1 = scenes[si]["zone"]
            pop = 0.86 + 0.14 * _ease(min((t - c0) / 0.12, 1.0))
            _blend(frame, _caption_img(words, active, accent, max_w), W // 2, (y0 + y1) // 2, pop)
        last = frame
        if i > 0 and lt < T_SLIDE and prev_last is not None:  # push transition
            p = _ease(lt / T_SLIDE)
            off = int(W * (1 - p))
            shift = int(W * 0.3 * p)
            comp = np.empty_like(frame)
            comp[:, :W - shift] = prev_last[:, shift:]
            comp[:, W - shift:] = 0
            comp[:, off:] = frame[:, :W - off]
            frame = comp
        enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("ffmpeg encode failed")
    voiced = sum(1 for v in voices if v)
    log.info("reel: %s (%.1fs, %d scenes, voiced %d/%d via %s, local music=%s)", out.name, total, len(scenes),
             voiced, len(scenes), ",".join(sorted(voice.used)) or "none", bool(with_music and _music_track()))
    if ch.require_voice and use_tts and voiced < len([s for s in scenes if s.get("vo")]):
        raise RuntimeError(f"voiceover missing on {len(scenes) - voiced} scene(s) - refusing to post a silent reel")
    return out
