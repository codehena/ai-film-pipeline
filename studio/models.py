"""The shapes of what the studio accepts and returns.

FastAPI checks every request against ShotRequest before our code runs: a missing
field or an over-long prompt is rejected with a 422 and a clear message.
Keys are SecretStr, so if one is ever printed or logged it shows as '**********';
the real value is read only with .get_secret_value(), inside the request.
"""
from pydantic import BaseModel, Field, SecretStr


class ShotRequest(BaseModel):
    """What a visitor sends: one picture prompt, one Amharic line, and their own keys."""
    image_prompt: str = Field(min_length=3, max_length=400)
    narration_text: str = Field(min_length=1, max_length=300)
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
