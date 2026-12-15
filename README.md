# Date Safety Vibe Checker

**Status: scaffold only. Nothing works with real data yet.** Every data endpoint returns HTTP 501 or an empty result, and the frontend shows empty states. No profiles, posts, records or findings are generated.

A free, no-sign-in web tool that helps someone (for example, before meeting a person for the first time) review a person's **publicly available** social media and public records. The output is a background summary plus a report of **concerning indicators, with the actual posts or records shown as evidence for human review**. It never produces a prediction score.

> This tool is not a consumer reporting agency report and must not be used for employment, housing, credit, insurance, tenant screening or any other purpose covered by the Fair Credit Reporting Act (FCRA). See [DISCLAIMER.md](DISCLAIMER.md).

## Product flow

1. **Search**: first name, last name and location (required), plus optional city, approximate age and phone. The searcher must state a reason for the search and acknowledge the FCRA notice.
2. **Pick**: a list of candidate profiles, each with the person's main profile picture, so the user confirms the right person.
3. **Scan**: for the confirmed person only, gather publicly available info and posts into a background summary.
4. **Report**: a threat assessment based on their public posts, looking at:
   - posting tempo and bursts
   - content
   - who the audience is
   - leakage (hints of planned violence)
   - text and audio comparisons against documented pre-attack posts of people who committed serious violent crimes such as school shootings or murders (before and, where applicable, after the event)

## Design: hybrid agentic

- **Fixed pipeline** for Scan and Report (`backend/pipeline/`): deterministic, ordered steps so results are repeatable and every finding can be traced back to its source.
- **Agentic steps** for profile matching (`backend/agents/matcher.py`) and source selection (`backend/agents/source_selector.py`): decide which candidate profiles plausibly match the search and which allowed sources to query. Agent output is only a suggestion for the user to confirm.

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

These are used as reference material for indicators. The attackers' actual posts would have to come from the primary records those sources cite, and none are collected in this scaffold.

## Repository layout

```
frontend/            Plain HTML/CSS/JS (no build step)
  index.html         Search screen + Pick / Scan / Report placeholders
  styles.css
  app.js             Type-ahead location lookup, form checks, step navigation
backend/             Python FastAPI stub
  main.py            /api/search, /api/candidates, /api/scan, /api/report (501 stubs), rate limit stub
  pipeline/          Fixed scan and report steps (function stubs)
  agents/            matcher.py, source_selector.py (stubs)
  requirements.txt
config/sources.yaml  Planned data sources and their status
DISCLAIMER.md
```

## Run locally

Backend:

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
# API docs: http://localhost:8000/docs
```

Frontend (separate terminal, served from the repo root so the disclaimer link works):

```bash
python3 -m http.server 8080
# open http://localhost:8080/frontend/
```

Nothing is deployed.

## Data source summary

See [config/sources.yaml](config/sources.yaml). In short: Bluesky is the most usable free source (public name search and posts, no sign-in), Mastodon works per server, YouTube is limited to 100 searches a day, Reddit needs approval, X is pay-per-use, and Meta, LinkedIn, Discord, TikTok and Snapchat are closed or forbid this use. Arrest and criminal-record sources are still pending research and unverified.
