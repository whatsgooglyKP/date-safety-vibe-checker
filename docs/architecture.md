# Architecture: Date Safety Vibe Checker

Reference for the current implementation on `main` (Part 1 commit
`0a6ef9c` plus the Part 2 CI and docs). Contributor rules are in
[AGENTS.md](../AGENTS.md).

## 1. Overview

The product flow has four steps: **Search -> Pick -> Scan -> Report**.

- **Search and Pick are live.** They run as a bounded, hybrid agentic workflow
  (`AgenticSearchWorkflow`) that queries the free Bluesky and Mastodon public APIs
  and returns real candidate profiles for a human to confirm.
- **Scan and Report are not built yet.** `POST /api/scan` and `POST /api/report`
  return HTTP 501, and every function in `backend/pipeline/` raises
  `NotImplementedError`.

## 2. Hybrid agentic vs. fixed-pipeline boundary

| Part | Modules | Nature | Why |
| --- | --- | --- | --- |
| Agentic (Search -> Pick) | `backend/agents/workflow.py`, `source_selector.py`, `matcher.py`; `backend/sources/` | Chooses which allowed sources to query and ranks plausible profile matches with explanations | People and sources vary; the output is only a suggestion the user confirms |
| Fixed (Scan -> Report) | `backend/pipeline/` (`scan`, `tempo`, `content`, `audience`, `leakage`, `comparison`, `report`) | Deterministic, ordered steps on the one confirmed person | Results must be repeatable and every finding traceable to its source evidence |

"Agentic" here means bounded decision steps inside a fixed state machine. There is
no open-ended LLM agent loop, and no LLM is called today.

The hand-off between the two parts is the user's confirmation in the Pick step.
The Scan request (`ScanRequest`) carries `search_id` and
`confirmed_candidate_id`. Until Scan is wired, that hand-off ends at a 501.

### 2.1 The 7-step `AgenticSearchWorkflow` state machine

```mermaid
flowchart TD
    U[User submits Search form<br/>name, location, reason, FCRA ack] --> API[POST /api/search<br/>per-IP rate limit, SearchRequest validation]
    API --> S1{1. VALIDATE_INPUT<br/>FCRA acknowledged?}
    S1 -- no --> E[HTTP 400]
    S1 -- yes --> S2{2. CHECK_OPTOUT<br/>searched full name opted out?}
    S2 -- yes --> B[status = blocked_opt_out<br/>steps 3-6 recorded as skipped]
    S2 -- no --> S3[3. SELECT_SOURCES<br/>PolicySourceSelector reads config/sources.yaml]
    S3 --> S4[4. QUERY_SOURCES<br/>selected adapters run concurrently<br/>12 s timeout each, per-source CircuitBreaker]
    S4 --> S5[5. MATCH_AND_EXPLAIN<br/>dedupe, MatchSignals, uncertainty notes, rank]
    S5 --> S6[6. FILTER_OPTOUT<br/>drop opted-out handles, URLs, names]
    S6 --> S7
    B --> S7[7. PERSIST_AND_TRACE<br/>save SearchRecord, candidates, WorkflowRunTrace]
    S7 --> P[Pick step: candidates with profile pictures<br/>human_confirmation_required = true]
    P --> C{User confirms one person}
    C -- confirmed --> SC[POST /api/scan<br/>ScanRequest]
    SC -. not implemented: HTTP 501 .-> FP[Fixed pipeline: run_scan<br/>profile -> posts -> background summary]
    FP -.-> RP[POST /api/report -> build_report<br/>tempo, content, audience, leakage, comparison]
    RP -.-> OUT[Concerning indicators with evidence<br/>for human review, never a score]

    T[GET /api/traces/search_id] -.-> S7
```

Step details as implemented:

1. **VALIDATE_INPUT**: rejects the request if `fcra_acknowledged` is false
   (the endpoint also returns 400 before the workflow runs).
2. **CHECK_OPTOUT**: if the searched full name is opted out, no source is queried;
   steps 3-6 are recorded as `skipped` and the status is `blocked_opt_out`.
3. **SELECT_SOURCES**: `PolicySourceSelector.select()` allows only sources with
   status `usable` or `limited` and a free cost, then skips sources that need
   unconfigured auth or have no registered adapter. Every skipped source is
   returned with a reason.
4. **QUERY_SOURCES**: selected adapters run concurrently with `asyncio.gather`;
   each call is wrapped in `asyncio.wait_for` (default 12 s). A timeout or
   exception is recorded as a circuit-breaker failure and becomes a warning.
5. **MATCH_AND_EXPLAIN**: `match_and_rank_candidates` deduplicates by
   `source:source_actor_id` and profile URL, then scores each candidate with
   explainable `MatchSignal` items (name tokens, handle, location hints in bio,
   avatar present) and adds uncertainty notes. `match_score` only orders
   candidates; it is not a threat score.
6. **FILTER_OPTOUT**: removes candidates whose handle, profile URL or display
   name matches an opt-out.
7. **PERSIST_AND_TRACE**: saves the `SearchRecord`, candidates and
   `WorkflowRunTrace`, and returns `CandidateSearchResponse`.

Final status is `completed`, `completed_with_warnings`, or `blocked_opt_out`
(`pending` and `failed` exist in `SearchStatus` but are not set by the workflow).

## 3. API surface

| Endpoint | Status | Purpose |
| --- | --- | --- |
| `GET /api/health` | live | `status`, `scaffold: false`, circuit-breaker snapshot per source |
| `POST /api/search` | live | Runs the workflow; returns `CandidateSearchResponse` |
| `POST /api/candidates` | live | Stored candidates for `{"search_id": ...}`; 400 if missing, 404 if unknown |
| `GET /api/traces/{search_id}` | live | `WorkflowRunTrace`; 404 if unknown |
| `POST /api/opt-out` | live | `OptOutRequest`; 201 with `OptOutEntry` |
| `POST /api/scan` | **501 stub** | Fixed Scan pipeline, not implemented |
| `POST /api/report` | **501 stub** | Fixed Report pipeline, not implemented |

Configuration via environment: `DSVC_DB_PATH` (SQLite path, default
`data/dsvc.sqlite`) and `DSVC_MASTODON_INSTANCE` (default `https://mastodon.social`).
CORS currently allows only `http://localhost:8080` and `http://127.0.0.1:8080`.

## 4. Contracts (`backend/schemas.py`)

All models use Pydantic v2 with `extra="forbid"`, so unknown fields are rejected.

| Contract | Role |
| --- | --- |
| `SearchRequest`, `Location` | Search input: names, location with `place_id`, optional city/age/phone, required `reason` (5-500 chars), `fcra_acknowledged`; `approx_age` is limited to 18-120 |
| `SourcePolicy`, `SourceSelectionResult` | Selector output: per-source policy, `allowed`, `skip_reason` |
| `CandidateProfile`, `MatchSignal` | A real profile from a source plus explainable match signals and uncertainty notes; `human_confirmation_required` defaults to true, `verified` to false |
| `CandidateSearchResponse` | Search result: status, candidates, sources checked/skipped, warnings, `trace_id`, notice |
| `SearchRecord` | Stored audit record of a search, including the stated reason |
| `WorkflowStepTrace`, `WorkflowRunTrace` | Per-step timing/status/details and the full run trace |
| `OptOutRequest`, `OptOutEntry` | Opt-out by handle, profile URL or full name (at least one required) |
| `ScanRequest`, `ReportRequest` | Inputs for the future fixed pipeline |
| `IndicatorItem`, `ReportResponse` | Future report: indicator sections with evidence, framing "Not a prediction score" |
| `SearchStatus` | `pending`, `completed`, `completed_with_warnings`, `blocked_opt_out`, `failed` |

## 5. Storage abstraction (`backend/storage.py`)

`Store` is an abstract base class with `save_search`, `get_search`,
`get_candidates`, `get_trace`, `add_opt_out`, `list_opt_outs`, `is_opted_out`
and `purge_expired`.

- `InMemoryStore`: used by tests.
- `SQLiteStore`: default; stores models as JSON payloads in `searches`,
  `candidates`, `traces` and `opt_outs` tables, with normalized opt-out indexes.
- `purge_expired(max_age_seconds)` deletes old searches, candidates and traces
  but keeps opt-outs. It is not scheduled automatically yet.
- `data/` and database files are gitignored so collected personal data is never committed.
- Swapping to Postgres or Redis means adding a new `Store` implementation and
  selecting it in `create_app()`; see AGENTS.md section 4.3.

## 6. Resilience

- **Timeouts**: each adapter HTTP request has an 8 s timeout; the workflow caps
  each source at 12 s.
- **Retries**: `fetch_json_with_retry` retries up to 2 times with exponential
  backoff (0.25 s, 0.5 s) on timeouts, network errors, and HTTP 429/500/502/503/504.
  HTTP 401/403 become `auth_required` and are not retried.
- **Per-source `CircuitBreaker`**: closed -> open after 3 failures -> half-open
  after 60 s -> closed on success (or open again on a failed trial). While open,
  the adapter returns `error.code="circuit_open"` without calling the platform.
- **Isolation**: one failing source does not fail the search; the response
  includes warnings and lists sources checked and skipped.
- **Rate limit**: in-memory per-IP sliding window, 20 requests per 60 s on `/api/*`, returns 429.

## 7. Observability

Every workflow run writes a `WorkflowRunTrace` with one `WorkflowStepTrace` per
step (`step`, `status` of `ok`/`warning`/`skipped`/`error`, start/finish times,
`duration_ms`, `details`). `QUERY_SOURCES` details include per-source candidate
count, duration and error code. Fetch it with `GET /api/traces/{search_id}`.
`GET /api/health` shows each source's circuit-breaker state.

Note: traces are readable by anyone who knows a `search_id`. Trace details hold
counts and ids rather than post content, but access control should be reviewed
before a public launch.

## 8. Misuse, FCRA and opt-out controls

- **FCRA**: `SearchRequest.fcra_acknowledged` must be true, otherwise 400. The
  frontend requires the checkbox, and [DISCLAIMER.md](../DISCLAIMER.md) states the
  tool must not be used for employment, housing, credit, insurance or tenant screening.
- **Stated reason**: `reason` is required (min 5 characters) and stored in `SearchRecord`.
- **Rate limiting**: 20 requests per minute per IP.
- **Opt-out**: `POST /api/opt-out` stores normalized handle, URL or name. Opt-outs
  block a search by full name (step 2) and remove matching candidates (step 6).
  The endpoint is currently unauthenticated, so abuse handling and verification of
  opt-out requests need a decision before launch. DISCLAIMER.md still lists the
  opt-out contact as "[opt-out contact to be added]".
- **Human confirmation**: every candidate has `human_confirmation_required=true`.
- **Source policy**: `config/sources.yaml` plus `PolicySourceSelector`; paid,
  cost-flagged, approval-needed, unverified and closed sources are never queried.
- **Policy guard in CI**: `scripts/check_policy.py` checks the disclaimer, source
  policy and that no database files are tracked.

## 9. Production hardening roadmap

Nothing below is built yet. Each item needs Kevin's confirmation before heavy work,
and any cost must be flagged first.

1. **Storage**: add Postgres (persistent across restarts and instances) and
   optionally Redis for shared rate limiting; schedule `purge_expired` for retention.
2. **Rate limiting**: move from in-memory to a shared store so limits hold across
   multiple instances or restarts.
3. **Deploy**: add a Dockerfile, serve the frontend, set production CORS origins,
   and deploy to a free host such as Render's free tier (it sleeps after idle).
4. **Scan**: implement `backend/pipeline/scan.py` for the confirmed person using
   free permitted sources (for example Bluesky public feeds), with opt-out re-check,
   then wire `/api/scan`.
5. **Report**: implement tempo, content, audience, leakage and comparison stages
   with evidence-linked `IndicatorItem`s, never a score; build a documented
   reference set only from primary records and with licensing checked.
6. **Opt-out and privacy**: choose an opt-out contact and verification process,
   decide trace access, and set retention periods.
7. **Legal review** of FCRA, privacy, platform terms and defamation risk before any public launch.
8. **Update docs and Devpost** at each user-visible milestone.
