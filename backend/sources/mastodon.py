"""Mastodon public account search adapter (free, per-server public endpoint).

Note on Mastodon endpoints (verified live):
- /api/v1/accounts/search requires an OAuth access token (returns HTTP 401 without auth).
- /api/v2/search?type=accounts&q=... is publicly readable on major servers such as
  mastodon.social, mastodon.online, and hachyderm.io, returning accounts known to
  that specific server.
If a server rejects unauthenticated requests or fails, this adapter returns a
structured SourceError and warning without crashing or inventing data.
"""

from __future__ import annotations

import html
import re
import time
from urllib.parse import urlparse

import httpx

from ..schemas import CandidateProfile
from .base import CircuitBreaker, SourceError, SourceResult, fetch_json_with_retry

DEFAULT_MASTODON_INSTANCE = "https://mastodon.social"
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    text = _HTML_TAG_RE.sub(" ", raw)
    text = html.unescape(text)
    cleaned = " ".join(text.split()).strip()
    return cleaned or None


class MastodonAdapter:
    """Adapter for Mastodon public /api/v2/search?type=accounts."""

    source_id = "mastodon"
    display_name = "Mastodon API"

    def __init__(
        self,
        *,
        instance_url: str = DEFAULT_MASTODON_INSTANCE,
        circuit_breaker: CircuitBreaker | None = None,
        timeout_seconds: float = 8.0,
        max_retries: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.instance_url = instance_url.rstrip("/")
        self.instance_host = urlparse(self.instance_url).netloc or "mastodon.social"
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
                    message="Mastodon circuit breaker is open due to recent failures.",
                    retryable=False,
                ),
                warnings=["Mastodon was skipped temporarily because its circuit breaker is open."],
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )

        url = f"{self.instance_url}/api/v2/search"
        data, err = await fetch_json_with_retry(
            url,
            source_id=self.source_id,
            params={"q": query, "type": "accounts", "limit": max(1, min(limit, 20))},
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
            client=self._client,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)

        if err is not None or data is None:
            err_obj = err or SourceError(
                source=self.source_id,
                code="empty_response",
                message="Mastodon returned no payload.",
            )
            self.circuit_breaker.record_failure(err_obj.message)
            return SourceResult(
                source=self.source_id,
                candidates=[],
                error=err_obj,
                warnings=[
                    f"Mastodon ({self.instance_host}) search unavailable ({err_obj.code}): {err_obj.message}"
                ],
                duration_ms=elapsed_ms,
            )

        self.circuit_breaker.record_success()
        accounts = data.get("accounts")
        if not isinstance(accounts, list):
            return SourceResult(
                source=self.source_id,
                candidates=[],
                warnings=[f"Mastodon ({self.instance_host}) response did not contain an accounts list."],
                duration_ms=elapsed_ms,
            )

        candidates: list[CandidateProfile] = []
        for acc in accounts:
            if not isinstance(acc, dict):
                continue
            actor_id = str(acc.get("id") or "").strip()
            acct = str(acc.get("acct") or acc.get("username") or "").strip()
            profile_url = str(acc.get("url") or "").strip()
            if not actor_id or not acct or not profile_url:
                continue
            full_handle = acct if "@" in acct else f"{acct}@{self.instance_host}"
            display_name = str(acc.get("display_name") or "").strip() or full_handle
            avatar = acc.get("avatar_static") or acc.get("avatar")
            bio = _strip_html(acc.get("note"))
            candidates.append(
                CandidateProfile(
                    candidate_id=f"mastodon:{self.instance_host}:{actor_id}",
                    source=self.source_id,
                    source_actor_id=actor_id,
                    handle=full_handle,
                    display_name=display_name,
                    profile_url=profile_url,
                    avatar_url=str(avatar).strip() if isinstance(avatar, str) and avatar.strip() else None,
                    bio=bio,
                    verified=False,
                    raw_metadata={
                        "instance": self.instance_host,
                        "bot": bool(acc.get("bot", False)),
                        "followers_count": acc.get("followers_count"),
                        "statuses_count": acc.get("statuses_count"),
                    },
                )
            )

        return SourceResult(
            source=self.source_id,
            candidates=candidates,
            warnings=[],
            duration_ms=elapsed_ms,
        )
