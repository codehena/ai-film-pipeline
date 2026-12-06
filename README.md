# ገጠር – Geter Studio: an AI short film, and the open pipeline that made it

[![tests](https://github.com/codehena/ai-film-pipeline/actions/workflows/tests.yml/badge.svg)](https://github.com/codehena/ai-film-pipeline/actions/workflows/tests.yml)

Geter Studio turns one declarative file, [`storyboard.json`](storyboard.json), into a 60–90 second narrated short film: AI keyframes moved like a camera, a narration voice in any language Gemini TTS speaks, music ducked under the voice, and subtitles, in 16:9 and 9:16. Its first film is *ገጠር – Geter* (70.3 s, Amharic with English subtitles), and a FastAPI web studio lets anyone make one shot of their own with the same pipeline.

**[▶ Try it live](https://geter-studio.onrender.com)** (free server: the first visit after a quiet spell can take up to a minute to wake it) · **[Watch the film](https://youtube.com/shorts/QUpR2UOz3KM)** · no keys needed to look around: the film plays shot by shot, and a studio example made earlier is shown, labelled "not live".

```
storyboard.json → validate → narration → keyframes → shots → music → assemble → final-16x9.mp4 + final-9x16.mp4
```

## Quick start

### Path A: try the web studio (nothing to install)
1. Open **[geter-studio.onrender.com](https://geter-studio.onrender.com)**. Without keys you can play the film and see the pre-made studio example.
2. To make your own shot, follow the page's 5-minute guide to get three free keys (a Gemini API key, a Cloudflare account ID and API token). They are used for your one request and forgotten: never stored, logged or echoed (tested).
3. Pick a look (painted, cartoon, comic, clay), a voice (nostalgic, cheerful, dramatic, excited), a camera move and a mood track (▶ Listen first), and write the line in Amharic or English (the language is detected from its words). Then **Save as video**: an AI-labelled MP4 recorded in your browser.

### Path B: run the whole pipeline on your computer
You need Python 3.11 or newer, **FFmpeg** on your PATH (Windows: `winget install --id Gyan.FFmpeg -e`) and free Gemini and Cloudflare keys.

**Windows (PowerShell)**
```powershell
git clone https://github.com/codehena/ai-film-pipeline
cd ai-film-pipeline
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # then put your real keys in .env
py -m pipeline validate
py -m pytest
py -m pipeline film
```

**Mac / Linux**
```bash
git clone https://github.com/codehena/ai-film-pipeline
cd ai-film-pipeline
make setup && source .venv/bin/activate
cp .env.example .env          # then put your real keys in .env
make validate && make test
make film
```

**Docker** (one image for the web studio and the CLI)
```bash
docker build -t geter-studio .
docker run --rm -p 8000:8000 geter-studio                    # web studio on http://localhost:8000
docker run --rm --env-file .env -v "${PWD}/outputs:/app/outputs" -v "${PWD}/storyboard.json:/app/storyboard.json" geter-studio python -m pipeline film
```

`film` runs validate → narration → keyframes → shots → music → assemble (final) and writes `outputs/cuts/final-16x9_<hash>.mp4` and `final-9x16_<hash>.mp4`. Anything whose inputs haven't changed is reused from `outputs/` (logged as `cache_hit`).

**From a clean clone** (`outputs/` is not in git, so the media is regenerated):
- **Narration and keyframes are regenerated** from the storyboard: 1 TTS request and 16 image calls (2 reference sheets, 9 shots, 5 beats; s09 reuses s08) on the free tiers (COSTS.md). These models aren't deterministic, so a fresh clone gets a new recording and new pictures, not byte-identical ones. On one machine, the input-hash cache is what makes re-runs identical.
- **Split corrections** in `narration_splits.json` are pinned to the exact recording they were verified on (`audio_hash`), so a new recording gets the automatic split. Check it with `py -m pipeline asr-check`.
- **The score and motion clips are GPU stages on Kaggle** (`notebooks/README.md`). Until a score is imported, `film` warns and uses the placeholder pad (a ready-made mood track, below, needs no GPU at all), and every shot without a clip uses its Ken Burns move. The film always renders (ARCHITECTURE.md, point 5).

### Make your own film (about 30 minutes)
1. **Write your story** in `storyboard.json`: for each shot an `image_prompt`, a `motion_prompt` ("slow push-in", "pan left to right", "static"...) and one line of `narration.text`, in any language Gemini TTS speaks. `validate` checks the schema and the story rules, including a total length of 60–90 s.
2. **Pick the music by mood**, no searching and no GPU: set `"score": {"mood": "happy", "version": 2}`. Each mood has two tracks in `music_library/` (version `1` by default). The track is looped if needed, trimmed to the film, faded out and ducked under the voice. A score generated for your film on Kaggle (`score.chosen`) takes priority; with neither, a soft pad plays.

   | `"mood"` | Sounds like |
   |---|---|
   | `nostalgic` | warm krar and washint, slow, tender (like *Geter*) |
   | `happy` | bright krar tune, light kebero, handclaps |
   | `peaceful` | calm morning pads and soft flute |
   | `hopeful` | starts soft, strings rise to a bright ending |
   | `festive` | holiday celebration, kebero drums, dance groove |
3. **Make it:** `py -m pipeline film`. Your 16:9 and 9:16 films land in `outputs/cuts/`.

## How it fits together

```
storyboard.json ─► validate (JSON Schema + story rules)
                      │
                      ▼  each stage, each shot: inputs ─► hash ─► cached file? ─► reuse (cache_hit, no call)
                      │                                                 └─ no ─► model call ─► retry if temporary ─► log
   narration (Gemini TTS) · keyframes (Cloudflare FLUX.2) · music (ACE-Step, Kaggle GPU) · motion (FFmpeg)
                      │
                      ▼
   assemble ─► outputs/cuts/final-16x9.mp4 and final-9x16.mp4 (subtitles, ducked music, −14 LUFS, AI end card)

Geter Studio  (studio/, FastAPI in Docker on Render's free plan)
   visitor form ─► checks (Pydantic: lengths, fixed choices, keys present, speakable line, no photo requests)
                ─► rate limit (6 shots / 10 min per visitor) ─► the same keyframes + narration stages,
                   with the visitor's own keys, 90 s deadline ─► disk cache (/tmp)
                ─► picture + voice + this request's log ─► played and recorded as video in the browser
```

Details: [ARCHITECTURE.md](ARCHITECTURE.md).

## Engineering highlights
- **Input-hash caching.** Every model call is named by a hash of its exact inputs; the same inputs reuse the file and log a `cache_hit` with no call. Retiming all 10 shots cost 0 TTS calls (COSTS.md).
- **Retries that know why.** Timeouts, HTTP 429 and 5xx are retried with backoff, waiting as long as the server asks (up to 120 s). Bad input, bad keys and a used-up daily quota stop at once with a clear message (`pipeline/common/retry.py`).
- **Every call on the record.** Each attempt is one line in [`runs.jsonl`](runs.jsonl): stage, model, status, latency. Costs and failures in the docs are measured from it, and the live page computes its numbers from it.
- **`audio_hash`-pinned subtitle splits.** Manual split corrections apply only to the recording they were verified on; a new recording falls back to the automatic split.
- **Fallbacks instead of dead ends.** Wan 2.2 motion clips didn't fit a free Kaggle T4 (out of memory, FAILURES.md F-26), so every shot keeps a Ken Burns move; with no score, a pad plays. A complete film always renders.
- **Two aspect ratios from one square keyframe,** with head-safe crops and moves, cached by the framing actually computed (F-24).
- **Secrets stay out.** Keys live only in a git-ignored `.env`; `tests/test_secrets.py` fails on a real-looking key in any file, and the Docker image excludes `.env`. In the studio a visitor's keys are scrubbed from errors, never fall back to the server's keys, and are never repeated in a rejected request's response (F-28, F-35).
- **Tested failure handling.** Rate limiting proven on the live site (F-27), a 90 s answer deadline (F-29), and lines and prompts the models can't or shouldn't handle refused before any call (F-32, F-33). Every incident and fix is written up in [FAILURES.md](FAILURES.md).

## Stages and models

| Stage | Model | Runs on | Output |
|---|---|---|---|
| narration | `gemini-3.8-flash-tts` (API v1beta, F-06) | Gemini API, free tier | `outputs/narration/` |
| keyframes | `@cf/black-forest-labs/flux-2-klein-4b` (FLUX.1 schnell in the smoke test) | Cloudflare Workers AI | `outputs/keyframes/` |
| shots | Wan 2.2 TI2V-5B, Ken Burns fallback | Kaggle GPU / FFmpeg | `outputs/shots/` |
| music | ACE-Step 1.5 turbo | Kaggle T4 | `outputs/music/`, `music_library/` |
| qa (`asr-check`) | `gemini-3.5-flash` | Gemini API, free tier | cached transcripts |
| assemble | FFmpeg | your machine | `outputs/cuts/` |

**Narration modes** (`voice.mode`): `continuous` reads the whole story in one TTS call (one voice and flow) and splits it at the pauses; `per_line` makes one call per shot. The free tier allows 10 TTS requests a day and 3 a minute (COSTS.md, F-08, F-09).

## Measured costs and latency
Everything ran on free tiers, so the film cost **USD 0**. All numbers are measured from `runs.jsonl` ([COSTS.md](COSTS.md) has the full breakdown).

| Stage | Service | Calls | Time |
|---|---|---|---|
| Narration | Gemini TTS, continuous mode | 1 request per full read | 24.3 s for the 64.7 s read |
| Keyframes | Cloudflare Workers AI, FLUX.2 klein 4B | 37 images, 0 errors (+ 48 cache hits) | median 18.0 s each |
| Score | ACE-Step 1.5 on a Kaggle T4 | 3 × 75 s candidates | 60 s each (≈4.5 GPU-min) |
| Mood library | ACE-Step 1.5 on a Kaggle T4 | 10 × 120 s tracks (5 moods × 2) | median 90.7 s each (≈15 GPU-min) |
| Motion clips | Wan 2.2 on a Kaggle T4 | 4 attempts, 0 clips (out of memory, F-26) | ≈18 GPU-min |
| Final cut | FFmpeg, local | both ratios | 13–42 s re-render with cached segments; 276 s + 265 s full rebuild |
| Studio example | the live studio's code path | 1 picture + 1 voice | 10.2 s + 8.5 s |

Studio memory: about 55 MB idle and 57 MB after 3 shots for the app process, measured locally on Windows with fake AI providers. **Not yet measured on Render.**

## Architecture and trade-offs (the live site)

| Choice | Why | What it costs / known limit |
|---|---|---|
| **No database** | Nothing needs keeping: every output is a file named by the hash of its inputs, so it can always be remade. | Files live in `/tmp` and are lost when the server restarts or redeploys; a repeat then calls the models again. |
| **Bring your own key** | Visitors spend their own free quota, so the site costs USD 0 and can't be drained by strangers. | A visitor needs 3 keys; the page has a step-by-step guide and a pre-made example to look at first. |
| **Disk cache, not memory** | The free server has 512 MB of RAM; pictures and audio go to disk (capped at 200 MB, oldest deleted first). | Shared by all visitors: a generated file is public to anyone who has its link. |
| **Video recorded in the browser** | Measured: an FFmpeg render of a 9 s clip takes 10–15 s of CPU, so minutes on the free plan's 0.1 CPU. The browser records it in the clip's own length. | Firefox saves WebM instead of MP4. |
| **In-memory rate limit** | 6 shots per visitor per 10 minutes, keyed on Cloudflare's `CF-Connecting-IP`, in one server process (F-27). No extra service. | Resets when the server restarts; correct only for a single server. |
| **90 s deadline per shot** | A visitor always gets an answer; each model call also has a 60 s timeout (F-29). | A shot that finishes late is cached, so pressing again usually returns it at once. |
| **Free plan** | USD 0. | The server sleeps when nobody visits: the first visit after that is slow. |

Known limits not yet fixed (rare at portfolio traffic, reproduced in tests):
- The server works on at most 4 shots at once. A shot stuck retrying keeps its place after its visitor got the 90 s answer, so 4 slow shots at the same time make a 5th visitor wait.
- If two visitors' requests finish at the same moment, the cache clean-up can fail and one visitor sees an error, although their shot was made; pressing again returns it from the cache.
- Language detection reads Tigrinya (same script) as Amharic and Afaan Oromo (Latin letters) as English. "Illustrations only" makes a fake photo hard, not impossible (ETHICS.md).

## Command reference

| Command | What it does |
|---|---|
| `py -m pipeline validate` | Check `storyboard.json` against the schema and the story rules |
| `py -m pipeline smoke` | Call each provider once and log latency |
| `py -m pipeline <stage> [--shot s03]` | Run one stage (`narration`, `keyframes`, `shots`, `music`, `assemble`), optionally for one shot |
| `py -m pipeline narration --shot s03` | Re-voice one line (`per_line` mode: only that shot calls TTS) |
| `py -m pipeline audition --shot s01 --voices Charon,Iapetus` | Speak one line in several voices to choose by ear (`outputs/auditions/`) |
| `py -m pipeline asr-check` | Transcribe each narration segment to check the split and the pronunciation (Gemini text model, cached) |
| `py -m pipeline retime` | Set every `duration_s` from the measured narration (review with `git diff`) |
| `py -m pipeline keyframes [--shot s04]` | Reference sheets, then one square keyframe per shot (cached; change a shot's `seed` to re-roll it) |
| `py -m pipeline framing [--shot s04]` | Draw safe boxes and 16:9/9:16 crops on the keyframes (`outputs/qa/framing.png`) before rendering |
| `py -m pipeline shots --export DIR` / `--import DIR` | Kaggle round trip for Wan 2.2 clips (`notebooks/README.md`) |
| `py -m pipeline music --export DIR` / `--import DIR` | Kaggle round trip for ACE-Step score candidates |
| `py -m pipeline assemble --mode final` | The film in every storyboard aspect ratio (16:9 and 9:16) |
| `py -m pipeline assemble --mode radio` | Radio cut: narration + ducked placeholder pad + subtitles on black, plus a timing report |
| `py -m pipeline film` | Run every stage in order and render the final film (cached work is skipped) |
| `py scripts/score_previews.py` | One listening preview per imported score candidate (`outputs/previews/`), to choose `score.chosen` by ear |
| `py scripts/import_moods.py moods_results.zip` | Import the mood tracks made by `notebooks/acestep_moods.ipynb` into `music_library/` |
| `.venv\Scripts\python scripts/make_example.py` | Make the studio's keyless example once, with your own keys (1 picture + 1 voice) |

Every `pipeline` command also takes `--storyboard PATH` and `--debug` (full tracebacks).

## Repository map

```
storyboard.json         the contract (shots, prompts, narration, music)
schema/                 its JSON Schema
pipeline/               one module per stage; pipeline/common/ holds caching, retries, logging
studio/                 the web app: portfolio page + live one-shot studio (FastAPI)
tests/                  offline tests, run on every push (GitHub Actions)
notebooks/              Kaggle GPU notebooks (score, mood library, motion clips)
scripts/                helper tools (score previews, mood import, studio example)
music_library/          ten ready-made tracks, 5 moods × 2 (ACE-Step, MIT)
runs.jsonl              one line per model call
narration_splits.json   verified split corrections, pinned to one recording
Dockerfile, render.yaml one image for the studio and the CLI; Render deploy
```

Documents: [ARCHITECTURE.md](ARCHITECTURE.md) (how it works) · [COSTS.md](COSTS.md) (measured cost) · [FAILURES.md](FAILURES.md) (what broke and the fixes) · [EXPERIMENTS.md](EXPERIMENTS.md) · [DESIGN.md](DESIGN.md) (user tests) · [ETHICS.md](ETHICS.md) (consent, licences, labelling) · [REPORT.md](REPORT.md) (course report).

## Status
- **Course result:** submitted 2026-11-26 as the Heritage Short assignment. The film renders in 16:9 and 9:16 from `storyboard.json`.
- **Geter Studio** is live: the film shot by shot, the one-shot studio, the mood library and save-as-video.
- **Open:** Wan 2.2 clips need a GPU with at least 24 GB (they slot in through the same `shots --import` contract); a pronunciation pass from user test 2 is prepared on `feat/pronunciation-pass` (not merged); the studio's memory on Render is not yet measured.

## Secrets
Real keys go only in `.env`, which is git-ignored. `.env.example` lists the names with placeholder values. `tests/test_secrets.py` fails if a real-looking key appears in any repository file.
