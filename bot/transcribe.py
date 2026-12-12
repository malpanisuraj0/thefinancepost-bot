"""Transcribe what the creator actually says in each candidate reel, so the 'key highlight'
comes from the video and not just the caption.

* Audio only: ffmpeg streams the reel's media_url and keeps the first ~2 min of mono 16 kHz audio.
  Nothing is stored or republished; files are deleted after transcription.
* media_url is only returned when the creator allows reel downloads. Otherwise we fall back to the caption.
* Backends, first available wins:
    GROQ_API_KEY    -> Groq whisper-large-v3 (fast, generous free tier, good with Hindi/Hinglish)
    OPENAI_API_KEY  -> OpenAI whisper-1
    faster-whisper  -> local CPU model (free, slower; model set per channel via whisper_model)
"""
from __future__ import annotations

import logging
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .config import Channel, env

log = logging.getLogger(__name__)
MAX_SECONDS = 120
_local_model = None


def _extract_audio(url: str, out: Path) -> bool:
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-t", str(MAX_SECONDS), "-i", url,
                        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(out)],
                       capture_output=True, timeout=180)
    return r.returncode == 0 and out.exists() and out.stat().st_size > 2000


def _api_transcribe(path: Path) -> str | None:
    for key_name, url, model in (
        ("GROQ_API_KEY", "https://api.groq.com/openai/v1/audio/transcriptions", "whisper-large-v3"),
        ("OPENAI_API_KEY", "https://api.openai.com/v1/audio/transcriptions", "whisper-1"),
    ):
        key = env(key_name)
        if not key:
            continue
        with open(path, "rb") as f:
            r = requests.post(url, headers={"Authorization": f"Bearer {key}"}, timeout=120,
                              files={"file": (path.name, f, "audio/mpeg")},
                              data={"model": model, "response_format": "json"})
        if r.ok:
            return r.json().get("text", "").strip()
        log.warning("%s transcription failed %s: %s", key_name, r.status_code, r.text[:200])
    return None


def _local_transcribe(path: Path, model_name: str) -> str | None:
    global _local_model
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    if _local_model is None:
        log.info("loading local whisper model '%s' (first run downloads it)", model_name)
        _local_model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, _ = _local_model.transcribe(str(path), beam_size=1, vad_filter=True)
    return " ".join(s.text.strip() for s in segs).strip()


def transcribe_reels(reels: list[dict], ch: Channel, mock: bool = False) -> None:
    """Adds r['transcript'] (str or None) in place."""
    if not ch.transcribe:
        return
    if mock:  # mock data carries canned transcripts
        for r in reels:
            r["transcript"] = r.get("mock_transcript")
        return

    try:
        import faster_whisper  # noqa: F401
        has_local = True
    except ImportError:
        has_local = False
    if not (env("GROQ_API_KEY") or env("OPENAI_API_KEY") or has_local):
        log.warning("no transcription backend (set GROQ_API_KEY or pip install faster-whisper) - highlights from captions only")
        for r in reels:
            r["transcript"] = None
        return

    with tempfile.TemporaryDirectory() as d:
        def grab(r):
            if not r.get("media_url"):
                return r, None
            p = Path(d) / f"{r['id']}.mp3"
            try:
                return r, p if _extract_audio(r["media_url"], p) else None
            except Exception as e:
                log.debug("audio extract failed for %s: %s", r["id"], e)
                return r, None

        with ThreadPoolExecutor(max_workers=4) as pool:
            audio = list(pool.map(grab, reels))

        use_api = bool(env("GROQ_API_KEY") or env("OPENAI_API_KEY"))
        done = 0
        for r, path in audio:
            r["transcript"] = None
            if not path:
                continue
            try:
                text = _api_transcribe(path) if use_api else None
                if text is None:
                    text = _local_transcribe(path, ch.whisper_model)
                r["transcript"] = (text or "")[:4000] or None
                done += bool(r["transcript"])
            except Exception as e:
                log.warning("transcription failed for @%s: %s", r["username"], e)
    no_url = sum(1 for r in reels if not r.get("media_url"))
    log.info("transcribed %d/%d reels (%d had downloads disabled -> caption only)", done, len(reels), no_url)
