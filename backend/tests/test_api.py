"""Tests for FastAPI endpoints, FCRA guardrails, rate limiting, and traces."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.schemas import CandidateProfile
from backend.sources.base import CircuitBreaker, SourceResult
from backend.storage import InMemoryStore


class _MockAdapter:
    def __init__(self, source_id: str, candidates: list[CandidateProfile]) -> None:
        self.source_id = source_id
        self.display_name = source_id
        self.circuit_breaker = CircuitBreaker()
        self._candidates = candidates

    async def search(self, query: str, limit: int = 10) -> SourceResult:
        return SourceResult(source=self.source_id, candidates=self._candidates, duration_ms=5.0)


def _valid_search_payload(*, fcra: bool = True) -> dict:
    return {
        "first_name": "Sam",
        "last_name": "Taylor",
        "location": {
            "place_id": "osm:R:55",
            "label": "Tampa, Florida, United States",
            "lat": 27.9506,
            "lon": -82.4572,
        },
        "city": "Tampa",
        "reason": "Checking public profile before a first date.",
        "fcra_acknowledged": fcra,
    }


def _make_test_client(rate_limit: int = 20) -> TestClient:
    cand = CandidateProfile(
        candidate_id="bluesky:did:plc:sam1",
        source="bluesky",
        source_actor_id="did:plc:sam1",
        handle="samtaylor.bsky.social",
        display_name="Sam Taylor",
        profile_url="https://bsky.app/profile/samtaylor.bsky.social",
        avatar_url="https://cdn.bsky.app/avatar/sam.jpg",
        bio="Tampa, Florida",
    )
    app = create_app(
        store=InMemoryStore(),
        adapters={
            "bluesky": _MockAdapter("bluesky", [cand]),
            "mastodon": _MockAdapter("mastodon", []),
        },
        rate_limit_requests=rate_limit,
    )
    return TestClient(app)


def test_health_reports_circuit_breakers() -> None:
    client = _make_test_client()
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["scaffold"] is False
    assert body["sources"]["bluesky"]["state"] == "closed"
    assert body["sources"]["mastodon"]["state"] == "closed"


def test_search_rejects_missing_fcra_with_400() -> None:
    client = _make_test_client()
    resp = client.post("/api/search", json=_valid_search_payload(fcra=False))
    assert resp.status_code == 400
    assert "FCRA" in resp.json()["detail"]


def test_search_candidates_trace_and_opt_out_flow() -> None:
    client = _make_test_client()

    # 1. Valid search returns candidate + trace_id
    resp = client.post("/api/search", json=_valid_search_payload())
    assert resp.status_code == 200
    data = resp.json()
    search_id = data["search_id"]
    assert len(data["candidates"]) == 1
    assert data["candidates"][0]["handle"] == "samtaylor.bsky.social"
    assert "bluesky" in data["sources_checked"]

    # 2. Fetch stored candidates
    cand_resp = client.post("/api/candidates", json={"search_id": search_id})
    assert cand_resp.status_code == 200
    assert len(cand_resp.json()["candidates"]) == 1

    # 3. Fetch workflow trace
    trace_resp = client.get(f"/api/traces/{search_id}")
    assert trace_resp.status_code == 200
    trace = trace_resp.json()
    assert trace["search_id"] == search_id
    assert len(trace["steps"]) == 7

    # 4. Register opt-out for that handle, re-run search -> candidate excluded
    opt_resp = client.post(
        "/api/opt-out",
        json={"handle": "samtaylor.bsky.social", "reason": "Self opt-out request"},
    )
    assert opt_resp.status_code == 201
    assert opt_resp.json()["handle"] == "samtaylor.bsky.social"

    resp2 = client.post("/api/search", json=_valid_search_payload())
    assert resp2.status_code == 200
    assert resp2.json()["candidates"] == []


def test_rate_limit_returns_429() -> None:
    client = _make_test_client(rate_limit=3)
    for _ in range(3):
        assert client.get("/api/health").status_code == 200
    blocked = client.get("/api/health")
    assert blocked.status_code == 429


def test_scan_and_report_remain_501_stubs() -> None:
    client = _make_test_client()
    scan_resp = client.post(
        "/api/scan",
        json={"search_id": "srch_1", "confirmed_candidate_id": "bluesky:did:1"},
    )
    assert scan_resp.status_code == 501

    report_resp = client.post("/api/report", json={"scan_id": "scan_1"})
    assert report_resp.status_code == 501
    assert "Not a prediction score" in report_resp.json()["framing"]
