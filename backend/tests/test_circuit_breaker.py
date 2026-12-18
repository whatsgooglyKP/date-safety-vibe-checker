"""Tests for per-source CircuitBreaker state transitions."""

from __future__ import annotations

from backend.sources.base import CircuitBreaker, CircuitState


def test_circuit_breaker_transitions_closed_open_half_open_closed() -> None:
    now = [100.0]
    cb = CircuitBreaker(
        failure_threshold=2,
        recovery_timeout_seconds=30.0,
        clock=lambda: now[0],
    )

    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure("timeout 1")
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure("timeout 2")
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    # Still within cooldown
    now[0] += 15.0
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    # Past cooldown -> half-open
    now[0] += 20.0
    assert cb.state == CircuitState.HALF_OPEN
    assert cb.allow_request() is True

    # Probe succeeds -> closed
    cb.record_success()
    assert cb.state == CircuitState.CLOSED
    assert cb.snapshot()["failure_count"] == 0


def test_circuit_breaker_half_open_failure_reopens() -> None:
    now = [0.0]
    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout_seconds=10.0,
        clock=lambda: now[0],
    )

    cb.record_failure("http 503")
    assert cb.state == CircuitState.OPEN

    now[0] += 10.0
    assert cb.state == CircuitState.HALF_OPEN

    cb.record_failure("still 503")
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False
