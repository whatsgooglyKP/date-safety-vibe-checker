"""Swappable storage layer for Date Safety Vibe Checker.

Provides a clean Store ABC with two implementations:
- InMemoryStore: fast, isolated store for tests and ephemeral runs.
- SQLiteStore: default local persistent store, easy to swap for Postgres/Redis later.

Persists search audit records, candidate results, workflow traces, and opt-out
exclusions. Includes a retention/TTL purge helper for search data while keeping
opt-out entries intact.
"""

from __future__ import annotations

import json
import sqlite3
from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock

from .schemas import CandidateProfile, OptOutEntry, SearchRecord, WorkflowRunTrace


def normalize_handle(handle: str | None) -> str | None:
    if not handle:
        return None
    cleaned = handle.strip().lower().lstrip("@")
    return cleaned or None


def normalize_url(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = url.strip().lower().rstrip("/")
    return cleaned or None


def normalize_name(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = " ".join(name.strip().lower().split())
    return cleaned or None


class Store(ABC):
    """Abstract storage interface for searches, candidates, traces, and opt-outs."""

    @abstractmethod
    def save_search(
        self,
        record: SearchRecord,
        candidates: list[CandidateProfile],
        trace: WorkflowRunTrace,
    ) -> None:
        """Persist a completed search record, its candidates, and its trace."""

    @abstractmethod
    def get_search(self, search_id: str) -> SearchRecord | None:
        """Fetch a stored search record by search_id."""

    @abstractmethod
    def get_candidates(self, search_id: str) -> list[CandidateProfile] | None:
        """Fetch stored candidates for a search_id, or None if search_id is unknown."""

    @abstractmethod
    def get_trace(self, search_id: str) -> WorkflowRunTrace | None:
        """Fetch the workflow run trace for a search_id."""

    @abstractmethod
    def add_opt_out(self, entry: OptOutEntry) -> OptOutEntry:
        """Register an opt-out entry."""

    @abstractmethod
    def list_opt_outs(self) -> list[OptOutEntry]:
        """List all registered opt-out entries."""

    @abstractmethod
    def is_opted_out(
        self,
        *,
        handle: str | None = None,
        profile_url: str | None = None,
        full_name: str | None = None,
    ) -> bool:
        """Return True if any provided identifier matches an opt-out entry."""

    @abstractmethod
    def purge_expired(
        self,
        max_age_seconds: int,
        *,
        now: datetime | None = None,
    ) -> int:
        """Delete search records, candidates, and traces older than max_age_seconds.

        Opt-out entries are never purged by TTL retention. Returns the number of
        expired searches removed.
        """


class InMemoryStore(Store):
    """Thread-safe in-memory store for tests and ephemeral runs."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._searches: dict[str, SearchRecord] = {}
        self._candidates: dict[str, list[CandidateProfile]] = {}
        self._traces: dict[str, WorkflowRunTrace] = {}
        self._opt_outs: list[OptOutEntry] = []

    def save_search(
        self,
        record: SearchRecord,
        candidates: list[CandidateProfile],
        trace: WorkflowRunTrace,
    ) -> None:
        with self._lock:
            self._searches[record.search_id] = record
            self._candidates[record.search_id] = list(candidates)
            self._traces[record.search_id] = trace

    def get_search(self, search_id: str) -> SearchRecord | None:
        with self._lock:
            return self._searches.get(search_id)

    def get_candidates(self, search_id: str) -> list[CandidateProfile] | None:
        with self._lock:
            items = self._candidates.get(search_id)
            return list(items) if items is not None else None

    def get_trace(self, search_id: str) -> WorkflowRunTrace | None:
        with self._lock:
            return self._traces.get(search_id)

    def add_opt_out(self, entry: OptOutEntry) -> OptOutEntry:
        with self._lock:
            self._opt_outs.append(entry)
            return entry

    def list_opt_outs(self) -> list[OptOutEntry]:
        with self._lock:
            return list(self._opt_outs)

    def is_opted_out(
        self,
        *,
        handle: str | None = None,
        profile_url: str | None = None,
        full_name: str | None = None,
    ) -> bool:
        n_handle = normalize_handle(handle)
        n_url = normalize_url(profile_url)
        n_name = normalize_name(full_name)
        with self._lock:
            for entry in self._opt_outs:
                if n_handle and normalize_handle(entry.handle) == n_handle:
                    return True
                if n_url and normalize_url(entry.profile_url) == n_url:
                    return True
                if n_name and normalize_name(entry.full_name) == n_name:
                    return True
        return False

    def purge_expired(
        self,
        max_age_seconds: int,
        *,
        now: datetime | None = None,
    ) -> int:
        cutoff = (now or datetime.now(UTC)) - timedelta(seconds=max_age_seconds)
        with self._lock:
            expired_ids = [
                sid
                for sid, rec in self._searches.items()
                if rec.created_at < cutoff
            ]
            for sid in expired_ids:
                self._searches.pop(sid, None)
                self._candidates.pop(sid, None)
                self._traces.pop(sid, None)
            return len(expired_ids)


class SQLiteStore(Store):
    """Default local persistent SQLite store (swappable for Postgres/Redis later)."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS searches (
                    search_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS candidates (
                    search_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    FOREIGN KEY (search_id) REFERENCES searches(search_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS traces (
                    search_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    FOREIGN KEY (search_id) REFERENCES searches(search_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS opt_outs (
                    opt_out_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    norm_handle TEXT,
                    norm_url TEXT,
                    norm_name TEXT,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_opt_outs_handle ON opt_outs(norm_handle);
                CREATE INDEX IF NOT EXISTS idx_opt_outs_url ON opt_outs(norm_url);
                CREATE INDEX IF NOT EXISTS idx_opt_outs_name ON opt_outs(norm_name);
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def save_search(
        self,
        record: SearchRecord,
        candidates: list[CandidateProfile],
        trace: WorkflowRunTrace,
    ) -> None:
        candidates_json = json.dumps([c.model_dump(mode="json") for c in candidates])
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO searches (search_id, created_at, payload) VALUES (?, ?, ?)",
                (record.search_id, record.created_at.isoformat(), record.model_dump_json()),
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO candidates (search_id, payload) VALUES (?, ?)",
                (record.search_id, candidates_json),
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO traces (search_id, trace_id, payload) VALUES (?, ?, ?)",
                (record.search_id, trace.trace_id, trace.model_dump_json()),
            )
            self._conn.commit()

    def get_search(self, search_id: str) -> SearchRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM searches WHERE search_id = ?", (search_id,)
            ).fetchone()
        if not row:
            return None
        return SearchRecord.model_validate_json(row["payload"])

    def get_candidates(self, search_id: str) -> list[CandidateProfile] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM candidates WHERE search_id = ?", (search_id,)
            ).fetchone()
        if not row:
            return None
        raw = json.loads(row["payload"])
        return [CandidateProfile.model_validate(item) for item in raw]

    def get_trace(self, search_id: str) -> WorkflowRunTrace | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM traces WHERE search_id = ?", (search_id,)
            ).fetchone()
        if not row:
            return None
        return WorkflowRunTrace.model_validate_json(row["payload"])

    def add_opt_out(self, entry: OptOutEntry) -> OptOutEntry:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO opt_outs
                    (opt_out_id, created_at, norm_handle, norm_url, norm_name, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.opt_out_id,
                    entry.created_at.isoformat(),
                    normalize_handle(entry.handle),
                    normalize_url(entry.profile_url),
                    normalize_name(entry.full_name),
                    entry.model_dump_json(),
                ),
            )
            self._conn.commit()
        return entry

    def list_opt_outs(self) -> list[OptOutEntry]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM opt_outs ORDER BY created_at ASC"
            ).fetchall()
        return [OptOutEntry.model_validate_json(r["payload"]) for r in rows]

    def is_opted_out(
        self,
        *,
        handle: str | None = None,
        profile_url: str | None = None,
        full_name: str | None = None,
    ) -> bool:
        clauses: list[str] = []
        params: list[str] = []
        n_handle = normalize_handle(handle)
        n_url = normalize_url(profile_url)
        n_name = normalize_name(full_name)
        if n_handle:
            clauses.append("norm_handle = ?")
            params.append(n_handle)
        if n_url:
            clauses.append("norm_url = ?")
            params.append(n_url)
        if n_name:
            clauses.append("norm_name = ?")
            params.append(n_name)
        if not clauses:
            return False
        query = f"SELECT 1 FROM opt_outs WHERE {' OR '.join(clauses)} LIMIT 1"
        with self._lock:
            row = self._conn.execute(query, params).fetchone()
        return row is not None

    def purge_expired(
        self,
        max_age_seconds: int,
        *,
        now: datetime | None = None,
    ) -> int:
        cutoff = (now or datetime.now(UTC)) - timedelta(seconds=max_age_seconds)
        with self._lock:
            rows = self._conn.execute("SELECT search_id, created_at FROM searches").fetchall()
            expired_ids = [
                r["search_id"]
                for r in rows
                if datetime.fromisoformat(r["created_at"]) < cutoff
            ]
            for sid in expired_ids:
                self._conn.execute("DELETE FROM candidates WHERE search_id = ?", (sid,))
                self._conn.execute("DELETE FROM traces WHERE search_id = ?", (sid,))
                self._conn.execute("DELETE FROM searches WHERE search_id = ?", (sid,))
            self._conn.commit()
            return len(expired_ids)
