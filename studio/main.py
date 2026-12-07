"""Geter Studio: the film's portfolio page plus a live, bring-your-own-key mini-studio.

Run locally:   uvicorn studio.main:app --reload        then open http://127.0.0.1:8000
API docs:      http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as ShotTimeout
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from pipeline import beats, music
from pipeline.common import config
from pipeline.common.storyboard import load_storyboard
from pipeline.render import move_for

from . import runner
from .measured import measured
from .models import LogRow, ShotRequest, ShotResult

STATIC = Path(__file__).parent / "static"
EXAMPLE = STATIC / "example" / "example.json"   # made once by scripts/make_example.py
MEASURED = measured(config.ROOT / "runs.jsonl")  # read once at start-up: the log doesn't change
RATE_LIMIT = 6            # live shots per visitor...
RATE_WINDOW_S = 600       # ...per 10 minutes (they use their own keys, but our server is small)
SHOT_DEADLINE_S = 90      # a visitor always gets an answer within this (FAILURES.md F-29)
_shots = ThreadPoolExecutor(max_workers=4, thread_name_prefix="shot")

app = FastAPI(title="Geter Studio",
              description="One shot of the ገጠር – Geter pipeline, live, with your own keys.")
runner.CACHE_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/files", StaticFiles(directory=runner.CACHE_DIR), name="files")
app.mount("/music", StaticFiles(directory=music.LIBRARY, check_dir=False), name="music")

_recent: dict[str, deque] = defaultdict(deque)


def client_ip(request: Request) -> str:
    """The visitor's IP: the CF-Connecting-IP header Cloudflare sets in front of Render.

    One address, set by Cloudflare for the connection it received. X-Forwarded-For was
    tried twice and is the wrong source here: its first entry is whatever the visitor
    wrote, and the entries after it depend on proxies we don't control (FAILURES.md F-27).
    Without Cloudflare (run locally) the connection's own address is used.
    """
    cf = request.headers.get("cf-connecting-ip", "").strip()
    if cf:
        return cf
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request) -> None:
    """A tiny in-memory limiter: enough to stop one visitor hammering a free server."""
    now = time.time()
    for ip in [k for k, v in _recent.items() if not v or now - v[-1] > RATE_WINDOW_S]:
        del _recent[ip]                       # forget idle visitors, so the dict can't grow forever
    hits = _recent[client_ip(request)]
    while hits and now - hits[0] > RATE_WINDOW_S:
        hits.popleft()
    if len(hits) >= RATE_LIMIT:
        raise HTTPException(429, "Too many shots: please wait a few minutes.")
    hits.append(now)


def provider_factory():
    """Returns the function that binds the real providers to a visitor's keys.
    Tests override this dependency with fakes, so no real API is ever called."""
    return runner.provider_closures


def file_url(path: Path) -> str:
    return "/files/" + path.relative_to(runner.CACHE_DIR).as_posix()


@app.exception_handler(RequestValidationError)
async def refuse_without_echo(request: Request, exc: RequestValidationError):
    """A rejected request (422) says which field and why, but never repeats what was sent.
    FastAPI's default handler echoes each bad value back ("input"), which would include
    a visitor's key if, say, it was too long (FAILURES.md F-35)."""
    errors = [{"loc": e.get("loc", []), "msg": e.get("msg", ""), "type": e.get("type", "")}
              for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.middleware("http")
async def always_fresh_page(request: Request, call_next):
    """The page and its script/styles are re-checked on every visit (a cheap 304 when
    unchanged), so after a deploy no browser mixes a new page with old files (F-31).
    Music, film stills and generated files keep normal caching: they never change in place."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


def move_dict(shot: dict) -> dict:
    """The film's Ken Burns move for a shot, as numbers the browser can animate."""
    m = move_for(shot)
    return {"zoom": list(m.zoom), "drift": list(m.drift)}


# The motion choices offered to visitors: the same words the film's motion_prompt uses,
# so the browser plays exactly the move FFmpeg would render for that word.
MOTIONS = {name: move_dict({"video": {}, "motion_prompt": name})
           for name in ("push-in", "pull-back", "pan left to right", "pan right to left", "static")}


def film_pictures(shot: dict) -> list[dict]:
    """The pictures the film really shows for a shot, in order, each from the word it lands on.

    Read the same way the film is cut (pipeline/assemble.py): a shot may borrow another
    shot's picture (`video.still.from`), and a shot with `beats` changes picture on a chosen
    word. `at` is where that word starts, as a share (0-1) of the spoken line
    (beats.word_starts). The page once showed only one picture per shot, and an unused one
    for shot 9 (FAILURES.md F-37).
    """
    words = shot["narration"]["text"].split()
    starts = beats.word_starts(shot["narration"]["text"])
    out = []
    for unit in beats.visual_units(shot):
        source = (unit["video"].get("still") or {}).get("from") or unit["id"]
        at = 0.0 if unit is shot else starts[min(unit["from_word"], len(words) - 1)]
        out.append({"id": unit["id"], "url": f"/static/film/{source}.jpg",
                    "move": move_dict(unit), "at": round(at, 4)})
    return out


@app.get("/api/film")
def film():
    """Everything the page shows about the film, read from the real storyboard."""
    board = load_storyboard()
    return {
        "title": board["title"],
        "logline": board["logline"],
        "motions": MOTIONS,
        "measured": MEASURED,
        # a real studio result made earlier, shown (labelled "not live") to visitors without keys
        "example": json.loads(EXAMPLE.read_text(encoding="utf-8")) if EXAMPLE.exists() else None,
        "moods": [{"id": m, "version": v, "url": f"/music/{music.mood_path(m, v).name}"}
                  for m in music.MOODS for v in music.VERSIONS
                  if music.mood_path(m, v).exists()],   # the ready-made library
        "shots": [{"id": s["id"],
                   "still_url": film_pictures(s)[0]["url"],
                   "pictures": film_pictures(s),
                   "audio_url": f"/static/film/{s['id']}.mp3",   # the film's own narration
                   "image_prompt": s["image_prompt"],
                   "motion_prompt": s["motion_prompt"],
                   "move": move_dict(s),
                   "text": s["narration"]["text"],
                   "subtitle": s["narration"]["subtitle_en"]} for s in board["shots"]],
    }


@app.post("/api/shot", response_model=ShotResult, dependencies=[Depends(rate_limit)])
def shot(req: ShotRequest, bind=Depends(provider_factory)) -> ShotResult:
    """Make one keyframe and one narration line with the visitor's own keys.

    A plain `def` on purpose: FastAPI runs it in a worker thread, so a slow
    model call never blocks other visitors.
    """
    secrets = [req.gemini_api_key.get_secret_value(), req.cloudflare_account_id.get_secret_value(),
               req.cloudflare_api_token.get_secret_value()]
    generate, synthesize = bind(*secrets)
    job = _shots.submit(runner.run_one_shot, req.image_prompt, req.narration_text,
                        generate=generate, synthesize=synthesize, secrets=secrets,
                        look=req.look, tone=req.tone)
    try:
        out = job.result(timeout=SHOT_DEADLINE_S)
    except ShotTimeout:
        # the job keeps running and caches its result, so a retry is usually instant
        raise HTTPException(504, "The AI services are slow right now. Your shot may still finish: "
                                 "press “Make this shot” again in a minute.") from None
    except runner.StudioError as e:
        raise HTTPException(502, str(e)) from None
    return ShotResult(image_url=file_url(out["image"]), audio_url=file_url(out["audio"]),
                      log=[LogRow(**row) for row in out["log"]], seconds=out["seconds"])
