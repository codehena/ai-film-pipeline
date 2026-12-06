"""Bring the Kaggle mood tracks into music_library/ (run once, after notebooks/acestep_moods.ipynb).

    py scripts/import_moods.py moods_results.zip

Every mood has two versions (seeds 1 and 2) and both are shipped, so people making a film
can choose. Each is re-encoded to a small mp3 (128 kb/s) as music_library/<mood>_<version>.mp3,
and the notebook's log lines are appended to runs.jsonl once (same rule as `music --import`).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import music  # noqa: E402
from pipeline.common import config  # noqa: E402
from pipeline.shots import _merge_runs  # noqa: E402


def unpack(src: Path, work: Path) -> Path:
    if src.suffix == ".zip":
        with zipfile.ZipFile(src) as z:
            z.extractall(work)
        return work
    return src


def versions(folder: Path) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    for p in sorted(folder.rglob("*_v*.*")):
        if p.suffix in (".mp3", ".wav"):
            found.setdefault(p.stem.rsplit("_v", 1)[0], []).append(p)
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source", type=Path, help="moods_results.zip or the unzipped folder")
    args = ap.parse_args(argv)

    with tempfile.TemporaryDirectory() as tmp:
        folder = unpack(args.source, Path(tmp))
        found = versions(folder)
        ffmpeg = config.find_tool("ffmpeg")
        music.LIBRARY.mkdir(exist_ok=True)
        for mood in music.MOODS:
            for src in found.get(mood, []):
                v = int(src.stem.rsplit("_v", 1)[1])
                if v not in music.VERSIONS:
                    continue
                out = music.mood_path(mood, v)
                subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                                "-ac", "2", "-ar", "44100", "-b:a", "128k", str(out)], check=True)
                print(f"  {src.name} -> music_library/{out.name} ({out.stat().st_size // 1024} KB)")
        fragment = next(folder.rglob("runs_fragment.jsonl"), None)
        if fragment:
            added = _merge_runs(fragment, None)
            print(f"  merged {added} log line(s) into runs.jsonl")
    missing = [music.mood_path(m, v).name for m in music.MOODS for v in music.VERSIONS
               if not music.mood_path(m, v).exists()]
    print("  library complete" if not missing else f"  still missing: {', '.join(missing)}")
    return 0 if not missing else 1

if __name__ == "__main__":
    raise SystemExit(main())
