"""Rate-limit-aware reel collection.

Meta caps a development-mode app at roughly 200 Graph calls per rolling hour. So instead of checking every
creator at post time, an hourly job walks the watchlist in slices and caches their recent reels in state["cache"].
At 7 pm the post run only re-checks the creators behind the top candidates (fresh view counts), then posts.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from .config import Channel
from .discover import effective_watchlist
from .fetch import _parse_ts, _profile_to_reels
from .graph import Graph, GraphError

log = logging.getLogger(__name__)
CACHE_HOURS = 48


def _store(state: dict, profile: dict, now: datetime) -> int:
    cache = state.setdefault("cache", {})
    n = 0
    for r in _profile_to_reels(profile, now, CACHE_HOURS):
        r["fetched_at"] = now.isoformat()
        old = cache.get(r["id"])
        if old:  # Instagram sometimes answers 0/None for a reel it reported plenty of views for - keep the best known
            for k in ("views", "likes", "comments"):
                if not r.get(k) and old.get(k):
                    r[k] = old[k]
                elif r.get(k) and old.get(k):
                    r[k] = max(r[k], old[k])
        cache[r["id"]] = r
        n += 1
    return n


def prune(state: dict, now: datetime) -> None:
    cache = state.get("cache", {})
    for k in [k for k, r in cache.items() if (now - _parse_ts(r["timestamp"])).total_seconds() > CACHE_HOURS * 3600]:
        del cache[k]


def collect(ch: Channel, g: Graph, state: dict, max_calls: int = 120, stop_usage: int = 75) -> int:
    """Fetch the next slice of the watchlist into the cache. Returns calls used."""
    now = datetime.now(timezone.utc)
    wl = effective_watchlist(ch, state)
    if not wl:
        return 0
    cur = state.get("cursor", 0) % len(wl)
    order = wl[cur:] + wl[:cur]
    bad = state.setdefault("bad_handles", {})
    used = got = 0
    for h in order:
        if used >= max_calls or g.usage >= stop_usage:
            break
        used += 1
        try:
            got += _store(state, g.discover(h), now)
            bad.pop(h, None)
        except GraphError as e:
            bad[h] = bad.get(h, 0) + 1
            log.debug("skip @%s: %s", h, e)
    state["cursor"] = (cur + used) % len(wl)
    prune(state, now)
    log.info("collect: %d/%d creators checked (cursor %d), %d fresh reels, cache %d, Meta usage %d%%",
             used, len(wl), state["cursor"], got, len(state.get("cache", {})), g.usage)
    return used


def reels_for_post(ch: Channel, g: Graph, state: dict, refresh: int = 45) -> list[dict]:
    """Cached reels in the lookback window, with fresh numbers for the creators most likely to make the cut."""
    from .rank import rank
    now = datetime.now(timezone.utc)
    if len(state.get("cache", {})) < 10:  # cold start: no cache yet
        collect(ch, g, state, max_calls=150, stop_usage=85)

    def window():
        out = []
        for r in state.get("cache", {}).values():
            age = (now - _parse_ts(r["timestamp"])).total_seconds() / 3600
            if age <= ch.lookback_hours:
                out.append({**r, "age_h": round(max(age, 0.1), 2)})
        return out

    prelim = rank([dict(r) for r in window()], ch, limit=refresh)
    creators = list(dict.fromkeys(r["username"] for r in prelim))
    n = 0
    for h in creators:
        if g.usage >= 85:
            break
        try:
            _store(state, g.discover(h), now)
            n += 1
        except GraphError:
            pass
    log.info("post: refreshed numbers for %d top creators (Meta usage %d%%)", n, g.usage)
    return window()
