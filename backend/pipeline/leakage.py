"""Leakage detection (stub).

Leakage = hints of planned violence communicated to others before an attack.
"""

from __future__ import annotations

from typing import Any


def detect_leakage(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag posts that may hint at planned violence, each with the post as evidence.

    Flags are for human review. Many flagged posts will be jokes, quotes,
    lyrics or unrelated; never present a flag as intent.
    """
    raise NotImplementedError("Scaffold only.")
