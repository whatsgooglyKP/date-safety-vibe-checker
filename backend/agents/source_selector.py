"""Policy-enforced source selector reading config/sources.yaml.

Rules enforced in code:
- Only free sources with status 'usable' or 'limited' may be selected.
- Paid sources (e.g. X), cost-flagged sources (e.g. Brave Search), closed/forbidden
  sources (Meta, LinkedIn, Discord, TikTok, Snapchat), approval-needed sources
  (Reddit), and unverified sources are ALWAYS rejected with explicit reasons.
- Sources requiring an API key or lacking a registered adapter are skipped with
  an explicit reason rather than silently dropped.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from ..schemas import SourcePolicy, SourceSelectionResult

ALLOWED_STATUSES = frozenset({"usable", "limited"})
REJECTED_STATUSES = frozenset({"paid", "not_usable", "approval_needed", "unverified"})
CANDIDATE_SEARCH_CATEGORIES = ("social_media", "web_search")

_KNOWN_SOURCE_IDS: dict[str, str] = {
    "bluesky public api": "bluesky",
    "mastodon api": "mastodon",
    "youtube data api v3": "youtube",
    "reddit api": "reddit",
    "x api": "x",
    "brave search api": "brave",
}


def default_sources_config_path() -> Path:
    """Resolve config/sources.yaml relative to the repository root."""
    return Path(__file__).resolve().parents[2] / "config" / "sources.yaml"


def _derive_source_id(name: str) -> str:
    key = name.strip().lower()
    if key in _KNOWN_SOURCE_IDS:
        return _KNOWN_SOURCE_IDS[key]
    slug = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
    return slug or "unknown"


def _is_cost_free(cost: str) -> tuple[bool, str | None]:
    lower = cost.strip().lower()
    if "cost flagged" in lower:
        return False, "Rejected by policy: cost flagged in sources.yaml."
    if any(token in lower for token in ("$", "pay-per-use", "paid", "card on file", "subscription")):
        return False, f"Rejected by policy: non-free cost ({cost})."
    if not lower.startswith("free"):
        return False, f"Rejected by policy: cost is not explicitly free ({cost})."
    return True, None


def _requires_unconfigured_auth(auth: str | None, configured_auth: set[str], source_id: str) -> str | None:
    if not auth:
        return None
    lower = auth.strip().lower()
    if any(term in lower for term in ("api key", "oauth", "developer account")) and source_id not in configured_auth:
            return f"Skipped: requires auth ({auth}) which is not configured."
    return None


class PolicySourceSelector:
    """Reads config/sources.yaml and selects only permitted, free, available sources."""

    def __init__(
        self,
        config_path: str | Path | None = None,
        *,
        configured_auth: Iterable[str] | None = None,
    ) -> None:
        self.config_path = Path(config_path) if config_path else default_sources_config_path()
        self.configured_auth = {s.strip().lower() for s in (configured_auth or [])}

    def _load_yaml(self) -> dict[str, Any]:
        with self.config_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        if not isinstance(data, dict):
            raise TypeError(f"Expected YAML mapping in {self.config_path}")
        return data

    def select(
        self,
        *,
        available_adapter_ids: Iterable[str] | None = None,
    ) -> SourceSelectionResult:
        raw = self._load_yaml()
        adapter_set = (
            {a.strip().lower() for a in available_adapter_ids}
            if available_adapter_ids is not None
            else None
        )

        selected: list[SourcePolicy] = []
        skipped: list[SourcePolicy] = []

        for category in CANDIDATE_SEARCH_CATEGORIES:
            entries = raw.get(category) or []
            if not isinstance(entries, list):
                continue
            for item in entries:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "unnamed").strip()
                source_id = _derive_source_id(name)
                cost = str(item.get("cost") or "unknown").strip()
                auth = str(item.get("auth")).strip() if item.get("auth") is not None else None
                status = str(item.get("status") or "unverified").strip().lower()
                capabilities = [str(c) for c in (item.get("capabilities") or [])]
                limits = str(item.get("limits")).strip() if item.get("limits") is not None else None
                notes = str(item.get("notes")).strip() if item.get("notes") is not None else None
                url = str(item.get("url")).strip() if item.get("url") is not None else None

                skip_reason: str | None = None

                # 1. Status policy gate
                if status in REJECTED_STATUSES or status not in ALLOWED_STATUSES:
                    skip_reason = f"Rejected by policy: status='{status}' is not allowed."

                # 2. Cost policy gate (enforced even if status is 'limited', e.g. Brave Search)
                if skip_reason is None:
                    cost_ok, cost_reason = _is_cost_free(cost)
                    if not cost_ok:
                        skip_reason = cost_reason

                # 3. Auth availability gate
                if skip_reason is None:
                    auth_reason = _requires_unconfigured_auth(auth, self.configured_auth, source_id)
                    if auth_reason:
                        skip_reason = auth_reason

                # 4. Adapter registration gate
                if skip_reason is None and adapter_set is not None and source_id not in adapter_set:
                    skip_reason = f"Skipped: no adapter registered for '{source_id}'."

                policy = SourcePolicy(
                    id=source_id,
                    name=name,
                    category=category,
                    url=url,
                    cost=cost,
                    auth=auth,
                    status=status,
                    capabilities=capabilities,
                    limits=limits,
                    notes=notes,
                    allowed=(skip_reason is None),
                    skip_reason=skip_reason,
                )
                if policy.allowed:
                    selected.append(policy)
                else:
                    skipped.append(policy)

        return SourceSelectionResult(selected=selected, skipped=skipped)
