"""Tests for AgenticSearchWorkflow state machine, audit traces, and storage."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.agents.workflow import AgenticSearchWorkflow
from backend.schemas import (
    CandidateProfile,
    Location,
    OptOutEntry,
    SearchRequest,
    SearchStatus,
)
from backend.sources.base import CircuitBreaker, SourceError, SourceResult
from backend.storage import InMemoryStore, SQLiteStore


class _FakeAdapter:
    def __init__(self, source_id: str, result: SourceResult) -> None:
        self.source_id = source_id
        self.display_name = source_id
        self.circuit_breaker = CircuitBreaker()
        self._result = result

    async def search(self, query: str, limit: int = 10) -> SourceResult:
        return self._result


def _sample_request(first: str = "Alex", last: str = "Rivera") -> SearchRequest:
    return SearchRequest(
        first_name=first,
        last_name=last,
        location=Location(place_id="osm:R:10", label="Eustis, Florida, United States"),
        city="Eustis",
        reason="Checking a date before meeting in person.",
        fcra_acknowledged=True,
    )


def test_workflow_executes_all_seven_steps_and_persists_trace(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "test.sqlite")
    bsky_cand = CandidateProfile(
        candidate_id="bluesky:did:plc:123",
        source="bluesky",
        source_actor_id="did:plc:123",
        handle="alexrivera.bsky.social",
        display_name="Alex Rivera",
        profile_url="https://bsky.app/profile/alexrivera.bsky.social",
        avatar_url="https://cdn.bsky.app/avatar/123.jpg",
        bio="Eustis, FL",
    )
    adapters = {
        "bluesky": _FakeAdapter(
            "bluesky",
            SourceResult(source="bluesky", candidates=[bsky_cand], duration_ms=42.0),
        ),
        "mastodon": _FakeAdapter(
            "mastodon",
            SourceResult(
                source="mastodon",
                candidates=[],
                error=SourceError(
                    source="mastodon",
                    code="http_503",
                    message="Temporarily unavailable",
                    retryable=True,
                    http_status=503,
                ),
                warnings=["Mastodon unavailable (http_503)"],
                duration_ms=15.0,
            ),
        ),
    }

    wf = AgenticSearchWorkflow(store=store, adapters=adapters)
    resp = asyncio.run(wf.run(_sample_request()))

    assert resp.status == SearchStatus.COMPLETED_WITH_WARNINGS
    assert len(resp.candidates) == 1
    assert resp.candidates[0].handle == "alexrivera.bsky.social"
    assert set(resp.sources_checked) == {"bluesky", "mastodon"}
    assert any(s["id"] == "x" for s in resp.sources_skipped)
    assert any("Mastodon unavailable" in w for w in resp.warnings)

    # Verify persistence in SQLiteStore
    stored_rec = store.get_search(resp.search_id)
    assert stored_rec is not None
    assert stored_rec.trace_id == resp.trace_id

    stored_cands = store.get_candidates(resp.search_id)
    assert stored_cands is not None and len(stored_cands) == 1

    trace = store.get_trace(resp.search_id)
    assert trace is not None
    assert [s.step for s in trace.steps] == [
        "VALIDATE_INPUT",
        "CHECK_OPTOUT",
        "SELECT_SOURCES",
        "QUERY_SOURCES",
        "MATCH_AND_EXPLAIN",
        "FILTER_OPTOUT",
        "PERSIST_AND_TRACE",
    ]

    # Verify TTL purge removes old searches while preserving opt-outs
    store.add_opt_out(
        OptOutEntry(
            opt_out_id="opt_keep",
            created_at=datetime.now(UTC) - timedelta(days=30),
            handle="keepme.bsky.social",
        )
    )
    purged = store.purge_expired(
        max_age_seconds=60,
        now=datetime.now(UTC) + timedelta(minutes=5),
    )
    assert purged == 1
    assert store.get_search(resp.search_id) is None
    assert store.is_opted_out(handle="keepme.bsky.social") is True
    store.close()


def test_workflow_short_circuits_when_target_name_is_opted_out() -> None:
    store = InMemoryStore()
    store.add_opt_out(
        OptOutEntry(
            opt_out_id="opt_target",
            created_at=datetime.now(UTC),
            full_name="Alex Rivera",
        )
    )
    adapters = {
        "bluesky": _FakeAdapter("bluesky", SourceResult(source="bluesky", candidates=[])),
    }
    wf = AgenticSearchWorkflow(store=store, adapters=adapters)
    resp = asyncio.run(wf.run(_sample_request("Alex", "Rivera")))

    assert resp.status == SearchStatus.BLOCKED_OPT_OUT
    assert resp.candidates == []
    assert resp.sources_checked == []
    trace = store.get_trace(resp.search_id)
    assert trace is not None
    skipped_steps = [s.step for s in trace.steps if s.status == "skipped"]
    assert skipped_steps == [
        "SELECT_SOURCES",
        "QUERY_SOURCES",
        "MATCH_AND_EXPLAIN",
        "FILTER_OPTOUT",
    ]
