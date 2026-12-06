"""Geter Studio: the web app runs one shot through the real pipeline stages.

The real providers are swapped for fakes with FastAPI's dependency_overrides,
so no network call is ever made and no real key is needed.
"""
import wave

import pytest
from fastapi.testclient import TestClient

from pipeline.common.retry import PermanentError
from studio import main, runner

# Fake keys, shaped so tests/test_secrets.py does not mistake them for real ones
KEYS = {"gemini_api_key": "gem-fake-111", "cloudflare_account_id": "acct-fake-222",
        "cloudflare_api_token": "tok-fake-333"}
SHOT = {"image_prompt": "a quiet green valley at dawn", "narration_text": "ያደግኩት ገጠር ነው።", **KEYS}


class FakeProviders:
    """Stands in for Cloudflare + Gemini; records calls and the keys it was given."""

    def __init__(self, fail=False):
        self.calls, self.bound, self.fail = [], [], fail

    def bind(self, gemini_key, cf_account, cf_token):
        self.bound.append((gemini_key, cf_account, cf_token))

        def generate(*, out_path, **kw):
            self.calls.append("image")
            if self.fail:   # an error that quotes the keys, like a real HTTP error might
                raise PermanentError(f"401 for account {cf_account} with token {cf_token}")
            out_path.write_bytes(b"\xff\xd8fake-jpeg")
            return {}

        def synthesize(*, out_path, **kw):
            self.calls.append("voice")
            with wave.open(str(out_path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
                w.writeframes(b"\x00\x00" * 24000)
            return {}
        return generate, synthesize


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A test client with fake providers and a fresh, empty cache folder."""
    monkeypatch.setattr(runner, "CACHE_DIR", tmp_path)
    main._recent.clear()                      # reset the rate limiter between tests
    fakes = FakeProviders()
    main.app.dependency_overrides[main.provider_factory] = lambda: fakes.bind
    yield TestClient(main.app), fakes, tmp_path
    main.app.dependency_overrides.clear()


def test_health_and_home_page(studio):
    client, _, _ = studio
    assert client.get("/health").json() == {"status": "ok"}
    assert "Geter Studio" in client.get("/").text


def test_demo_needs_no_key_and_its_files_exist(studio):
    client, fakes, _ = studio
    demo = client.get("/api/demo").json()
    assert demo["narration_text"] and demo["image_prompt"]
    assert client.get(demo["image_url"]).status_code == 200
    assert client.get(demo["audio_url"]).status_code == 200
    assert fakes.calls == []                  # the demo never calls a model


def test_film_lists_all_ten_shots_with_their_files_and_moves(studio):
    client, fakes, _ = studio
    film = client.get("/api/film").json()
    assert [s["id"] for s in film["shots"]] == [f"s{i:02d}" for i in range(1, 11)]
    for s in film["shots"]:
        assert s["text"] and s["subtitle"]
        assert client.get(s["still_url"]).status_code == 200
        assert client.get(s["audio_url"]).status_code == 200
        assert len(s["move"]["zoom"]) == 2 and len(s["move"]["drift"]) == 2
    assert fakes.calls == []


def test_motion_choices_match_the_films_render_moves(studio):
    client, _, _ = studio
    motions = client.get("/api/film").json()["motions"]
    assert motions["push-in"]["zoom"] == [1.0, 1.1]
    assert motions["pan left to right"]["drift"] == [0.42, 0.58]
    assert motions["pan right to left"]["drift"] == [0.58, 0.42]   # not a copy of L->R
    assert motions["pull-back"]["zoom"] == [1.12, 1.0]


def test_page_loads_its_script_and_styles(studio):
    client, _, _ = studio
    home = client.get("/").text
    assert "/static/app.js" in home and "/static/styles.css" in home
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


def test_a_shot_makes_one_image_and_one_line_with_the_callers_keys(studio):
    client, fakes, cache = studio
    r = client.post("/api/shot", json=SHOT)
    assert r.status_code == 200
    body = r.json()
    assert fakes.calls == ["image", "voice"]
    assert fakes.bound == [tuple(KEYS.values())]
    assert [(row["stage"], row["status"]) for row in body["log"]] == [
        ("keyframes", "ok"), ("narration", "ok")]
    for url in (body["image_url"], body["audio_url"]):
        assert url.startswith("/files/") and (cache / url.removeprefix("/files/")).exists()


def test_the_same_shot_again_is_a_cache_hit_with_no_model_call(studio):
    client, fakes, _ = studio
    first = client.post("/api/shot", json=SHOT).json()
    second = client.post("/api/shot", json=SHOT).json()
    assert fakes.calls == ["image", "voice"]  # nothing new on the second request
    assert [row["status"] for row in second["log"]] == ["cache_hit", "cache_hit"]
    assert second["image_url"] == first["image_url"]


def test_a_changed_line_makes_new_audio_but_reuses_the_image(studio):
    client, fakes, _ = studio
    client.post("/api/shot", json=SHOT)
    client.post("/api/shot", json={**SHOT, "narration_text": "ሰላም"})
    assert fakes.calls == ["image", "voice", "voice"]


def test_keys_never_appear_in_the_response_or_on_disk(studio):
    client, _, cache = studio
    r = client.post("/api/shot", json=SHOT)
    texts = [r.text] + [p.read_text(errors="ignore") for p in cache.rglob("*") if p.is_file()]
    for key in KEYS.values():
        assert not any(key in t for t in texts)
    assert not list((cache / "logs").glob("*.jsonl"))   # the per-request log is deleted


def test_a_failing_model_gives_502_with_the_keys_scrubbed(studio):
    client, fakes, _ = studio
    fakes.fail = True
    r = client.post("/api/shot", json=SHOT)
    assert r.status_code == 502
    assert "401 for account" in r.json()["detail"]
    for key in KEYS.values():
        assert key not in r.text


@pytest.mark.parametrize("change", [
    {"image_prompt": "x" * 401},              # too long
    {"image_prompt": "ab"},                   # too short
    {"narration_text": ""},                   # empty line
    {"gemini_api_key": None},                 # missing key
])
def test_bad_input_is_rejected_before_any_model_call(studio, change):
    client, fakes, _ = studio
    r = client.post("/api/shot", json={**SHOT, **change})
    assert r.status_code == 422
    assert fakes.calls == []


def test_rate_limit_stops_a_visitor_after_six_shots(studio):
    client, _, _ = studio
    codes = [client.post("/api/shot", json=SHOT).status_code for _ in range(main.RATE_LIMIT + 1)]
    assert codes[:-1] == [200] * main.RATE_LIMIT and codes[-1] == 429


def test_prune_cache_deletes_the_oldest_files_first(tmp_path):
    import os
    for i, name in enumerate(["old.bin", "mid.bin", "new.bin"]):
        p = tmp_path / name
        p.write_bytes(b"\x00" * 1024 * 1024)                  # 1 MB each
        os.utime(p, (1000 + i, 1000 + i))
    runner.prune_cache(tmp_path, max_mb=2)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mid.bin", "new.bin"]


def test_film_offers_every_mood_track_and_serves_it(studio):
    client, _, _ = studio
    moods = client.get("/api/film").json()["moods"]
    assert [(m["id"], m["version"]) for m in moods] == [
        (mood, v) for mood in ("nostalgic", "happy", "peaceful", "hopeful", "festive") for v in (1, 2)]
    for m in moods:
        assert client.get(m["url"]).status_code == 200
