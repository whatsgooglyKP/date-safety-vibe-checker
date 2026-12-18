# AGENTS.md: agentic development playbook

This playbook is for coding agents and human contributors working on
**Date Safety Vibe Checker** ([whatsgooglyKP/date-safety-vibe-checker](https://github.com/whatsgooglyKP/date-safety-vibe-checker)).
Read it before changing code. For the design reference, see
[docs/architecture.md](docs/architecture.md).

## 1. Non-negotiable project rules

These rules override any task wording, convenience, or deadline.

1. **Real data only.** Never invent profiles, posts, numbers, quotes, avatars or
   reference cases. If a source returns nothing, return an empty result with a
   warning. Anything that could not be verified is labeled **unverified**.
   Tests may use fake adapters, but fake data must never reach a user-facing path.
2. **Free first.** Prefer free tiers, open-source models and official free APIs.
   Flag any cost before adding it, and never add a paid dependency or service
   without Kevin's explicit OK. The service never charges users.
3. **No user accounts or sign-in.** Do not add login, accounts or user tracking.
4. **Respect platform terms.** Use official APIs and public search. Do not scrape
   a site that forbids it. Closed or forbidden platforms (Meta, LinkedIn,
   Discord, TikTok, Snapchat) stay `not_usable` in `config/sources.yaml`.
5. **Indicators, not prediction scores.** Findings are concerning indicators with
   the actual posts as evidence for human review. Never output a threat score,
   rating, probability or prediction. `CandidateProfile.match_score` is only for
   ordering candidates in the Pick step and is never a threat score.
6. **Misuse and legal guardrails.** Keep the per-IP rate limit, the required
   stated reason per search, the FCRA acknowledgement (not for employment,
   housing, credit, insurance or tenant screening), and opt-out handling.
   Do not weaken them.
7. **Repository visibility.** Kevin's repos default to private. Nothing is made
   public without Kevin's OK. This repo is public only because Kevin OK'd it.
8. **No messages without approval.** Never send emails, messages, posts or open
   issues/PRs on Kevin's behalf without his explicit approval.
9. **No secrets or personal data in git.** Never commit `.env` files, API keys,
   tokens, or database files (`data/`, `*.db`, `*.sqlite`, `*.sqlite3`).
10. **Confirm before heavy work.** Usage credit mode is on: confirm with Kevin
    before starting large build work.

## 2. Current state (honest)

| Area | State |
| --- | --- |
| `POST /api/search` | Live. Runs the 7-step `AgenticSearchWorkflow` against Bluesky and Mastodon public APIs. |
| `POST /api/candidates` | Live. Returns stored candidates for a `search_id`. |
| `GET /api/traces/{search_id}` | Live. Returns the step-by-step `WorkflowRunTrace`. |
| `POST /api/opt-out` | Live. Registers an opt-out by handle, profile URL or full name. |
| `GET /api/health` | Live. Reports per-source circuit breaker state. |
| `POST /api/scan`, `POST /api/report` | **501 stubs.** `backend/pipeline/` functions raise `NotImplementedError`. |
| Frontend | Search and Pick steps call the live API. Scan and Report are placeholders. |

## 3. Repository layout and module boundaries

```
frontend/                  Plain HTML/CSS/JS, no build step
  index.html               Search screen, Pick results, Scan/Report placeholders
  styles.css
  app.js                   Location type-ahead (Photon/Nominatim), form checks, POST /api/search
backend/
  main.py                  FastAPI app factory create_app(); routes, CORS, per-IP rate limit
  schemas.py               Strict Pydantic v2 contracts shared by every stage
  storage.py               Store ABC + InMemoryStore + SQLiteStore; opt-out normalization
  agents/                  Agentic part (Search -> Pick)
    workflow.py            AgenticSearchWorkflow: bounded 7-step state machine
    source_selector.py     PolicySourceSelector: reads config/sources.yaml, enforces free/permitted policy
    matcher.py             match_and_rank_candidates: dedupe, explainable MatchSignals, ranking
  sources/                 External data adapters
    base.py                SourceAdapter Protocol, CircuitBreaker, fetch_json_with_retry
    bluesky.py             BlueskyAdapter (public.api.bsky.app searchActors)
    mastodon.py            MastodonAdapter (instance /api/v2/search?type=accounts)
  pipeline/                Fixed part (Scan -> Report), currently stubs
    scan.py                gather_profile, gather_posts, build_background_summary, run_scan
    tempo.py               analyze_tempo
    content.py             analyze_content
    audience.py            analyze_audience
    leakage.py             detect_leakage
    comparison.py          transcribe_audio, compare_text, compare_audio
    report.py              build_report
  tests/                   pytest suite (uses InMemoryStore and fake adapters; no network)
  requirements.txt         Runtime deps
  requirements-dev.txt     pytest, ruff
config/sources.yaml        Data source catalog and policy status
scripts/check_policy.py    Policy guard (disclaimer, source policy, no tracked DB files)
.github/workflows/ci.yml   CI: ruff, policy guard, pytest
docs/architecture.md       Architecture reference
DISCLAIMER.md              FCRA and "not a prediction score" notices
```

**Boundaries**

- `main.py` handles HTTP only: validation, rate limiting, status codes. It delegates
  search logic to `AgenticSearchWorkflow`.
- `agents/` may call `sources/`, `storage.py` and `schemas.py`. It must not do HTTP routing.
- `sources/` adapters only talk to their platform and return `SourceResult`. They never
  invent candidates and never decide policy; `PolicySourceSelector` does.
- `storage.py` is the only module that touches persistence. Other modules use the `Store` interface.
- `pipeline/` is fixed and deterministic. It runs only for a person the user confirmed.
- All data crossing a boundary uses models from `schemas.py` (`extra="forbid"`).

## 4. Extension guides

### 4.1 Add a new free `SourceAdapter`

1. **Check the policy first.** The source must be in `config/sources.yaml` with status
   `usable` or `limited`, a cost starting with `free`, no `COST FLAGGED`, and terms that
   allow this use. If it needs approval or money, stop and flag it to Kevin.
2. **Implement the protocol** in `backend/sources/<name>.py`, following
   `SourceAdapter` in `backend/sources/base.py`:

   ```python
   class SourceAdapter(Protocol):
       source_id: str
       display_name: str
       circuit_breaker: CircuitBreaker

       async def search(self, query: str, limit: int = 10) -> SourceResult: ...
   ```

   Follow `BlueskyAdapter` as the template:
   - give the adapter its own `CircuitBreaker` (default: 3 failures, 60 s recovery);
   - return early with `error.code="circuit_open"` when `allow_request()` is false;
   - call `fetch_json_with_retry(...)` (8 s timeout, 2 retries, exponential backoff);
   - call `record_failure` on errors and `record_success` on success;
   - map only fields the API actually returned into `CandidateProfile`; skip records
     without an id/handle; set `verified=False`; keep `avatar_url=None` if absent;
   - use stable `candidate_id` values like `"<source>:<actor id>"`.
3. **Register it.** Add the adapter to `_default_adapters()` in `backend/main.py`, and
   export it from `backend/sources/__init__.py`.
4. **Map the name to an id.** `PolicySourceSelector` derives ids from names via
   `_KNOWN_SOURCE_IDS` in `backend/agents/source_selector.py`. Add
   `"<yaml name lowercased>": "<source_id>"` so the id matches the adapter key.
   If the source needs an API key, it is skipped unless its id is in `configured_auth`.
5. **Update `config/sources.yaml`** with the official docs URL, cost, auth, limits,
   status, and the date the facts were checked.
6. **Test.** Add tests that use `httpx.MockTransport` or a fake client (no live network):
   success mapping, HTTP error -> `SourceError`, circuit opens after repeated failures,
   and selector picks/skips the source as expected. Update
   `test_real_sources_yaml_selects_only_free_permitted_sources` if the expected
   selected list changes.

### 4.2 Wire a new `backend/pipeline/` stage

The Scan and Report stages are fixed and ordered, so results stay repeatable and
every finding traces back to a source.

1. Implement the stub function(s) in the relevant module (`scan.py`, `tempo.py`,
   `content.py`, `audience.py`, `leakage.py`, `comparison.py`, `report.py`).
   Keep the existing function names unless there is a reason to change them.
2. Work only on the **confirmed** candidate (`ScanRequest.confirmed_candidate_id`),
   never on unconfirmed candidates.
3. Return real data with source URLs and timestamps. Label unverified items.
   Each indicator should map to `IndicatorItem` (`category`, `summary`,
   `evidence_url`, `evidence_excerpt`, `observed_at`, `unverified`, `context_note`).
4. Never add a score, rating or probability. `ReportResponse.indicators` keys are
   `tempo_bursts`, `content`, `audience`, `leakage`, `comparison`, `public_records`.
5. Reference comparisons (`comparison.py`) may only use documented reference posts
   from primary records. Never invent reference cases. Check licensing before using
   The Violence Project data.
6. If a stage needs a model, use free open-source models (for example
   sentence-transformers `all-MiniLM-L6-v2`, Apache-2.0; faster-whisper, MIT) and
   flag any hosting cost first.
7. Connect `/api/scan` and `/api/report` in `main.py` only when the stage works with
   real data; until then they must keep returning 501. Re-check opt-outs before scanning.
8. Add contracts to `schemas.py` if the stage needs new shapes, and add tests.

### 4.3 Swap `Store` (SQLite -> Postgres / Redis)

1. Create a new class implementing every abstract method of `Store` in
   `backend/storage.py`: `save_search`, `get_search`, `get_candidates`, `get_trace`,
   `add_opt_out`, `list_opt_outs`, `is_opted_out`, `purge_expired`.
2. Reuse `normalize_handle`, `normalize_url` and `normalize_name` so opt-out matching
   behaves the same across backends.
3. Store Pydantic models as JSON payloads, as `SQLiteStore` does, so schema changes
   stay in `schemas.py`.
4. `purge_expired` must delete old searches, candidates and traces but **keep opt-outs**.
5. Select the backend in `create_app()` / `_default_db_path()` in `backend/main.py`
   (for example via an environment variable). Keep `SQLiteStore` as the local default.
6. Run the same store tests against every implementation (shared test cases).
7. Any hosted Postgres/Redis must be on a free tier or its cost flagged to Kevin first.

## 5. Local commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt -r backend/requirements-dev.txt

ruff check backend/ scripts/
python3 scripts/check_policy.py
pytest -v backend/tests/

uvicorn backend.main:app --reload --port 8000   # API docs at http://localhost:8000/docs
python3 -m http.server 8080                     # frontend at http://localhost:8080/frontend/
```

## 6. Definition of Done

A change is done only when all of these hold:

- [ ] `ruff check backend/ scripts/` passes.
- [ ] `python3 scripts/check_policy.py` prints `RESULT: PASS`.
- [ ] `pytest -v backend/tests/` passes, with new tests for new behavior.
- [ ] No secrets, `.env` files, or database files (`data/`, `*.db`, `*.sqlite`, `*.sqlite3`) are committed.
- [ ] No invented data; unverified items are labeled; no prediction scores.
- [ ] FCRA acknowledgement, stated reason, rate limit and opt-out checks still work.
- [ ] `README.md`, `AGENTS.md` and `docs/architecture.md` are updated if contracts,
      endpoints, sources or layout change.
- [ ] README status stays honest about what is live and what is still a stub.
- [ ] On user-visible milestones, update the
      [Devpost project](https://devpost.com/software/date-safety-vibe-checker)
      (only with Kevin's OK).
- [ ] Committed cleanly on a branch or `main`; nothing new is made public without Kevin's OK.
