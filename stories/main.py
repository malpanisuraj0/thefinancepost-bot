"""Once Upon a Lesson: one part of a 4-part moral story, posted as a reel every evening.

  python -m stories.main --preview            # render the next part locally (out/stories/), no API calls
  python -m stories.main --preview --part ek-rupaye-ka-hisaab:2
  python -m stories.main --check              # token + Instagram account check
  python -m stories.main --dry-run            # real state, render, don't post
  python -m stories.main                      # post the next part (GitHub Actions, 7 pm IST)

Secrets (kept apart from The Finance Post): META_ACCESS_TOKEN_STORIES, IG_USER_ID_STORIES.
Only the Content Publishing API is used (about 5 calls a day). No Business Discovery, no scraping.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bot.config import ROOT, Channel, env
from bot.graph import GRAPH, Graph
from bot.storage import make_storage
from bot.video import build_reel

from .look import build_scenes
from .write import new_series

IST = timezone(timedelta(hours=5, minutes=30))
SERIES_DIR = Path(__file__).parent / "series"
HANDLE = "once_upona_lesson"
log = logging.getLogger("stories")

CHANNEL = Channel(
    id="stories", display_name="Once Upon a Lesson", ig_handle=HANDLE, watchlist=[],
    ig_user_id_env="IG_USER_ID_STORIES", access_token_env="META_ACCESS_TOKEN_STORIES",
    accent="#E8B04B", voice_pace=1.0, tts_voice="hi-IN-MadhurNeural",
    trending_audio=True, trending_audio_volume=12, trending_audio_query="emotional piano",
    music_volume=0.10, require_voice=True,
)
BASE_TAGS = ["#onceuponalesson", "#kahani", "#storytime", "#hindistory"]


def all_series(state: dict) -> list[dict]:
    files = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SERIES_DIR.glob("*.json"))]
    return files + state.get("generated", [])


def next_part(series: list[dict], state: dict) -> tuple[dict, int] | None:
    done = set(state.get("posted", []))
    for s in series:
        for i in range(len(s["parts"])):
            if f"{s['id']}:{i + 1}" not in done:
                return s, i
    return None


def caption(s: dict, i: int) -> str:
    p, total = s["parts"][i], len(s["parts"])
    lines = [p["hook"]["cap"], "",
             f"{s['title']} \u00b7 Part {i + 1}/{total}"]
    if p.get("moral"):
        lines += ["", f"Seekh: {p['moral']['cap']}"]
    lines += ["", p.get("question", "")]
    if i + 1 < total:
        lines += ["", f"Part {i + 2} kal shaam 7 baje. Follow karo taaki miss na ho."]
    else:
        lines += ["", "Nayi kahani kal shaam 7 baje se."]
    lines += ["", "Original kahani, Once Upon a Lesson ki apni. Awaaz AI se banayi gayi hai.", "",
              " ".join(dict.fromkeys(BASE_TAGS + s.get("tags", [])))]
    return "\n".join(x for x in lines if x is not None).strip()


def check(ch: Channel) -> int:
    import requests
    token, ig = ch.access_token, ch.ig_user_id
    if not token or not ig:
        print("Not set up yet: add the GitHub secrets META_ACCESS_TOKEN_STORIES and IG_USER_ID_STORIES.")
        return 0
    r = requests.get(f"{GRAPH}/{ig}", timeout=30,
                     params={"access_token": token, "fields": "username,followers_count,media_count"})
    print("Instagram account:", r.status_code, r.text[:300])
    q = requests.get(f"{GRAPH}/{ig}/content_publishing_limit", timeout=30,
                     params={"access_token": token, "fields": "config,quota_usage"})
    print("Publishing quota:", q.status_code, q.text[:300])
    return 0 if r.ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true", help="render locally only, no API calls")
    ap.add_argument("--dry-run", action="store_true", help="load real state, render, but don't post")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--scheduled", action="store_true", help="once-a-day guard (cron runs)")
    ap.add_argument("--part", help="series-id:N to render a specific part (preview only)")
    ap.add_argument("--no-tts", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ch = CHANNEL

    if args.check:
        return check(ch)
    live = not (args.preview or args.dry_run)
    if live and not (ch.access_token and ch.ig_user_id):
        log.warning("Once Upon a Lesson is not set up yet (secrets META_ACCESS_TOKEN_STORIES / IG_USER_ID_STORIES "
                    "missing) - nothing to do.")
        return 0

    storage = make_storage(ch.id, dry_run=args.preview)
    state = storage.load_state()
    today = datetime.now(IST).strftime("%Y-%m-%d")
    if args.scheduled and state.get("last_post_date") == today:
        log.info("already posted today (%s) - skipping", today)
        return 0

    series = all_series(state)
    if args.part:
        sid, n = args.part.rsplit(":", 1)
        s = next(x for x in series if x["id"] == sid)
        pick = (s, int(n) - 1)
    else:
        pick = next_part(series, state)
    if pick is None:
        log.info("story queue empty - writing a new series")
        fresh = new_series([x["title"] for x in series])
        if not fresh:
            log.error("could not write a new series (set GROQ_API_KEY or ANTHROPIC_API_KEY) - not posting")
            return 1
        state.setdefault("generated", []).append(fresh)
        series.append(fresh)
        pick = (fresh, 0)
    s, i = pick
    key = f"{s['id']}:{i + 1}"
    log.info("today: %s (%s part %d/%d)", key, s["title"], i + 1, len(s["parts"]))

    out_dir = ROOT / "out" / "stories" / today
    out_dir.mkdir(parents=True, exist_ok=True)
    ch.accent = s.get("accent", ch.accent)
    reel = build_reel(build_scenes(s, i), ch, out_dir / f"{key.replace(':', '-p')}.mp4",
                      use_tts=not args.no_tts, with_music=False)
    cap = caption(s, i)
    (out_dir / "caption.txt").write_text(cap, encoding="utf-8")
    log.info("caption:\n%s", cap)
    if not live:
        if args.dry_run:
            storage.save_state(state)  # keeps a newly written series
        print(f"rendered {reel}")
        return 0

    g = Graph(ch.ig_user_id, ch.access_token)
    audio = g.pick_trending_audio(ch.trending_audio_query) if ch.trending_audio else None
    url = storage.upload([reel], f"{today}-reel")[0]
    link = g.publish_reel(reel, cap, audio=audio, audio_volume=ch.trending_audio_volume, video_url=url,
                          extra={"is_ai_generated": "true"})   # Instagram's "AI info" label (AI voice)
    log.info("posted %s -> %s", key, link)
    state.setdefault("posted", []).append(key)
    state.setdefault("history", []).append({"date": today, "part": key, "link": link})
    state["last_post_date"] = today
    storage.save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
