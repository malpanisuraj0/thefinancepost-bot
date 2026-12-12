"""Turn ranked reels into Hinglish news copy (cards, caption, voiceover) with an LLM.

Uses the Anthropic Messages API if ANTHROPIC_API_KEY is set, otherwise a plain
template fallback so dry-runs work offline.
"""
from __future__ import annotations

import json
import logging
import os
import re

import requests

from .config import Channel, env
from .fmt import fmt_num

log = logging.getLogger(__name__)

SYSTEM = """You are the writer for an Instagram news-style page that does a daily roundup of the top reels from creators in one niche.
For each reel you get its CAPTION, its numbers and, when available, a TRANSCRIPT of what the creator says in it
(auto speech-to-text, may contain small errors). Prefer the transcript: it is what the video actually says.

Rules:
- Write in natural Hinglish (Hindi + English mix, Roman script) like a sharp Indian news anchor on Instagram. Short, punchy, no cringe.
- Never invent facts that are not in the caption. If a caption is vague, describe the topic at the level the caption supports ("Market crash pe apna take", not made-up numbers).
- Attribute everything to the creator ("@handle ke hisaab se", "@handle bata rahe hain"). You report what creators said; you don't endorse it.
- No emojis inside headline / summary / tag (they break the card font). Emojis are fine in caption_hook.
- headline: max 8 words. summary: max 20 words. tag: 1-2 word UPPERCASE topic label in English.
- highlight: THE single most interesting, specific takeaway from the reel - a number, a rule, a surprising claim,
  or the punchline - max 18 words, in Hinglish. Must come from the transcript (or caption if no transcript).
  Don't repeat the headline. It's what the creator said, so frame it as theirs, never as our advice.
  If nothing specific is available, give the clearest point you can without inventing.
- Set skip=true for any reel you shouldn't feature under the channel rules below, or whose caption is just promo/giveaway/collab ad with no substance.
{rules}

Voiceover: energetic, fast Instagram-news-anchor delivery - punchy, conversational, no filler.
- vo fields are what the TTS voice reads. {vo_style}
- vo_caption fields are the SAME words in Roman-script Hinglish - shown as on-screen captions.
- intro_vo is the HOOK heard in the first 2 seconds: max 10 words, curiosity-driven (no "namaste doston").
Each item's vo is ~2 short sentences (max ~26 words) and should land the highlight that a voice will read over that card. Start with the rank ("Number 1...").
Return ONLY a JSON object, no markdown."""

SCHEMA_HINT = """JSON shape:
{
  "cover_title": "max 6 words, e.g. 'Aaj ke Top 7 Reels'",
  "cover_subtitle": "max 12 words teaser of what's inside",
  "caption_hook": "1-2 line Hinglish hook for the post caption (emojis ok)",
  "intro_vo": "hook, max 10 words", "intro_caption": "same in Roman Hinglish",
  "outro_vo": "1 sentence asking to follow for the daily roundup", "outro_caption": "same in Roman Hinglish",
  "items": [{"id": "...", "skip": false, "tag": "MARKETS", "headline": "...", "summary": "...", "highlight": "...", "vo": "...", "vo_caption": "..."}]
}"""

EMOJI_RE = re.compile("[\U00010000-\U0010FFFF☀-➿️‍]+")


def clean_card_text(s: str) -> str:
    return re.sub(r"\s+", " ", EMOJI_RE.sub("", s or "")).strip()


def _vo_style(ch: Channel) -> str:
    if ch.tts_voice.startswith("hi-"):
        return ("Write vo in Hindi using DEVANAGARI script, keeping English words/brand names/numbers in Latin script "
                "where that's how people say them (a Hindi TTS voice will read it).")
    return "Write vo in Roman-script Hinglish."


def _payload(reels: list[dict], ch: Channel) -> str:
    rows = []
    for r in reels:
        rows.append({
            "id": r["id"], "rank": r["rank"], "creator": f"@{r['username']}", "creator_name": r["name"],
            "views": fmt_num(r["views_eff"], ch.number_style), "breakout_vs_their_usual": r.get("breakout"),
            "caption": r["caption"][:1200],
            "transcript": (r.get("transcript") or None) and r["transcript"][:2500],
        })
    return json.dumps({"channel": ch.display_name, "niche_tagline": ch.tagline,
                       "note": f"These are ranked candidates. The post will feature the first {ch.top_n} that are not skipped, "
                               f"so say 'Top {ch.top_n}' in titles.",
                       "reels": rows}, ensure_ascii=False)


def _call_claude(ch: Channel, reels: list[dict]) -> dict:
    key = env("ANTHROPIC_API_KEY")
    system = SYSTEM.format(rules=("Channel rules:\n" + ch.content_rules.strip()) if ch.content_rules else "",
                           vo_style=_vo_style(ch))
    body = {
        "model": os.environ.get("LLM_MODEL", ch.llm_model),
        "max_tokens": 4000,
        "system": system,
        "messages": [{"role": "user", "content": SCHEMA_HINT + "\n\nToday's ranked reels:\n" + _payload(reels, ch)}],
    }
    r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=120, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json",
    })
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0))


GROQ_PREFERRED = ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b"]


def _groq_model(key: str) -> str:
    """Groq's free-tier catalogue changes; pick the best model that is live right now."""
    r = requests.get("https://api.groq.com/openai/v1/models", timeout=30, headers={"Authorization": f"Bearer {key}"})
    r.raise_for_status()
    live = [m["id"] for m in r.json().get("data", [])]
    for m in GROQ_PREFERRED:
        if m in live:
            return m
    chat = [m for m in live if not any(x in m for x in ("whisper", "tts", "guard", "orpheus", "playai"))]
    if not chat:
        raise RuntimeError("no Groq chat model available")
    return chat[0]


def _call_groq(ch: Channel, reels: list[dict]) -> dict:
    """Free option: same prompt on Groq's free tier (OpenAI-compatible API)."""
    key = env("GROQ_API_KEY")
    system = SYSTEM.format(rules=("Channel rules:\n" + ch.content_rules.strip()) if ch.content_rules else "",
                           vo_style=_vo_style(ch))
    model = os.environ.get("GROQ_LLM_MODEL") or _groq_model(key)
    log.info("writing copy with Groq model %s", model)
    r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=180,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"model": model, "temperature": 0.6, "max_tokens": 6000,
                            "response_format": {"type": "json_object"},
                            "messages": [{"role": "system", "content": system},
                                         {"role": "user", "content": SCHEMA_HINT + "\n\nToday's ranked reels:\n" + _payload(reels, ch)}]})
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0))


def _fallback(ch: Channel, reels: list[dict]) -> dict:
    items = []
    for r in reels:
        cap = re.sub(r"[#@]\w[\w.]*", "", r["caption"])
        lines = [l.strip(" -") for l in re.split(r"[\n.!?]", clean_card_text(cap)) if l.strip(" -")]
        head = " ".join((lines[0] if lines else "Naya reel").split()[:8]).rstrip(" ,;:-")
        summ = " ".join(" ".join(lines[1:3]).split()[:24]) or f"@{r['username']} ka latest reel trend kar raha hai."
        src = r.get("transcript") or " ".join(lines[1:])
        sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", src) if len(x.split()) >= 5]
        pick = next((x for x in sents if re.search(r"\d", x)), sents[1] if len(sents) > 1 else (sents[0] if sents else ""))
        words = pick.split()
        hl = " ".join(words[:18])
        if len(words) > 18:  # cut at the last clause boundary instead of mid-phrase
            hl = (hl.rsplit(",", 1)[0] if "," in hl else hl) + "…"
        items.append({"id": r["id"], "skip": False, "tag": "TRENDING", "headline": head, "summary": summ, "highlight": hl,
                      "vo": f"Number {r['rank']}: {r['name']}, {fmt_num(r['views_eff'], ch.number_style)} views. {hl}",
                      "vo_caption": f"Number {r['rank']}: {r['name']}, {fmt_num(r['views_eff'], ch.number_style)} views. {hl}"})
    n = min(len(reels), ch.top_n)
    return {"cover_title": f"Aaj ke Top {n} Reels", "cover_subtitle": f"{ch.tagline} - ek swipe mein poora din",
            "caption_hook": f"Aaj ke top {n} reels, ek hi post mein", "intro_vo": f"Aaj ke top {n} reels, chaliye shuru karte hain.",
            "outro_vo": "Roz ka roundup chahiye toh follow kar lo.", "items": items,
            "intro_caption": f"Aaj ke top {n} reels, chaliye shuru karte hain.",
            "outro_caption": "Roz ka roundup chahiye toh follow kar lo."}


def write_copy(ch: Channel, candidates: list[dict]) -> tuple[dict, list[dict]]:
    """Returns (copy, final_reels). Skipped reels are dropped and later candidates backfill."""
    copy = None
    # Claude if a key is set (best Hinglish), else Groq's free tier, else plain templates
    for name, key, fn in (("Claude", "ANTHROPIC_API_KEY", _call_claude), ("Groq", "GROQ_API_KEY", _call_groq)):
        if copy is None and env(key):
            try:
                copy = fn(ch, candidates)
            except Exception as e:  # never let copywriting kill the daily post
                log.error("%s copywriting failed (%s) - trying next option", name, e)
    if copy is None:
        log.warning("no LLM available - using template copy")
        copy = _fallback(ch, candidates)

    by_id = {it["id"]: it for it in copy.get("items", [])}
    final = []
    for r in candidates:
        it = by_id.get(r["id"])
        if not it or it.get("skip"):
            continue
        r["tag"] = clean_card_text(it.get("tag", "TRENDING")).upper()[:18]
        r["headline"] = clean_card_text(it.get("headline", ""))
        r["summary"] = clean_card_text(it.get("summary", ""))
        r["highlight"] = clean_card_text(it.get("highlight", "")).strip('"“” ')
        r["highlight_from_video"] = bool(r.get("transcript"))
        r["vo"] = (it.get("vo") or "").strip()
        r["vo_caption"] = clean_card_text(it.get("vo_caption") or "") or None
        final.append(r)
        if len(final) >= ch.top_n:
            break
    for i, r in enumerate(final, 1):
        if r["rank"] != i and r["vo"]:
            r["vo"] = re.sub(r"^(Number|नंबर)\s*\d+", lambda m: f"{m.group(1)} {i}", r["vo"])
            if r.get("vo_caption"):
                r["vo_caption"] = re.sub(r"^(Number)\s*\d+", lambda m: f"{m.group(1)} {i}", r["vo_caption"], flags=re.I)
        r["rank"] = i
    n = len(final)
    count_re = re.compile(r"\b\d+\b(?=\s*(?:top\s*)?(?:reels?|रील))", re.I)
    copy["cover_title"] = clean_card_text(copy.get("cover_title") or f"Aaj ke Top {n} Reels")
    for k in ("cover_title", "caption_hook", "intro_vo", "intro_caption"):
        if copy.get(k):
            copy[k] = count_re.sub(str(n), copy[k])
    copy["cover_subtitle"] = clean_card_text(copy.get("cover_subtitle", ""))
    return copy, final


def build_caption(ch: Channel, copy: dict, reels: list[dict], date_label: str, with_highlights: bool = True) -> str:
    lines = [copy.get("caption_hook", "").strip(), "", f"{ch.tagline} | {date_label}", ""]
    for r in reels:
        lines.append(f"{r['rank']}. @{r['username']} - {r['headline']} ({fmt_num(r['views_eff'], ch.number_style)} views)")
        if with_highlights and r.get("highlight"):
            lines.append(f"   ↳ {r['highlight']}")
    lines += ["", "Saare reels ka credit original creators ko. Full reel dekhne ke liye unke profile pe jaayein."]
    if ch.disclaimer:
        lines += ["", ch.disclaimer.strip()]
    lines += ["", f"Follow @{ch.ig_handle} for the daily roundup", "", " ".join(f"#{h.lstrip('#')}" for h in ch.hashtags[:12])]
    cap = "\n".join(lines).strip()
    if len(cap) > 2150 and with_highlights:  # Instagram caps captions at 2,200 chars: drop highlights first
        return build_caption(ch, copy, reels, date_label, with_highlights=False)
    return cap[:2150]  # Instagram caption limit is 2,200 chars
