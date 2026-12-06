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
import re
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
CALL_TIMEOUT_S = 60       # one model call; the whole shot has a deadline in main.py (F-29)


# Picture looks. "film" is the film's own style_block (read from storyboard.json).
# Every look keeps faces stylised: the studio makes illustrations, never realistic
# photos of people (ETHICS.md), so it cannot be used to fake a photo of someone.
LOOKS = {
    "cartoon": "bright colourful cartoon illustration, bold clean outlines, flat cheerful colours, "
               "playful exaggerated expressions, stylised simple faces, subject centred in frame",
    "comic": "comic book panel, bold black ink lines, halftone dots, dramatic lighting, vivid colours, "
             "stylised faces, subject centred in frame",
    "clay": "handmade claymation scene, plasticine figures with visible fingerprints, soft studio "
            "light, miniature set, stylised faces, subject centred in frame",
}
# Voice tones (Gemini TTS style instructions; the style is never spoken).
# "nostalgic" is the film's own voice.style.
TONES = {
    "cheerful": "bright, warm and smiling, light and bouncy",
    "dramatic": "deep, slow and dramatic, like a movie trailer",
    "excited": "fast, loud and excited, like a sports commentator at the final goal",
}


class StudioError(Exception):
    """A failure the visitor should see, with every key already scrubbed out."""


# Plain-language explanations of the failures visitors actually hit, per stage.
# Checked in order; the first pattern found in the (lower-cased) error text wins.
_HINTS = {
    "keyframes": [
        (("quota", "429", "neurons", "daily"),
         "Your free Cloudflare allowance for today is used up. Try again tomorrow."),
        (("could not route", "7003", "object identifier"),
         "Cloudflare didn't recognise your Account ID. Copy it again from the Workers AI page "
         "(“Use REST API” → Account ID)."),
        (("401", "403", "authentication", "unauthorized", "forbidden", "10000"),
         "Cloudflare refused your API token. Copy the whole token again, and make sure it was made "
         "with “Create a Workers AI API Token”."),
        (("nsfw", "flagged", "safety", "3030", "blocked"),
         "The picture model refused this description. Try describing it with different words."),
    ],
    "narration": [
        (("quota", "429", "resource_exhausted", "resource exhausted"),
         "Your free Gemini voice allowance is used up for now. Try again later, or tomorrow."),
        (("api key not valid", "api_key_invalid", "401", "403", "permission_denied",
          "unauthenticated"),
         "Google refused your Gemini API key. Copy it again from aistudio.google.com/apikey."),
        (("no audio", "finish_reason", "safety", "blocked"),
         "The voice model couldn't read this line. Try rewording it."),
    ],
}
_STAGE_NAME = {"keyframes": "picture", "narration": "voice"}


def friendly_error(stage: str, raw: str) -> str:
    """One plain sentence for the visitor, then the (already scrubbed) technical detail."""
    low = raw.lower()
    hint = next((h for needles, h in _HINTS.get(stage, []) if any(n in low for n in needles)),
                f"Something went wrong while making the {_STAGE_NAME.get(stage, stage)}. "
                "Please try again in a minute.")
    return f"{hint} (Details: {raw[:300]})"


# Amharic is written in Ge'ez script (ፊደል), which has its own Unicode blocks, so the line
# itself says which language it is: no menu for a visitor to get wrong.
_ETHIOPIC = re.compile("[ሀ-᎟ⶀ-⷟꬀-꬯]")


def detect_language(text: str) -> str:
    """'am' if the line has any Ge'ez letter, otherwise 'en'. The voice model is told the
    language so it pronounces the words correctly; it never translates them."""
    return "am" if _ETHIOPIC.search(text) else "en"


def one_shot_board(image_prompt: str, narration_text: str, *, look: str = "film",
                   tone: str = "nostalgic") -> dict:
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
    board["voice"] = {**board["voice"], "mode": "per_line",
                      "language_code": detect_language(narration_text)}
    board["voice"].pop("pronunciations", None)
    if look in LOOKS:
        board["style_block"] = LOOKS[look]
    if tone in TONES:
        board["voice"]["style"] = TONES[tone]
    return board


def provider_closures(gemini_key: str, cf_account: str, cf_token: str):
    """The real providers, bound to one visitor's keys."""
    creds = {"account_id": cf_account, "api_token": cf_token}

    def generate(**kw):
        return cloudflare.text_to_image(**kw, creds=creds, timeout_s=CALL_TIMEOUT_S)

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
                 secrets=(), cache_dir: Path = None, look: str = "film",
                 tone: str = "nostalgic") -> dict:
    """Make (or reuse) one keyframe and one narration line. Returns paths and this run's log."""
    cache_dir = cache_dir or CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    log_path = cache_dir / "logs" / f"{uuid.uuid4().hex}.jsonl"   # this request's lines only
    log_path.parent.mkdir(exist_ok=True)
    board = one_shot_board(image_prompt, narration_text, look=look, tone=tone)
    start = time.perf_counter()
    stage = "keyframes"
    try:
        image = keyframes.run(board, [SHOT_ID], generate=generate, out_base=cache_dir,
                              log_path=log_path)[SHOT_ID]
        stage = "narration"
        audio = narration.run(board, [SHOT_ID], synthesize=synthesize, out_base=cache_dir,
                              log_path=log_path)[SHOT_ID]
    except Exception as exc:
        raw = scrub(f"{type(exc).__name__}: {exc}", secrets)
        raise StudioError(friendly_error(stage, raw)) from None
    finally:
        rows = read_log(log_path) if log_path.exists() else []
        log_path.unlink(missing_ok=True)
    log = [{"stage": r["stage"], "status": r["status"], "latency_s": r["latency_s"],
            "error": scrub(r["error"], secrets) if r.get("error") else None} for r in rows]
    prune_cache(cache_dir)
    return {"image": image, "audio": audio, "log": log,
            "seconds": round(time.perf_counter() - start, 2)}
