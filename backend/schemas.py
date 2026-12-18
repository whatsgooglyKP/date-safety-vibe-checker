"""Strict Pydantic v2 data contracts for Date Safety Vibe Checker.

Every workflow stage communicates through these models so that data sources,
storage backends, and future pipeline stages can be swapped without rewrites.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SearchStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    BLOCKED_OPT_OUT = "blocked_opt_out"
    FAILED = "failed"


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place_id: str = Field(..., min_length=1, description="Geocoder place id (e.g. osm:R:123)")
    label: str = Field(..., min_length=1)
    lat: float | None = None
    lon: float | None = None


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    location: Location
    city: str | None = Field(default=None, max_length=120)
    approx_age: int | None = Field(default=None, ge=18, le=120)
    phone: str | None = Field(default=None, max_length=40)
    reason: str = Field(..., min_length=5, max_length=500, description="Required stated reason for the search")
    fcra_acknowledged: bool = Field(..., description="Must be true: user acknowledged the FCRA notice")


class SourcePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: str
    url: str | None = None
    cost: str
    auth: str | None = None
    status: str
    capabilities: list[str] = Field(default_factory=list)
    limits: str | None = None
    notes: str | None = None
    allowed: bool
    skip_reason: str | None = None


class SourceSelectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected: list[SourcePolicy] = Field(default_factory=list)
    skipped: list[SourcePolicy] = Field(default_factory=list)
    policy_version: str = "1.0"


class MatchSignal(BaseModel):
    """Explainable candidate relevance signal for human review in the Pick step.

    This is strictly for ordering candidate profiles so a human can confirm the
    right person. It is never a threat or prediction score.
    """

    model_config = ConfigDict(extra="forbid")

    signal: str
    detail: str
    weight: float = Field(..., ge=0.0, le=1.0)


class CandidateProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    source: str
    source_actor_id: str
    handle: str
    display_name: str
    profile_url: str
    avatar_url: str | None = None
    bio: str | None = None
    match_signals: list[MatchSignal] = Field(default_factory=list)
    match_score: float = Field(default=0.0, ge=0.0, le=1.0)
    uncertainty_notes: list[str] = Field(default_factory=list)
    human_confirmation_required: bool = True
    verified: bool = False
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowStepTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str
    status: Literal["ok", "warning", "skipped", "error"]
    started_at: datetime
    finished_at: datetime
    duration_ms: float = Field(..., ge=0.0)
    details: dict[str, Any] = Field(default_factory=dict)


class WorkflowRunTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    search_id: str
    status: SearchStatus
    started_at: datetime
    finished_at: datetime
    total_duration_ms: float = Field(..., ge=0.0)
    steps: list[WorkflowStepTrace] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SearchRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search_id: str
    created_at: datetime
    first_name: str
    last_name: str
    location_label: str
    location_place_id: str
    city: str | None = None
    reason: str
    fcra_acknowledged: bool
    status: SearchStatus
    sources_checked: list[str] = Field(default_factory=list)
    sources_skipped: list[dict[str, str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    trace_id: str


class CandidateSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search_id: str
    status: SearchStatus
    candidates: list[CandidateProfile] = Field(default_factory=list)
    sources_checked: list[str] = Field(default_factory=list)
    sources_skipped: list[dict[str, str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    trace_id: str
    notice: str = (
        "Candidate profiles come only from live public APIs. "
        "Human confirmation is required before any scan. Not a prediction score."
    )


class CandidatesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search_id: str | None = None


class OptOutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: str | None = Field(default=None, max_length=200)
    profile_url: str | None = Field(default=None, max_length=500)
    full_name: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def require_at_least_one_identifier(self) -> OptOutRequest:
        if not any(
            (v and v.strip())
            for v in (self.handle, self.profile_url, self.full_name)
        ):
            raise ValueError("Provide at least one of handle, profile_url, or full_name.")
        return self


class OptOutEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opt_out_id: str
    created_at: datetime
    handle: str | None = None
    profile_url: str | None = None
    full_name: str | None = None
    reason: str | None = None


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search_id: str
    confirmed_candidate_id: str


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scan_id: str


class IndicatorItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    summary: str
    evidence_url: str | None = None
    evidence_excerpt: str | None = None
    observed_at: datetime | None = None
    unverified: bool = False
    context_note: str | None = None


class ReportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: str | None = None
    scan_id: str | None = None
    framing: str = "Concerning indicators with evidence for human review. Not a prediction score."
    indicators: dict[str, list[IndicatorItem]] = Field(
        default_factory=lambda: {
            "tempo_bursts": [],
            "content": [],
            "audience": [],
            "leakage": [],
            "comparison": [],
            "public_records": [],
        }
    )
