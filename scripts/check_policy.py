#!/usr/bin/env python3
"""Policy guard for Date Safety Vibe Checker.

Checks repository-level rules that must hold before a change is merged:

1. DISCLAIMER.md exists and includes the FCRA notice (employment, housing,
   credit, insurance, tenant screening).
2. config/sources.yaml:
   - every social_media / web_search / geocoding entry has a valid status;
   - no entry with status "usable" has "COST FLAGGED" or a non-free cost;
   - an entry with status "limited" may carry a cost flag ONLY if it is
     explicitly marked "COST FLAGGED" (so the runtime PolicySourceSelector,
     which checks cost even for "limited" entries, rejects it). A "limited"
     entry with a hidden, unflagged non-free cost is a violation;
   - closed/forbidden platforms (Meta, LinkedIn, Discord, TikTok, Snapchat)
     are marked "not_usable".
3. No database files (*.db, *.sqlite, *.sqlite3 and their -wal/-shm files)
   are tracked by git.

Uses only the Python standard library plus PyYAML.
Prints a PASS/FAIL summary and exits 1 on any violation.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DISCLAIMER_PATH = REPO_ROOT / "DISCLAIMER.md"
SOURCES_PATH = REPO_ROOT / "config" / "sources.yaml"

FCRA_REQUIRED_TERMS = ("FCRA", "employment", "housing", "credit", "insurance", "tenant")

VALID_STATUSES = frozenset(
    {"usable", "limited", "approval_needed", "paid", "not_usable", "unverified"}
)
CHECKED_CATEGORIES = ("social_media", "web_search", "geocoding")
FORBIDDEN_PLATFORMS = ("meta", "linkedin", "discord", "tiktok", "snapchat")
NON_FREE_TOKENS = ("$", "pay-per-use", "paid", "card on file", "subscription")
DB_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm", ".db-wal", ".db-shm")


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.notes: list[str] = []
        self.passes: list[str] = []

    def fail(self, message: str) -> None:
        self.failures.append(message)

    def note(self, message: str) -> None:
        self.notes.append(message)

    def ok(self, message: str) -> None:
        self.passes.append(message)


def check_disclaimer(report: Report) -> None:
    if not DISCLAIMER_PATH.is_file():
        report.fail("DISCLAIMER.md is missing.")
        return
    text = DISCLAIMER_PATH.read_text(encoding="utf-8").lower()
    missing = [term for term in FCRA_REQUIRED_TERMS if term.lower() not in text]
    if missing:
        report.fail(f"DISCLAIMER.md is missing FCRA notice terms: {', '.join(missing)}.")
    else:
        report.ok("DISCLAIMER.md exists and includes the FCRA notice terms.")


def _cost_state(cost: str) -> tuple[bool, bool]:
    """Return (is_free, is_cost_flagged). Mirrors PolicySourceSelector._is_cost_free."""
    lower = cost.strip().lower()
    flagged = "cost flagged" in lower
    non_free = any(token in lower for token in NON_FREE_TOKENS)
    is_free = (not flagged) and (not non_free) and lower.startswith("free")
    return is_free, flagged


def check_sources(report: Report) -> None:
    if not SOURCES_PATH.is_file():
        report.fail("config/sources.yaml is missing.")
        return
    try:
        data: Any = yaml.safe_load(SOURCES_PATH.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        report.fail(f"config/sources.yaml is not valid YAML: {exc}")
        return
    if not isinstance(data, dict):
        report.fail("config/sources.yaml must be a YAML mapping.")
        return

    before = len(report.failures)
    seen_forbidden: set[str] = set()
    entries_checked = 0

    for category in CHECKED_CATEGORIES:
        entries = data.get(category)
        if entries is None:
            report.fail(f"config/sources.yaml has no '{category}' section.")
            continue
        if not isinstance(entries, list):
            report.fail(f"config/sources.yaml '{category}' must be a list.")
            continue
        for index, item in enumerate(entries):
            if not isinstance(item, dict):
                report.fail(f"{category}[{index}] is not a mapping.")
                continue
            entries_checked += 1
            name = str(item.get("name") or f"{category}[{index}]").strip()
            status = str(item.get("status") or "").strip().lower()
            cost = str(item.get("cost") or "").strip()

            if status not in VALID_STATUSES:
                report.fail(
                    f"{category}: '{name}' has invalid or missing status '{status}'. "
                    f"Valid: {', '.join(sorted(VALID_STATUSES))}."
                )

            is_free, flagged = _cost_state(cost)
            if status == "usable" and not is_free:
                report.fail(
                    f"{category}: '{name}' is 'usable' but its cost is not free ('{cost}')."
                )
            elif status == "limited" and not is_free:
                if flagged:
                    report.note(
                        f"{category}: '{name}' is 'limited' and COST FLAGGED; "
                        "the runtime source selector rejects it on cost."
                    )
                else:
                    report.fail(
                        f"{category}: '{name}' is 'limited' with a non-free cost that is "
                        f"not marked 'COST FLAGGED' ('{cost}')."
                    )

            lower_name = name.lower()
            for platform in FORBIDDEN_PLATFORMS:
                if lower_name.startswith(platform):
                    seen_forbidden.add(platform)
                    if status != "not_usable":
                        report.fail(
                            f"{category}: closed/forbidden platform '{name}' must be "
                            f"'not_usable' but is '{status}'."
                        )

    for platform in FORBIDDEN_PLATFORMS:
        if platform not in seen_forbidden:
            report.fail(
                f"Closed/forbidden platform '{platform}' is not listed in config/sources.yaml; "
                "it must be listed with status 'not_usable'."
            )

    if len(report.failures) == before:
        report.ok(
            f"config/sources.yaml: {entries_checked} social/web/geocoding entries have valid "
            "statuses, free-cost rules hold, and closed platforms are 'not_usable'."
        )


def check_no_tracked_databases(report: Report) -> None:
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        report.fail(f"Could not run 'git ls-files': {exc}")
        return
    tracked = [p for p in proc.stdout.split("\0") if p]
    bad = [p for p in tracked if p.lower().endswith(DB_SUFFIXES)]
    if bad:
        report.fail("Database files are tracked by git: " + ", ".join(bad))
    else:
        report.ok("No .db/.sqlite/.sqlite3 database files are tracked by git.")


def main() -> int:
    report = Report()
    check_disclaimer(report)
    check_sources(report)
    check_no_tracked_databases(report)

    print("Policy guard: Date Safety Vibe Checker")
    print("=" * 40)
    for message in report.passes:
        print(f"[PASS] {message}")
    for message in report.notes:
        print(f"[NOTE] {message}")
    for message in report.failures:
        print(f"[FAIL] {message}")
    print("-" * 40)
    if report.failures:
        print(f"RESULT: FAIL ({len(report.failures)} violation(s))")
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
