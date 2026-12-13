"""Creator discovery + vetting, resumable across runs (progress lives in state["discovery"]).

1. Vets candidates with Business Discovery (name, bio, followers, recent reels, captions).
2. Keeps accounts whose name/bio is clearly finance/fintech, with >= MIN_FOLLOWERS and a reel in the last 30 days.
3. Snowballs: @mentions in kept creators' recent captions (collabs, podcast guests) become new candidates.
Prints one machine-readable line per account:  VET|handle|followers|score|reels30d|region|KEEP/DROP|name|bio
Stops (never sleeps) when Meta's rolling usage gets high - the next hourly run simply continues.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from .config import ROOT, Channel
from .graph import GRAPH, Graph, GraphError

MIN_FOLLOWERS = 10_000
QUOTA = {"IN": 400, "GL": 100}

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
         "jaipur", "gujarat", "zerodha", "groww", "upstox", "angel one", "rbi", "epf", "ppf", "gst"]
HINGLISH = re.compile(r"\b(hai|hain|ka|ke|ki|kya|aap|apne|kaise|kar|karo|nahi|paisa|paise|mein|bhi|yeh|ye|toh)\b", re.I)
MENTION = re.compile(r"@([A-Za-z0-9._]{2,30})")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
FIELDS = "username,name,biography,followers_count,media_count,media.limit(15){caption,media_product_type,timestamp}"


def _score(text: str) -> int:
    t = f" {text.lower()} "
    return sum(1 for k in FIN if k in t) - 2 * sum(1 for k in BAD if k in t)


def _region(bio: str, captions: str) -> str:
    t = f" {bio.lower()} {captions.lower()} "
    if DEVANAGARI.search(bio + captions) or any(k in t for k in INDIA):
        return "IN"
    return "IN" if len(HINGLISH.findall(captions)) >= 8 else "GL"


def _seed_queue(ch: Channel) -> list[str]:
    path = ROOT / "channels" / f"candidates_{ch.id}.txt"
    seeds = [l.strip().lstrip("@").lower() for l in path.read_text().splitlines()
             if l.strip() and not l.startswith("#")] if path.exists() else []
    return list(dict.fromkeys(ch.watchlist + seeds))


def step(ch: Channel, g: Graph, state: dict, max_calls: int, stop_usage: int = 80) -> int:
    """Vet up to max_calls queued handles. Returns calls used."""
    d = state.setdefault("discovery", {})
    if "queue" not in d:
        d.update(queue=_seed_queue(ch), seen=[], kept={})
    seen = set(d["seen"])
    queue = d["queue"]
    now = datetime.now(timezone.utc)
    used = 0
    while queue and used < max_calls and g.usage < stop_usage:
        h = queue.pop(0)
        if h in seen or h == ch.ig_handle:
            continue
        seen.add(h)
        used += 1
        try:
            p = g._req("GET", f"{GRAPH}/{g.ig}",
                       params={"fields": f"business_discovery.username({h}){{{FIELDS}}}"})["business_discovery"]
        except GraphError as e:
            print(f"VET|{h}|0|0|0|-|FAIL|{str(e)[-60:]}|")
            continue
        media = (p.get("media") or {}).get("data", [])
        caps = " ".join((m.get("caption") or "") for m in media)
        bio = f"{p.get('name', '')} {p.get('biography', '')}"
        reels30 = sum(1 for m in media if m.get("media_product_type") == "REELS" and
                      (now - datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")).days <= 30)
        sc, fol, region = _score(bio), p.get("followers_count", 0), _region(bio, caps)
        keep = sc >= 1 and fol >= MIN_FOLLOWERS and reels30 >= 1
        user = p.get("username", h).lower()
        if keep:
            d["kept"][user] = {"followers": fol, "region": region, "score": sc, "name": (p.get("name") or "")[:60]}
            for m in MENTION.findall(caps):
                m = m.rstrip(".").lower()
                if m not in seen and m not in queue:
                    queue.append(m)
        clean = lambda s: re.sub(r"[|\n\r]+", " ", s or "")[:90]
        print(f"VET|{user}|{fol}|{sc}|{reels30}|{region}|{'KEEP' if keep else 'DROP'}|"
              f"{clean(p.get('name'))}|{clean(p.get('biography'))}")
    d["seen"] = sorted(seen)
    kept = d["kept"]
    n_in = sum(1 for v in kept.values() if v["region"] == "IN")
    print(f"== Discovery: {used} lookups this run | kept {len(kept)} total ({n_in} India, {len(kept) - n_in} global) "
          f"| {len(queue)} queued | Meta usage {g.usage}% ==")
    return used


def effective_watchlist(ch: Channel, state: dict) -> list[str]:
    """YAML watchlist + discovered creators (India up to 400, global up to 100, biggest first), minus dead handles."""
    kept = (state.get("discovery") or {}).get("kept", {})
    bad = state.get("bad_handles", {})
    out = list(ch.watchlist)
    for region, cap in QUOTA.items():
        ranked = sorted((h for h, v in kept.items() if v["region"] == region), key=lambda h: -kept[h]["followers"])
        out += ranked[:cap]
    return [h for h in dict.fromkeys(out) if bad.get(h, 0) < 3]
