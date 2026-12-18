"""Date Safety Vibe Checker - FastAPI backend.

Provides the hybrid agentic candidate-search workflow (Steps 1-2: Search -> Pick)
backed by free public APIs only, with policy enforcement, circuit breakers,
opt-out exclusions, FCRA acknowledgement checks, per-IP rate limiting, and full
step-by-step audit traces.

Steps 3-4 (/api/scan and /api/report) remain honest 501 stubs until implemented.

Run from repo root: uvicorn backend.main:app --reload --port 8000
Run from backend/:  uvicorn main:app --reload --port 8000
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# Support running as both 'backend.main' (from repo root) and 'main' (from backend/).
if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[1])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    from backend.agents.source_selector import PolicySourceSelector
    from backend.agents.workflow import AgenticSearchWorkflow
    from backend.schemas import (
        CandidateProfile,
        CandidateSearchResponse,
        CandidatesRequest,
        OptOutEntry,
        OptOutRequest,
        ReportRequest,
        ReportResponse,
        ScanRequest,
        SearchRequest,
        WorkflowRunTrace,
    )
    from backend.sources.base import SourceAdapter
    from backend.sources.bluesky import BlueskyAdapter
    from backend.sources.mastodon import MastodonAdapter
    from backend.storage import SQLiteStore, Store
else:
    from .agents.source_selector import PolicySourceSelector
    from .agents.workflow import AgenticSearchWorkflow
    from .schemas import (
        CandidateProfile,
        CandidateSearchResponse,
        CandidatesRequest,
        OptOutEntry,
        OptOutRequest,
        ReportRequest,
        ReportResponse,
        ScanRequest,
        SearchRequest,
        WorkflowRunTrace,
    )
    from .sources.base import SourceAdapter
    from .sources.bluesky import BlueskyAdapter
    from .sources.mastodon import MastodonAdapter
    from .storage import SQLiteStore, Store

DEFAULT_RATE_LIMIT_REQUESTS = 20
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60
NOT_IMPLEMENTED = "Not implemented yet: no real scan/report data."


class InMemoryRateLimiter:
    """Simple per-IP sliding-window rate limiter (misuse protection)."""

    def __init__(
        self,
        *,
        max_requests: int = DEFAULT_RATE_LIMIT_REQUESTS,
        window_seconds: int = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, client_ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[client_ip]
            while q and now - q[0] > self.window_seconds:
                q.popleft()
            if len(q) >= self.max_requests:
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Please try again later.",
                )
            q.append(now)


def _default_db_path() -> Path:
    env_path = os.environ.get("DSVC_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parents[1] / "data" / "dsvc.sqlite"


def _default_adapters() -> dict[str, SourceAdapter]:
    mastodon_instance = os.environ.get("DSVC_MASTODON_INSTANCE", "https://mastodon.social")
    return {
        "bluesky": BlueskyAdapter(),
        "mastodon": MastodonAdapter(instance_url=mastodon_instance),
    }


def _require_fcra(req: SearchRequest) -> None:
    if not req.fcra_acknowledged:
        raise HTTPException(
            status_code=400,
            detail="The FCRA notice must be acknowledged.",
        )


def create_app(
    *,
    store: Store | None = None,
    adapters: dict[str, SourceAdapter] | None = None,
    source_selector: PolicySourceSelector | None = None,
    rate_limit_requests: int = DEFAULT_RATE_LIMIT_REQUESTS,
    rate_limit_window_seconds: int = DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
) -> FastAPI:
    active_store: Store = store if store is not None else SQLiteStore(_default_db_path())
    active_adapters: dict[str, SourceAdapter] = (
        adapters if adapters is not None else _default_adapters()
    )
    active_selector = source_selector or PolicySourceSelector()
    workflow = AgenticSearchWorkflow(
        store=active_store,
        adapters=active_adapters,
        source_selector=active_selector,
    )
    limiter = InMemoryRateLimiter(
        max_requests=rate_limit_requests,
        window_seconds=rate_limit_window_seconds,
    )

    application = FastAPI(
        title="Date Safety Vibe Checker API",
        version="0.2.0",
        description=(
            "Free, no-sign-in hybrid agentic candidate search and future threat-indicator "
            "pipeline. Findings are concerning indicators with evidence for human review, "
            "never a prediction score."
        ),
    )

    application.state.store = active_store
    application.state.adapters = active_adapters
    application.state.workflow = workflow
    application.state.rate_limiter = limiter

    # Local dev origins. Tighten allowed origins before any public deployment.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:8080", "http://127.0.0.1:8080"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def rate_limit_middleware(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            ip = request.client.host if request.client else "unknown"
            try:
                limiter.check(ip)
            except HTTPException as exc:
                return JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail},
                )
        return await call_next(request)

    @application.get("/api/health")
    def health() -> dict:
        return {
            "status": "ok",
            "scaffold": False,
            "sources": {
                sid: adapter.circuit_breaker.snapshot()
                for sid, adapter in active_adapters.items()
            },
        }

    @application.post("/api/search", response_model=CandidateSearchResponse)
    async def search(req: SearchRequest) -> CandidateSearchResponse:
        """Step 1-2: Run the bounded agentic candidate-search workflow."""
        _require_fcra(req)
        return await workflow.run(req)

    @application.post("/api/candidates")
    def candidates(req: CandidatesRequest | None = None) -> dict:
        """Step 2: Fetch stored candidate profiles for a previous search_id."""
        if req is None or not req.search_id:
            raise HTTPException(status_code=400, detail="search_id is required.")
        stored: list[CandidateProfile] | None = active_store.get_candidates(req.search_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="Search not found.")
        record = active_store.get_search(req.search_id)
        return {
            "search_id": req.search_id,
            "status": record.status.value if record else "completed",
            "candidates": [c.model_dump(mode="json") for c in stored],
            "warnings": record.warnings if record else [],
        }

    @application.get("/api/traces/{search_id}", response_model=WorkflowRunTrace)
    def get_trace(search_id: str) -> WorkflowRunTrace:
        """Return the full step-by-step WorkflowRunTrace for a search_id."""
        trace = active_store.get_trace(search_id)
        if trace is None:
            raise HTTPException(status_code=404, detail="Trace not found.")
        return trace

    @application.post("/api/opt-out", response_model=OptOutEntry, status_code=201)
    def opt_out(req: OptOutRequest) -> OptOutEntry:
        """Register an opt-out exclusion by handle, profile URL, or full name."""
        entry = OptOutEntry(
            opt_out_id=f"opt_{uuid.uuid4().hex[:12]}",
            created_at=datetime.now(UTC),
            handle=req.handle.strip() if req.handle else None,
            profile_url=req.profile_url.strip() if req.profile_url else None,
            full_name=req.full_name.strip() if req.full_name else None,
            reason=req.reason.strip() if req.reason else None,
        )
        return active_store.add_opt_out(entry)

    @application.post("/api/scan", status_code=501)
    def scan(req: ScanRequest) -> dict:
        """Step 3: fixed pipeline that gathers public info and posts for the confirmed person. Stub."""
        return {
            "detail": NOT_IMPLEMENTED,
            "search_id": req.search_id,
            "confirmed_candidate_id": req.confirmed_candidate_id,
            "scan_id": None,
            "background_summary": None,
            "posts": [],
            "sources_checked": [],
        }

    @application.post("/api/report", status_code=501)
    def report(req: ReportRequest) -> dict:
        """Step 4: fixed pipeline that builds indicator sections with evidence. Stub. Never a score."""
        resp = ReportResponse(detail=NOT_IMPLEMENTED, scan_id=req.scan_id)
        return resp.model_dump(mode="json")

    return application


app = create_app()
