"""Voiceover via edge-tts (free Microsoft neural voices). Script: Hindi in Devanagari, English words in Latin."""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from pathlib import Path

from .config import Channel

log = logging.getLogger(__name__)


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


class Voice:
    """Stops trying after the first failure so one outage doesn't cost a timeout per scene."""

    def __init__(self, ch: Channel, enabled: bool = True):
        self.ch, self.ok = ch, enabled

    def say(self, text: str, out: Path) -> float | None:
        if not (self.ok and text.strip()):
            return None
        try:
            import edge_tts
            rate = f"{int(round((self.ch.voice_pace - 1) * 100)):+d}%"
            asyncio.run(edge_tts.Communicate(text, self.ch.tts_voice, rate=rate).save(str(out)))
            return duration(out)
        except Exception as e:
            log.warning("voiceover unavailable (%s) - reel will be captions + music only", e.__class__.__name__)
            self.ok = False
            return None
