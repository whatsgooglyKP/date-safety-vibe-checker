"""Posting tempo and burst analysis (stub)."""

from __future__ import annotations

from typing import Any


def analyze_tempo(posts: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe posting frequency over time and detect bursts.

    Uses real post timestamps only. Output is descriptive counts and time
    ranges with the posts involved as evidence, not a risk score.
    Returns e.g. {"posts_per_day": ..., "bursts": [...], "evidence": [...]}.
    """
    raise NotImplementedError("Scaffold only.")
