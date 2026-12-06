"""Bring-your-own-key: a caller's keys reach the provider for that call only,
the .env path still works for the CLI, and secrets are scrubbed from text."""
import io
import wave
from types import SimpleNamespace

import pytest

from pipeline.common.redact import MASK, scrub
from pipeline.providers import cloudflare, gemini

# Fake values, shaped so tests/test_secrets.py does not mistake them for real keys
CALLER = {"account_id": "acct-caller-123", "api_token": "tok-caller-xyz"}


class FakeResponse:
    status_code = 200
    headers = {"content-type": "image/jpeg"}
    content = b"\xff\xd8fake-jpeg"


@pytest.fixture
def posted(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append({"url": url, "headers": kw.get("headers", {})})
        return FakeResponse()
    monkeypatch.setattr(cloudflare.requests, "post", fake_post)
    return calls


def test_cloudflare_uses_the_callers_own_keys(posted, tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct-from-env")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok-from-env")
    cloudflare.text_to_image(model="@cf/black-forest-labs/flux-1-schnell", prompt="valley",
                             params={}, out_path=tmp_path / "a.jpg", creds=CALLER)
    assert "acct-caller-123" in posted[0]["url"] and "acct-from-env" not in posted[0]["url"]
    assert posted[0]["headers"]["Authorization"] == "Bearer tok-caller-xyz"


def test_cloudflare_without_creds_still_uses_env(posted, tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct-from-env")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok-from-env")
    cloudflare.text_to_image(model="@cf/black-forest-labs/flux-1-schnell", prompt="valley",
                             params={}, out_path=tmp_path / "a.jpg")
    assert "acct-from-env" in posted[0]["url"]
    assert posted[0]["headers"]["Authorization"] == "Bearer tok-from-env"


def _wav_bytes():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 2400)
    return buf.getvalue()


def _fake_client(made):
    def generate_content(**kw):
        blob = SimpleNamespace(data=_wav_bytes(), mime_type="audio/wav")
        part = SimpleNamespace(inline_data=blob)
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])
    return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))


def test_gemini_callers_key_gets_its_own_client_and_is_never_cached(tmp_path, monkeypatch):
    made, timeouts = [], []
    monkeypatch.setattr(gemini, "make_client", lambda key, timeout_s=None: (
        made.append(key), timeouts.append(timeout_s)) and _fake_client(made))
    monkeypatch.setattr(gemini, "_client", None)
    kw = dict(model="tts", text="ሰላም", voice_name="Iapetus", style=None, style_mode="none",
              language_code="am")
    gemini.synthesize(**kw, out_path=tmp_path / "a.wav", api_key="key-caller-a")
    gemini.synthesize(**kw, out_path=tmp_path / "b.wav", api_key="key-caller-b")
    assert made == ["key-caller-a", "key-caller-b"]   # a fresh client per caller
    assert timeouts == [gemini.CALLER_TIMEOUT_S] * 2  # a visitor's call can't hang (F-29)
    assert gemini._client is None                      # the shared CLI client was never set


def test_gemini_without_key_uses_the_shared_env_client(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(gemini, "make_client",
                        lambda key, timeout_s=None: made.append(key) or _fake_client(made))
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setenv("GEMINI_API_KEY", "key-from-env")
    kw = dict(model="tts", text="ሰላም", voice_name="Iapetus", style=None, style_mode="none",
              language_code="am")
    gemini.synthesize(**kw, out_path=tmp_path / "a.wav")
    gemini.synthesize(**kw, out_path=tmp_path / "b.wav")
    assert made == ["key-from-env"]                    # built once, then reused


def test_scrub_removes_every_secret_and_keeps_other_text():
    text = "HTTP 401 at https://x/accounts/acct-caller-123/ai with tok-caller-xyz"
    out = scrub(text, CALLER.values())
    assert "acct-caller-123" not in out and "tok-caller-xyz" not in out
    assert out.count(MASK) == 2 and out.startswith("HTTP 401 at https://x/accounts/")


def test_scrub_ignores_empty_and_tiny_values():
    assert scrub("a b c", ["", None, "a"]) == "a b c"
