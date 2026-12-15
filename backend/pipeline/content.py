"""Content analysis (stub)."""

from __future__ import annotations

from typing import Any

# Free / open-source model options (not used yet):
# - sentence-transformers "all-MiniLM-L6-v2" (Apache-2.0) for semantic similarity.
# - An open instruction model via Hugging Face (check each model's license) for
#   labeling themes, always quoting the source post as evidence.


def analyze_content(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Identify content themes (e.g. threats, weapons interest, grievances) with quoted evidence.

    Each indicator must cite the actual post (text, timestamp, permalink).
    """
    raise NotImplementedError("Scaffold only.")
