"""The shapes of what the studio accepts and returns.

FastAPI checks every request against ShotRequest before our code runs: a missing
field or an over-long prompt is rejected with a 422 and a clear message.
Keys are SecretStr, so if one is ever printed or logged it shows as '**********';
the real value is read only with .get_secret_value(), inside the request.
"""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, StringConstraints, field_validator

from .language import line_problem

# Spaces are stripped before the length check, so "   " is not a picture and " " not a line.
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=400)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]

# The choices a visitor can make. The words are keys into runner.LOOKS / runner.TONES,
# so the browser can never send a free-form style prompt.
Look = Literal["film", "cartoon", "comic", "clay"]
Tone = Literal["nostalgic", "cheerful", "dramatic", "excited"]

# The studio makes illustrations only, so it can't be asked for a realistic photo, e.g. of a
# real person (ETHICS.md, FAILURES.md F-33). Whole words, any case, English and Amharic.
PHOTO_WORDS = re.compile(
    r"\b(photos?|photographs?|photographic|photography|photo-?realistic|photoreal|"
    r"hyper-?realistic|realistic|realism|dslr|selfies?|headshots?|ፎቶ\w*)\b", re.IGNORECASE)


class ShotRequest(BaseModel):
    """What a visitor sends: one picture prompt, one narration line, the look and voice,
    and their own keys. Look and tone default to the film's own; the language is detected
    from the line itself (runner.detect_language)."""
    image_prompt: Prompt
    narration_text: Line
    look: Look = "film"
    tone: Tone = "nostalgic"
    gemini_api_key: SecretStr = Field(min_length=1, max_length=200)
    cloudflare_account_id: SecretStr = Field(min_length=1, max_length=200)
    cloudflare_api_token: SecretStr = Field(min_length=1, max_length=200)

    @field_validator("image_prompt")
    @classmethod
    def _illustrations_only(cls, v: str) -> str:
        found = PHOTO_WORDS.search(v)
        if found:
            raise ValueError(f"The studio makes illustrations only, not realistic photos. "
                             f"Please remove “{found.group(0)}”.")
        return v

    @field_validator("narration_text")
    @classmethod
    def _speakable(cls, v: str) -> str:
        problem = line_problem(v)           # checked before any call: no wasted picture
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("gemini_api_key", "cloudflare_account_id", "cloudflare_api_token", mode="before")
    @classmethod
    def _strip_key(cls, v):
        """A pasted key often carries a space or newline; an empty one is refused (422)."""
        return v.strip() if isinstance(v, str) else v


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
