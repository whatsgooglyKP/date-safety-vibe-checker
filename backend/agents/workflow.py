"""Bounded state-machine orchestrator for candidate search.

Executes the exact 7-step workflow:
  1. VALIDATE_INPUT
  2. CHECK_OPTOUT
  3. SELECT_SOURCES
  4. QUERY_SOURCES
  5. MATCH_AND_EXPLAIN
  6. FILTER_OPTOUT
  7. PERSIST_AND_TRACE

Every step records timing, status, and structured details into WorkflowRunTrace.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from ..schemas import (
    CandidateProfile,
    CandidateSearchResponse,
    SearchRecord,
    SearchRequest,
    SearchStatus,
    WorkflowRunTrace,
    WorkflowStepTrace,
)
from ..sources.base import SourceAdapter, SourceResult
from ..storage import Store
from .matcher import match_and_rank_candidates
from .source_selector import PolicySourceSelector


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AgenticSearchWorkflow:
    """Production-grade hybrid agentic orchestrator for Steps 1-2 (Search -> Pick)."""

    def __init__(
        self,
        *,
        store: Store,
        adapters: dict[str, SourceAdapter],
        source_selector: PolicySourceSelector | None = None,
        per_source_limit: int = 10,
        source_timeout_seconds: float = 12.0,
    ) -> None:
        self.store = store
        self.adapters = adapters
        self.source_selector = source_selector or PolicySourceSelector()
        self.per_source_limit = per_source_limit
        self.source_timeout_seconds = source_timeout_seconds

    async def run(self, req: SearchRequest) -> CandidateSearchResponse:
        run_started_at = _utc_now()
        run_t0 = time.perf_counter()
        search_id = f"srch_{uuid.uuid4().hex[:12]}"
        trace_id = f"trc_{uuid.uuid4().hex[:12]}"
        steps: list[WorkflowStepTrace] = []
        warnings: list[str] = []

        def record_step(
            step_name: str,
            status: Literal["ok", "warning", "skipped", "error"],
            started_at: datetime,
            t0: float,
            details: dict[str, Any],
        ) -> None:
            steps.append(
                WorkflowStepTrace(
                    step=step_name,
                    status=status,
                    started_at=started_at,
                    finished_at=_utc_now(),
                    duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                    details=details,
                )
            )

        # ------------------------------------------------------------------
        # Step 1: VALIDATE_INPUT
        # ------------------------------------------------------------------
        s1_at, s1_t0 = _utc_now(), time.perf_counter()
        full_name = f"{req.first_name.strip()} {req.last_name.strip()}"
        if not req.fcra_acknowledged:
            record_step(
                "VALIDATE_INPUT",
                "error",
                s1_at,
                s1_t0,
                {"error": "FCRA notice not acknowledged."},
            )
            raise ValueError("The FCRA notice must be acknowledged.")
        record_step(
            "VALIDATE_INPUT",
            "ok",
            s1_at,
            s1_t0,
            {
                "query_name": full_name,
                "location_place_id": req.location.place_id,
                "has_city": bool(req.city),
                "fcra_acknowledged": True,
            },
        )

        # ------------------------------------------------------------------
        # Step 2: CHECK_OPTOUT (search-target level)
        # ------------------------------------------------------------------
        s2_at, s2_t0 = _utc_now(), time.perf_counter()
        target_opted_out = self.store.is_opted_out(full_name=full_name)
        if target_opted_out:
            warnings.append("This person has opted out of searches; no sources were queried.")
            record_step(
                "CHECK_OPTOUT",
                "warning",
                s2_at,
                s2_t0,
                {"opted_out": True},
            )
            for skipped_step in (
                "SELECT_SOURCES",
                "QUERY_SOURCES",
                "MATCH_AND_EXPLAIN",
                "FILTER_OPTOUT",
            ):
                sk_at, sk_t0 = _utc_now(), time.perf_counter()
                record_step(
                    skipped_step,
                    "skipped",
                    sk_at,
                    sk_t0,
                    {"reason": "Target opted out."},
                )
            return self._persist_and_return(
                search_id=search_id,
                trace_id=trace_id,
                req=req,
                status=SearchStatus.BLOCKED_OPT_OUT,
                candidates=[],
                sources_checked=[],
                sources_skipped=[],
                warnings=warnings,
                steps=steps,
                run_started_at=run_started_at,
                run_t0=run_t0,
            )
        record_step("CHECK_OPTOUT", "ok", s2_at, s2_t0, {"opted_out": False})

        # ------------------------------------------------------------------
        # Step 3: SELECT_SOURCES (policy-enforced)
        # ------------------------------------------------------------------
        s3_at, s3_t0 = _utc_now(), time.perf_counter()
        selection = self.source_selector.select(available_adapter_ids=self.adapters.keys())
        selected_ids = [s.id for s in selection.selected]
        sources_skipped = [
            {"id": s.id, "name": s.name, "reason": s.skip_reason or "Skipped by policy"}
            for s in selection.skipped
        ]
        record_step(
            "SELECT_SOURCES",
            "ok" if selected_ids else "warning",
            s3_at,
            s3_t0,
            {
                "selected": selected_ids,
                "skipped_count": len(sources_skipped),
            },
        )
        if not selected_ids:
            warnings.append("No eligible free public sources were available to query.")

        # ------------------------------------------------------------------
        # Step 4: QUERY_SOURCES (bounded concurrent adapter calls)
        # ------------------------------------------------------------------
        s4_at, s4_t0 = _utc_now(), time.perf_counter()
        raw_candidates: list[CandidateProfile] = []
        sources_checked: list[str] = []
        source_summaries: dict[str, Any] = {}
        had_source_error = False

        async def _run_adapter(source_id: str) -> SourceResult:
            adapter = self.adapters[source_id]
            try:
                return await asyncio.wait_for(
                    adapter.search(full_name, limit=self.per_source_limit),
                    timeout=self.source_timeout_seconds,
                )
            except TimeoutError:
                adapter.circuit_breaker.record_failure("Workflow-level source timeout")
                return SourceResult(
                    source=source_id,
                    candidates=[],
                    warnings=[f"{source_id} timed out after {self.source_timeout_seconds}s."],
                )
            except Exception as exc:  # noqa: BLE001 - defensive guard for third-party adapters
                adapter.circuit_breaker.record_failure(str(exc))
                return SourceResult(
                    source=source_id,
                    candidates=[],
                    warnings=[f"{source_id} raised an unexpected error: {exc}"],
                )

        if selected_ids:
            results = await asyncio.gather(*(_run_adapter(sid) for sid in selected_ids))
            for res in results:
                sources_checked.append(res.source)
                raw_candidates.extend(res.candidates)
                if res.warnings:
                    warnings.extend(res.warnings)
                if res.error is not None:
                    had_source_error = True
                source_summaries[res.source] = {
                    "count": len(res.candidates),
                    "duration_ms": res.duration_ms,
                    "error": res.error.code if res.error else None,
                }

        record_step(
            "QUERY_SOURCES",
            "warning" if had_source_error else "ok",
            s4_at,
            s4_t0,
            {
                "sources": source_summaries,
                "raw_candidate_count": len(raw_candidates),
            },
        )

        # ------------------------------------------------------------------
        # Step 5: MATCH_AND_EXPLAIN
        # ------------------------------------------------------------------
        s5_at, s5_t0 = _utc_now(), time.perf_counter()
        ranked_candidates, _ = match_and_rank_candidates(req, raw_candidates, store=None)
        record_step(
            "MATCH_AND_EXPLAIN",
            "ok",
            s5_at,
            s5_t0,
            {
                "deduped_and_scored_count": len(ranked_candidates),
            },
        )

        # ------------------------------------------------------------------
        # Step 6: FILTER_OPTOUT (candidate-level opt-out check)
        # ------------------------------------------------------------------
        s6_at, s6_t0 = _utc_now(), time.perf_counter()
        final_candidates: list[CandidateProfile] = []
        filtered_count = 0
        for cand in ranked_candidates:
            if self.store.is_opted_out(
                handle=cand.handle,
                profile_url=cand.profile_url,
                full_name=cand.display_name,
            ):
                filtered_count += 1
                continue
            final_candidates.append(cand)
        if filtered_count > 0:
            warnings.append(
                f"{filtered_count} candidate(s) were excluded due to opt-out records."
            )
        record_step(
            "FILTER_OPTOUT",
            "ok",
            s6_at,
            s6_t0,
            {
                "filtered_count": filtered_count,
                "remaining_count": len(final_candidates),
            },
        )

        final_status = (
            SearchStatus.COMPLETED_WITH_WARNINGS
            if warnings
            else SearchStatus.COMPLETED
        )

        return self._persist_and_return(
            search_id=search_id,
            trace_id=trace_id,
            req=req,
            status=final_status,
            candidates=final_candidates,
            sources_checked=sources_checked,
            sources_skipped=sources_skipped,
            warnings=warnings,
            steps=steps,
            run_started_at=run_started_at,
            run_t0=run_t0,
        )

    def _persist_and_return(
        self,
        *,
        search_id: str,
        trace_id: str,
        req: SearchRequest,
        status: SearchStatus,
        candidates: list[CandidateProfile],
        sources_checked: list[str],
        sources_skipped: list[dict[str, str]],
        warnings: list[str],
        steps: list[WorkflowStepTrace],
        run_started_at: datetime,
        run_t0: float,
    ) -> CandidateSearchResponse:
        # ------------------------------------------------------------------
        # Step 7: PERSIST_AND_TRACE
        # ------------------------------------------------------------------
        s7_at, s7_t0 = _utc_now(), time.perf_counter()
        record = SearchRecord(
            search_id=search_id,
            created_at=run_started_at,
            first_name=req.first_name.strip(),
            last_name=req.last_name.strip(),
            location_label=req.location.label,
            location_place_id=req.location.place_id,
            city=req.city.strip() if req.city else None,
            reason=req.reason.strip(),
            fcra_acknowledged=req.fcra_acknowledged,
            status=status,
            sources_checked=sources_checked,
            sources_skipped=sources_skipped,
            warnings=warnings,
            trace_id=trace_id,
        )

        steps.append(
            WorkflowStepTrace(
                step="PERSIST_AND_TRACE",
                status="ok",
                started_at=s7_at,
                finished_at=_utc_now(),
                duration_ms=round((time.perf_counter() - s7_t0) * 1000, 2),
                details={
                    "search_id": search_id,
                    "candidate_count": len(candidates),
                },
            )
        )

        trace = WorkflowRunTrace(
            trace_id=trace_id,
            search_id=search_id,
            status=status,
            started_at=run_started_at,
            finished_at=_utc_now(),
            total_duration_ms=round((time.perf_counter() - run_t0) * 1000, 2),
            steps=steps,
            warnings=warnings,
        )
        self.store.save_search(record, candidates, trace)

        return CandidateSearchResponse(
            search_id=search_id,
            status=status,
            candidates=candidates,
            sources_checked=sources_checked,
            sources_skipped=sources_skipped,
            warnings=warnings,
            trace_id=trace_id,
        )
