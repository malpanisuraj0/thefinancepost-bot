"""Creator discovery + vetting (runs inside `--check` when channels/candidates_<id>.txt exists).

1. Vets every seed handle with Business Discovery (name, bio, followers, recent reels).
2. Keeps accounts whose name/bio is clearly finance/fintech and that have >= MIN_FOLLOWERS.
3. Snowballs: @mentions in kept creators' recent captions (collabs, podcast guests) become new candidates.
Prints one machine-readable line per account:  VET|handle|followers|score|reels30d|region|KEEP/DROP|name|bio
Throttles itself using Meta's X-Business-Use-Case-Usage / X-App-Usage headers.
"""
from __future__ import annotations

import json
import re
import time
from collections import deque
from datetime import datetime, timezone

from .config import ROOT, Channel
from .graph import GRAPH, Graph, GraphError

MIN_FOLLOWERS = 10_000
BUDGET = 480

FIN = ["financ", "invest", "stock", "share market", "sharemarket", "trading", "trader", "mutual fund", "sip ",
       "money", "wealth", "tax", "chartered accountant", " ca ", "ca.", "sebi", "nism", "amfi", "crypto", "bitcoin",
       "fintech", "economy", "economic", "market", "nifty", "sensex", "option", "budget", "paisa", "credit card",
       "insurance", "banking", "portfolio", "dividend", "real estate", "retire", "fire ", "personal finance",
       "cfa", "cfp", "ipo", "equity", "forex", "loan", "salary", "income",
       "शेयर", "निवेश", "पैसा", "पैसे", "ट्रेडिंग", "बाजार", "बाज़ार", "फाइनेंस"]
BAD = ["astrolog", "jyotish", "fashion", "makeup", "recipe", "kitchen", "fitness", "gym", "university", "college",
       "school", "sarees", "jewel", "cars", "automobile", "memes", "meme", "astro", "tarot", "music", "actor", "dance"]
INDIA = ["india", "indian", "₹", "sebi", "nism", "amfi", "nifty", "sensex", "crore", "lakh", "paisa", "hindi",
         "mumbai", "delhi", "bangalore", "bengaluru", "hyderabad", "pune", "chennai", "kolkata", "ahmedabad",
         "jaipur", "gujarat", "zerodha", "groww", "upstox", "angel one", "ca ", "ca."]
MENTION = re.compile(r"@([A-Za-z0-9._]{2,30})")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _score(text: str) -> int:
    t = f" {text.lower()} "
    return sum(1 for k in FIN if k in t) - 2 * sum(1 for k in BAD if k in t)


def _region(text: str) -> str:
    t = f" {text.lower()} "
    return "IN" if DEVANAGARI.search(text) or any(k in t for k in INDIA) else "GL"


class Throttled(Graph):
    def _req(self, method, url, **kw):
        res = super()._req(method, url, **kw)
        return res

    def usage_pause(self, resp_headers) -> None:
        worst, regain = 0, 0
        for h in ("x-business-use-case-usage", "x-app-usage"):
            raw = resp_headers.get(h)
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            blocks = [data] if h == "x-app-usage" else [b for v in data.values() for b in v]
            for b in blocks:
                worst = max(worst, b.get("call_count", 0), b.get("total_time", 0), b.get("total_cputime", 0))
                regain = max(regain, b.get("estimated_time_to_regain_access", 0) or 0)
        if worst >= 85 or regain:
            wait = max(regain * 60, 120)
            print(f"  ...rate usage {worst}% - pausing {wait}s")
            time.sleep(wait)


def _profile(g: Throttled, handle: str) -> dict:
    fields = (f"business_discovery.username({handle}){{username,name,biography,followers_count,media_count,"
              f"media.limit(15){{caption,media_product_type,timestamp}}}}")
    r = g.s.get(f"{GRAPH}/{g.ig}", params={"fields": fields, "access_token": g.token}, timeout=60)
    g.usage_pause(r.headers)
    if not r.ok:
        raise GraphError(r.json().get("error", {}).get("message", r.text[:120]))
    return r.json()["business_discovery"]


def run(ch: Channel) -> None:
    path = ROOT / "channels" / f"candidates_{ch.id}.txt"
    if not path.exists():
        return
    seeds = [l.strip().lstrip("@").lower() for l in path.read_text().splitlines()
             if l.strip() and not l.startswith("#")]
    seeds = list(dict.fromkeys(ch.watchlist + seeds))
    g = Throttled(ch.ig_user_id, ch.access_token)
    queue, seen, calls, kept = deque(seeds), set(), 0, 0
    now = datetime.now(timezone.utc)
    print(f"\n== Discovery: {len(seeds)} seeds, budget {BUDGET} lookups ==")
    while queue and calls < BUDGET:
        h = queue.popleft()
        if h in seen or h == "thefinancepost.in":
            continue
        seen.add(h)
        calls += 1
        try:
            p = _profile(g, h)
        except Exception as e:
            print(f"VET|{h}|0|0|0|-|FAIL|{str(e)[:60]}|")
            continue
        text = f"{p.get('name', '')} {p.get('biography', '')}"
        media = (p.get("media") or {}).get("data", [])
        reels30 = sum(1 for m in media if m.get("media_product_type") == "REELS" and
                      (now - datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")).days <= 30)
        sc, fol = _score(text), p.get("followers_count", 0)
        keep = sc >= 1 and fol >= MIN_FOLLOWERS and reels30 >= 1
        kept += keep
        clean = lambda s: re.sub(r"[|\n\r]+", " ", s or "")[:90]
        print(f"VET|{p.get('username', h)}|{fol}|{sc}|{reels30}|{_region(text)}|{'KEEP' if keep else 'DROP'}|"
              f"{clean(p.get('name'))}|{clean(p.get('biography'))}")
        if keep:
            for m in media:
                for mention in MENTION.findall(m.get("caption") or ""):
                    mention = mention.rstrip(".").lower()
                    if mention not in seen:
                        queue.append(mention)
    print(f"== Discovery done: {calls} lookups, {kept} kept, {len(queue)} still queued ==")
