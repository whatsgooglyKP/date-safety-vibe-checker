"""Explainable candidate matching and ranking for human confirmation.

Produces explicit MatchSignal items and uncertainty_notes for every candidate.
Never decides identity automatically — human_confirmation_required is always True.
Never invents profile fields, posts, or prediction scores.
"""

from __future__ import annotations

import re

from ..schemas import CandidateProfile, MatchSignal, SearchRequest
from ..storage import Store, normalize_url

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_LOCATION_STOPWORDS = frozenset(
    {"united", "states", "usa", "us", "county", "state", "city", "town", "village", "of", "the"}
)


def _tokens(text: str | None) -> list[str]:
    if not text:
        return []
    return _TOKEN_RE.findall(text.lower())


def _extract_location_hints(req: SearchRequest) -> list[str]:
    hints: list[str] = []
    seen: set[str] = set()
    sources = [req.location.label]
    if req.city:
        sources.append(req.city)
    for raw in sources:
        for tok in _tokens(raw):
            if len(tok) >= 2 and tok not in _LOCATION_STOPWORDS and tok not in seen:
                seen.add(tok)
                hints.append(tok)
    return hints


def score_candidate(req: SearchRequest, candidate: CandidateProfile) -> CandidateProfile:
    """Compute explainable match signals and uncertainty notes for a single candidate."""
    first = req.first_name.strip().lower()
    last = req.last_name.strip().lower()
    display_tokens = set(_tokens(candidate.display_name))
    handle_lower = candidate.handle.lower()
    handle_tokens = set(_tokens(handle_lower))
    bio_tokens = set(_tokens(candidate.bio))

    signals: list[MatchSignal] = []
    uncertainty: list[str] = []

    # 1. Name token overlap
    first_in_display = first in display_tokens
    last_in_display = last in display_tokens
    if first_in_display and last_in_display:
        signals.append(
            MatchSignal(
                signal="name_exact_tokens",
                detail=f"Display name contains both '{req.first_name}' and '{req.last_name}'.",
                weight=0.45,
            )
        )
    elif first_in_display or last_in_display:
        matched = req.first_name if first_in_display else req.last_name
        signals.append(
            MatchSignal(
                signal="name_partial_token",
                detail=f"Display name contains '{matched}' only (partial name match).",
                weight=0.20,
            )
        )
        uncertainty.append("Only part of the searched name appeared in the display name.")
    else:
        uncertainty.append("Searched name tokens were not found in the display name.")

    # 2. Handle similarity
    handle_handle_part = handle_lower.split("@")[0].split(".")[0]
    first_in_handle = first in handle_tokens or first in handle_handle_part
    last_in_handle = last in handle_tokens or last in handle_handle_part
    if first_in_handle and last_in_handle:
        signals.append(
            MatchSignal(
                signal="handle_full_name",
                detail=f"Handle '@{candidate.handle}' includes both first and last name.",
                weight=0.25,
            )
        )
    elif first_in_handle or last_in_handle:
        signals.append(
            MatchSignal(
                signal="handle_partial_name",
                detail=f"Handle '@{candidate.handle}' partially matches the searched name.",
                weight=0.12,
            )
        )

    # 3. Bio / location hint overlap
    location_hints = _extract_location_hints(req)
    bio_and_name_tokens = bio_tokens | display_tokens
    matched_loc = [h for h in location_hints if h in bio_and_name_tokens]
    if matched_loc:
        signals.append(
            MatchSignal(
                signal="location_hint_overlap",
                detail=f"Profile text mentions location hint(s): {', '.join(matched_loc[:4])}.",
                weight=0.20,
            )
        )
    else:
        uncertainty.append(
            f"No mention of '{req.location.label}' found in profile bio or display name."
        )

    # 4. Avatar presence (helps human confirm identity in Pick step)
    if candidate.avatar_url:
        signals.append(
            MatchSignal(
                signal="avatar_present",
                detail="Profile picture is available for visual confirmation.",
                weight=0.10,
            )
        )
    else:
        uncertainty.append("No profile picture available; visual confirmation is harder.")

    # 5. Platform-specific uncertainty notes (always explicit)
    if candidate.source == "bluesky":
        uncertainty.append(
            "Bluesky public search does not filter by location; verify this is the right person."
        )
    elif candidate.source == "mastodon":
        instance = candidate.raw_metadata.get("instance", "the queried server")
        uncertainty.append(
            f"Mastodon search only covers accounts known to {instance} and does not filter by location."
        )
        if candidate.raw_metadata.get("bot"):
            uncertainty.append("This Mastodon account is marked as a bot.")
    else:
        uncertainty.append("Platform search does not guarantee identity; verify manually.")

    total_score = round(min(1.0, sum(s.weight for s in signals)), 4)

    return candidate.model_copy(
        update={
            "match_signals": signals,
            "match_score": total_score,
            "uncertainty_notes": uncertainty,
            "human_confirmation_required": True,
        }
    )


def match_and_rank_candidates(
    req: SearchRequest,
    raw_candidates: list[CandidateProfile],
    *,
    store: Store | None = None,
) -> tuple[list[CandidateProfile], int]:
    """Deduplicate, score, sort, and optionally filter opt-outs.

    Returns (ranked_candidates, opt_out_filtered_count).
    """
    deduped: list[CandidateProfile] = []
    seen_keys: set[str] = set()

    for cand in raw_candidates:
        url_key = normalize_url(cand.profile_url) or ""
        actor_key = f"{cand.source}:{cand.source_actor_id}"
        if actor_key in seen_keys or (url_key and url_key in seen_keys):
            continue
        seen_keys.add(actor_key)
        if url_key:
            seen_keys.add(url_key)
        deduped.append(cand)

    scored = [score_candidate(req, cand) for cand in deduped]
    scored.sort(
        key=lambda c: (-c.match_score, c.source, c.display_name.lower(), c.handle.lower())
    )

    if store is None:
        return scored, 0

    kept: list[CandidateProfile] = []
    filtered_count = 0
    for cand in scored:
        if store.is_opted_out(
            handle=cand.handle,
            profile_url=cand.profile_url,
            full_name=cand.display_name,
        ):
            filtered_count += 1
            continue
        kept.append(cand)

    return kept, filtered_count
