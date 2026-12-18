# Date Safety Vibe Checker

**Status: partly working.** Candidate search (Search -> Pick) is live and uses the
free Bluesky and Mastodon public APIs to return real public profiles. Scan and
Report are **not built yet**: `/api/scan` and `/api/report` return HTTP 501, and the
frontend shows placeholders for those steps. No posts, records or findings are generated.

A free, no-sign-in web tool that helps someone (for example, before meeting a person for the first time) review a person's **publicly available** social media and public records. The output is a background summary plus a report of **concerning indicators, with the actual posts or records shown as evidence for human review**. It never produces a prediction score.

> This tool is not a consumer reporting agency report and must not be used for employment, housing, credit, insurance, tenant screening or any other purpose covered by the Fair Credit Reporting Act (FCRA). See [DISCLAIMER.md](DISCLAIMER.md).

## What works today

| Feature | Status |
| --- | --- |
| `POST /api/search` | **Live.** Runs the 7-step candidate-search workflow against Bluesky and Mastodon public APIs and returns real candidates with profile pictures, match signals and uncertainty notes. |
| `POST /api/candidates` | **Live.** Returns the stored candidates for a `search_id`. |
| `GET /api/traces/{search_id}` | **Live.** Returns the step-by-step workflow trace (timing, status and details per step). |
| `POST /api/opt-out` | **Live.** Registers an opt-out by handle, profile URL or full name. Opted-out people are blocked or removed from results. |
| `GET /api/health` | **Live.** Shows each source's circuit-breaker state. |
| Per-IP rate limit | **Live.** 20 requests per minute on `/api/*`. |
| CI (GitHub Actions) | **Live.** Runs ruff, the policy guard and pytest on pushes to `main` and on pull requests. |
| `POST /api/scan` | **501 stub.** Not implemented. |
| `POST /api/report` | **501 stub.** Not implemented. |
| Deployment | Not deployed. |

## Product flow

1. **Search** (live): first name, last name and location (required), plus optional city, approximate age and phone. The searcher must state a reason for the search and acknowledge the FCRA notice.
2. **Pick** (live): a list of candidate profiles, each with the person's main profile picture, so the user confirms the right person. Candidates are suggestions only; the sources cannot filter by location, so check carefully.
3. **Scan** (not built): for the confirmed person only, gather publicly available info and posts into a background summary.
4. **Report** (not built): a threat assessment based on their public posts, looking at:
   - posting tempo and bursts
   - content
   - who the audience is
   - leakage (hints of planned violence)
   - text and audio comparisons against documented pre-attack posts of people who committed serious violent crimes such as school shootings or murders (before and, where applicable, after the event)

## Design: hybrid agentic

- **Agentic steps** for Search -> Pick (`backend/agents/`): `AgenticSearchWorkflow` is a bounded 7-step state machine that selects allowed sources (`source_selector.py`), queries them, and matches and explains candidate profiles (`matcher.py`). Agent output is only a suggestion for the user to confirm.
- **Fixed pipeline** for Scan and Report (`backend/pipeline/`): deterministic, ordered steps so results are repeatable and every finding can be traced back to its source. Currently stubs.

See [docs/architecture.md](docs/architecture.md) for the architecture and state-machine diagram, and [AGENTS.md](AGENTS.md) for the contributor playbook.

## Strict rules

- **Real data only.** Never invent profiles, posts, numbers, quotes or reference cases. Anything unverified is labeled as unverified.
- **Free first.** Use free tiers, open-source models and official free APIs first, and flag any cost before adding it. The service never charges users.
- **No user accounts or sign-in.**
- **Respect platform terms.** Prefer official APIs and public search over scraping that a site forbids.
- **Indicators, not scores.** Present findings as concerning indicators with the actual posts as evidence for human review. Pattern matching against past attackers produces many false positives.
- **FCRA notice.** Show a not-for-hiring/housing/credit/insurance/tenant-decisions notice.
- **Misuse protections.** Rate limits, a stated reason per search, and opt-out handling.
- **Repository visibility.** Kevin's repos default to private. This one is public because Kevin explicitly OK'd it.
- **License.** No LICENSE file is included yet because Kevin hasn't chosen one. Until he does, default copyright applies.

## Reference sources

- **The Violence Project mass shooter database.** Access is by request. Commercial use and redistribution need The Violence Project's permission. It does not contain attackers' full original posts.
- **U.S. Secret Service National Threat Assessment Center (NTAC) reports.** Public reports on targeted violence. They stress that there is no single attacker profile.

These are reference material for indicators. The attackers' actual posts would have to come from the primary records those sources cite, and none are collected yet.

## Repository layout

```
frontend/                  Plain HTML/CSS/JS (no build step)
  index.html               Search screen, Pick results, Scan/Report placeholders
  styles.css
  app.js                   Location type-ahead, form checks, POST /api/search, candidate rendering
backend/
  main.py                  FastAPI app: search, candidates, traces, opt-out, health; scan/report 501 stubs; rate limit
  schemas.py               Strict Pydantic contracts
  storage.py               Store interface, in-memory and SQLite stores, opt-out matching
  agents/                  workflow.py (7-step orchestrator), source_selector.py, matcher.py
  sources/                 base.py (SourceAdapter, CircuitBreaker, retries), bluesky.py, mastodon.py
  pipeline/                Fixed scan and report steps (stubs)
  tests/                   pytest suite (no network calls)
  requirements.txt         Runtime dependencies
  requirements-dev.txt     pytest and ruff
config/sources.yaml        Data sources and their policy status
scripts/check_policy.py    Policy guard: FCRA disclaimer, source policy, no tracked database files
.github/workflows/ci.yml   CI workflow
docs/architecture.md       Architecture reference
AGENTS.md                  Contributor and coding-agent playbook
DISCLAIMER.md
```

## Run locally

Backend (from the repo root):

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
uvicorn backend.main:app --reload --port 8000
# API docs: http://localhost:8000/docs
```

Frontend (separate terminal, served from the repo root so the disclaimer link works):

```bash
python3 -m http.server 8080
# open http://localhost:8080/frontend/
```

Optional environment variables: `DSVC_DB_PATH` (SQLite file, default `data/dsvc.sqlite`, gitignored) and `DSVC_MASTODON_INSTANCE` (default `https://mastodon.social`).

Nothing is deployed.

## Checks

Run from the repo root:

```bash
ruff check backend/ scripts/      # lint
python3 scripts/check_policy.py   # policy guard
pytest -v backend/tests/          # tests
```

CI runs the same three checks on every push to `main` and every pull request.

## Data source summary

See [config/sources.yaml](config/sources.yaml). In short: Bluesky (free public name search and profile pictures, no sign-in) and Mastodon (free, per server) are integrated for candidate search. YouTube is limited to 100 searches a day and needs an API key, Reddit needs approval, X is pay-per-use, Brave Search has a cost flag, and Meta, LinkedIn, Discord, TikTok and Snapchat are closed or forbid this use. The source selector never queries those. Arrest and criminal-record sources are still pending research and unverified.
