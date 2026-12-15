"""Text and audio comparison against documented pre-attack posts (stub)."""

from __future__ import annotations

from typing import Any

# Free / open-source model options (not used yet):
# - Text similarity: sentence-transformers "all-MiniLM-L6-v2" (Apache-2.0).
# - Audio transcription: openai-whisper or faster-whisper (both MIT).
#   Note: no free, permitted source for other people's YouTube captions was found,
#   so audio input is limited to media the allowed sources expose.
#
# Reference material: The Violence Project database (access by request; commercial
# use / redistribution needs permission) and U.S. Secret Service NTAC reports.
# Neither contains attackers' full original posts; reference posts must come from
# documented primary records and must never be invented.


def transcribe_audio(media_path: str) -> str:
    """Transcribe public audio/video with an open-source Whisper model."""
    raise NotImplementedError("Scaffold only.")


def compare_text(posts: list[dict[str, Any]], reference_set: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare post text with documented reference posts.

    Returns similarities as indicators with both texts shown side by side for
    human review. Similarity is not a prediction; false positives are common.
    """
    raise NotImplementedError("Scaffold only.")


def compare_audio(transcripts: list[dict[str, Any]], reference_set: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare transcripts of public audio with documented reference material."""
    raise NotImplementedError("Scaffold only.")
