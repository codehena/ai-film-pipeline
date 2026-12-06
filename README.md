# ገጠር – Geter: an AI short film, and the open pipeline that made it

**[Try it live](https://geter-studio.onrender.com)** · **[Watch the film](https://youtube.com/shorts/QUpR2UOz3KM)** · code: this repo

A 70-second Amharic film about growing up in the Ethiopian countryside. Every picture, the voice and the music were made by AI models, driven by one tested pipeline: one file ([`storyboard.json`](storyboard.json)) describes the film, every model call is cached by a fingerprint of its inputs and logged to [`runs.jsonl`](runs.jsonl). Change one shot and only that shot is remade. The live site plays the film and lets anyone make one shot of their own with their own free keys.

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
   visitor form ─► checks (Pydantic: lengths, fixed choices, keys present) ─► rate limit (6 shots / 10 min)
                ─► the same keyframes + narration stages, with the visitor's own keys, 90 s deadline
                ─► disk cache (/tmp) ─► picture + voice + this request's log ─► played and recorded in the browser
```

## Architecture & trade-offs (the live site)

| Choice | Why | What it costs / known limit |
|---|---|---|
| **No database** | Nothing needs keeping: every output is a file named by the hash of its inputs, so it can always be remade. | Files live in `/tmp` and are lost when the server restarts or redeploys; a repeat then calls the models again. |
| **Bring your own key** | Visitors spend their own free quota, so the site costs USD 0 and can't be drained by strangers. Keys live only in the request: never stored, logged or echoed (tested). | A visitor needs 3 keys; the page has a step-by-step guide and a pre-made example to look at first. |
| **Disk cache, not memory** | The free server has 512 MB of RAM; pictures and audio go to disk (capped at 200 MB, oldest deleted first). | Shared by all visitors: a generated file is public to anyone who has its link. |
| **Video recorded in the browser** | Measured: an FFmpeg render of a 9 s clip takes 10–15 s of CPU, so 2–3 minutes on the free plan's 0.1 CPU. The browser records it in the clip's own length. | Firefox saves WebM instead of MP4. |
| **In-memory rate limit** | 6 shots per visitor per 10 minutes, keyed on the visitor address Cloudflare sets (`CF-Connecting-IP`), in one server process (FAILURES.md F-27). No extra service. | Resets when the server restarts; correct only for a single server. |
| **90 s deadline per shot** | A visitor always gets an answer; slow calls also have 60 s timeouts (F-29). | A shot that finishes late is cached, so pressing again usually returns it at once. |
| **Free plan** | USD 0. | The server sleeps when nobody visits: the first visit after that is slow. |

Measured so far (from `runs.jsonl`; the page computes the same numbers live): 37 picture calls, median 18.0 s; 48 picture cache hits with no call; 12 voice calls, median 4.7 s. Memory: about 55 MB idle and 57 MB after 3 shots for the app process, measured locally on Windows with fake AI providers. **Not yet measured on Render.**

> **Course result:** submitted 2026-11-26 as the Heritage Short assignment (the film renders in 16:9 and 9:16 from `storyboard.json`). Wan 2.2 motion clips didn't fit a free Kaggle T4 (FAILURES.md F-26), so every shot keeps its Ken Burns move.

## Quick start

**Windows (PowerShell)**
```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # then put your real keys in .env
py -m pipeline validate
py -m pytest
```

**Mac / Linux**
```bash
make setup && source .venv/bin/activate
cp .env.example .env          # then put your real keys in .env
make validate && make test
```

You also need **FFmpeg** on your PATH for the assembly stage (Windows: `winget install --id Gyan.FFmpeg -e`).

## One command: make the film

```
py -m pipeline film        # Windows
make film                  # Mac / Linux
```
Runs validate → narration → keyframes → shots → music → assemble (final), and writes `outputs/cuts/final-16x9_<hash>.mp4` and `final-9x16_<hash>.mp4`. Anything whose inputs have not changed is reused from `outputs/` (logged as `cache_hit`).

**From a clean clone** (`outputs/` is not in git, so the media is regenerated):
- **You need:** the keys in `.env` (Gemini, Cloudflare) and FFmpeg on your PATH.
- **Narration and keyframes are regenerated** from the storyboard: 1 TTS request and 16 image calls (2 reference sheets, 9 shots, 5 beats; s09 reuses s08) on the free tiers (COSTS.md). These models aren't deterministic, so a fresh clone gets a new recording and new pictures, not byte-identical ones. On one machine, the input-hash cache is what makes re-runs identical.
- **Split corrections** in `narration_splits.json` are pinned to the exact recording they were verified on (`audio_hash`), so a new recording gets the automatic split. Check it with `py -m pipeline asr-check`.
- **The score and motion clips are GPU stages on Kaggle** (`notebooks/README.md`). Until the score is imported, `film` warns and uses the placeholder pad, and every shot without a clip uses its Ken Burns move. The film always renders (ARCHITECTURE.md, point 5).

## Commands

| Command | What it does |
|---|---|
| `py -m pipeline validate` | Check `storyboard.json` against the schema and the extra rules |
| `py -m pipeline smoke` | Call each provider once and log latency |
| `py -m pipeline <stage> [--shot s03]` | Run one stage, optionally for one shot |
| `py -m pipeline narration --shot s03` | Re-voice one line (per_line mode: only that shot calls TTS) |
| `py -m pipeline audition --shot s01 --voices Charon,Iapetus` | Speak one line in several voices to choose by ear (`outputs/auditions/`) |
| `py -m pipeline asr-check` | Transcribe each narration segment to check the split and the pronunciation (Gemini text model, cached) |
| `py -m pipeline retime` | Set every `duration_s` from the measured narration (review with `git diff`) |
| `py -m pipeline keyframes [--shot s04]` | Reference sheets, then one square keyframe per shot (cached; change a shot's `seed` to re-roll it) |
| `py -m pipeline shots --export DIR` / `--import DIR` | Kaggle round trip for Wan 2.2 clips (`notebooks/README.md`) |
| `py -m pipeline music --export DIR` / `--import DIR` | Kaggle round trip for ACE-Step score candidates |
| `py scripts/score_previews.py` | one listening preview per imported score candidate (narration + ducked score, same audio chain as the final cut) in `outputs/previews/`, to choose `score.chosen` by ear |
| `py -m pipeline framing [--shot s04]` | Draw safe boxes and 16:9/9:16 crops on the keyframes (`outputs/qa/framing.png`) before rendering |
| `py -m pipeline assemble --mode final` | The film in every storyboard aspect ratio (16:9 and 9:16) |
| `py -m pipeline assemble --mode radio` | Radio cut: narration + ducked placeholder pad + subtitles on black, plus a timing report |
| `py -m pipeline film` | Run every stage in order and render the final film in 16:9 and 9:16 (cached work is skipped) |

**Narration modes** (`voice.mode` in `storyboard.json`): `continuous` reads the whole story in one TTS call (one voice and flow, 1 request) and splits it at the pauses. `per_line` makes one call per shot. The free tier allows 10 TTS requests a day (FAILURES.md F-09).

Tested models (2026-11-25/26):
- narration: `gemini-3.8-flash-tts` on API **v1beta** (it is not returned by `models.list`; see FAILURES.md F-06)
- QA: `gemini-3.5-flash`
- images: `@cf/black-forest-labs/flux-2-klein-4b` (FLUX.1 schnell in the smoke test)
- music: ACE-Step 1.5 turbo on a Kaggle T4

## Stages

| Stage | Model | Runs on | Output |
|---|---|---|---|
| narration | Gemini Flash TTS | Gemini API (free tier) | `outputs/narration/` |
| keyframes | FLUX (schnell / klein) | Cloudflare Workers AI | `outputs/keyframes/` |
| shots | Wan 2.2 TI2V-5B, Ken Burns fallback | Kaggle GPU / FFmpeg | `outputs/shots/` |
| music | ACE-Step 1.5 | Kaggle GPU | `outputs/music/` |
| assemble | FFmpeg | your machine | `outputs/cuts/` |

How the pieces fit together: [ARCHITECTURE.md](ARCHITECTURE.md). Measured cost: [COSTS.md](COSTS.md).

## Make your own film (about 30 minutes)

**Try it first, no install:** [geter-studio.onrender.com](https://geter-studio.onrender.com) plays the film shot by shot and makes one shot of your own with your free keys: pick a look (painted, cartoon, comic, clay), a voice (nostalgic, cheerful, dramatic, excited), a line in Amharic or English (detected from its words; mixed lines go by the majority), a camera move and a mood, then save it as an AI-labelled video recorded in your browser (the `studio/` web app, in Docker on Render's free plan; a step-by-step key guide is on the page).

1. **Set up** with the Quick start above, and put your free Gemini and Cloudflare keys in `.env`.
2. **Write your story** in `storyboard.json`: for each shot an `image_prompt`, a `motion_prompt` ("slow push-in", "pan left to right", "static"...) and one line of `narration.text`, in any language Gemini TTS speaks. Run `py -m pipeline validate` until it is clean.
3. **Pick the music by mood**, no searching and no GPU: set `"mood"` in the `score` block to one of the ready-made moods in `music_library/`, and `"version"` to `1` or `2` (each mood has two different tracks; default `1`), for example `"score": {"mood": "happy", "version": 2}`:

   | `"mood"` | Sounds like |
   |---|---|
   | `nostalgic` | warm krar and washint, slow, tender (like *Geter*) |
   | `happy` | bright krar tune, light kebero, handclaps |
   | `peaceful` | calm morning pads and soft flute |
   | `hopeful` | starts soft, strings rise to a bright ending |
   | `festive` | holiday celebration, kebero drums, dance groove |

   The track is looped if needed, trimmed to your film, faded out and ducked under the voice. (A custom score generated for your film on Kaggle, `score.chosen`, takes priority; with neither, a soft pad plays.)
4. **Make it:** `py -m pipeline film`. Your 16:9 and 9:16 films land in `outputs/cuts/`.

Or with Docker, no Python install: `docker build -t geter-studio .` then `docker run --rm --env-file .env -v "${PWD}/outputs:/app/outputs" -v "${PWD}/storyboard.json:/app/storyboard.json" geter-studio python -m pipeline film`.

## Repository map

```
storyboard.json   the contract          schema/      its JSON Schema
pipeline/         one script per stage  pipeline/common/  shared helpers
tests/            offline tests         notebooks/   Kaggle GPU notebooks
runs.jsonl        one line per model call
scripts/          helper tools (score previews, mood library import, studio example)
studio/           the web app: portfolio page + live one-shot studio (FastAPI)
music_library/    ten ready-made tracks, 5 moods x 2 (ACE-Step, MIT)
Dockerfile  render.yaml   one image for the studio and the CLI; Render deploy
narration_splits.json  verified split corrections, pinned to one recording
DESIGN.md  ARCHITECTURE.md  EXPERIMENTS.md  FAILURES.md  COSTS.md  ETHICS.md  REPORT.md
```

## Roadmap
- [x] Skeleton: schema, validation, caching, retries, logging, tests
- [x] Step 2: smoke test, narration, radio cut, real story, user test 1 (DESIGN.md)
- [x] Step 3a: reference sheets, keyframes, Ken Burns final cut in 16:9 and 9:16
- [x] Step 3b: ACE-Step score: 3 candidates generated on Kaggle T4 (`notebooks/acestep_score.ipynb`)
- [x] Step 4: final edit (ducking, subtitles, loudness, end card, 9:16 + 16:9), score c1 chosen (EXP-13), user test 2 (DESIGN.md)
- [ ] Wan 2.2 clips: tried on Kaggle T4, out of memory (FAILURES.md F-26); shots keep their Ken Burns moves, and clips from a ≥ 24 GB GPU slot in through the same contract
- [x] Geter Studio: live web app (FastAPI, Docker, Render), mood music library, save as video
- [ ] Pronunciation pass from user test 2: prepared on `feat/pronunciation-pass` (not merged), needs one TTS re-read
- [ ] Measure the studio's memory on Render (Metrics tab) after a real shot

## Costs (measured, from `runs.jsonl`; details in [COSTS.md](COSTS.md))
Everything ran on free tiers, so the film cost **USD 0**.

| Stage | Service | Calls | Typical time |
|---|---|---|---|
| Narration | Gemini TTS (free tier: 10 requests/day) | 1 request per full read (continuous mode) | about 24 s per read |
| Keyframes | Cloudflare Workers AI, FLUX.2 klein 4B | 37 images, 0 errors | about 17 s each |
| Music | ACE-Step 1.5 on a Kaggle T4 | 3 × 75 s candidates | about 60 s each (≈4.5 GPU-min) |
| Mood library | ACE-Step 1.5 on a Kaggle T4 | 10 × 120 s tracks (5 moods × 2) | median 90.7 s each (≈15 GPU-min) |
| Motion clips | Wan 2.2 on a Kaggle T4 | 4 attempts, out of memory (F-26) | ≈18 GPU-min, 0 clips |
| Final cut | FFmpeg, local | re-render after one change | 13–140 s; unchanged segments are cached |

Caching is the main saving: an unchanged shot is a logged `cache_hit` with 0 calls. Licences for every model: [ETHICS.md → Licences](ETHICS.md#licences).

## Secrets
Real keys go only in `.env`, which is git-ignored. `.env.example` lists the names with placeholder values. `tests/test_secrets.py` fails if a real-looking key appears in any repository file.
