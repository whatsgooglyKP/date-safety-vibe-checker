"""Date Safety Vibe Checker - FastAPI backend stub.

Status: scaffold only. Nothing works with real data yet.
Every data endpoint validates input and then returns HTTP 501 with an empty
structure. No profiles, posts, records or findings are invented.

Run: uvicorn main:app --reload --port 8000   (from the backend/ folder)
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(
    title="Date Safety Vibe Checker API",
    version="0.0.1",
    description="Scaffold only. Findings would be concerning indicators for human review, never a prediction score.",
)

# Local dev only. Tighten allowed origins before any deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8080", "http://127.0.0.1:8080"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Simple in-memory per-IP rate limit stub (misuse protection).
# Not suitable for production: state is per process and resets on restart.
# A real deployment would use a shared store and also limit per search target.
# ---------------------------------------------------------------------------
RATE_LIMIT_REQUESTS = 20
RATE_LIMIT_WINDOW_SECONDS = 60
_hits: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def check_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    with _lock:
        q = _hits[client_ip]
        while q and now - q[0] > RATE_LIMIT_WINDOW_SECONDS:
            q.popleft()
        if len(q) >= RATE_LIMIT_REQUESTS:
            raise HTTPException(status_code=429, detail="Too many requests. Please try again later.")
        q.append(now)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        ip = request.client.host if request.client else "unknown"
        try:
            check_rate_limit(ip)
        except HTTPException as exc:
            from fastapi.responses import JSONResponse

            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return await call_next(request)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class Location(BaseModel):
    place_id: str = Field(..., min_length=1, description="Geocoder place id (e.g. osm:R:123)")
    label: str = Field(..., min_length=1)
    lat: Optional[float] = None
    lon: Optional[float] = None


class SearchRequest(BaseModel):
    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)
    location: Location
    city: Optional[str] = None
    approx_age: Optional[int] = Field(None, ge=18, le=120)
    phone: Optional[str] = None
    reason: str = Field(..., min_length=5, description="Required stated reason for the search")
    fcra_acknowledged: bool = Field(..., description="Must be true: user acknowledged the FCRA notice")


class CandidateSelection(BaseModel):
    search_id: str
    candidate_id: str


class CandidatesRequest(BaseModel):
    search_id: Optional[str] = None


class ScanRequest(BaseModel):
    search_id: str
    confirmed_candidate_id: str


class ReportRequest(BaseModel):
    scan_id: str


def _require_fcra(req: SearchRequest) -> None:
    if not req.fcra_acknowledged:
        raise HTTPException(status_code=400, detail="The FCRA notice must be acknowledged.")


NOT_IMPLEMENTED = "Scaffold only: not implemented, no real data."


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "scaffold": True}


@app.post("/api/search", status_code=501)
def search(req: SearchRequest) -> dict:
    """Step 1: validate a search and record the stated reason. Stub."""
    _require_fcra(req)
    # TODO: log the stated reason (without storing more personal data than needed).
    # TODO: check opt-out exclusions before returning anything.
    return {"detail": NOT_IMPLEMENTED, "search_id": None}


@app.post("/api/candidates", status_code=501)
def candidates(req: Optional[CandidatesRequest] = None) -> dict:
    """Step 2: list candidate profiles with main profile pictures. Stub.

    Candidates would come only from real source responses (e.g. Bluesky account
    search) via agents.matcher. Never fabricated.
    """
    return {"detail": NOT_IMPLEMENTED, "search_id": req.search_id if req else None, "candidates": []}


@app.post("/api/scan", status_code=501)
def scan(req: ScanRequest) -> dict:
    """Step 3: fixed pipeline that gathers public info and posts for the confirmed person. Stub."""
    return {"detail": NOT_IMPLEMENTED, "scan_id": None, "background_summary": None, "posts": [], "sources_checked": []}


@app.post("/api/report", status_code=501)
def report(req: ReportRequest) -> dict:
    """Step 4: fixed pipeline that builds indicator sections with evidence. Stub. Never a score."""
    return {
        "detail": NOT_IMPLEMENTED,
        "framing": "Concerning indicators with evidence for human review. Not a prediction score.",
        "indicators": {
            "tempo_bursts": [],
            "content": [],
            "audience": [],
            "leakage": [],
            "comparison": [],
            "public_records": [],
        },
    }
