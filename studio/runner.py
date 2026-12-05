"""Run ONE shot through the real pipeline with a visitor's own keys (BYOK).

The studio does not re-implement anything: it builds a one-shot storyboard from
the film's real one (same style, voice and image model), then calls the real
stages, keyframes.run and narration.run, with small closures that carry the
visitor's keys. Caching, retries and logging all come from run_model_step, so a
repeated identical shot is an instant cache hit.

Keys live only inside the closures for the length of one request: they are
never written to disk, never logged, and scrubbed from any error text.
"""
from __future__ import annotations

import copy
import os
import tempfile
import time
import uuid
from pathlib import Path

from pipeline import keyframes, narration
from pipeline.common.redact import scrub
from pipeline.common.runlog import read_log
from pipeline.common.storyboard import load_storyboard
from pipeline.providers import cloudflare, gemini

CACHE_DIR = Path(os.environ.get("STUDIO_CACHE") or Path(tempfile.gettempdir()) / "geter-studio")
CACHE_MAX_MB = float(os.environ.get("STUDIO_CACHE_MAX_MB", "200"))
SHOT_ID = "s01"


class StudioError(Exception):
    """A failure the visitor should see, with every key already scrubbed out."""


def one_shot_board(image_prompt: str, narration_text: str) -> dict:
    """The film's storyboard reduced to one shot carrying the visitor's text.

    Kept from the film: style block, voice, image model and size, so a visitor's shot
    looks and sounds like the film. Changed: one shot, no characters (no reference
    sheets: one image call), and per-line narration (the visitor's single line).
    """
    board = copy.deepcopy(load_storyboard())
    shot = copy.deepcopy(board["shots"][0])
    shot.update(id=SHOT_ID, image_prompt=image_prompt.strip(), characters=[])
    shot.pop("beats", None)
    shot.pop("appearance", None)
    shot["narration"] = {"text": narration_text.strip(), "subtitle_en": ""}
    board["shots"] = [shot]
    board["voice"] = {**board["voice"], "mode": "per_line"}
    board["voice"].pop("pronunciations", None)
    return board


def provider_closures(gemini_key: str, cf_account: str, cf_token: str):
    """The real providers, bound to one visitor's keys."""
    creds = {"account_id": cf_account, "api_token": cf_token}

    def generate(**kw):
        return cloudflare.text_to_image(**kw, creds=creds)

    def synthesize(**kw):
        return gemini.synthesize(**kw, api_key=gemini_key)
    return generate, synthesize


def prune_cache(root: Path = None, max_mb: float = None) -> None:
    """Keep the shared cache small (free hosting has little disk): delete oldest files first."""
    root, max_mb = root or CACHE_DIR, CACHE_MAX_MB if max_mb is None else max_mb
    files = sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    while files and total > max_mb * 1024 * 1024:
        oldest = files.pop(0)
        total -= oldest.stat().st_size
        oldest.unlink(missing_ok=True)


def run_one_shot(image_prompt: str, narration_text: str, *, generate, synthesize,
                 secrets=(), cache_dir: Path = None) -> dict:
    """Make (or reuse) one keyframe and one narration line. Returns paths and this run's log."""
    cache_dir = cache_dir or CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    log_path = cache_dir / "logs" / f"{uuid.uuid4().hex}.jsonl"   # this request's lines only
    log_path.parent.mkdir(exist_ok=True)
    board = one_shot_board(image_prompt, narration_text)
    start = time.perf_counter()
    try:
        image = keyframes.run(board, [SHOT_ID], generate=generate, out_base=cache_dir,
                              log_path=log_path)[SHOT_ID]
        audio = narration.run(board, [SHOT_ID], synthesize=synthesize, out_base=cache_dir,
                              log_path=log_path)[SHOT_ID]
    except Exception as exc:
        raise StudioError(scrub(f"{type(exc).__name__}: {exc}", secrets)[:500]) from None
    finally:
        rows = read_log(log_path) if log_path.exists() else []
        log_path.unlink(missing_ok=True)
    log = [{"stage": r["stage"], "status": r["status"], "latency_s": r["latency_s"],
            "error": scrub(r["error"], secrets) if r.get("error") else None} for r in rows]
    prune_cache(cache_dir)
    return {"image": image, "audio": audio, "log": log,
            "seconds": round(time.perf_counter() - start, 2)}
