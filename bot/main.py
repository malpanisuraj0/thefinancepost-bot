"""Daily pipeline for one channel.

  python -m bot.main --channel finance --mock --dry-run   # offline preview, no API calls
  python -m bot.main --channel finance --dry-run          # real data, render only, don't post
  python -m bot.main --channel finance --check            # which watchlist handles resolve
  python -m bot.main --channel finance                    # the real thing (GitHub Actions)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone

from .config import ROOT, load_channel
from .fetch import check_watchlist, fetch_live, fetch_mock
from .graph import GRAPH, Graph
from .rank import rank
from .broadcast import scene_cover, scene_item, scene_outro
from .design import Theme, render_carousel
from .storage import make_storage
from .summarize import build_caption, write_copy
from .transcribe import transcribe_reels
from .video import build_reel

IST = timezone(timedelta(hours=5, minutes=30))
MIN_ITEMS = 3
log = logging.getLogger("bot")


def list_accounts(token: str | None) -> None:
    import requests
    r = requests.get(f"{GRAPH}/me/accounts", timeout=30, params={
        "access_token": token, "fields": "name,instagram_business_account{id,username}"})
    if not r.ok:
        print(f"Token check FAILED ({r.status_code}): {r.json().get('error', {}).get('message', r.text[:200])}")
        print("Make sure META_ACCESS_TOKEN is a Facebook-Login (system user / page) token, not an Instagram-Login token.")
        return
    pages = r.json().get("data", [])
    if not pages:
        print("Token works but sees no Facebook Pages. Assign the Page + IG account to the system user, then regenerate the token.")
    for page in pages:
        ig = page.get("instagram_business_account") or {}
        print(f"Page: {page['name']:<30}  IG @{ig.get('username', '-'):<25} IG user id: {ig.get('id', 'not linked')}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", required=True)
    ap.add_argument("--mock", action="store_true", help="use tests/mock_<channel>.json instead of the API")
    ap.add_argument("--dry-run", action="store_true", help="render everything but don't upload/publish")
    ap.add_argument("--check", action="store_true", help="validate watchlist handles and exit")
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--list-accounts", action="store_true",
                    help="print the Pages + linked Instagram account ids your token can see")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    ch = load_channel(args.channel)
    if args.list_accounts:
        list_accounts(ch.access_token)
        return 0
    if args.mock and not args.dry_run:
        log.info("--mock implies --dry-run (never publish fake data)")
        args.dry_run = True
    if args.check:
        check_watchlist(ch)
        return 0

    now = datetime.now(timezone.utc)
    today = now.astimezone(IST)
    date_label = today.strftime("%d %b").upper().lstrip("0")
    out = ROOT / "out" / ch.id / today.strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)

    storage = make_storage(ch.id, args.dry_run)
    state = storage.load_state()
    reels, failed = (fetch_mock if args.mock else fetch_live)(ch, now)
    if failed:
        log.warning("%d handles failed Business Discovery: %s", len(failed), ", ".join(failed[:20]))

    candidates = rank(reels, ch, exclude_ids=set(state["posted_ids"]), limit=ch.top_n + 4)
    if len(candidates) < MIN_ITEMS:
        log.warning("only %d eligible reels - skipping today's post (grow the watchlist or lower min_views)", len(candidates))
        return 0
    transcribe_reels(candidates, ch, mock=args.mock)
    copy, final = write_copy(ch, candidates)
    if len(final) < MIN_ITEMS:
        log.warning("only %d reels survived content rules - skipping today's post", len(final))
        return 0

    edition = len(state["history"]) + 1
    th = Theme(ch)
    carousel = render_carousel(ch, copy, final, today, edition, out)
    total = len(final) + 2
    scenes = [dict(scene_cover(th, copy, final, date_label, total), vo=copy.get("intro_vo", ""),
                   caption=copy.get("intro_caption") or copy.get("intro_vo", ""))]
    for i, r in enumerate(final, 1):
        scenes.append(dict(scene_item(th, r, i, total), vo=r.get("vo", ""),
                           caption=r.get("vo_caption") or r.get("vo", "")))
    scenes.append(dict(scene_outro(th, final, total), vo=copy.get("outro_vo", ""),
                       caption=copy.get("outro_caption") or copy.get("outro_vo", "")))
    # When a trending Instagram sound gets attached at publish time, keep the local music out of the mix
    trending = ch.trending_audio and "reel" in ch.publish and not args.dry_run
    reel_path = build_reel(scenes, ch, out / "reel.mp4", use_tts=not args.no_tts, with_music=not trending)
    caption = build_caption(ch, copy, final, date_label)
    (out / "caption.txt").write_text(caption, encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps({"copy": copy, "reels": final}, indent=1, ensure_ascii=False, default=str))

    if args.dry_run:
        log.info("DRY RUN - output in %s", out)
        print(caption)
        return 0

    g = Graph(ch.ig_user_id, ch.access_token)
    results, ok = {}, True
    try:
        if "carousel" in ch.publish:
            urls = storage.upload(carousel, today.strftime("%Y-%m-%d"))
            results["carousel"] = g.publish_carousel(urls, caption)
            log.info("carousel published: %s", results["carousel"])
        if "reel" in ch.publish:
            if results and ch.reel_delay_minutes:
                log.info("waiting %d min before posting the reel", ch.reel_delay_minutes)
                time.sleep(ch.reel_delay_minutes * 60)
            audio = g.pick_trending_audio(ch.trending_audio_query, min_ms=10_000) if ch.trending_audio else None
            results["reel"] = g.publish_reel(reel_path, caption, audio=audio, audio_volume=ch.trending_audio_volume)
            if audio:
                results["audio"] = f"{audio.get('title')} - {audio.get('display_artist', '')}".strip(" -")
            log.info("reel published: %s", results["reel"])
    except Exception as e:
        ok = False
        log.error("publishing failed: %s", e)
    finally:
        if results:  # remember what we featured so tomorrow doesn't repeat it
            state["posted_ids"] = ([r["id"] for r in final] + state["posted_ids"])[:600]
            state["history"] = ([{"date": today.strftime("%Y-%m-%d"), **results}] + state["history"])[:120]
        storage.save_state(state)  # also wipes the day's images from the media branch
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
