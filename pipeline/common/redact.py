"""Remove secrets from text before it is shown or logged.

A caller's own keys (BYOK) must never appear in an error message, a response or a
log line. Some errors echo the request (a URL with the Cloudflare account id, for
example), so every error text that leaves the server goes through scrub().
"""
from __future__ import annotations

MASK = "[redacted]"
MIN_SECRET_LEN = 4  # never "redact" tiny strings: that would mangle ordinary text


def scrub(text: str, secrets) -> str:
    """Replace every occurrence of each secret in text with MASK."""
    out = str(text)
    for s in sorted({s for s in secrets if s and len(s) >= MIN_SECRET_LEN}, key=len, reverse=True):
        out = out.replace(s, MASK)
    return out
