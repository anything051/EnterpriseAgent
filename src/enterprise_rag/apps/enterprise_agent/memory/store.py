"""SQLite persistence for owner-scoped episodic and semantic memory."""

from datetime import datetime, timezone
from hashlib import sha256
import sqlite3
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .models import FactCandidate, MemoryItem


class MemorySourceDeletedError(Exception):
    """Raised when a session write targets a source whose memory was explicitly deleted."""


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return utc(value).isoformat()


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class SQLiteMemoryStore:
    """A single local SQLite database with conflict-preserving fact updates."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._conn = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._create_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _create_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS episodic_memories (
                    memory_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    thread_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    turn_count INTEGER NOT NULL,
                    UNIQUE (owner_id, thread_id, run_id)
                );
                CREATE INDEX IF NOT EXISTS episodic_owner_time_idx
                    ON episodic_memories (owner_id, occurred_at DESC);

                CREATE TABLE IF NOT EXISTS semantic_memories (
                    memory_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    fact_key TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('fact', 'preference')),
                    content TEXT NOT NULL,
                    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
                    source_thread_id TEXT NOT NULL,
                    source_run_id TEXT NOT NULL,
                    source_message_index INTEGER,
                    source_excerpt TEXT,
                    occurred_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                    supersedes TEXT,
                    superseded_by TEXT,
                    invalidation_reason TEXT,
                    invalidated_at TEXT,
                    valid_until TEXT
                );
                CREATE INDEX IF NOT EXISTS semantic_owner_key_idx
                    ON semantic_memories (owner_id, fact_key, active, occurred_at DESC);
                CREATE UNIQUE INDEX IF NOT EXISTS semantic_one_active_per_key
                    ON semantic_memories (owner_id, fact_key) WHERE active = 1;

                CREATE TABLE IF NOT EXISTS deleted_memory_sources (
                    source_digest TEXT PRIMARY KEY,
                    deleted_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS semantic_memory_reusers (
                    memory_id TEXT NOT NULL,
                    source_digest TEXT NOT NULL,
                    PRIMARY KEY (memory_id, source_digest)
                );
                """
            )

    @staticmethod
    def _source_digest(owner_id: str, thread_id: str, run_id: str) -> str:
        digest = sha256(b"enterprise-memory-source-v1\0")
        for part in (owner_id, thread_id, run_id):
            encoded = part.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
        return digest.hexdigest()

    def _begin_immediate(self) -> None:
        if not self._conn.in_transaction:
            self._conn.execute("BEGIN IMMEDIATE")

    def _is_source_deleted_locked(self, owner_id: str, thread_id: str, run_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM deleted_memory_sources WHERE source_digest=?",
            (self._source_digest(owner_id, thread_id, run_id),),
        ).fetchone()
        return row is not None

    def _mark_deleted_locked(self, owner_id: str, thread_id: str, run_id: str) -> None:
        self._mark_deleted_digest_locked(self._source_digest(owner_id, thread_id, run_id))

    def _mark_deleted_digest_locked(self, source_digest: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO deleted_memory_sources (source_digest, deleted_at) VALUES (?, ?)",
            (source_digest, _iso(datetime.now(timezone.utc))),
        )

    def _record_reuse_locked(self, memory_id: str, source_digest: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO semantic_memory_reusers (memory_id, source_digest) VALUES (?, ?)",
            (memory_id, source_digest),
        )

    def is_source_deleted(self, owner_id: str, thread_id: str, run_id: str) -> bool:
        with self._lock:
            return self._is_source_deleted_locked(owner_id, thread_id, run_id)

    def _expire_stale(self, owner_id: str, now: datetime) -> None:
        self._conn.execute(
            "UPDATE semantic_memories SET active=0, invalidation_reason='expired', invalidated_at=? "
            "WHERE owner_id=? AND active=1 AND valid_until IS NOT NULL AND valid_until <= ?",
            (_iso(now), owner_id, _iso(now)),
        )

    @staticmethod
    def _episodic_item(row: sqlite3.Row) -> MemoryItem:
        thread_id, run_id = row["thread_id"], row["run_id"]
        return MemoryItem(
            memory_id=row["memory_id"],
            tier="episodic",
            content=row["summary"],
            source=f"thread:{thread_id}/run:{run_id}/episodic:{row['memory_id']}",
            source_session=f"{thread_id}/{run_id}",
            thread_id=thread_id,
            run_id=run_id,
            created_at=_dt(row["created_at"]),
            occurred_at=_dt(row["occurred_at"]),
            confidence=None,
        )

    @staticmethod
    def _semantic_item(row: sqlite3.Row) -> MemoryItem:
        thread_id, run_id = row["source_thread_id"], row["source_run_id"]
        return MemoryItem(
            memory_id=row["memory_id"],
            tier="semantic",
            content=row["content"],
            source=f"thread:{thread_id}/run:{run_id}/semantic:{row['memory_id']}",
            source_session=f"{thread_id}/{run_id}",
            thread_id=thread_id,
            run_id=run_id,
            created_at=_dt(row["created_at"]),
            occurred_at=_dt(row["occurred_at"]),
            confidence=row["confidence"],
            fact_key=row["fact_key"],
            kind=row["kind"],
            active=bool(row["active"]),
            supersedes=row["supersedes"],
            superseded_by=row["superseded_by"],
            invalidation_reason=row["invalidation_reason"],
            valid_until=_dt(row["valid_until"]),
        )

    def _save_session_locked(
        self,
        owner_id: str,
        thread_id: str,
        run_id: str,
        summary: str,
        occurred_at: datetime,
        created_at: datetime,
        turn_count: int,
    ) -> MemoryItem:
        if self._is_source_deleted_locked(owner_id, thread_id, run_id):
            raise MemorySourceDeletedError("Memories for this thread and run were deleted.")
        existing = self._conn.execute(
            "SELECT * FROM episodic_memories WHERE owner_id=? AND thread_id=? AND run_id=?",
            (owner_id, thread_id, run_id),
        ).fetchone()
        if existing is not None:
            return self._episodic_item(existing)
        memory_id = f"ep-{uuid4().hex}"
        self._conn.execute(
            "INSERT INTO episodic_memories "
            "(memory_id,owner_id,thread_id,run_id,summary,occurred_at,created_at,turn_count) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (memory_id, owner_id, thread_id, run_id, summary, _iso(occurred_at), _iso(created_at), turn_count),
        )
        row = self._conn.execute("SELECT * FROM episodic_memories WHERE memory_id=?", (memory_id,)).fetchone()
        return self._episodic_item(row)

    def save_session(
        self,
        owner_id: str,
        thread_id: str,
        run_id: str,
        summary: str,
        occurred_at: datetime,
        created_at: datetime,
        turn_count: int,
    ) -> MemoryItem:
        occurred_at, created_at = utc(occurred_at), utc(created_at)
        with self._lock, self._conn:
            self._begin_immediate()
            return self._save_session_locked(
                owner_id, thread_id, run_id, summary, occurred_at, created_at, turn_count,
            )

    def has_episodic(self, owner_id: str, thread_id: str, run_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM episodic_memories WHERE owner_id=? AND thread_id=? AND run_id=?",
                (owner_id, thread_id, run_id),
            ).fetchone()
            return row is not None

    def _add_fact_locked(
        self,
        owner_id: str,
        candidate: FactCandidate,
        source_thread_id: str,
        source_run_id: str,
        occurred_at: datetime,
        created_at: datetime,
    ) -> tuple[MemoryItem, MemoryItem | None]:
        if self._is_source_deleted_locked(owner_id, source_thread_id, source_run_id):
            raise MemorySourceDeletedError("Memories for this thread and run were deleted.")
        key = candidate.fact_key or sha256(candidate.content.encode("utf-8")).hexdigest()[:12]
        self._expire_stale(owner_id, occurred_at)
        duplicate = self._conn.execute(
            "SELECT * FROM semantic_memories WHERE owner_id=? AND source_thread_id=? AND source_run_id=? "
            "AND fact_key=? AND content=? ORDER BY created_at LIMIT 1",
            (owner_id, source_thread_id, source_run_id, key, candidate.content),
        ).fetchone()
        if duplicate is not None:
            return self._semantic_item(duplicate), None

        active_row = self._conn.execute(
            "SELECT * FROM semantic_memories WHERE owner_id=? AND fact_key=? AND active=1",
            (owner_id, key),
        ).fetchone()
        if active_row is not None and active_row["content"] == candidate.content and (
            active_row["valid_until"] == (_iso(candidate.valid_until) if candidate.valid_until else None)
        ):
            if (active_row["source_thread_id"], active_row["source_run_id"]) != (
                source_thread_id, source_run_id,
            ):
                self._record_reuse_locked(
                    active_row["memory_id"],
                    self._source_digest(owner_id, source_thread_id, source_run_id),
                )
            return self._semantic_item(active_row), None

        memory_id = f"sem-{uuid4().hex}"
        valid_until = _iso(candidate.valid_until) if candidate.valid_until else None
        expired = candidate.valid_until is not None and utc(candidate.valid_until) <= occurred_at

        if expired:
            self._conn.execute(
                "INSERT INTO semantic_memories "
                "(memory_id,owner_id,fact_key,kind,content,confidence,source_thread_id,source_run_id,"
                "source_message_index,source_excerpt,occurred_at,created_at,active,invalidation_reason,"
                "invalidated_at,valid_until) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,'expired',?,?)",
                (memory_id, owner_id, key, candidate.kind, candidate.content, candidate.confidence,
                 source_thread_id, source_run_id, candidate.source_message_index, candidate.source_excerpt,
                 _iso(occurred_at), _iso(created_at), _iso(occurred_at), valid_until),
            )
            row = self._conn.execute("SELECT * FROM semantic_memories WHERE memory_id=?", (memory_id,)).fetchone()
            return self._semantic_item(row), None

        superseded_item = None
        if active_row is not None and occurred_at < _dt(active_row["occurred_at"]):
            self._conn.execute(
                "INSERT INTO semantic_memories "
                "(memory_id,owner_id,fact_key,kind,content,confidence,source_thread_id,source_run_id,"
                "source_message_index,source_excerpt,occurred_at,created_at,active,superseded_by,"
                "invalidation_reason,invalidated_at,valid_until) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)",
                (memory_id, owner_id, key, candidate.kind, candidate.content, candidate.confidence,
                 source_thread_id, source_run_id, candidate.source_message_index, candidate.source_excerpt,
                 _iso(occurred_at), _iso(created_at), active_row["memory_id"], "superseded_by_newer",
                 _iso(created_at), valid_until),
            )
        else:
            supersedes = None
            if active_row is not None:
                supersedes = active_row["memory_id"]
                self._conn.execute(
                    "UPDATE semantic_memories SET active=0, superseded_by=?, invalidation_reason='superseded', "
                    "invalidated_at=? WHERE memory_id=?",
                    (memory_id, _iso(created_at), supersedes),
                )
                superseded_item = self._semantic_item(
                    self._conn.execute("SELECT * FROM semantic_memories WHERE memory_id=?", (supersedes,)).fetchone()
                )
            self._conn.execute(
                "INSERT INTO semantic_memories "
                "(memory_id,owner_id,fact_key,kind,content,confidence,source_thread_id,source_run_id,"
                "source_message_index,source_excerpt,occurred_at,created_at,active,supersedes,valid_until) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)",
                (memory_id, owner_id, key, candidate.kind, candidate.content, candidate.confidence,
                 source_thread_id, source_run_id, candidate.source_message_index, candidate.source_excerpt,
                 _iso(occurred_at), _iso(created_at), supersedes, valid_until),
            )
        row = self._conn.execute("SELECT * FROM semantic_memories WHERE memory_id=?", (memory_id,)).fetchone()
        return self._semantic_item(row), superseded_item

    def add_fact(
        self,
        owner_id: str,
        candidate: FactCandidate,
        source_thread_id: str,
        source_run_id: str,
        occurred_at: datetime,
        created_at: datetime,
    ) -> tuple[MemoryItem, MemoryItem | None]:
        occurred_at, created_at = utc(occurred_at), utc(created_at)
        with self._lock, self._conn:
            self._begin_immediate()
            return self._add_fact_locked(
                owner_id, candidate, source_thread_id, source_run_id, occurred_at, created_at,
            )

    def record_session(
        self,
        owner_id: str,
        thread_id: str,
        run_id: str,
        summary: str,
        occurred_at: datetime,
        created_at: datetime,
        turn_count: int,
        facts: list[FactCandidate],
    ) -> tuple[MemoryItem, list[tuple[MemoryItem, MemoryItem | None]]]:
        occurred_at, created_at = utc(occurred_at), utc(created_at)
        with self._lock, self._conn:
            self._begin_immediate()
            episodic = self._save_session_locked(
                owner_id, thread_id, run_id, summary, occurred_at, created_at, turn_count,
            )
            semantic = [
                self._add_fact_locked(
                    owner_id, candidate, thread_id, run_id, occurred_at, created_at,
                )
                for candidate in facts
            ]
        return episodic, semantic

    def list_episodic(self, owner_id: str) -> list[MemoryItem]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM episodic_memories WHERE owner_id=? ORDER BY occurred_at DESC, created_at DESC",
                (owner_id,),
            ).fetchall()
            return [self._episodic_item(row) for row in rows]

    def list_semantic(self, owner_id: str, *, include_inactive: bool = False, now: datetime | None = None) -> list[MemoryItem]:
        with self._lock, self._conn:
            self._expire_stale(owner_id, now or datetime.now(timezone.utc))
            clause = "" if include_inactive else " AND active=1"
            rows = self._conn.execute(
                f"SELECT * FROM semantic_memories WHERE owner_id=?{clause} ORDER BY occurred_at DESC, created_at DESC",
                (owner_id,),
            ).fetchall()
            return [self._semantic_item(row) for row in rows]

    def get(self, owner_id: str, memory_id: str) -> MemoryItem | None:
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM episodic_memories WHERE owner_id=? AND memory_id=?", (owner_id, memory_id)
            ).fetchone()
            if row is not None:
                return self._episodic_item(row)
            self._expire_stale(owner_id, datetime.now(timezone.utc))
            row = self._conn.execute(
                "SELECT * FROM semantic_memories WHERE owner_id=? AND memory_id=?", (owner_id, memory_id)
            ).fetchone()
            return self._semantic_item(row) if row is not None else None

    def delete(self, owner_id: str, memory_id: str) -> bool:
        with self._lock, self._conn:
            self._begin_immediate()
            row = self._conn.execute(
                "SELECT thread_id, run_id FROM episodic_memories WHERE owner_id=? AND memory_id=?",
                (owner_id, memory_id),
            ).fetchone()
            if row is not None:
                deleted = self._conn.execute(
                    "DELETE FROM episodic_memories WHERE owner_id=? AND memory_id=?", (owner_id, memory_id)
                )
                if deleted.rowcount:
                    self._mark_deleted_locked(owner_id, row["thread_id"], row["run_id"])
                    return True
            row = self._conn.execute(
                "SELECT source_thread_id, source_run_id FROM semantic_memories "
                "WHERE owner_id=? AND memory_id=?",
                (owner_id, memory_id),
            ).fetchone()
            if row is None:
                return False
            reuser_digests = [
                item["source_digest"]
                for item in self._conn.execute(
                    "SELECT source_digest FROM semantic_memory_reusers WHERE memory_id=?",
                    (memory_id,),
                ).fetchall()
            ]
            deleted = self._conn.execute(
                "DELETE FROM semantic_memories WHERE owner_id=? AND memory_id=?", (owner_id, memory_id)
            )
            if deleted.rowcount:
                self._mark_deleted_locked(owner_id, row["source_thread_id"], row["source_run_id"])
                for digest in reuser_digests:
                    self._mark_deleted_digest_locked(digest)
                self._conn.execute(
                    "DELETE FROM semantic_memory_reusers WHERE memory_id=?", (memory_id,)
                )
                return True
            return False
