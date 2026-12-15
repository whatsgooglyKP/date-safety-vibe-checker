"""Scan step: gather publicly available info and posts for the CONFIRMED person only."""

from __future__ import annotations

from typing import Any


def gather_profile(confirmed_candidate: dict[str, Any]) -> dict[str, Any]:
    """Fetch the confirmed person's public profile data from allowed sources.

    Real data only: return exactly what sources return, with source URLs and
    retrieval time. Never fill gaps with guesses.
    """
    raise NotImplementedError("Scaffold only.")


def gather_posts(confirmed_candidate: dict[str, Any]) -> list[dict[str, Any]]:
    """Fetch the confirmed person's public posts, keeping timestamps and permalinks as evidence."""
    raise NotImplementedError("Scaffold only.")


def build_background_summary(profile: dict[str, Any], posts: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize gathered data into a background summary, labeling anything unverified."""
    raise NotImplementedError("Scaffold only.")


def run_scan(confirmed_candidate: dict[str, Any]) -> dict[str, Any]:
    """Run the fixed scan order: profile -> posts -> summary."""
    raise NotImplementedError("Scaffold only.")
