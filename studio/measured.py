"""Numbers the page shows, computed from runs.jsonl (the log of every model call).

Nothing here is typed in by hand: if the log changes, the page changes. Only the two
model calls the studio itself makes are summarised: pictures (Cloudflare FLUX) and
voice (Gemini TTS).
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path


def _summary(rows: list[dict], stage: str) -> dict:
    ok = sorted(r["latency_s"] for r in rows
                if r["stage"] == stage and r["status"] == "ok" and r.get("latency_s") is not None)
    return {
        "calls": len(ok),
        "errors": sum(r["stage"] == stage and r["status"] == "error" for r in rows),
        "cache_hits": sum(r["stage"] == stage and r["status"] == "cache_hit" for r in rows),
        "median_s": round(statistics.median(ok), 1) if ok else None,
        "p90_s": round(statistics.quantiles(ok, n=10)[-1], 1) if len(ok) >= 2 else None,
    }


def measured(log: Path) -> dict:
    """{log_lines, pictures, voice, cost_usd} from the run log; empty dict if there is none."""
    if not log.exists():
        return {}
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    costs = [r["cost_usd_list"] for r in rows if r.get("cost_usd_list") is not None]
    return {
        "log_lines": len(rows),
        "pictures": _summary(rows, "keyframes"),
        "voice": _summary(rows, "narration"),
        # every call ran on a free tier, so no list price was recorded; None = not recorded
        "cost_usd": round(sum(costs), 4) if costs else None,
    }
