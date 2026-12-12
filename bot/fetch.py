"""Pull recent reels for every handle in a channel's watchlist."""
from __future__ import annotations

import json
import logging
import statistics
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, Channel
from .graph import GRAPH, Graph, GraphError

log = logging.getLogger(__name__)


def _parse_ts(ts: str) -> datetime:
    # Graph returns e.g. 2026-12-12T14:03:11+0000
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")


def _profile_to_reels(profile: dict, now: datetime, lookback_h: float) -> list[dict]:
    media = (profile.get("media") or {}).get("data", [])
    reels = [m for m in media if m.get("media_product_type") == "REELS"]
    # Creator baseline = median views of their older reels (what "normal" looks like for them)
    older = [m.get("view_count") for m in reels
             if m.get("view_count") and (now - _parse_ts(m["timestamp"])).total_seconds() / 3600 > lookback_h]
    baseline = statistics.median(older) if len(older) >= 3 else None

    out = []
    for m in reels:
        age_h = (now - _parse_ts(m["timestamp"])).total_seconds() / 3600
        if age_h > lookback_h:
            continue
        out.append({
            "id": m["id"],
            "username": profile.get("username"),
            "name": profile.get("name") or profile.get("username"),
            "followers": profile.get("followers_count") or 0,
            "avatar_url": profile.get("profile_picture_url"),
            "caption": (m.get("caption") or "").strip(),
            "timestamp": m["timestamp"],
            "permalink": m.get("permalink"),
            "media_url": m.get("media_url"),        # absent if creator disabled downloads
            "mock_transcript": m.get("mock_transcript"),
            "views": m.get("view_count"),
            "likes": m.get("like_count"),        # None if creator hides likes
            "comments": m.get("comments_count") or 0,
            "baseline_views": baseline,
            "age_h": round(max(age_h, 0.1), 2),
        })
    return out


def fetch_live(ch: Channel, now: datetime | None = None) -> tuple[list[dict], list[str]]:
    now = now or datetime.now(timezone.utc)
    g = Graph(ch.ig_user_id, ch.access_token)
    reels, failed = [], []
    for handle in ch.watchlist:
        try:
            profile = g.discover(handle)
        except GraphError as e:
            log.warning("skip @%s: %s", handle, e)
            failed.append(handle)
            continue
        reels.extend(_profile_to_reels(profile, now, ch.lookback_hours))
    log.info("fetched %d recent reels from %d/%d creators", len(reels), len(ch.watchlist) - len(failed), len(ch.watchlist))
    return reels, failed


def fetch_mock(ch: Channel, now: datetime | None = None) -> tuple[list[dict], list[str]]:
    """Offline test data: tests/mock_<channel>.json holds Business-Discovery-shaped profiles."""
    now = now or datetime.now(timezone.utc)
    path = ROOT / "tests" / f"mock_{ch.id}.json"
    if not path.exists():
        path = ROOT / "tests" / "mock_finance.json"
    profiles = json.loads(path.read_text(encoding="utf-8"))
    reels = []
    for p in profiles:
        # mock timestamps are stored as "hours ago" so the data never goes stale
        for m in p["media"]["data"]:
            if "hours_ago" in m:
                m["timestamp"] = (now.timestamp() - m.pop("hours_ago") * 3600)
                m["timestamp"] = datetime.fromtimestamp(m["timestamp"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
        reels.extend(_profile_to_reels(p, now, ch.lookback_hours))
    return reels, []


def check_watchlist(ch: Channel) -> None:
    """Print which handles resolve via Business Discovery (must be public Creator/Business accounts)."""
    if not ch.ig_user_id or not ch.access_token:
        print(f"Missing secrets: {ch.ig_user_id_env if not ch.ig_user_id else ''} {ch.access_token_env if not ch.access_token else ''}")
        return
    g = Graph(ch.ig_user_id, ch.access_token)
    try:
        me = g._req("GET", f"{GRAPH}/{ch.ig_user_id}", params={"fields": "username,followers_count"})
        print(f"Channel account: @{me.get('username')} ({me.get('followers_count', 0)} followers) - token + IG id OK\n")
    except GraphError as e:
        print(f"Channel account check FAILED: {e}\n"); return
    ok = 0
    for handle in ch.watchlist:
        try:
            p = g.discover(handle, media_limit=1)
            ok += 1
            print(f"  OK    @{handle:<30} {p.get('followers_count', 0):>12,} followers")
        except GraphError as e:
            print(f"  FAIL  @{handle:<30} {str(e)[:90]}")
    print(f"\n{ok}/{len(ch.watchlist)} handles usable.")
