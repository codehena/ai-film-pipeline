"""Geter Studio: the web app runs one shot through the real pipeline stages.

The real providers are swapped for fakes with FastAPI's dependency_overrides,
so no network call is ever made and no real key is needed.
"""
import json
import wave
from pathlib import Path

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


def test_film_pictures_are_the_ones_the_film_cuts_to(studio):
    """Each shot shows the pictures the film really shows, in order (FAILURES.md F-37).

    The page once showed an unused picture for shot 9 (the film borrows shot 8's) and
    only the first picture of shots that change picture on a word (2, 3 and 10)."""
    from pipeline import beats
    from pipeline.common.storyboard import load_storyboard
    client, _, _ = studio
    board = {s["id"]: s for s in load_storyboard()["shots"]}
    shots = {s["id"]: s for s in client.get("/api/film").json()["shots"]}
    for sid, s in shots.items():
        units = beats.visual_units(board[sid])
        assert [p["id"] for p in s["pictures"]] == [u["id"] for u in units]
        assert s["still_url"] == s["pictures"][0]["url"]
        assert s["pictures"][0]["at"] == 0
        ats = [p["at"] for p in s["pictures"]]
        assert ats == sorted(ats) and all(0 <= a < 1 for a in ats)
        for p in s["pictures"]:
            assert client.get(p["url"]).status_code == 200
    assert shots["s09"]["pictures"][0]["url"] == "/static/film/s08.jpg"   # borrowed, zoomed in
    assert shots["s09"]["pictures"][0]["move"]["zoom"] == [1.15, 1.4]
    assert [p["url"] for p in shots["s10"]["pictures"]] == ["/static/film/s10.jpg",
                                                          "/static/film/s10-b1.jpg"]
    assert len(shots["s02"]["pictures"]) == 4 and len(shots["s03"]["pictures"]) == 2


def test_no_film_picture_is_on_the_site_unused(studio):
    """Every picture in static/film is one the page shows, so no stale one can be shown."""
    client, _, _ = studio
    used = {p["url"].rsplit("/", 1)[1] for s in client.get("/api/film").json()["shots"]
            for p in s["pictures"]}
    on_disk = {p.name for p in (Path(main.__file__).parent / "static" / "film").glob("*.jpg")}
    assert on_disk == used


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


def test_look_tone_and_detected_language_change_the_prompt_and_voice(studio):
    client, fakes, _ = studio
    seen = {}

    def bind(g, a, t):
        generate, synthesize = fakes.bind(g, a, t)

        def gen(**kw):
            seen["prompt"] = kw.get("prompt", "")
            return generate(**kw)

        def syn(**kw):
            seen.update(style=kw["style"], lang=kw["language_code"])
            return synthesize(**kw)
        return gen, syn
    main.app.dependency_overrides[main.provider_factory] = lambda: bind
    r = client.post("/api/shot", json={**SHOT, "narration_text": "This goat has had eleven coffees.",
                                       "look": "cartoon", "tone": "excited"})
    assert r.status_code == 200
    assert "cartoon" in seen["prompt"] and "Ethiopian highland" not in seen["prompt"]
    assert seen["style"] == runner.TONES["excited"] and seen["lang"] == "en"


def test_default_choices_are_the_films_own_style_and_voice(studio):
    from pipeline.common.storyboard import load_storyboard
    film = load_storyboard()
    board = runner.one_shot_board("a valley", "ሰላም")
    assert board["style_block"] == film["style_block"]
    assert board["voice"]["style"] == film["voice"]["style"] and board["voice"]["language_code"] == "am"


@pytest.mark.parametrize("change", [{"look": "photo"}, {"tone": "angry"}])
def test_unknown_choices_are_rejected(studio, change):
    client, fakes, _ = studio
    assert client.post("/api/shot", json={**SHOT, **change}).status_code == 422
    assert fakes.calls == []


@pytest.mark.parametrize("stage,raw,expect", [
    ("keyframes", "HTTPError: HTTP 401: Authentication error code 10000", "refused your API token"),
    ("keyframes", "HTTPError: HTTP 400: Could not route to /accounts/[redacted], code 7003", "Account ID"),
    ("keyframes", "QuotaExhausted: daily free allocation of neurons used", "used up"),
    ("narration", "ClientError: 400 INVALID_ARGUMENT. API key not valid. API_KEY_INVALID", "Gemini API key"),
    ("narration", "QuotaExhausted: 429 RESOURCE_EXHAUSTED", "used up"),
    ("narration", "RuntimeError: TTS response contained no audio (finish_reason=OTHER)", "couldn't read"),
    ("narration", "ConnectionError: boom", "try again"),
])
def test_errors_are_explained_in_plain_words(stage, raw, expect):
    msg = runner.friendly_error(stage, raw)
    assert expect in msg and raw[:40] in msg


def test_a_failing_picture_says_which_key_to_check(studio):
    client, fakes, _ = studio
    fakes.fail = True
    detail = client.post("/api/shot", json=SHOT).json()["detail"]
    assert detail.startswith("Cloudflare refused your API token")


def test_page_offers_the_key_guide_choices_and_video_save(studio):
    from studio.models import Look, Tone
    from typing import get_args
    client, _, _ = studio
    home = client.get("/").text
    assert "How to get your 3 free keys" in home and "Create a Workers AI API Token" in home
    assert 'id="language"' not in home                 # detected from the line, no menu
    for name, choices in (("look", Look), ("tone", Tone)):
        for value in get_args(choices):                 # every option the server accepts
            assert f'value="{value}"' in home, (name, value)
    assert 'id="save-video"' in home


# ---- audit fixes (FAILURES.md F-27 to F-29)

def test_a_made_up_forwarded_ip_cannot_reset_the_rate_limit(studio):
    client, _, _ = studio
    codes = [client.post("/api/shot", json=SHOT, headers={
                 "CF-Connecting-IP": "198.51.100.9",                     # set by Cloudflare
                 "X-Forwarded-For": f"203.0.113.{i}, 198.51.100.9"}).status_code   # first hop faked
             for i in range(main.RATE_LIMIT + 1)]
    assert codes[-1] == 429


def test_visitors_behind_cloudflare_are_counted_separately(studio):
    client, _, _ = studio
    for _ in range(main.RATE_LIMIT):
        client.post("/api/shot", json=SHOT, headers={"CF-Connecting-IP": "198.51.100.1"})
    other = client.post("/api/shot", json=SHOT, headers={"CF-Connecting-IP": "198.51.100.2"})
    assert other.status_code == 200


def test_the_server_runs_one_process_so_there_is_one_rate_limit_counter():
    from pipeline.common import config
    cmd = next(l for l in (config.ROOT / "Dockerfile").read_text().splitlines() if l.startswith("CMD"))
    assert "--workers 1" in cmd and "forwarded-allow-ips" not in cmd


def test_without_proxies_the_connection_address_is_used(studio):
    client, _, _ = studio
    codes = [client.post("/api/shot", json=SHOT).status_code for _ in range(main.RATE_LIMIT + 1)]
    assert codes[-1] == 429


@pytest.mark.parametrize("change", [
    {"image_prompt": "     "}, {"narration_text": "   "},
    {"gemini_api_key": ""}, {"cloudflare_api_token": "   "}, {"cloudflare_account_id": "\t"},
])
def test_blank_text_or_empty_keys_are_rejected(studio, change):
    client, fakes, _ = studio
    assert client.post("/api/shot", json={**SHOT, **change}).status_code == 422
    assert fakes.calls == []


def test_pasted_keys_are_trimmed(studio):
    client, fakes, _ = studio
    client.post("/api/shot", json={**SHOT, "gemini_api_key": "  gem-fake-111\t"})
    assert fakes.bound[0][0] == "gem-fake-111"


def test_a_callers_empty_key_never_falls_back_to_the_server_keys(monkeypatch):
    from pipeline.common.retry import PermanentError
    from pipeline.providers import cloudflare, gemini
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "server-token-should-not-be-used")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "server-account-should-not-be-used")
    with pytest.raises(PermanentError):
        cloudflare._headers({"api_token": "", "account_id": "x"})
    with pytest.raises(PermanentError):
        cloudflare._base({"api_token": "x", "account_id": " "})
    assert "server-token" in cloudflare._headers(None)["Authorization"]   # the CLI still uses .env
    with pytest.raises(PermanentError):
        gemini.synthesize(model="m", text="t", voice_name="v", style=None, style_mode="none",
                          language_code="am", out_path=Path("unused.wav"), api_key="  ")


def test_a_slow_shot_answers_504_within_the_deadline(studio, monkeypatch):
    import time as _time
    client, fakes, _ = studio
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(main, "SHOT_DEADLINE_S", 0.5)
    pool = ThreadPoolExecutor(max_workers=1)        # its own pool, so the test can wait for it
    monkeypatch.setattr(main, "_shots", pool)

    def slow_bind(g, a, t):
        generate, synthesize = fakes.bind(g, a, t)

        def slow(**kw):
            _time.sleep(2)
            return generate(**kw)
        return slow, synthesize
    main.app.dependency_overrides[main.provider_factory] = lambda: slow_bind
    started = _time.perf_counter()
    r = client.post("/api/shot", json=SHOT)
    assert r.status_code == 504 and "slow" in r.json()["detail"]
    assert _time.perf_counter() - started < 1.5
    pool.shutdown(wait=True)                        # the late job finishes (and caches) quietly


def test_the_old_made_up_demo_endpoint_is_gone(studio):
    client, _, _ = studio
    assert client.get("/api/demo").status_code == 404


def test_measured_numbers_come_from_the_run_log(tmp_path):
    from studio.measured import measured
    log = tmp_path / "runs.jsonl"
    rows = [{"stage": "keyframes", "status": "ok", "latency_s": s} for s in (10.0, 20.0, 30.0)]
    rows += [{"stage": "keyframes", "status": "cache_hit", "latency_s": 0.0}] * 2
    rows += [{"stage": "narration", "status": "error", "latency_s": 1.0}]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    m = measured(log)
    assert m["log_lines"] == 6 and m["cost_usd"] is None             # free tiers: no price recorded
    assert m["pictures"] == {"calls": 3, "errors": 0, "cache_hits": 2, "median_s": 20.0,
                             "p90_s": m["pictures"]["p90_s"]}
    assert m["voice"]["errors"] == 1 and m["voice"]["median_s"] is None
    assert measured(tmp_path / "missing.jsonl") == {}


def test_the_page_gets_the_real_measured_numbers(studio):
    client, _, _ = studio
    m = client.get("/api/film").json()["measured"]
    assert m == main.MEASURED and m["pictures"]["calls"] > 0


def test_the_keyless_example_is_served_only_when_it_was_made(studio, tmp_path, monkeypatch):
    client, _, _ = studio
    monkeypatch.setattr(main, "EXAMPLE", tmp_path / "example.json")
    assert client.get("/api/film").json()["example"] is None
    (tmp_path / "example.json").write_text(json.dumps({"narration_text": "hi", "log": []}))
    assert client.get("/api/film").json()["example"]["narration_text"] == "hi"


def test_the_music_can_be_heard_before_choosing(studio):
    client, _, _ = studio
    assert 'id="listen"' in client.get("/").text


def test_page_files_are_rechecked_on_every_visit_but_music_is_cached(studio):
    client, _, _ = studio
    for path in ("/", "/static/app.js", "/static/styles.css"):
        assert client.get(path).headers.get("cache-control") == "no-cache", path
    assert client.get("/music/happy_1.mp3").headers.get("cache-control") is None


@pytest.mark.parametrize("line,lang", [
    ("ያደግኩት ገጠር ነው።", "am"),
    ("This goat has had eleven cups of coffee today.", "en"),
    ("My grandmother always made ቡና for every guest who came.", "en"),   # mostly English
    ("ዛሬ football ተጫወትን።", "am"),                                       # mostly Amharic
    ("ቡና coffee", "am"),                                                  # a tie: the site's language
    ("Hello! 😂", "en"),                                                    # emoji are not words
])
def test_the_language_is_the_majority_of_the_words(line, lang):
    assert runner.detect_language(line) == lang
    assert runner.one_shot_board("a valley", line)["voice"]["language_code"] == lang


@pytest.mark.parametrize("line,why", [
    ("😂😂😂", "Write a few words"), ("...", "Write a few words"), ("2026", "Write a few words"),
    ("نشأت في الريف", "Amharic or English"),
])
def test_a_line_the_voice_cant_read_is_refused_before_any_call(studio, line, why):
    client, fakes, _ = studio
    r = client.post("/api/shot", json={**SHOT, "narration_text": line})
    assert r.status_code == 422 and why in r.text
    assert fakes.calls == []                         # no picture spent on it


@pytest.mark.parametrize("prompt", [
    "a photorealistic photo of a famous politician", "a DSLR shot of a street", "a realistic goat",
    "ፎቶ of a market", "a family Photo album",
])
def test_requests_for_realistic_photos_are_refused(studio, prompt):
    client, fakes, _ = studio
    r = client.post("/api/shot", json={**SHOT, "image_prompt": prompt})
    assert r.status_code == 422 and "illustrations only" in r.text
    assert fakes.calls == []


@pytest.mark.parametrize("prompt", ["a goat in sunglasses", "photosynthesis in a leaf", "unrealistic dreams"])
def test_ordinary_pictures_are_not_mistaken_for_photo_requests(studio, prompt):
    client, _, _ = studio
    assert client.post("/api/shot", json={**SHOT, "image_prompt": prompt}).status_code == 200


def test_the_look_comes_first_and_says_illustration(studio):
    from pipeline.keyframes import shot_prompt
    board = runner.one_shot_board("a goat drinking coffee", "hello", look="cartoon")
    prompt = shot_prompt(board, board["shots"][0])
    assert prompt.startswith(runner.ILLUSTRATION + " " + runner.LOOKS["cartoon"])
    assert prompt.index("not a photograph") < prompt.index("a goat drinking coffee")


def test_identical_calls_at_the_same_moment_use_different_temp_files(tmp_path):
    import threading
    from pipeline.common.modelcall import run_model_step
    seen, gate = [], threading.Barrier(2)

    def produce(path):
        seen.append(path.name)
        gate.wait(timeout=5)                         # both calls are writing at the same time
        path.write_bytes(b"x")
        return {}
    kw = dict(stage="keyframes", shot="s01", provider="fake", model="m", params={}, seed=None, inputs={"same": 1},
              ext="jpg", produce=produce, out_base=tmp_path, log_path=tmp_path / "log.jsonl")
    threads = [threading.Thread(target=run_model_step, kwargs=kw) for _ in range(2)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert len(set(seen)) == 2 and all(".part." in n for n in seen)


def test_an_old_page_that_still_sends_a_language_is_not_broken(studio):
    client, _, _ = studio                            # e.g. a browser with the old page open
    assert client.post("/api/shot", json={**SHOT, "language": "en"}).status_code == 200


@pytest.mark.parametrize("bad_key", ["SECRETKEY-" + "x" * 250, ["SECRETKEY-in-a-list"], {"k": "SECRETKEY"}])
def test_a_rejected_request_never_echoes_what_was_sent(studio, bad_key):
    client, fakes, _ = studio
    r = client.post("/api/shot", json={**SHOT, "gemini_api_key": bad_key,
                                       "narration_text": "SECRETLINE-" + "y" * 400})
    assert r.status_code == 422 and fakes.calls == []
    assert "SECRET" not in r.text                           # neither the key nor the text comes back
    fields = {e["loc"][-1] for e in r.json()["detail"]}
    assert {"gemini_api_key", "narration_text"} <= fields   # but it still says what was wrong
