"""The shapes of what the studio accepts and returns.

FastAPI checks every request against ShotRequest before our code runs: a missing
field or an over-long prompt is rejected with a 422 and a clear message.
Keys are SecretStr, so if one is ever printed or logged it shows as '**********';
the real value is read only with .get_secret_value(), inside the request.
"""
from typing import Literal

from pydantic import BaseModel, Field, SecretStr

# The choices a visitor can make. The words are keys into runner.LOOKS / runner.TONES,
# so the browser can never send a free-form style prompt.
Look = Literal["film", "cartoon", "comic", "clay"]
Tone = Literal["nostalgic", "cheerful", "dramatic", "excited"]
Language = Literal["am", "en"]


class ShotRequest(BaseModel):
    """What a visitor sends: one picture prompt, one narration line, the look and voice,
    and their own keys. Look, tone and language default to the film's own."""
    image_prompt: str = Field(min_length=3, max_length=400)
    narration_text: str = Field(min_length=1, max_length=300)
    look: Look = "film"
    tone: Tone = "nostalgic"
    language: Language = "am"
    gemini_api_key: SecretStr
    cloudflare_account_id: SecretStr
    cloudflare_api_token: SecretStr


class LogRow(BaseModel):
    """One line of this request's run log (ok, cache_hit, retry, failed...)."""
    stage: str
    status: str
    latency_s: float
    error: str | None = None


class ShotResult(BaseModel):
    """What the server sends back: links to the files, the log, and the total time."""
    image_url: str
    audio_url: str
    log: list[LogRow]
    seconds: float
