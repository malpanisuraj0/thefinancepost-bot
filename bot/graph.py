"""Thin client for the Instagram API with Facebook Login (graph.facebook.com).

Covers the two things the bot needs:
  * Business Discovery  - read other Creator/Business accounts' recent media + metrics
  * Content Publishing  - post carousels (image_url) and reels (resumable upload)
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)

GRAPH_VERSION = os.environ.get("GRAPH_API_VERSION", "v27.0")
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"

MEDIA_FIELDS = (
    "id,caption,media_type,media_product_type,timestamp,permalink,"
    "like_count,comments_count,view_count,media_url"
)


class GraphError(RuntimeError):
    pass


class Graph:
    def __init__(self, ig_user_id: str, token: str):
        if not ig_user_id or not token:
            raise GraphError("Missing IG user id or access token (check GitHub secrets / env vars).")
        self.ig = ig_user_id
        self.token = token
        self.s = requests.Session()
        self.usage = 0        # worst % of Meta's rolling rate-limit buckets, from response headers
        self.calls = 0

    # ------------------------------------------------------------------ core
    def _req(self, method: str, url: str, **kw) -> dict:
        params = kw.pop("params", {}) or {}
        params.setdefault("access_token", self.token)
        for attempt in range(4):
            r = self.s.request(method, url, params=params, timeout=60, **kw)
            self.calls += 1
            self.track(r.headers)
            if r.status_code < 400:
                return r.json()
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"raw": r.text}
            err = body.get("error", {})
            # 4 / 17 / 32 / 613 = rate limiting, 2 = transient
            if err.get("code") in (2, 4, 17, 32, 613) and attempt < 3:
                wait = 30 * (attempt + 1)
                log.warning("Graph rate/transient error %s, retrying in %ss", err.get("code"), wait)
                time.sleep(wait)
                continue
            raise GraphError(f"{method} {url.split('?')[0]} -> {r.status_code}: {err.get('message') or body}")
        raise GraphError("unreachable")

    def track(self, headers) -> None:
        worst = 0
        for h in ("x-business-use-case-usage", "x-app-usage"):
            raw = headers.get(h)
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            blocks = [data] if h == "x-app-usage" else [b for v in data.values() for b in v]
            for b in blocks:
                worst = max(worst, b.get("call_count", 0), b.get("total_time", 0), b.get("total_cputime", 0))
        self.usage = worst

    # ------------------------------------------------------ business discovery
    def discover(self, username: str, media_limit: int = 25) -> dict:
        fields = (
            f"business_discovery.username({username})"
            f"{{username,name,profile_picture_url,followers_count,"
            f"media.limit({media_limit}){{{MEDIA_FIELDS}}}}}"
        )
        data = self._req("GET", f"{GRAPH}/{self.ig}", params={"fields": fields})
        return data["business_discovery"]

    # ---------------------------------------------------------- publishing
    def _wait_ready(self, container_id: str, timeout_s: int = 600) -> None:
        t0 = time.time()
        while True:
            st = self._req("GET", f"{GRAPH}/{container_id}", params={"fields": "status_code,status"})
            code = st.get("status_code")
            if code == "FINISHED":
                return
            if code in ("ERROR", "EXPIRED"):
                raise GraphError(f"container {container_id} {code}: {st.get('status')}")
            if time.time() - t0 > timeout_s:
                raise GraphError(f"container {container_id} still {code} after {timeout_s}s")
            time.sleep(10)

    def _publish(self, creation_id: str) -> str:
        res = self._req("POST", f"{GRAPH}/{self.ig}/media_publish", data={"creation_id": creation_id})
        media_id = res["id"]
        link = self._req("GET", f"{GRAPH}/{media_id}", params={"fields": "permalink"}).get("permalink")
        return link or media_id

    def publish_carousel(self, image_urls: list[str], caption: str) -> str:
        if not 2 <= len(image_urls) <= 10:
            raise GraphError("carousel needs 2-10 images")
        children = []
        for url in image_urls:
            c = self._req("POST", f"{GRAPH}/{self.ig}/media",
                          data={"image_url": url, "is_carousel_item": "true"})
            children.append(c["id"])
        for cid in children:
            self._wait_ready(cid, timeout_s=180)
        parent = self._req("POST", f"{GRAPH}/{self.ig}/media", data={
            "media_type": "CAROUSEL", "children": ",".join(children), "caption": caption,
        })
        self._wait_ready(parent["id"], timeout_s=300)
        return self._publish(parent["id"])

    def pick_trending_audio(self, query: str = "", min_ms: int = 10_000) -> dict | None:
        """Instagram Audio API: no query -> Instagram's trending music authorised for third-party use."""
        params = {"user_id": self.ig, "audio_type": "music"}
        if query:
            params["search_query"] = query
        try:
            data = self._req("GET", f"{GRAPH}/ig_audio", params=params).get("data", [])
        except GraphError as e:
            log.warning("trending audio search failed, posting with our own audio: %s", e)
            return None
        for a in data:
            if (a.get("duration_in_ms") or 0) >= min_ms:
                log.info("trending audio: %s - %s", a.get("title"), a.get("display_artist"))
                return a
        log.info("no usable trending audio returned (%d results) - posting with our own audio", len(data))
        return None

    def publish_reel(self, video_path: Path, caption: str, thumb_offset_ms: int = 600,
                     audio: dict | None = None, audio_volume: int = 18, video_url: str | None = None,
                     extra: dict | None = None) -> str:
        """Resumable upload straight from disk. Optional trending audio sits under our voiceover."""
        import json as _json
        data = {"media_type": "REELS", "caption": caption,
                "share_to_feed": "true", "thumb_offset": str(thumb_offset_ms), **(extra or {})}
        if video_url:
            data["video_url"] = video_url      # Meta fetches the file itself (same route as carousel images)
        else:
            data["upload_type"] = "resumable"  # we push the bytes to rupload.facebook.com
        if audio:
            data["audio_configuration"] = _json.dumps({"audio_id": audio["audio_id"],
                                                       "audio_volume": audio_volume, "video_volume": 100})
        try:
            c = self._req("POST", f"{GRAPH}/{self.ig}/media", data=data)
        except GraphError as e:
            if not audio:
                raise
            log.warning("attaching trending audio failed (%s) - retrying without it", e)
            return self.publish_reel(video_path, caption, thumb_offset_ms, audio=None, video_url=video_url, extra=extra)
        cid = c["id"]
        if not video_url:
            upload_uri = c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{cid}"
            data = Path(video_path).read_bytes()
            r = self.s.post(upload_uri, data=data, timeout=600, headers={
                "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(data)),
                "Content-Type": "application/octet-stream",
            })
            if r.status_code >= 400:
                raise GraphError(f"reel upload failed {r.status_code}: {r.text[:300]}")
        self._wait_ready(cid, timeout_s=900)
        return self._publish(cid)

    def publishing_quota(self) -> dict:
        return self._req("GET", f"{GRAPH}/{self.ig}/content_publishing_limit",
                         params={"fields": "config,quota_usage"})
