"""Writes a new original 4-part moral story when the queue runs out (Claude if ANTHROPIC_API_KEY, else Groq)."""
from __future__ import annotations

import json
import logging
import re

import requests

from bot.config import env

log = logging.getLogger(__name__)
ACCENTS = ["#E8B04B", "#5FB3A6", "#E07A5F", "#9C8ADE", "#7FB069", "#D4A5A5"]

PROMPT = """You write "Once Upon a Lesson", an Instagram page of ORIGINAL Indian moral stories told in 4 reels.

Write ONE new story. Hard rules:
- Wholly original. Not Panchatantra, Jataka, Akbar-Birbal, Tenali Raman, Aesop, a known viral story,
  a film or a book. No real or famous people, brands, religions, castes, politics, or real crimes.
  No violence, self-harm, illness detail or anything unsuitable for families.
- Indian everyday setting (a town, a trade, a family, an office), 2-4 named characters.
- 4 parts. Parts 1-3 each END on a cliffhanger: a reveal or question answered only in the next part.
  The moral is never stated until part 4. Part 4 ends with a twist that pays off part 1's hook.
- Each part: a hook (1 sentence, starts mid-action), 4-5 scene lines (1-2 short sentences each),
  then "cliff" (parts 1-3) or "moral" (part 4, 1-2 sentences). Parts 2-4 start with a one-line "recap"
  beginning "Pichhle part mein:". About 90-110 spoken words per part.
- Every line twice: "cap" = Hinglish in Roman script (for captions), "say" = the same line in Devanagari
  Hindi, English words may stay Latin (for the voice). Numbers in "say" as Hindi words.
- "question": one comment prompt per part (a guess or an opinion), no emoji.
- Plain human words. No "dive", "unlock", "game-changer", no emoji.
Titles already used (do not repeat or imitate): {used}

Return ONLY JSON:
{{"id": "kebab-case-title", "title": "Title in Hinglish", "tags": ["#hindikahani", "#moralstory"],
  "parts": [
   {{"hook": {{"cap": "", "say": ""}}, "scenes": [{{"cap": "", "say": ""}}], "cliff": {{"cap": "", "say": ""}}, "question": ""}},
   {{"recap": {{"cap": "", "say": ""}}, "hook": {{...}}, "scenes": [...], "cliff": {{...}}, "question": ""}},
   {{"recap": ..., "hook": ..., "scenes": [...], "cliff": ..., "question": ""}},
   {{"recap": ..., "hook": ..., "scenes": [...], "moral": {{"cap": "", "say": ""}}, "question": ""}}]}}"""


def _valid(s: dict) -> bool:
    try:
        assert s["id"] and s["title"] and len(s["parts"]) == 4
        for i, p in enumerate(s["parts"]):
            assert p["hook"]["cap"] and p["hook"]["say"] and 3 <= len(p["scenes"]) <= 7
            assert all(x["cap"] and x["say"] for x in p["scenes"])
            assert (p.get("moral") if i == 3 else p.get("cliff"))
            if i:
                assert p.get("recap", {}).get("say")
        return True
    except (AssertionError, KeyError, TypeError):
        return False


def _json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def _claude(prompt: str) -> str | None:
    key = env("ANTHROPIC_API_KEY")
    if not key:
        return None
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=240, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": env("LLM_MODEL") or "claude-sonnet-5-5", "max_tokens": 8000,
              "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"])


def _groq(prompt: str) -> str | None:
    key = env("GROQ_API_KEY")
    if not key:
        return None
    from bot.summarize import _groq_model
    r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=240,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"model": _groq_model(key), "temperature": 0.9, "max_tokens": 8000,
                            "response_format": {"type": "json_object"},
                            "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def new_series(used_titles: list[str]) -> dict | None:
    prompt = PROMPT.format(used=", ".join(used_titles) or "none")
    for fn in (_claude, _groq):
        for _ in range(2):
            try:
                text = fn(prompt)
            except Exception as e:
                log.warning("%s failed: %s", fn.__name__, str(e)[:200])
                break
            if text is None:
                break
            s = _json(text)
            if s and _valid(s) and s["title"] not in used_titles:
                s["accent"] = ACCENTS[len(used_titles) % len(ACCENTS)]
                s["id"] = re.sub(r"[^a-z0-9-]", "", s["id"].lower()) or f"kissa-{len(used_titles) + 1}"
                log.info("new series written: %s", s["title"])
                return s
            log.warning("%s returned an invalid story, retrying", fn.__name__)
    return None
