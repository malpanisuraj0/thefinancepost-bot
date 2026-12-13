# The Finance Post: daily "top reels" bot

Posts to **@thefinancepost.in** every day at **7 pm IST**: a carousel (the "Daily Edition") and a reel (the "Broadcast").

## Design system
- **Carousel, "The Daily Edition".** Warm newsprint with a newspaper masthead and an edition number. Headlines are condensed Anton, the key highlight is a Crimson Text serif pull quote, and each card ends with a data strip (views / vs their usual / comments).
- **Reel, "The Broadcast".** Ink black with a giant numeral behind each scene. A lower-third slides in, the headline rises line by line, views count up, a red "X× their usual" chip pops, and a live ticker scrolls. Captions highlight each word as it's spoken. Scenes push into each other with a whoosh, and the first frame is the hook.
- **Typefaces:** Anton (display), Crimson Text (editorial), Inter (UI). All are open-licence and bundled in `assets/fonts/`.
- **Trending sound:** at publish time the bot picks a trending track from Instagram's Audio API and attaches it under the voiceover at volume 18/100. If attaching fails, the reel posts without it.

Each channel posts **a carousel and a reel every day**, summarising the top reels its watchlist of creators posted in the last ~24h. Copy is in Hinglish and the posts are styled like a news channel.

```
watchlist ─► Business Discovery ─► rank ─► transcribe audio ─► LLM copy (Hinglish) ─► cards + reel ─► publish
(YAML)        views/likes/comments   velocity  what the creator   headline, summary,     Pillow+ffmpeg   Content Publishing
              + media_url            +breakout actually says      KEY HIGHLIGHT, VO      + edge-tts      (GitHub Actions)
```

One engine, one YAML file per channel. Three channels are set up: `finance`, `creators` (Indian creators overall) and `tech`. To add a channel, copy a YAML file.

---

## What it does, and what it can't do

- **The ranking is limited to your watchlist.** Instagram has no public "trending reels" endpoint. The bot reads every handle in `watchlist:` through Business Discovery. That only works for **public Creator/Business accounts**; personal accounts are invisible to it. Aim for 50–200 handles per channel.
- **The score is 50% views/hour, 35% breakout and 15% engagement.** Breakout is how many times that creator's own median reel the new reel got. One reel per creator per day, and nothing that was featured before is repeated.
- **It summarises and does not repost.** Cards carry the @handle, the stats and a one-line summary. No creator video is downloaded or re-uploaded, which keeps the account clear of copyright strikes. Credits go in the caption and on the outro card.
- **Every card has a KEY HIGHLIGHT taken from the reel itself.** The bot transcribes the first 2 minutes of each candidate reel's audio. The LLM then picks the single most specific takeaway, such as a number, a rule or the punchline, and the card marks it with **"REEL SE"**. Audio is processed in temp files and deleted afterwards; no video is stored or reposted.
  - This only works when the creator allows reel downloads, because Instagram doesn't return `media_url` otherwise. In that case the highlight comes from the caption, without the "REEL SE" tag.
  - Transcription uses the first of these that's available: `GROQ_API_KEY` (Whisper large-v3, with a free tier, and the best option for Hinglish), then `OPENAI_API_KEY`, then local `faster-whisper` on the runner (free, but slower and less accurate on Hinglish).
  - The LLM is told not to invent facts beyond the transcript or caption.
- **The finance channel filters stock tips.** `content_rules` makes the LLM skip buy/sell calls, F&O tips, Telegram promos and similar, and the caption carries a disclaimer.

---

## One-time setup (about 30–45 min)

### 1. Instagram accounts, one per channel
1. Create the account and switch it to **Professional → Creator** (or Business).
2. Create a **Facebook Page** for it, then link the Page to the Instagram account under Page settings → Linked accounts → Instagram.

### 2. Meta app and a token that never expires
1. At **business.facebook.com**, create a Business portfolio. Add every Page and Instagram account to it.
2. At **developers.facebook.com**, Create app → **Business** type → add the **Instagram** product, choosing *API setup with Facebook login*.
3. In Business settings → **System users**, add a user with the *Admin* role. Assign it the Pages, the Instagram accounts and the app, with full control.
4. On that system user, click **Generate token**. Pick your app and *Never expire*, and tick:
   `instagram_basic`, `instagram_content_publish`, `pages_read_engagement`, `pages_show_list`, `business_management`
5. Development mode / Standard access is enough. You only post to your own accounts, and Hashtag Search (the API that needs App Review) isn't used.

To find each account's IG user id, run this locally:
```bash
pip install -r requirements.txt
META_ACCESS_TOKEN=xxx python -m bot.main --channel finance --list-accounts
```

### 3. GitHub
1. Create a **public** repo and push this folder to it. Instagram fetches carousel images from public URLs, and the bot serves them from a throwaway branch `media-<channel>`. Secrets stay in GitHub Secrets and never touch the code. If the repo must be private, see *Private repo* below.
2. Settings → Actions → General → Workflow permissions → **Read and write**.
3. Settings → Secrets and variables → Actions → **New repository secret**:

| Secret | Value |
|---|---|
| `META_ACCESS_TOKEN` | the system-user token |
| `ANTHROPIC_API_KEY` | optional: Claude writes the best Hinglish copy, but needs prepaid API credits (separate from a Claude subscription). Without it the copy is written free on Groq |
| `GROQ_API_KEY` | **recommended:** transcribes reel audio for the key highlights. Free tier at console.groq.com, no card needed |
| `IG_USER_ID_FINANCE` | the numeric IG user id of @thefinancepost.in (run the workflow in **check** mode to see it) |
| `IG_USER_ID_FINANCE` | IG user id of the finance account |
| `IG_USER_ID_CREATORS` | … creators account |
| `IG_USER_ID_TECH` | … tech account |

### 4. Watchlists
Edit `watchlist:` in each `channels/*.yaml`, then check which handles resolve:
```bash
META_ACCESS_TOKEN=xxx IG_USER_ID_FINANCE=xxx python -m bot.main --channel finance --check
```

### 5. Test, then go live
- **Locally, offline, with fake data:** `python -m bot.main --channel finance --mock` writes the cards, `reel.mp4` and the caption to `out/finance/<date>/`.
- **On GitHub with real data:** Actions → *daily-roundup* → *Run workflow*, with `dry_run` ticked. Download the `roundup-<channel>` artifact and check it.
- **Check first:** Actions → daily-roundup → Run workflow → mode **check**. It lists your Page and IG account, confirms the token, and validates every watchlist handle.
- **Live:** the cron starts at 18:50 IST so posts land around **7 pm**. To change the time, edit the `cron:` line in `.github/workflows/daily.yml`; it's in UTC.

---

## Channel config (`channels/<id>.yaml`)

| Key | What it does |
|---|---|
| `display_name`, `ig_handle`, `tagline`, `accent`, `accent_2` | branding on the cards |
| `ig_user_id_env` | name of the secret holding this account's IG user id |
| `lookback_hours` / `top_n` / `min_views` / `max_per_creator` | ranking window and filters (`top_n` max 8) |
| `publish` | `[carousel, reel]`, or just one of them |
| `reel_delay_minutes` | post the reel N minutes after the carousel (0 = together) |
| `tts_voice` / `voice_pace` | free edge-tts voice: `hi-IN-MadhurNeural` (male) or `hi-IN-SwaraNeural` (female); pace 1.12 = brisk |
| `trending_audio` / `trending_audio_volume` / `trending_audio_query` | attach a trending Instagram sound under the voice |
| `content_rules` | extra instructions to the LLM, such as what to skip |
| `transcribe` / `whisper_model` | turn audio-based highlights on or off; choose the local model if there's no API key (`small` is the default, `medium` is better but slower) |
| `disclaimer`, `hashtags` | added to the caption and the outro card |

**To add a channel:** copy a YAML file, change `id` and `ig_user_id_env`, and add that secret. The workflow picks up every file in `channels/` on its own.

**Music:** put one royalty-free `.mp3` in `assets/music/`. Without it, the reel has voiceover only.

---

## Private repo
Set the repo variable `MEDIA_STORAGE=s3` and point it at a public-read bucket; Cloudflare R2's free tier works. Variables: `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_PUBLIC_BASE_URL`. Secrets: `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`.
Alternatively, keep the code private and push media to a separate public repo with `MEDIA_REPO=user/repo` (variable) plus `MEDIA_REPO_TOKEN` (a PAT secret).

## Known gotchas
- **GitHub pauses cron in a public repo after 60 days with no activity.** The daily push to the media branches should count as activity. If Actions ever shows "workflow disabled", re-enable it there.
- **Limits:** Instagram allows 100 API posts per 24h per account, and you use 2. Business Discovery allows 1,000 calls per hour, and you use one per creator.
- **Hidden likes:** if a creator hides likes, the card shows "hidden". If `view_count` is missing, views are estimated from likes and marked `VIEWS*`.
- **A day is skipped automatically** when fewer than 3 reels qualify. When that happens, grow the watchlist or lower `min_views`.

## Rate limits & hourly collection
Meta caps a development-mode app at roughly 200 Graph calls per rolling hour. An hourly `collect` run walks the watchlist in slices (max 120 lookups, stops at 70% usage) and caches recent reels in the `media-<channel>` branch state; leftover budget continues creator discovery. The 7 pm `post` run re-checks only the creators behind the top ~45 candidates, then posts.

## Repo layout
```
bot/main.py        pipeline + CLI (--mock, --dry-run, --check, --list-accounts)
bot/graph.py       Graph API: business discovery, carousel + reel publishing
bot/fetch.py       watchlist → recent reels with creator baselines
bot/rank.py        velocity / breakout / engagement scoring
bot/transcribe.py  reel audio → transcript (Groq / OpenAI / local faster-whisper)
bot/summarize.py   LLM copy (Claude) incl. key highlight + template fallback, caption builder
bot/render.py      1080×1350 carousel + 1080×1920 reel cards
bot/video.py       ffmpeg reel: slide transitions, voiceover, music
bot/storage.py     public image hosting (git branch / S3) + per-channel state
channels/*.yaml    one file per Instagram channel
tests/             fictional mock data for offline runs
```
