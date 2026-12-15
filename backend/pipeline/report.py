"""Report step: fixed pipeline combining indicator sections (stub)."""

from __future__ import annotations

from typing import Any

from . import audience, comparison, content, leakage, tempo


def build_report(scan_result: dict[str, Any]) -> dict[str, Any]:
    """Run tempo, content, audience, leakage and comparison in a fixed order.

    The report lists concerning indicators with evidence for human review.
    It must never include a score, rating or probability.
    """
    raise NotImplementedError("Scaffold only.")
