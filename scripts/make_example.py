"""Make the studio's keyless example ONCE, with your own keys from .env (run on your PC).

    .venv\Scripts\python scripts/make_example.py      (Windows; the project's own Python)
    .venv/bin/python scripts/make_example.py          (Mac / Linux)

Runs the studio's real code path (studio.runner.run_one_shot) for one shot, the
"coffee goat" example, and saves what a visitor would get into studio/static/example/:
the picture, the voice (as a small mp3) and example.json with the request's real log.
The page then shows it to visitors without keys, labelled "made earlier, not live".
Uses 1 picture call and 1 voice call from your free quota. No key is written anywhere.
"""
from __future__ import annotations

import datetime
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.common import config  # noqa: E402
from studio import runner  # noqa: E402

OUT = ROOT / "studio" / "static" / "example"
SHOT = {   # the same as the first "Funny ones" button in studio/static/app.js
    "image_prompt": "a goat wearing tiny sunglasses, sipping coffee from a small cup next to a clay "
                    "jebena coffee pot, very pleased with himself",
    "narration_text": "This goat has had eleven cups of coffee today. He regrets nothing.",
    "subtitle": "", "look": "cartoon", "tone": "excited", "language": "en",
    "motion": "push-in", "mood": "happy_1",
}


def main() -> int:
    config.load_env()
    keys = [config.get_secret(k) for k in ("GEMINI_API_KEY", "CLOUDFLARE_ACCOUNT_ID",
                                           "CLOUDFLARE_API_TOKEN")]
    generate, synthesize = runner.provider_closures(*keys)
    with tempfile.TemporaryDirectory() as tmp:
        out = runner.run_one_shot(SHOT["image_prompt"], SHOT["narration_text"], generate=generate,
                                  synthesize=synthesize, secrets=keys, cache_dir=Path(tmp),
                                  look=SHOT["look"], tone=SHOT["tone"], language=SHOT["language"])
        OUT.mkdir(parents=True, exist_ok=True)
        shutil.copy(out["image"], OUT / "shot.jpg")
        subprocess.run([config.find_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(out["audio"]), "-ac", "1", "-b:a", "96k", str(OUT / "voice.mp3")],
                       check=True)
    example = {**SHOT, "image_url": "/static/example/shot.jpg", "audio_url": "/static/example/voice.mp3",
               "log": out["log"], "seconds": out["seconds"],
               "made_on": datetime.date.today().isoformat()}
    (OUT / "example.json").write_text(json.dumps(example, indent=1, ensure_ascii=False) + "\n",
                                      encoding="utf-8")
    print(f"  example saved in studio/static/example/ ({out['seconds']} s, "
          f"{', '.join(r['stage'] + ' ' + r['status'] for r in out['log'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
