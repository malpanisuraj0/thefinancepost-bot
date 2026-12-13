"""Channel configuration loaded from channels/<id>.yaml."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import json

import yaml

ROOT = Path(__file__).resolve().parent.parent


def env(name: str) -> str | None:
    """Env var, falling back to the SECRETS_JSON blob the workflow passes (so new channels need no workflow edit)."""
    if os.environ.get(name):
        return os.environ[name]
    blob = os.environ.get("SECRETS_JSON")
    if blob:
        try:
            return json.loads(blob).get(name)
        except ValueError:
            return None
    return None


@dataclass
class Channel:
    id: str
    display_name: str
    ig_handle: str
    watchlist: list[str]
    ig_user_id_env: str = "IG_USER_ID"
    ig_user_id_value: str = ""            # the IG user id is not secret; set it here or via the env/secret
    access_token_env: str = "META_ACCESS_TOKEN"
    tagline: str = "Daily Reel Roundup"
    accent: str = "#22C55E"
    accent_2: str = "#0EA5E9"
    lookback_hours: int = 26
    top_n: int = 7
    max_per_creator: int = 1
    min_views: int = 0
    number_style: str = "indian"          # indian -> K / L / Cr, intl -> K / M / B
    hashtags: list[str] = field(default_factory=list)
    content_rules: str = ""
    disclaimer: str = ""
    publish: list[str] = field(default_factory=lambda: ["carousel", "reel"])
    exclude_posted: bool = True           # skip reels featured on earlier days
    reel_delay_minutes: int = 0
    voice_pace: float = 1.12              # trending reels talk fast
    tts_voice: str = "hi-IN-MadhurNeural" # free edge-tts voice (hi-IN-SwaraNeural = female)
    elevenlabs_voice_id: str = "21m00Tcm4TlvDq8ikWAM"   # used only if ELEVENLABS_API_KEY is set
    require_voice: bool = True            # never post a silent reel
    trending_audio: bool = True           # attach a trending Instagram sound under the voice
    trending_audio_volume: int = 18       # 1-100, keep low so the voice stays clear
    trending_audio_query: str = ""        # empty = Instagram's trending list
    music_volume: float = 0.12
    show_avatars: bool = True
    llm_model: str = "claude-sonnet-5-5"
    transcribe: bool = True               # pull the key highlight from the reel audio
    whisper_model: str = "small"          # local fallback model: tiny / base / small / medium

    @property
    def ig_user_id(self) -> str | None:
        return env(self.ig_user_id_env) or (str(self.ig_user_id_value) or None)

    @property
    def access_token(self) -> str | None:
        return env(self.access_token_env)


def load_channel(path_or_id: str) -> Channel:
    p = Path(path_or_id)
    if not p.exists():
        p = ROOT / "channels" / f"{path_or_id}.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    data["watchlist"] = [h.strip().lstrip("@") for h in (data.get("watchlist") or []) if h and str(h).strip()]
    known = set(Channel.__dataclass_fields__)
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"{p.name}: unknown keys {sorted(unknown)}")
    ch = Channel(**data)
    if not 1 <= ch.top_n <= 8:
        raise ValueError("top_n must be 1-8 (carousel = cover + items + outro, Instagram max is 10)")
    return ch
