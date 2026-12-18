"""Bluesky public API adapter (free, no authentication required)."""

from __future__ import annotations

import time

import httpx

from ..schemas import CandidateProfile
from .base import CircuitBreaker, SourceError, SourceResult, fetch_json_with_retry

BLUESKY_SEARCH_URL = "https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors"


class BlueskyAdapter:
    """Adapter for Bluesky's public app.bsky.actor.searchActors endpoint."""

    source_id = "bluesky"
    display_name = "Bluesky public API"

    def __init__(
        self,
        *,
        circuit_breaker: CircuitBreaker | None = None,
        timeout_seconds: float = 8.0,
        max_retries: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._client = client

    async def search(self, query: str, limit: int = 10) -> SourceResult:
        started = time.perf_counter()
        if not self.circuit_breaker.allow_request():
            return SourceResult(
                source=self.source_id,
                candidates=[],
                error=SourceError(
                    source=self.source_id,
                    code="circuit_open",
                    message="Bluesky circuit breaker is open due to recent failures.",
                    retryable=False,
                ),
                warnings=["Bluesky was skipped temporarily because its circuit breaker is open."],
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )

        data, err = await fetch_json_with_retry(
            BLUESKY_SEARCH_URL,
            source_id=self.source_id,
            params={"q": query, "limit": max(1, min(limit, 25))},
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
            client=self._client,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)

        if err is not None or data is None:
            err_obj = err or SourceError(
                source=self.source_id,
                code="empty_response",
                message="Bluesky returned no payload.",
            )
            self.circuit_breaker.record_failure(err_obj.message)
            return SourceResult(
                source=self.source_id,
                candidates=[],
                error=err_obj,
                warnings=[f"Bluesky search failed ({err_obj.code}): {err_obj.message}"],
                duration_ms=elapsed_ms,
            )

        self.circuit_breaker.record_success()
        actors = data.get("actors")
        if not isinstance(actors, list):
            return SourceResult(
                source=self.source_id,
                candidates=[],
                warnings=["Bluesky response did not contain an actors list."],
                duration_ms=elapsed_ms,
            )

        candidates: list[CandidateProfile] = []
        for actor in actors:
            if not isinstance(actor, dict):
                continue
            did = str(actor.get("did") or "").strip()
            handle = str(actor.get("handle") or "").strip()
            if not did or not handle:
                continue
            display_name = str(actor.get("displayName") or "").strip() or handle
            avatar = actor.get("avatar")
            bio = actor.get("description")
            candidates.append(
                CandidateProfile(
                    candidate_id=f"bluesky:{did}",
                    source=self.source_id,
                    source_actor_id=did,
                    handle=handle,
                    display_name=display_name,
                    profile_url=f"https://bsky.app/profile/{handle}",
                    avatar_url=str(avatar).strip() if isinstance(avatar, str) and avatar.strip() else None,
                    bio=str(bio).strip() if isinstance(bio, str) and bio.strip() else None,
                    verified=False,
                    raw_metadata={
                        "did": did,
                        "created_at": actor.get("createdAt"),
                    },
                )
            )

        return SourceResult(
            source=self.source_id,
            candidates=candidates,
            warnings=[],
            duration_ms=elapsed_ms,
        )
