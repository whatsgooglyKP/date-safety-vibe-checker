"""Agentic source selection (stub)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

SOURCES_CONFIG = Path(__file__).resolve().parents[2] / "config" / "sources.yaml"


def load_sources() -> dict[str, Any]:
    """Load config/sources.yaml."""
    import yaml  # PyYAML

    with SOURCES_CONFIG.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def select_sources(search: dict[str, Any], config: dict[str, Any]) -> list[str]:
    """Choose which allowed, free sources to query for this search.

    Only sources whose status is usable and whose terms allow this use may be
    chosen. Paid sources must be flagged and are off unless Kevin approves.
    """
    raise NotImplementedError("Scaffold only.")
