"""Base source adapter protocol, circuit breaker, and bounded HTTP helper."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from enum import Enum
from threading import RLock
from typing import Any, Protocol, runtime_checkable

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..schemas import CandidateProfile

DEFAULT_USER_AGENT = "DateSafetyVibeChecker/0.1 (+https://github.com/whatsgooglyKP/date-safety-vibe-checker)"


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Per-source circuit breaker: closed -> open -> half_open -> closed."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self._clock = clock
        self._lock = RLock()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._opened_at: float | None = None
        self._last_error: str | None = None

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if (
                self._state == CircuitState.OPEN
                and self._opened_at is not None
                and (self._clock() - self._opened_at) >= self.recovery_timeout_seconds
            ):
                self._state = CircuitState.HALF_OPEN
            return self._state

    def allow_request(self) -> bool:
        return self.state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)

    def record_success(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._opened_at = None
            self._last_error = None

    def record_failure(self, error: str) -> None:
        with self._lock:
            self._last_error = error
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
                self._failure_count = self.failure_threshold
                return
            self._failure_count += 1
            if self._failure_count >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            current = self.state
            return {
                "state": current.value,
                "failure_count": self._failure_count,
                "failure_threshold": self.failure_threshold,
                "recovery_timeout_seconds": self.recovery_timeout_seconds,
                "last_error": self._last_error,
            }


class SourceError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    code: str
    message: str
    retryable: bool = False
    http_status: int | None = None


class SourceResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    candidates: list[CandidateProfile] = Field(default_factory=list)
    error: SourceError | None = None
    warnings: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0


@runtime_checkable
class SourceAdapter(Protocol):
    source_id: str
    display_name: str
    circuit_breaker: CircuitBreaker

    async def search(self, query: str, limit: int = 10) -> SourceResult:
        """Search public accounts for a query string and return real candidates only."""
        ...


async def fetch_json_with_retry(
    url: str,
    *,
    source_id: str,
    params: dict[str, Any] | None = None,
    timeout_seconds: float = 8.0,
    max_retries: int = 2,
    backoff_seconds: float = 0.25,
    client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any] | None, SourceError | None]:
    """Bounded async HTTP GET returning (json_payload, SourceError)."""
    headers = {
        "Accept": "application/json",
        "User-Agent": DEFAULT_USER_AGENT,
    }
    own_client = client is None
    active_client = client or httpx.AsyncClient(timeout=timeout_seconds, headers=headers)
    last_error: SourceError | None = None

    try:
        for attempt in range(max_retries + 1):
            try:
                resp = await active_client.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=timeout_seconds,
                )
            except httpx.TimeoutException as exc:
                last_error = SourceError(
                    source=source_id,
                    code="timeout",
                    message=f"Request timed out after {timeout_seconds}s: {exc}",
                    retryable=True,
                )
            except httpx.HTTPError as exc:
                last_error = SourceError(
                    source=source_id,
                    code="network_error",
                    message=f"HTTP client error: {exc}",
                    retryable=True,
                )
            else:
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                    except ValueError as exc:
                        return None, SourceError(
                            source=source_id,
                            code="invalid_json",
                            message=f"Response was not valid JSON: {exc}",
                            retryable=False,
                            http_status=resp.status_code,
                        )
                    if not isinstance(data, dict):
                        return None, SourceError(
                            source=source_id,
                            code="unexpected_shape",
                            message="Expected JSON object from source API.",
                            retryable=False,
                            http_status=resp.status_code,
                        )
                    return data, None

                retryable = resp.status_code in (429, 500, 502, 503, 504)
                code = (
                    "auth_required"
                    if resp.status_code in (401, 403)
                    else "rate_limited"
                    if resp.status_code == 429
                    else f"http_{resp.status_code}"
                )
                last_error = SourceError(
                    source=source_id,
                    code=code,
                    message=f"Source returned HTTP {resp.status_code}.",
                    retryable=retryable,
                    http_status=resp.status_code,
                )
                if not retryable:
                    return None, last_error

            if attempt < max_retries and last_error and last_error.retryable:
                await asyncio.sleep(backoff_seconds * (2**attempt))

        return None, last_error
    finally:
        if own_client:
            await active_client.aclose()
