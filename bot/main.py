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
import os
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
    """Diagnose a token: who it is, what it may do, which Pages / IG accounts it can reach."""
    import requests

    def get(path, **params):
        r = requests.get(f"{GRAPH}/{path}", timeout=30, params={"access_token": token, **params})
        body = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
        return r.ok, body

    ok, me = get("me", fields="id,name")
    if not ok:
        print(f"Token check FAILED: {me.get('error', {}).get('message', me)}")
        print("Make sure META_ACCESS_TOKEN is a Facebook-Login (system user) token starting with EAA.")
        return
    print(f"Token belongs to: {me.get('name')} (id {me.get('id')})")
    ok, perms = get("me/permissions")
    granted = sorted(p["permission"] for p in perms.get("data", []) if p.get("status") == "granted")
    need = {"instagram_basic", "instagram_content_publish", "pages_read_engagement", "pages_show_list", "business_management"}
    print("Permissions granted:", ", ".join(granted) or "none")
    if need - set(granted):
        print("MISSING permissions:", ", ".join(sorted(need - set(granted))), "-> regenerate the token with these ticked")
    found = False
    ok, pages = get("me/accounts", fields="id,name,access_token,instagram_business_account{id,username},"
                                         "connected_instagram_account{id,username}")
    for page in pages.get("data", []):
        found = True
        ig = page.get("instagram_business_account") or page.get("connected_instagram_account") or {}
        if not ig and page.get("access_token"):  # some setups only expose the link to the Page's own token
            r = requests.get(f"{GRAPH}/{page['id']}", timeout=30, params={
                "access_token": page["access_token"],
                "fields": "instagram_business_account{id,username},connected_instagram_account{id,username}"})
            if r.ok:
                ig = r.json().get("instagram_business_account") or r.json().get("connected_instagram_account") or {}
        print(f"Page: {page['name']} (page id {page['id']})  ->  IG @{ig.get('username', '-')}  "
              f"IG user id: {ig.get('id', 'NOT LINKED to this Page')}")
        if ig.get("id"):
            print(f"\n>>> Save this as the GitHub secret IG_USER_ID_FINANCE:  {ig['id']}\n")
    ok, biz = get("me/businesses", fields="id,name")
    for b in biz.get("data", []):
        print(f"Business portfolio: {b['name']} (id {b['id']})")
        for edge in ("owned_pages", "client_pages"):
            _, op = get(f"{b['id']}/{edge}", fields="name,instagram_business_account{id,username}")
            for page in op.get("data", []):
                ig = page.get("instagram_business_account") or {}
                found = True
                print(f"  Page in portfolio: {page['name']:<28} IG @{ig.get('username', '-')}  IG user id: {ig.get('id', 'not linked')}")
        _, igs = get(f"{b['id']}/instagram_accounts", fields="id,username")
        for a in igs.get("data", []):
            print(f"  IG account in portfolio: @{a.get('username')} (id {a.get('id')}) - note: use the IG user id shown next to a Page above")
    if not found:
        print("No Pages visible. In Business settings -> System users -> financepost-bot -> Assign assets: give the Page "
              "Full control, then click Generate token again (assets added after a token was made need a new token).")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", required=True)
    ap.add_argument("--mock", action="store_true", help="use tests/mock_<channel>.json instead of the API")
    ap.add_argument("--dry-run", action="store_true", help="render everything but don't upload/publish")
    ap.add_argument("--check", action="store_true", help="validate watchlist handles, run discovery, exit")
    ap.add_argument("--collect", action="store_true", help="hourly: cache the next slice of creators' reels")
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
    if args.check or args.collect:
        from .collect import collect
        from .discover import step as discover_step
        storage = make_storage(ch.id, dry_run=False)
        state = storage.load_state()
        g = Graph(ch.ig_user_id, ch.access_token)
        if args.check:
            check_watchlist(ch)
            discover_step(ch, g, state, max_calls=170, stop_usage=85)
        else:
            collect(ch, g, state, max_calls=120, stop_usage=70)
            if g.usage < 60:  # spare budget this hour -> keep discovering creators
                discover_step(ch, g, state, max_calls=60, stop_usage=70)
        storage.save_state(state)
        return 0

    now = datetime.now(timezone.utc)
    today = now.astimezone(IST)
    date_label = today.strftime("%d %b").upper().lstrip("0")
    out = ROOT / "out" / ch.id / today.strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)

    storage = make_storage(ch.id, args.dry_run)
    state = storage.load_state()
    if (not args.dry_run and os.environ.get("GITHUB_EVENT_NAME") == "schedule"
            and any(h.get("date") == today.strftime("%Y-%m-%d") and h.get("carousel") for h in state["history"])):
        log.info("already posted today - skipping this scheduled run")
        return 0
    if args.mock:
        reels, _ = fetch_mock(ch, now)
    else:
        from .collect import reels_for_post
        reels = reels_for_post(ch, Graph(ch.ig_user_id, ch.access_token), state)
        if not args.dry_run:
            storage.save_state(state)   # keep the refreshed cache even if today gets skipped

    exclude = set(state["posted_ids"]) if ch.exclude_posted else set()
    candidates = rank(reels, ch, exclude_ids=exclude, limit=ch.top_n + 4)
    if len(candidates) < MIN_ITEMS:
        log.warning("only %d eligible reels - skipping today's post (grow the watchlist or lower min_views)", len(candidates))
        return 0
    transcribe_reels(candidates, ch, mock=args.mock)
    copy, final = write_copy(ch, candidates)
    if len(final) < MIN_ITEMS:
        log.warning("only %d reels survived content rules - skipping today's post", len(final))
        return 0

    edition = len({h.get("date") for h in state["history"]}) + 1
    th = Theme(ch)
    carousel = render_carousel(ch, copy, final, today, edition, out)
    total = len(final) + 2
    scenes = [dict(scene_cover(th, copy, final, date_label, total, edition), vo=copy.get("intro_vo", ""),
                   caption=copy.get("intro_caption") or copy.get("intro_vo", ""))]
    for i, r in enumerate(final, 1):
        scenes.append(dict(scene_item(th, r, i, total), vo=r.get("vo", ""),
                           caption=r.get("vo_caption") or r.get("vo", "")))
    scenes.append(dict(scene_outro(th, final, total, edition), vo=copy.get("outro_vo", ""),
                       caption=copy.get("outro_caption") or copy.get("outro_vo", "")))
    # When a trending Instagram sound gets attached at publish time, keep the local music out of the mix
    trending = ch.trending_audio and "reel" in ch.publish and not args.dry_run
    try:
        reel_path = build_reel(scenes, ch, out / "reel.mp4", use_tts=not args.no_tts, with_music=not trending)
    except RuntimeError as e:
        log.error("reel skipped: %s", e)
        reel_path = None
    caption = build_caption(ch, copy, final, date_label, edition)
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
        if "reel" in ch.publish and reel_path:
            if results and ch.reel_delay_minutes:
                log.info("waiting %d min before posting the reel", ch.reel_delay_minutes)
                time.sleep(ch.reel_delay_minutes * 60)
            audio = g.pick_trending_audio(ch.trending_audio_query, min_ms=10_000) if ch.trending_audio else None
            # Hosted video_url is the reliable route (Meta's direct rupload returned ProcessingFailedError for us)
            try:
                vurl = storage.upload([reel_path], today.strftime("%Y-%m-%d") + "-reel")[0]
            except Exception as e:
                log.warning("could not host the reel (%s) - trying direct upload", str(e)[:160])
                vurl = None
            results["reel"] = g.publish_reel(reel_path, caption, audio=audio,
                                             audio_volume=ch.trending_audio_volume, video_url=vurl)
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
