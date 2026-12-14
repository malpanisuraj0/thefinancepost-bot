"""Rank candidate reels into 'top of the day'.

Score blends three percentile ranks across today's pool:
  50%  velocity   - views per hour since posting (what's hot right now)
  35%  breakout   - views vs that creator's own median reel (beats their usual -> newsworthy)
  15%  engagement - (likes + 2*comments) / views
Percentiles make it robust to a few mega-creators dominating raw view counts.
"""
from __future__ import annotations

import logging

from .config import Channel

log = logging.getLogger(__name__)


def _pct_rank(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    n = max(len(values) - 1, 1)
    for r, i in enumerate(order):
        ranks[i] = r / n
    return ranks


def rank(reels: list[dict], ch: Channel, exclude_ids: set[str] = frozenset(), limit: int | None = None) -> list[dict]:
    limit = limit or ch.top_n
    pool = []
    for r in reels:
        if r["id"] in exclude_ids:
            continue
        views = r.get("views") or None   # 0 views on a live reel means "not reported", not zero
        if views is None:
            # view_count missing: estimate from likes so the reel can still compete
            views = (r.get("likes") or 0) * 25 + r.get("comments", 0) * 100
            r["views_estimated"] = True
        if views < ch.min_views:
            continue
        r["views_eff"] = views
        pool.append(r)
    if not pool:
        return []

    velocity = [r["views_eff"] / max(r["age_h"], 1.0) for r in pool]
    breakout = []
    for r in pool:
        b = r["views_eff"] / r["baseline_views"] if r.get("baseline_views") else 1.0
        r["breakout"] = round(b, 1) if r.get("baseline_views") else None
        breakout.append(b)
    engagement = [((r.get("likes") or 0) + 2 * r.get("comments", 0)) / max(r["views_eff"], 1) for r in pool]

    pv, pb, pe = _pct_rank(velocity), _pct_rank(breakout), _pct_rank(engagement)
    for i, r in enumerate(pool):
        r["score"] = round(0.50 * pv[i] + 0.35 * pb[i] + 0.15 * pe[i], 4)

    pool.sort(key=lambda r: r["score"], reverse=True)
    picked, per_creator = [], {}
    for r in pool:
        if per_creator.get(r["username"], 0) >= ch.max_per_creator:
            continue
        per_creator[r["username"]] = per_creator.get(r["username"], 0) + 1
        picked.append(r)
        if len(picked) >= limit:
            break
    for i, r in enumerate(picked, 1):
        r["rank"] = i
        log.info("rank %d  @%-22s score %.3f  views %-9s age %5.1fh  breakout %s", i, r["username"], r["score"],
                 int(r["views_eff"]), r["age_h"], r.get("breakout"))
    return picked
