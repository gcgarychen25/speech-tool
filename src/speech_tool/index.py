"""Derived SQLite WAL + FTS5 (trigram) index and in-process SSE event broker.

The immutable filesystem under data_dir() remains the canonical source of truth.
index.sqlite is strictly local (never pushed to Git) and can be rebuilt from
disk at any time via `SearchIndex.rebuild_from_store(store)`.
"""
from __future__ import annotations

import json
import queue
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from speech_tool.models import LectureSession, NoteDocument, SpeechEvent


SCHEMA_VERSION = 1

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    capture_id TEXT UNIQUE,
    created_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL DEFAULT 0.0,
    kind TEXT NOT NULL DEFAULT 'note',
    note_id TEXT,
    turn_index INTEGER,
    session_id TEXT,
    chunk_index INTEGER,
    asr_status TEXT NOT NULL DEFAULT 'pending',
    polish_status TEXT NOT NULL DEFAULT 'pending',
    state TEXT NOT NULL DEFAULT 'captured',
    lm_version TEXT,
    privacy_scope TEXT NOT NULL DEFAULT 'shared',
    capture_mode TEXT NOT NULL DEFAULT 'web',
    source_device TEXT NOT NULL DEFAULT 'mac',
    active_app TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_events_note ON events(note_id, turn_index);
CREATE INDEX IF NOT EXISTS idx_events_kind_created ON events(kind, created_at DESC);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    ended_at TEXT,
    course TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    revision INTEGER NOT NULL DEFAULT 0,
    expected_chunk_count INTEGER NOT NULL DEFAULT 0,
    privacy_scope TEXT NOT NULL DEFAULT 'shared',
    capture_mode TEXT NOT NULL DEFAULT 'lecture',
    source_device TEXT NOT NULL DEFAULT 'mac',
    summary_json TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_created ON sessions(created_at DESC);

CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    final_revision INTEGER NOT NULL DEFAULT 0,
    privacy_scope TEXT NOT NULL DEFAULT 'shared',
    capture_mode TEXT NOT NULL DEFAULT 'note',
    source_device TEXT NOT NULL DEFAULT 'mac',
    summary_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes(updated_at DESC);

CREATE TABLE IF NOT EXISTS search_docs (
    doc_id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    privacy_scope TEXT NOT NULL DEFAULT 'shared',
    created_at TEXT NOT NULL DEFAULT '',
    snippet_ref TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_search_docs_kind ON search_docs(source_kind, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_search_docs_scope ON search_docs(privacy_scope);

CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    doc_id UNINDEXED,
    title,
    tags,
    body,
    tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS chatgpt_imports (
    conversation_id TEXT PRIMARY KEY,
    update_time REAL NOT NULL DEFAULT 0.0,
    title TEXT NOT NULL DEFAULT '',
    imported_at TEXT NOT NULL,
    capsule_path TEXT NOT NULL DEFAULT ''
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_snippet(body: str, query: str, radius: int = 120) -> str:
    clean = " ".join((body or "").split())
    if not clean:
        return ""
    needle = (query or "").strip().lower()
    if needle:
        pos = clean.lower().find(needle)
        if pos >= 0:
            start = max(0, pos - radius)
            end = min(len(clean), pos + len(needle) + radius)
            prefix = "…" if start > 0 else ""
            suffix = "…" if end < len(clean) else ""
            return f"{prefix}{clean[start:end]}{suffix}"
    return clean[: radius * 2] + ("…" if len(clean) > radius * 2 else "")


def _fts_phrase(query: str) -> str:
    # Quote terms cleanly for trigram FTS5 so punctuation does not trigger syntax errors.
    escaped = query.replace('"', '""')
    return f'"{escaped}"'


class EventBroadcaster:
    """Thread-safe in-process pub/sub for SSE change notifications."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, kind: str, entity_id: str = "", action: str = "updated") -> None:
        event = {
            "kind": kind,
            "id": entity_id,
            "action": action,
            "ts": round(time.time(), 3),
        }
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass


class SearchIndex:
    """Derived SQLite WAL + FTS5 trigram index synchronized with EventStore."""

    def __init__(self, root: Path):
        self.root = root
        self.db_path = root / "index.sqlite"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=10.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.execute("PRAGMA temp_store=MEMORY;")
            self._conn.executescript(_SCHEMA_SQL)
            # Safe additive migration for existing index.sqlite files
            for table in ("sessions", "notes"):
                cols = {
                    r["name"]
                    for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
                }
                if "summary_json" not in cols:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN summary_json TEXT")
            self._conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def stats(self) -> dict[str, int]:
        with self._lock:
            counts: dict[str, int] = {}
            for table in ("events", "sessions", "notes", "search_docs", "chatgpt_imports"):
                row = self._conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                counts[table] = int(row["n"]) if row else 0
            return counts

    def is_empty(self) -> bool:
        s = self.stats()
        return s["events"] == 0 and s["sessions"] == 0 and s["notes"] == 0

    def upsert_event(
        self,
        event: SpeechEvent,
        *,
        body: str | None = None,
        title: str = "",
        tags: str = "",
    ) -> None:
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO events (
                    id, capture_id, created_at, duration_seconds, kind,
                    note_id, turn_index, session_id, chunk_index,
                    asr_status, polish_status, state, lm_version,
                    privacy_scope, capture_mode, source_device, active_app, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    capture_id=excluded.capture_id,
                    duration_seconds=excluded.duration_seconds,
                    kind=excluded.kind,
                    note_id=excluded.note_id,
                    turn_index=excluded.turn_index,
                    session_id=excluded.session_id,
                    chunk_index=excluded.chunk_index,
                    asr_status=excluded.asr_status,
                    polish_status=excluded.polish_status,
                    state=excluded.state,
                    lm_version=excluded.lm_version,
                    privacy_scope=excluded.privacy_scope,
                    capture_mode=excluded.capture_mode,
                    source_device=excluded.source_device,
                    active_app=excluded.active_app,
                    updated_at=excluded.updated_at
                """,
                (
                    event.id,
                    event.capture_id,
                    event.created_at,
                    float(event.duration_seconds or 0.0),
                    event.kind,
                    event.note_id,
                    event.turn_index,
                    event.session_id,
                    event.chunk_index,
                    event.asr_status,
                    event.polish_status,
                    event.state.value,
                    event.lm_version,
                    event.privacy_scope,
                    event.capture_mode,
                    event.source_device,
                    event.active_app,
                    now,
                ),
            )
            if event.session_id:
                self._conn.execute(
                    "UPDATE sessions SET summary_json=NULL WHERE id=?",
                    (event.session_id,),
                )
            if event.note_id:
                self._conn.execute(
                    "UPDATE notes SET summary_json=NULL WHERE id=?",
                    (event.note_id,),
                )
            if body is not None:
                self._upsert_search_doc_locked(
                    doc_id=f"event:{event.id}",
                    source_kind="event",
                    source_id=event.id,
                    title=title or f"{event.kind} {event.created_at[:16]}",
                    tags=tags or event.kind,
                    privacy_scope=event.privacy_scope,
                    created_at=event.created_at,
                    snippet_ref=f"event:{event.id}",
                    body=body,
                )
            else:
                self._conn.execute(
                    "UPDATE search_docs SET privacy_scope=? WHERE doc_id=?",
                    (event.privacy_scope, f"event:{event.id}"),
                )
            self._conn.commit()

    def delete_event(self, event_id: str) -> None:
        with self._lock:
            row = self._conn.execute(
                "SELECT session_id, note_id FROM events WHERE id=?", (event_id,)
            ).fetchone()
            if row:
                if row["session_id"]:
                    self._conn.execute(
                        "UPDATE sessions SET summary_json=NULL WHERE id=?",
                        (row["session_id"],),
                    )
                if row["note_id"]:
                    self._conn.execute(
                        "UPDATE notes SET summary_json=NULL WHERE id=?",
                        (row["note_id"],),
                    )
            self._conn.execute("DELETE FROM events WHERE id=?", (event_id,))
            self._delete_search_doc_locked(f"event:{event_id}")
            self._conn.commit()

    def invalidate_session_summary(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET summary_json=NULL WHERE id=?", (session_id,)
            )
            self._conn.commit()

    def invalidate_note_summary(self, note_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE notes SET summary_json=NULL WHERE id=?", (note_id,)
            )
            self._conn.commit()

    def get_session_summary(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT summary_json FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row or not row["summary_json"]:
                return None
            try:
                return json.loads(row["summary_json"])
            except json.JSONDecodeError:
                return None

    def set_session_summary(self, session_id: str, summary: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET summary_json=? WHERE id=?",
                (json.dumps(summary, ensure_ascii=False), session_id),
            )
            self._conn.commit()

    def list_session_summary_rows(self) -> list[tuple[str, dict[str, Any] | None]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, summary_json FROM sessions ORDER BY created_at DESC"
            ).fetchall()
        out: list[tuple[str, dict[str, Any] | None]] = []
        for row in rows:
            parsed = None
            if row["summary_json"]:
                try:
                    parsed = json.loads(row["summary_json"])
                except json.JSONDecodeError:
                    parsed = None
            out.append((str(row["id"]), parsed))
        return out

    def get_note_summary(self, note_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT summary_json FROM notes WHERE id=?", (note_id,)
            ).fetchone()
            if not row or not row["summary_json"]:
                return None
            try:
                return json.loads(row["summary_json"])
            except json.JSONDecodeError:
                return None

    def set_note_summary(self, note_id: str, summary: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE notes SET summary_json=? WHERE id=?",
                (json.dumps(summary, ensure_ascii=False), note_id),
            )
            self._conn.commit()

    def list_note_summary_rows(self) -> list[tuple[str, dict[str, Any] | None]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, summary_json FROM notes ORDER BY updated_at DESC"
            ).fetchall()
        out: list[tuple[str, dict[str, Any] | None]] = []
        for row in rows:
            parsed = None
            if row["summary_json"]:
                try:
                    parsed = json.loads(row["summary_json"])
                except json.JSONDecodeError:
                    parsed = None
            out.append((str(row["id"]), parsed))
        return out

    def find_event_id_by_capture_id(self, capture_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM events WHERE capture_id=?", (capture_id,)
            ).fetchone()
            return str(row["id"]) if row else None

    def legacy_note_event_ids(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM events WHERE kind='note' OR (kind='note_turn' AND note_id IS NULL)"
            ).fetchall()
            return [str(r["id"]) for r in rows]

    def upsert_session(
        self,
        session: LectureSession,
        *,
        body: str | None = None,
    ) -> None:
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (
                    id, created_at, ended_at, course, title, status,
                    revision, expected_chunk_count, privacy_scope,
                    capture_mode, source_device, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    ended_at=excluded.ended_at,
                    course=excluded.course,
                    title=excluded.title,
                    status=excluded.status,
                    revision=excluded.revision,
                    expected_chunk_count=excluded.expected_chunk_count,
                    privacy_scope=excluded.privacy_scope,
                    capture_mode=excluded.capture_mode,
                    source_device=excluded.source_device,
                    summary_json=NULL,
                    updated_at=excluded.updated_at
                """,
                (
                    session.id,
                    session.created_at,
                    session.ended_at,
                    session.course,
                    session.title,
                    session.status,
                    int(session.revision),
                    int(session.expected_chunk_count),
                    session.privacy_scope,
                    session.capture_mode,
                    session.source_device,
                    now,
                ),
            )
            if body is not None:
                self._upsert_search_doc_locked(
                    doc_id=f"session:{session.id}",
                    source_kind="session",
                    source_id=session.id,
                    title=session.title or session.course or session.created_at[:16],
                    tags=session.course or session.capture_mode,
                    privacy_scope=session.privacy_scope,
                    created_at=session.created_at,
                    snippet_ref=f"session:{session.id}",
                    body=body,
                )
            else:
                self._conn.execute(
                    "UPDATE search_docs SET privacy_scope=?, title=?, tags=? WHERE doc_id=?",
                    (
                        session.privacy_scope,
                        session.title or session.course or session.created_at[:16],
                        session.course or session.capture_mode,
                        f"session:{session.id}",
                    ),
                )
            self._conn.commit()

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            self._delete_search_doc_locked(f"session:{session_id}")
            self._conn.commit()

    def upsert_note(
        self,
        note: NoteDocument,
        *,
        body: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO notes (
                    id, created_at, updated_at, title, final_revision,
                    privacy_scope, capture_mode, source_device
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    updated_at=excluded.updated_at,
                    title=excluded.title,
                    final_revision=excluded.final_revision,
                    privacy_scope=excluded.privacy_scope,
                    capture_mode=excluded.capture_mode,
                    source_device=excluded.source_device,
                    summary_json=NULL
                """,
                (
                    note.id,
                    note.created_at,
                    note.updated_at,
                    note.title,
                    int(note.final_revision),
                    note.privacy_scope,
                    note.capture_mode,
                    note.source_device,
                ),
            )
            if body is not None:
                self._upsert_search_doc_locked(
                    doc_id=f"note:{note.id}",
                    source_kind="note",
                    source_id=note.id,
                    title=note.title or note.created_at[:16],
                    tags=note.capture_mode,
                    privacy_scope=note.privacy_scope,
                    created_at=note.updated_at,
                    snippet_ref=f"note:{note.id}",
                    body=body,
                )
            else:
                self._conn.execute(
                    "UPDATE search_docs SET privacy_scope=?, title=? WHERE doc_id=?",
                    (note.privacy_scope, note.title or note.created_at[:16], f"note:{note.id}"),
                )
            self._conn.commit()

    def delete_note(self, note_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM notes WHERE id=?", (note_id,))
            self._delete_search_doc_locked(f"note:{note_id}")
            self._conn.commit()

    def upsert_document(
        self,
        *,
        doc_id: str,
        source_kind: str,
        source_id: str,
        title: str,
        tags: str,
        body: str,
        privacy_scope: str = "shared",
        created_at: str = "",
        snippet_ref: str = "",
    ) -> None:
        with self._lock:
            self._upsert_search_doc_locked(
                doc_id=doc_id,
                source_kind=source_kind,
                source_id=source_id,
                title=title,
                tags=tags,
                privacy_scope=privacy_scope,
                created_at=created_at or _now_iso(),
                snippet_ref=snippet_ref or doc_id,
                body=body,
            )
            self._conn.commit()

    def delete_document(self, doc_id: str) -> None:
        with self._lock:
            self._delete_search_doc_locked(doc_id)
            self._conn.commit()

    def _upsert_search_doc_locked(
        self,
        *,
        doc_id: str,
        source_kind: str,
        source_id: str,
        title: str,
        tags: str,
        privacy_scope: str,
        created_at: str,
        snippet_ref: str,
        body: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO search_docs (
                doc_id, source_kind, source_id, title, tags,
                privacy_scope, created_at, snippet_ref, body
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                source_kind=excluded.source_kind,
                source_id=excluded.source_id,
                title=excluded.title,
                tags=excluded.tags,
                privacy_scope=excluded.privacy_scope,
                created_at=excluded.created_at,
                snippet_ref=excluded.snippet_ref,
                body=excluded.body
            """,
            (
                doc_id,
                source_kind,
                source_id,
                title,
                tags,
                privacy_scope,
                created_at,
                snippet_ref,
                body,
            ),
        )
        self._conn.execute("DELETE FROM search_fts WHERE doc_id=?", (doc_id,))
        self._conn.execute(
            "INSERT INTO search_fts(doc_id, title, tags, body) VALUES (?, ?, ?, ?)",
            (doc_id, title, tags, body),
        )

    def _delete_search_doc_locked(self, doc_id: str) -> None:
        self._conn.execute("DELETE FROM search_docs WHERE doc_id=?", (doc_id,))
        self._conn.execute("DELETE FROM search_fts WHERE doc_id=?", (doc_id,))

    def get_chatgpt_import(self, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM chatgpt_imports WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
            return dict(row) if row else None

    def record_chatgpt_import(
        self,
        conversation_id: str,
        update_time: float,
        title: str,
        capsule_path: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO chatgpt_imports (
                    conversation_id, update_time, title, imported_at, capsule_path
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                    update_time=excluded.update_time,
                    title=excluded.title,
                    imported_at=excluded.imported_at,
                    capsule_path=excluded.capsule_path
                """,
                (conversation_id, float(update_time or 0.0), title, _now_iso(), capsule_path),
            )
            self._conn.commit()

    def search(
        self,
        query: str,
        *,
        kinds: Iterable[str] | None = None,
        limit: int = 10,
        exclude_private: bool = True,
    ) -> list[dict[str, Any]]:
        """Search across sessions, notes, capsules, and ChatGPT archives.

        Uses SQLite FTS5 `trigram` for queries >= 3 chars (supporting both
        English and Chinese substrings) and falls back to indexed LIKE for
        1-2 character queries (e.g. "RL" or "微调").
        """
        q = (query or "").strip()
        bound = max(1, min(int(limit), 50))
        kind_list = [k.strip() for k in (kinds or []) if k and k.strip()]
        filters: list[str] = []
        params: list[Any] = []
        if exclude_private:
            filters.append("d.privacy_scope != 'private'")
        if kind_list:
            placeholders = ",".join("?" for _ in kind_list)
            filters.append(f"d.source_kind IN ({placeholders})")
            params.extend(kind_list)

        where_clause = (" AND " + " AND ".join(filters)) if filters else ""

        with self._lock:
            if not q:
                sql = (
                    "SELECT d.doc_id, d.source_kind, d.source_id, d.title, d.tags, "
                    "d.privacy_scope, d.created_at, d.snippet_ref, d.body "
                    "FROM search_docs d "
                    f"WHERE 1=1{where_clause} "
                    "ORDER BY d.created_at DESC LIMIT ?"
                )
                rows = self._conn.execute(sql, [*params, bound]).fetchall()
            elif len(q) >= 3:
                tokens = [tok for tok in q.split() if len(tok) >= 3]
                fts_query = (
                    " AND ".join(_fts_phrase(tok) for tok in tokens)
                    if tokens
                    else _fts_phrase(q)
                )
                sql = (
                    "SELECT d.doc_id, d.source_kind, d.source_id, d.title, d.tags, "
                    "d.privacy_scope, d.created_at, d.snippet_ref, d.body, bm25(search_fts) AS rank "
                    "FROM search_fts "
                    "JOIN search_docs d ON d.doc_id = search_fts.doc_id "
                    f"WHERE search_fts MATCH ?{where_clause} "
                    "ORDER BY rank ASC, d.created_at DESC LIMIT ?"
                )
                try:
                    rows = self._conn.execute(sql, [fts_query, *params, bound]).fetchall()
                except sqlite3.OperationalError:
                    rows = []
                if not rows and len(tokens) > 1:
                    or_query = " OR ".join(_fts_phrase(tok) for tok in tokens)
                    try:
                        rows = self._conn.execute(
                            sql, [or_query, *params, bound]
                        ).fetchall()
                    except sqlite3.OperationalError:
                        rows = []
            else:
                like = f"%{q}%"
                sql = (
                    "SELECT d.doc_id, d.source_kind, d.source_id, d.title, d.tags, "
                    "d.privacy_scope, d.created_at, d.snippet_ref, d.body "
                    "FROM search_docs d "
                    "WHERE (d.title LIKE ? OR d.tags LIKE ? OR d.body LIKE ?)"
                    f"{where_clause} "
                    "ORDER BY d.created_at DESC LIMIT ?"
                )
                rows = self._conn.execute(
                    sql, [like, like, like, *params, bound]
                ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            results.append(
                {
                    "doc_id": row["doc_id"],
                    "source_kind": row["source_kind"],
                    "source_id": row["source_id"],
                    "title": row["title"],
                    "tags": row["tags"],
                    "privacy_scope": row["privacy_scope"],
                    "created_at": row["created_at"],
                    "snippet_ref": row["snippet_ref"],
                    "snippet": _make_snippet(row["body"], q),
                }
            )
        return results

    def rebuild_from_store(self, store) -> dict[str, int]:
        """Deterministically rebuild all Speech Tool tables in a single fast pass."""
        now = _now_iso()
        events_by_id: dict[str, tuple[SpeechEvent, str, str]] = {}
        for child in store.events_path.iterdir():
            meta = child / "event.json"
            if not meta.is_file():
                continue
            try:
                event = SpeechEvent.model_validate(
                    json.loads(meta.read_text(encoding="utf-8"))
                )
            except Exception:
                continue
            raw_p = child / "transcript.raw.txt"
            pol_p = child / "transcript.polished.txt"
            raw = raw_p.read_text(encoding="utf-8") if raw_p.is_file() else ""
            pol = (
                pol_p.read_text(encoding="utf-8")
                if pol_p.is_file() and event.transcript_revision == event.polished_revision
                else ""
            )
            events_by_id[event.id] = (event, raw, pol)

        sessions_list: list[tuple[LectureSession, str]] = []
        for child in store.sessions_path.iterdir():
            meta = child / "session.json"
            if not meta.is_file():
                continue
            try:
                session = LectureSession.model_validate(
                    json.loads(meta.read_text(encoding="utf-8"))
                )
            except Exception:
                continue
            chunk_rows = []
            for cid in dict.fromkeys(session.chunk_ids):
                found = events_by_id.get(cid)
                if found:
                    chunk_rows.append(found)
            chunk_rows.sort(
                key=lambda item: (
                    item[0].chunk_index if item[0].chunk_index is not None else 10**9,
                    item[0].created_at,
                    item[0].id,
                )
            )
            parts = []
            for _ev, raw, pol in chunk_rows:
                chosen = pol.strip() or raw.strip()
                if chosen:
                    parts.append(chosen)
            notes_p = child / "listener_notes.txt"
            if notes_p.is_file():
                notes_txt = notes_p.read_text(encoding="utf-8").strip()
                if notes_txt:
                    parts.append(notes_txt)
            sessions_list.append((session, "\n\n".join(parts)))

        notes_list: list[tuple[NoteDocument, str]] = []
        for child in store.notes_path.iterdir():
            meta = child / "note.json"
            if not meta.is_file():
                continue
            try:
                note = NoteDocument.model_validate(
                    json.loads(meta.read_text(encoding="utf-8"))
                )
            except Exception:
                continue
            final_p = child / "note.final.edited.txt"
            body = final_p.read_text(encoding="utf-8") if final_p.is_file() else ""
            notes_list.append((note, body))

        with self._lock:
            self._conn.execute("DELETE FROM events")
            self._conn.execute("DELETE FROM sessions")
            self._conn.execute("DELETE FROM notes")
            self._conn.execute(
                "DELETE FROM search_fts WHERE doc_id IN ("
                "SELECT doc_id FROM search_docs WHERE source_kind IN ('event','session','note'))"
            )
            self._conn.execute(
                "DELETE FROM search_docs WHERE source_kind IN ('event','session','note')"
            )

            self._conn.executemany(
                """
                INSERT OR REPLACE INTO events (
                    id, capture_id, created_at, duration_seconds, kind,
                    note_id, turn_index, session_id, chunk_index,
                    asr_status, polish_status, state, lm_version,
                    privacy_scope, capture_mode, source_device, active_app, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        ev.id,
                        ev.capture_id,
                        ev.created_at,
                        float(ev.duration_seconds or 0.0),
                        ev.kind,
                        ev.note_id,
                        ev.turn_index,
                        ev.session_id,
                        ev.chunk_index,
                        ev.asr_status,
                        ev.polish_status,
                        ev.state.value,
                        ev.lm_version,
                        ev.privacy_scope,
                        ev.capture_mode,
                        ev.source_device,
                        ev.active_app,
                        now,
                    )
                    for ev, _raw, _pol in events_by_id.values()
                ],
            )
            for ev, raw, pol in events_by_id.values():
                if ev.kind == "note":
                    body = pol.strip() or raw.strip()
                    if body:
                        self._upsert_search_doc_locked(
                            doc_id=f"event:{ev.id}",
                            source_kind="event",
                            source_id=ev.id,
                            title=f"{ev.kind} {ev.created_at[:16]}",
                            tags=ev.kind,
                            privacy_scope=ev.privacy_scope,
                            created_at=ev.created_at,
                            snippet_ref=f"event:{ev.id}",
                            body=body,
                        )

            self._conn.executemany(
                """
                INSERT OR REPLACE INTO sessions (
                    id, created_at, ended_at, course, title, status,
                    revision, expected_chunk_count, privacy_scope,
                    capture_mode, source_device, summary_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                [
                    (
                        s.id,
                        s.created_at,
                        s.ended_at,
                        s.course,
                        s.title,
                        s.status,
                        int(s.revision),
                        int(s.expected_chunk_count),
                        s.privacy_scope,
                        s.capture_mode,
                        s.source_device,
                        now,
                    )
                    for s, _body in sessions_list
                ],
            )
            for s, body in sessions_list:
                self._upsert_search_doc_locked(
                    doc_id=f"session:{s.id}",
                    source_kind="session",
                    source_id=s.id,
                    title=s.title or s.course or s.created_at[:16],
                    tags=s.course or s.capture_mode,
                    privacy_scope=s.privacy_scope,
                    created_at=s.created_at,
                    snippet_ref=f"session:{s.id}",
                    body=body,
                )

            self._conn.executemany(
                """
                INSERT OR REPLACE INTO notes (
                    id, created_at, updated_at, title, final_revision,
                    privacy_scope, capture_mode, source_device, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                [
                    (
                        n.id,
                        n.created_at,
                        n.updated_at,
                        n.title,
                        int(n.final_revision),
                        n.privacy_scope,
                        n.capture_mode,
                        n.source_device,
                    )
                    for n, _body in notes_list
                ],
            )
            for n, body in notes_list:
                self._upsert_search_doc_locked(
                    doc_id=f"note:{n.id}",
                    source_kind="note",
                    source_id=n.id,
                    title=n.title or n.created_at[:16],
                    tags=n.capture_mode,
                    privacy_scope=n.privacy_scope,
                    created_at=n.updated_at,
                    snippet_ref=f"note:{n.id}",
                    body=body,
                )

            self._conn.commit()

        return {
            "events": len(events_by_id),
            "sessions": len(sessions_list),
            "notes": len(notes_list),
        }
