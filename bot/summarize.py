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

SYSTEM = """You are the editor of The Finance Post - an Instagram page that every evening tells people which finance reels
mattered today and WHY. Think like a Netflix showrunner writing a cold open, not like a content bot.
For each reel you get its CAPTION, its numbers and, when available, a TRANSCRIPT of what the creator actually says
(auto speech-to-text, may have small errors). The transcript is the truth of the video - mine it for specifics.

VOICE
- Natural Hinglish (Roman script), the way a sharp 28-year-old Mumbai finance journalist talks to a friend.
- Specific beats generic, always: names, numbers, places, rules, before/after. "Bengaluru mein 80,000 ghar bik nahi rahe"
  beats "Real estate pe important update".
- Short sentences. Verbs. One idea per line. Light wit is good; cringe is not.
- NEVER use these AI-isms (or anything like them): insights, dive, deep dive, unlock, game-changer, must-watch,
  "miss nahi karna chahiye", "aapko jaana chahiye", journey, landscape, navigate, empower, delve, "in today's world",
  "let's", "dekho kaunse", "roundup ka time", exclamation marks everywhere, emoji chains.
- Never invent a fact, number or claim. If the reel is vague, describe it at the level it supports.
- Attribute: you report what creators said ("Sharan ka kehna hai...", "Neha ne bataya..."); you never advise.

THE HOOK (lead_hook) - the most important line of the whole post
- Pick the single most surprising, concrete fact across ALL of today's reels and state it plainly, like a headline
  that stops a thumb. Max 12 words. No question marks, no "you won't believe". Example style:
  "Bengaluru mein 80,000 naye ghar khaali pade hain" / "PF ka 90% ab bina reason nikal sakte ho".

PER REEL
- headline: max 9 words, specific, like a newspaper headline - not a topic label.
- summary: 2 short sentences, max 34 words total: WHAT the creator said, with the concrete detail (number/rule/example).
- why: max 16 words - why a normal salaried Indian should care. Starts with "Kyun matter karta hai:" is NOT allowed;
  just say it ("Agle saal EMI badh sakti hai agar..." style).
- highlight: the sharpest line from the reel itself (quote-like, max 18 words), not a repeat of the headline.
- tag: 1-2 word UPPERCASE topic (REAL ESTATE, PF, TAX, MARKETS, IPO, CREDIT CARDS...).
- No emojis in headline/summary/why/highlight/tag.
- skip=true for anything the channel rules exclude, or pure promo/giveaway/course pitch with no substance.
{rules}

VOICEOVER (reads over the reel; fast, energetic, conversational - a friend narrating, not a robot anchor)
- vo fields are what the TTS voice reads. {vo_style}
- vo_caption fields: the SAME words in Roman-script Hinglish (shown as on-screen captions).
- intro_vo: the cold open = the lead_hook said out loud + a 3-5 word tease ("...aur ye toh sirf shuruaat hai").
- each item's vo: 2 sentences, max 30 words: who said it + the concrete point. Start with the creator's first name,
  not "Number 1". Vary the openings.
- outro_vo: one line that closes the episode and teases tomorrow ("Kal shaam 7 baje, agla episode."), no begging to follow.

Return ONLY a JSON object, no markdown."""

SCHEMA_HINT = """JSON shape:
{
  "lead_hook": "max 12 words - the thumb-stopping fact of the day",
  "cover_subtitle": "max 16 words - what else is in today's episode, concrete",
  "caption_hook": "first line of the Instagram caption: the lead_hook rewritten as a sentence (max 1 emoji)",
  "editor_note": "2 sentences, max 35 words: the day's theme in plain words, like an editor's note",
  "intro_vo": "...", "intro_caption": "...",
  "outro_vo": "...", "outro_caption": "...",
  "items": [{"id": "...", "skip": false, "tag": "REAL ESTATE", "headline": "...", "summary": "...", "why": "...",
             "highlight": "...", "vo": "...", "vo_caption": "..."}]
}"""

AI_ISMS = re.compile(r"\b(insights?|deep[- ]dive|dive in(to)?|unlock(s|ed)?|game[- ]?changer|must[- ]watch|delve|"
                     r"navigat(e|ing)|empower(s|ing)?|landscape|journey)\b", re.I)


ROMAN = {"हैं": "hain", "है": "hai", "।": ".", "का": "ka", "की": "ki", "के": "ke", "में": "mein", "और": "aur",
         "नहीं": "nahi", "भी": "bhi", "तो": "toh", "को": "ko", "से": "se"}
DEVA_WORD = re.compile(r"[\u0900-\u097F]+")


def romanize(s: str) -> str:
    """Roman-script fields must not carry stray Devanagari (models sometimes slip 'है।' in)."""
    s = (s or "").replace("।", ".")
    return DEVA_WORD.sub(lambda m: ROMAN.get(m.group(0), m.group(0)), s)


def de_ai(s: str) -> str:
    """Last-line defence against stock AI phrasing slipping through."""
    s = AI_ISMS.sub("", romanize(s))
    s = re.sub(r"!{2,}", "!", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ,-")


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


GROQ_PREFERRED = ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b", "qwen/qwen3-32b"]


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
    """Free option: Groq's OpenAI-compatible API. Tries strict JSON mode, then plain mode, then a second model."""
    key = env("GROQ_API_KEY")
    system = SYSTEM.format(rules=("Channel rules:\n" + ch.content_rules.strip()) if ch.content_rules else "",
                           vo_style=_vo_style(ch))
    user = SCHEMA_HINT + "\n\nToday's ranked reels:\n" + _payload(reels, ch)
    first = os.environ.get("GROQ_LLM_MODEL") or _groq_model(key)
    models = list(dict.fromkeys([first] + [m for m in GROQ_PREFERRED if m != first]))
    last_err = None
    for model in models[:3]:
        for json_mode in (True, False):
            body = {"model": model, "temperature": 0.7, "max_tokens": 8000,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=180,
                              headers={"Authorization": f"Bearer {key}"}, json=body)
            if not r.ok:
                last_err = f"{model} json={json_mode}: {r.status_code} {r.text[:300]}"
                log.warning("Groq attempt failed - %s", last_err)
                continue
            text = r.json()["choices"][0]["message"].get("content") or ""
            m = re.search(r"\{.*\}", text, re.S)
            if not m:
                last_err = f"{model}: no JSON in reply"
                continue
            try:
                out = json.loads(m.group(0))
            except ValueError as e:
                last_err = f"{model}: bad JSON ({e})"
                continue
            log.info("copy written by Groq %s (json_mode=%s)", model, json_mode)
            return out
    raise RuntimeError(last_err or "Groq failed")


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
        r["highlight"] = clean_card_text(de_ai(it.get("highlight", ""))).strip('"“” ')
        r["why"] = clean_card_text(de_ai(it.get("why", "")))
        r["headline"] = de_ai(r["headline"])
        r["summary"] = de_ai(r["summary"])
        r["highlight_from_video"] = bool(r.get("transcript"))
        r["vo"] = (it.get("vo") or "").strip()
        r["vo_caption"] = clean_card_text(romanize(it.get("vo_caption") or "")) or None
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
    copy["cover_title"] = clean_card_text(de_ai(copy.get("lead_hook") or copy.get("cover_title") or f"Aaj ke Top {n} Reels"))
    copy["cover_subtitle"] = clean_card_text(de_ai(copy.get("cover_subtitle", "")))
    for k in ("cover_title", "caption_hook", "intro_vo", "intro_caption"):
        if copy.get(k):
            copy[k] = count_re.sub(str(n), copy[k])
    copy["cover_subtitle"] = clean_card_text(copy.get("cover_subtitle", ""))
    return copy, final


def build_caption(ch: Channel, copy: dict, reels: list[dict], date_label: str, edition: int = 1,
                  detail: int = 2) -> str:
    """Editorial caption. detail=2: summary + why per story, 1: summary only, 0: headlines only."""
    hook = de_ai(copy.get("caption_hook") or copy.get("lead_hook") or "").strip()
    lines = [hook, ""]
    if copy.get("editor_note"):
        lines += [de_ai(copy["editor_note"]).strip(), ""]
    lines += [f"EP {edition:02d} · {ch.display_name} · {date_label.title()}", ""]
    for r in reels:
        lines.append(f"{r['rank']:02d} — {r['headline']}")
        lines.append(f"@{r['username']} · {fmt_num(r['views_eff'], ch.number_style)} views")
        if detail >= 1 and r.get("summary"):
            lines.append(de_ai(r["summary"]))
        if detail >= 2 and r.get("why"):
            lines.append(f"→ {de_ai(r['why'])}")
        lines.append("")
    lines += ["Saare reels unke creators ke hain - poori baat sunne ke liye unke profile pe jaayein."]
    if ch.disclaimer:
        lines += [ch.disclaimer.strip()]
    lines += ["", f"Roz shaam 7 baje, naya episode. @{ch.ig_handle}", "",
              " ".join(f"#{h.lstrip('#')}" for h in ch.hashtags[:6])]
    cap = "\n".join(l for l in lines if l is not None).strip()
    if len(cap) > 2150 and detail > 0:  # Instagram caps captions at 2,200 chars: trim detail first
        return build_caption(ch, copy, reels, date_label, edition, detail - 1)
    return cap[:2150]
