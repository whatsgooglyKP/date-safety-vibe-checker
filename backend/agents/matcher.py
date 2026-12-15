"""Agentic profile matching (stub)."""

from __future__ import annotations

from typing import Any

# Optional free / open-source help: sentence-transformers "all-MiniLM-L6-v2"
# (Apache-2.0) for name/bio similarity; an open model via Hugging Face for
# reasoning over match signals (check license).


def find_candidates(search: dict[str, Any], sources: list[str]) -> list[dict[str, Any]]:
    """Search allowed sources for profiles that may match the search.

    Returns only real profiles returned by sources, each with its profile
    picture URL, profile URL and the match signals used. The user confirms
    the right person; the agent never decides identity on its own.
    """
    raise NotImplementedError("Scaffold only.")


def explain_match(search: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Explain why a candidate may or may not be the searched person, labeling uncertainty."""
    raise NotImplementedError("Scaffold only.")
