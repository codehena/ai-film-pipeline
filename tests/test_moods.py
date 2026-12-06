"""The mood music library: a film can use a ready-made track by naming a mood."""
import json
import subprocess
import wave

import pytest

from pipeline import assemble, music
from pipeline.common import MissingInput, config
from pipeline.common.storyboard import load_schema, schema_problems


def test_schema_offers_exactly_the_library_moods():
    enum = load_schema()["properties"]["score"]["properties"]["mood"]["enum"]
    assert [m for m in enum if m] == list(music.MOODS)


@pytest.mark.parametrize("mood,version,ok", [("happy", None, True), ("nostalgic", 2, True), (None, None, True),
                                             ("sad", None, False), ("happy", 3, False)])
def test_storyboard_mood_is_checked(board, mood, version, ok):
    board["score"].update(mood=mood, version=version)
    assert (not schema_problems(board, load_schema())) == ok


def test_schema_offers_exactly_the_library_versions():
    enum = load_schema()["properties"]["score"]["properties"]["version"]["enum"]
    assert tuple(v for v in enum if v) == music.VERSIONS


def test_every_mood_has_both_tracks_in_the_library():
    for mood in music.MOODS:
        for v in music.VERSIONS:
            p = music.mood_path(mood, v)
            assert p.exists() and p.stat().st_size > 500_000, f"music_library/{p.name} is missing"


def test_mood_track_is_used_when_no_candidate_is_chosen(board, tmp_path, monkeypatch):
    monkeypatch.setattr(music, "LIBRARY", tmp_path)
    for v in (1, 2):
        (tmp_path / f"happy_{v}.mp3").write_bytes(b"ID3")
    board["score"].update(chosen=None, mood="happy")
    assert music.score_path(board, tmp_path) == tmp_path / "happy_1.mp3"      # version 1 by default
    board["score"]["version"] = 2
    assert music.score_path(board, tmp_path) == tmp_path / "happy_2.mp3"


def test_a_chosen_candidate_wins_over_the_mood(board, tmp_path, monkeypatch):
    monkeypatch.setattr(music, "LIBRARY", tmp_path)
    (tmp_path / "happy_1.mp3").write_bytes(b"ID3")
    board["score"].update(chosen=1, mood="happy")
    cand = music.candidate_path(board, 1, tmp_path)
    cand.parent.mkdir(parents=True)
    cand.write_bytes(b"RIFF")
    assert music.score_path(board, tmp_path) == cand


def test_a_missing_mood_track_is_a_clear_error(board, tmp_path, monkeypatch):
    monkeypatch.setattr(music, "LIBRARY", tmp_path)
    board["score"].update(chosen=None, mood="festive")
    with pytest.raises(MissingInput, match="music_library"):
        music.score_path(board, tmp_path)


def test_the_kaggle_notebook_makes_exactly_these_moods():
    nb = json.loads((config.ROOT / "notebooks" / "acestep_moods.ipynb").read_text(encoding="utf-8"))
    setup = "".join(nb["cells"][1]["source"])
    # Read the values without running the cell: running it also creates /kaggle/working,
    # which Linux refuses and Windows silently made as C:\kaggle (FAILURES.md F-36).
    import ast
    values = {node.targets[0].id: ast.literal_eval(node.value) for node in ast.parse(setup).body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
              and node.targets[0].id in ("MOODS", "SECONDS", "SEEDS")}
    assert values["MOODS"] == music.MOODS and values["SECONDS"] == music.MOOD_SECONDS
    assert values["SEEDS"] == list(music.VERSIONS)


def _has_ffmpeg():
    try:
        config.find_tool("ffmpeg")
        return True
    except config.MissingTool:
        return False


def _tone(path, seconds, rate=24000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x10\x00\xf0\xff" * int(rate * seconds / 2))


@pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg not installed")
def test_a_short_track_loops_to_cover_the_whole_film(tmp_path):
    ffmpeg = config.find_tool("ffmpeg")
    voice, track, out = tmp_path / "voice.wav", tmp_path / "song.wav", tmp_path / "mix.wav"
    _tone(voice, 9)
    _tone(track, 2)                                   # much shorter than the 9 s film
    cmd = assemble.ffmpeg_mix_cmd(ffmpeg, str(voice), 9.0, str(out), score=str(track))
    assert "-stream_loop" in cmd
    subprocess.run(cmd, check=True)
    with wave.open(str(out)) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(9.0, abs=0.05)


@pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg not installed")
def test_import_moods_brings_in_every_version(tmp_path, monkeypatch):
    import sys
    import zipfile
    sys.path.insert(0, str(config.ROOT / "scripts"))
    import import_moods
    lib = tmp_path / "lib"
    monkeypatch.setattr(music, "LIBRARY", lib)
    _tone(tmp_path / "happy_v1.wav", 1)
    _tone(tmp_path / "happy_v2.wav", 2)
    with zipfile.ZipFile(tmp_path / "moods_results.zip", "w") as z:
        for n in (1, 2):
            z.write(tmp_path / f"happy_v{n}.wav", f"happy_v{n}.wav")
    monkeypatch.setattr(import_moods, "_merge_runs", lambda *a: 0)
    assert import_moods.main([str(tmp_path / "moods_results.zip")]) == 1     # other moods still missing
    assert (lib / "happy_1.mp3").exists() and (lib / "happy_2.mp3").exists()
    assert not (lib / "nostalgic_1.mp3").exists()
