"""Voiceover with a fallback chain, so every reel has a voice.

  1. ElevenLabs (if ELEVENLABS_API_KEY is set)  - most natural; eleven_multilingual_v2 speaks Hindi/Hinglish
  2. edge-tts (free Microsoft neural voices)    - hi-IN-MadhurNeural / hi-IN-SwaraNeural
  3. gTTS (free Google Translate voice, Hindi)  - plainest, but almost never down
Script: Hindi in Devanagari, English words in Latin (what Hindi voices read best).
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from pathlib import Path

import requests

from .config import Channel, env

log = logging.getLogger(__name__)


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def _speed(src: Path, out: Path, tempo: float) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter:a", f"atempo={tempo:.3f}",
                    "-ar", "44100", "-ac", "1", str(out)], check=True)


def _elevenlabs(text: str, ch: Channel, out: Path) -> bool:
    key = env("ELEVENLABS_API_KEY")
    if not key:
        return False
    r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{ch.elevenlabs_voice_id}", timeout=90,
                      headers={"xi-api-key": key, "accept": "audio/mpeg"},
                      json={"text": text, "model_id": "eleven_multilingual_v2",
                            "voice_settings": {"stability": 0.4, "similarity_boost": 0.8, "style": 0.35}})
    if not r.ok:
        raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:150]}")
    raw = out.with_suffix(".raw.mp3")
    raw.write_bytes(r.content)
    _speed(raw, out, ch.voice_pace)
    return True


def _edge(text: str, ch: Channel, out: Path) -> bool:
    import time
    import edge_tts
    rate = f"{int(round((ch.voice_pace - 1) * 100)):+d}%"
    for attempt in range(3):
        try:
            asyncio.run(edge_tts.Communicate(text, ch.tts_voice, rate=rate).save(str(out)))
            return out.exists() and out.stat().st_size > 1000
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    return False


def _gtts(text: str, ch: Channel, out: Path) -> bool:
    from gtts import gTTS
    raw = out.with_suffix(".raw.mp3")
    gTTS(text, lang="hi", tld="co.in").save(str(raw))
    _speed(raw, out, ch.voice_pace + 0.08)   # gTTS is slow by default
    return True


PROVIDERS = {"elevenlabs": _elevenlabs, "edge": _edge, "gtts": _gtts}


class Voice:
    """Tries providers in order per line; a provider that errors is dropped for the rest of the run."""

    def __init__(self, ch: Channel, enabled: bool = True):
        self.ch = ch
        order = ["elevenlabs", "edge", "gtts"] if env("ELEVENLABS_API_KEY") else ["edge", "gtts"]
        self.providers = order if enabled else []
        self.used: set[str] = set()

    def say(self, text: str, out: Path) -> float | None:
        if not text.strip():
            return None
        for name in list(self.providers):
            try:
                if PROVIDERS[name](text, self.ch, out) and out.exists() and out.stat().st_size > 1000:
                    self.used.add(name)
                    return duration(out)
            except Exception as e:
                log.warning("voice provider %s failed (%s) - falling back", name, str(e)[:120])
            self.providers.remove(name)
        return None
