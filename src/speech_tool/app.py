from __future__ import annotations

from pathlib import Path
import logging
import time
from typing import Optional, Literal
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import json
import queue

from speech_tool.pipeline import PROVIDER_POLISH_FAILURES, Pipeline, CaptureConflict
from speech_tool.polish_quality import polish_quality_issue
from speech_tool.store import EventStore, NoteRevisionConflict, SessionRevisionConflict
from speech_tool.transcript_quality import is_noise_transcript
from speech_tool.logging_setup import log_event
from speech_tool.telemetry import ACTIVITY_LOG_NAME, DeploymentLog, normalize_api_path

STATIC_DIR = Path(__file__).resolve().parent.parent.parent / "web"
AUDIO_STORE_FAILURE = "Audio could not be stored; original upload retained in browser"


def public_client_message(exc: BaseException, fallback: str) -> str:
    """Drop filesystem paths and oversized decoder output before it reaches the page."""
    text = " ".join(str(exc).split())
    if not text or len(text) > 180 or "/" in text or "\\" in text:
        return fallback
    return text


class TextUpdate(BaseModel):
    text: str
    transcript_revision: Optional[int] = None


class CopyPayload(BaseModel):
    text: str


class NoteCreate(BaseModel):
    title: str = ""
    privacy_scope: Literal["shared", "private"] = "shared"
    capture_mode: str = "note"
    source_device: str = "mac"


class NoteMetaUpdate(BaseModel):
    title: Optional[str] = None
    privacy_scope: Optional[Literal["shared", "private"]] = None


class NoteFinalUpdate(BaseModel):
    base_revision: int
    base_text: str
    text: str


class TurnDraftUpdate(BaseModel):
    text: str


class SessionCreate(BaseModel):
    course: str = ""
    title: str = ""
    privacy_scope: Literal["shared", "private"] = "shared"
    capture_mode: str = "lecture"
    source_device: str = "mac"


class SessionEnd(BaseModel):
    expected_chunk_count: int = Field(ge=0, le=10000)


class SessionPatch(BaseModel):
    base_revision: Optional[int] = None
    text: Optional[str] = None
    listener_notes: Optional[str] = None
    course: Optional[str] = None
    title: Optional[str] = None
    draft_chunk_ids: Optional[list[str]] = None
    privacy_scope: Optional[Literal["shared", "private"]] = None


class InboxSnippetCreate(BaseModel):
    title: str = "ChatGPT Memory Snippet"
    text: str
    tags: list[str] = Field(default_factory=lambda: ["chatgpt", "inbox"])


class QuestionRequest(BaseModel):
    mode: Literal["polish", "explore"] = "polish"
    use_context: bool = False
    preserve_draft: bool = False
    anchor_chunk_id: Optional[str] = None
    lecture_excerpt: str = ""
    confusion: str = ""
    refine: str = ""
    prior_question: str = ""


class QuestionIdeasRequest(BaseModel):
    force: bool = False
    count: int = Field(default=4, ge=2, le=5)
    trigger: Literal["manual", "auto"] = "manual"


class SessionChunkView(BaseModel):
    id: str
    chunk_index: Optional[int]
    asr_status: str
    polish_status: str
    lm_version: Optional[str] = None
    duration_seconds: float = 0.0
    skip_merge: bool = False
    raw_transcript: Optional[str] = None
    cleanup_issue: Optional[str] = None


class NoteTurnView(BaseModel):
    id: str
    created_at: str
    turn_index: int
    duration_seconds: float
    state: str
    asr_status: str
    polish_status: str
    last_error: Optional[str]
    transcript_revision: int
    polished_revision: int
    polish_available: bool
    lm_version: Optional[str] = None
    preview: str = ""
    skipped_noise: bool = False
    raw_transcript: Optional[str] = None
    polished_transcript: Optional[str] = None
    asr_draft: Optional[str] = None
    polished_draft: Optional[str] = None


class NoteView(BaseModel):
    id: str
    created_at: str
    updated_at: str
    title: str
    turn_count: int
    duration_seconds: float
    state: str
    final_text: Optional[str] = None
    final_revision: int = 0
    cleanup_provider_available: bool = True
    cleanup_cooldown_seconds: int = 0
    cleanup_failed_turns: int = 0
    cleanup_guard_turns: int = 0
    cleanup_provider_failed_turns: int = 0
    empty_transcript_turns: int = 0
    noise_transcript_turns: int = 0
    privacy_scope: str = "shared"
    turns: list[NoteTurnView] = Field(default_factory=list)


class SessionView(BaseModel):
    revision: int = 0
    id: str
    created_at: str
    ended_at: Optional[str]
    course: str
    title: str
    status: str
    privacy_scope: str = "shared"
    chunk_count: int
    duration_seconds: float
    state: str
    polish_status: str
    polish_available: bool = False
    polish_ready: bool = False
    polish_skipped: bool = False
    cleanup_provider_available: bool = True
    cleanup_cooldown_seconds: int = 0
    cleanup_provider_detail: Optional[str] = None
    display_text: Optional[str] = None
    raw_transcript: Optional[str] = None
    polished_transcript: Optional[str] = None
    listener_notes: Optional[str] = None
    latest_question: Optional[str] = None
    latest_question_suggestion: Optional[dict] = None
    chunks: list[SessionChunkView] = Field(default_factory=list)
    draft_chunk_ids: list[str] = Field(default_factory=list)
    last_error: Optional[str] = None
    transcribed_chunks: int = 0
    empty_transcript_chunks: int = 0
    noise_transcript_chunks: int = 0
    transcription_pending_chunks: int = 0
    asr_failed_chunks: int = 0
    cleanup_failed_chunks: int = 0
    cleanup_guard_chunks: int = 0
    cleanup_provider_failed_chunks: int = 0
    cleanup_pending_chunks: int = 0
    missing_chunk_indices: list[int] = Field(default_factory=list)
    duplicate_chunk_indices: list[int] = Field(default_factory=list)
    next_chunk_index: int = 0
    expected_chunk_count: int = 0
    completeness_known: bool = False


class EventView(BaseModel):
    id: str
    capture_id: Optional[str] = None
    created_at: str
    duration_seconds: float
    state: str
    asr_status: str
    polish_status: str
    asr_model: Optional[str]
    asr_version: Optional[str]
    lm_model: Optional[str]
    lm_version: Optional[str]
    last_error: Optional[str]
    asr_rtf: Optional[float]
    display_text: Optional[str] = None
    raw_transcript: Optional[str] = None
    polished_transcript: Optional[str] = None
    pending_append_transcripts: list[dict] = Field(default_factory=list)
    transcript_revision: int = 0
    polished_revision: int = 0
    edited_revision: int = 0
    polish_available: bool = False
    polish_ready: bool = False
    kind: str = "note"
    note_id: Optional[str] = None
    turn_index: Optional[int] = None
    session_id: Optional[str] = None
    chunk_index: Optional[int] = None


def create_app(store: EventStore, pipeline: Pipeline | None = None) -> FastAPI:
    pipe = pipeline or Pipeline(store)
    app = FastAPI(title="Speech Tool")
    activity_log = DeploymentLog(log_dir=store.root / "runtime" / "logs")
    app.state.activity_log = activity_log
    if STATIC_DIR.exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

    @app.middleware("http")
    async def telemetry_middleware(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/") or path.startswith("/api/telemetry"):
            return await call_next(request)
        started = time.monotonic()
        method = request.method.upper()
        route = normalize_api_path(path)
        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            activity_log.record(
                name="api_exception",
                kind="error",
                source="server",
                level="error",
                meta={
                    "method": method,
                    "route": route,
                    "elapsed_ms": elapsed_ms,
                    "error_code": type(exc).__name__,
                    "error_detail": str(exc)[:180],
                },
            )
            raise
        status = response.status_code
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        if status >= 500:
            activity_log.record(
                name="api_error",
                kind="error",
                source="server",
                level="error",
                meta={
                    "method": method,
                    "route": route,
                    "status_code": status,
                    "elapsed_ms": elapsed_ms,
                },
            )
        elif status >= 400:
            activity_log.record(
                name="api_client_error",
                kind="error",
                source="server",
                level="warning",
                meta={
                    "method": method,
                    "route": route,
                    "status_code": status,
                    "elapsed_ms": elapsed_ms,
                },
            )
        elif method in {"POST", "PATCH", "DELETE"}:
            activity_log.record(
                name=f"api_{method.lower()}",
                kind="action",
                source="server",
                level="info",
                meta={
                    "method": method,
                    "route": route,
                    "status_code": status,
                    "elapsed_ms": elapsed_ms,
                },
            )
        return response

    def view(event_id: str, include_text: bool = False) -> EventView:
        event = store.get(event_id)
        raw = store.read_raw_transcript(event.id)
        polished = store.read_polished_transcript(event.id)
        display = store.display_text(event.id)
        current_polished = store.current_polished_transcript(event.id)
        polish_available = bool(
            event.asr_status == "completed"
            and event.polish_status == "completed"
            and event.lm_version not in {
                "timeout",
                "error",
                "empty",
                "provider_unavailable",
                "model_unavailable",
            }
            and current_polished
        )
        polish_ready = bool(
            polish_available
            and (raw or "").strip() != current_polished.strip()
        )
        return EventView(
            id=event.id,
            capture_id=event.capture_id,
            created_at=event.created_at,
            duration_seconds=event.duration_seconds,
            state=event.state.value,
            asr_status=event.asr_status,
            polish_status=event.polish_status,
            asr_model=event.asr_model,
            asr_version=event.asr_version,
            lm_model=event.lm_model,
            lm_version=event.lm_version,
            last_error=event.last_error,
            asr_rtf=event.asr_rtf,
            display_text=display,
            raw_transcript=raw if include_text else None,
            polished_transcript=polished if include_text else None,
            pending_append_transcripts=(
                store.pending_segment_transcripts(event.id) if include_text else []
            ),
            transcript_revision=event.transcript_revision,
            polished_revision=event.polished_revision,
            edited_revision=event.edited_revision,
            polish_available=polish_available,
            polish_ready=polish_ready,
            kind=event.kind,
            note_id=event.note_id,
            turn_index=event.turn_index,
            session_id=event.session_id,
            chunk_index=event.chunk_index,
        )

    def turn_view(event_id: str, include_text: bool = False) -> NoteTurnView:
        event = store.get(event_id)
        raw = store.read_raw_transcript(event_id)
        polished = store.current_polished_transcript(event_id)
        skipped_noise = bool((raw or "").strip()) and is_noise_transcript(
            raw or "", event.duration_seconds or 0
        )
        polish_available = bool(
            event.polish_status == "completed"
            and event.lm_version
            not in {
                "timeout",
                "error",
                "empty",
                "provider_unavailable",
                "model_unavailable",
            }
            and polished is not None
        )
        return NoteTurnView(
            id=event.id,
            created_at=event.created_at,
            turn_index=event.turn_index or 0,
            duration_seconds=event.duration_seconds,
            state=event.state.value,
            asr_status=event.asr_status,
            polish_status=event.polish_status,
            last_error=event.last_error,
            transcript_revision=event.transcript_revision,
            polished_revision=event.polished_revision,
            polish_available=polish_available,
            lm_version=event.lm_version,
            preview=(raw or "").strip().replace("\n", " ")[:120],
            skipped_noise=skipped_noise,
            raw_transcript=raw if include_text else None,
            polished_transcript=polished if include_text else None,
            asr_draft=store.read_asr_draft(event_id) if include_text else None,
            polished_draft=(
                store.read_polished_draft(event_id) if include_text else None
            ),
        )

    def note_view(note_id: str, include_turns: bool = False) -> NoteView:
        provider = pipe.polish_provider_status()
        if not include_turns:
            cached = store.index.get_note_summary(note_id)
            if cached is not None:
                cached["cleanup_provider_available"] = bool(provider.get("available", True))
                cached["cleanup_cooldown_seconds"] = int(
                    provider.get("cooldown_remaining_seconds") or 0
                )
                return NoteView.model_validate(cached)
        note = store.get_note(note_id)
        turns = [store.get(event_id) for event_id in note.turn_ids]
        duration = sum(event.duration_seconds or 0 for event in turns)
        cleanup_failed = cleanup_guard = cleanup_provider_failed = 0
        empty_transcript = noise_transcript = 0
        speech_polish_open = False
        for event in turns:
            raw = store.read_raw_transcript(event.id) or ""
            noise = bool(raw.strip()) and is_noise_transcript(raw, event.duration_seconds or 0)
            if event.asr_status == "completed" and not raw.strip():
                empty_transcript += 1
            if event.asr_status == "completed" and noise:
                noise_transcript += 1
            # Silence and leftover microphone noise are not waiting on cleanup.
            if not raw.strip() or noise:
                continue
            cleaned = store.current_polished_transcript(event.id) or ""
            issue = polish_quality_issue(raw, cleaned) if cleaned else None
            cleanup_failed += int(event.polish_status == "failed" or bool(issue))
            guarded = event.lm_version == "quality_rejected" or bool(issue)
            provider_failed = (
                event.polish_status == "failed"
                and event.lm_version in PROVIDER_POLISH_FAILURES
            )
            if guarded:
                cleanup_guard += 1
            elif provider_failed:
                cleanup_provider_failed += 1
            if event.polish_status in {"pending", "running"}:
                speech_polish_open = True
        if not turns:
            note_state = "empty"
        elif any(event.asr_status == "failed" for event in turns):
            note_state = "transcription_failed"
        elif any(event.asr_status != "completed" for event in turns):
            note_state = "transcribing"
        elif speech_polish_open:
            note_state = "polishing"
        elif cleanup_failed:
            note_state = "polishing_failed"
        else:
            note_state = "completed"
        final_text = None
        final_revision = note.final_revision
        if include_turns:
            final_text, final_revision = store.read_note_final(note_id)
        result = NoteView(
            id=note.id,
            created_at=note.created_at,
            updated_at=note.updated_at,
            title=note.title,
            turn_count=len(note.turn_ids),
            duration_seconds=duration,
            state=note_state,
            final_text=final_text,
            final_revision=final_revision,
            cleanup_provider_available=bool(provider.get("available", True)),
            cleanup_cooldown_seconds=int(provider.get("cooldown_remaining_seconds") or 0),
            cleanup_failed_turns=cleanup_failed,
            cleanup_guard_turns=cleanup_guard,
            cleanup_provider_failed_turns=cleanup_provider_failed,
            empty_transcript_turns=empty_transcript,
            noise_transcript_turns=noise_transcript,
            privacy_scope=note.privacy_scope,
            turns=(
                [turn_view(event.id, include_text=False) for event in turns]
                if include_turns
                else []
            ),
        )
        if not include_turns:
            store.index.set_note_summary(note_id, result.model_dump())
        return result

    def session_view(session_id: str, include_text: bool = False) -> SessionView:
        provider = pipe.polish_provider_status()
        if not include_text:
            cached = store.index.get_session_summary(session_id)
            if cached is not None:
                cached["cleanup_provider_available"] = bool(provider.get("available", True))
                cached["cleanup_cooldown_seconds"] = int(
                    provider.get("cooldown_remaining_seconds") or 0
                )
                cached["cleanup_provider_detail"] = provider.get("last_detail")
                return SessionView.model_validate(cached)
        session = store.get_session(session_id)
        chunks = []
        chunk_views: list[SessionChunkView] = []
        chunk_data_by_id: dict[str, tuple] = {}
        duration = 0.0
        last_error = None
        worst = "completed"
        rank = {
            "transcription_failed": 4,
            "polishing_failed": 3,
            "transcribing": 2,
            "polishing": 2,
            "captured": 2,
            "transcribed": 1,
            "completed": 0,
        }
        worst_n = 0
        transcribed = asr_failed = cleanup_failed = cleanup_pending = 0
        empty_transcript = noise_transcript = transcription_pending = 0
        cleanup_guard = cleanup_provider_failed = 0
        indices = []
        for event_id in session.chunk_ids:
            event = store.get(event_id)
            chunks.append(event)
            raw = store.read_raw_transcript(event.id) or ''
            noise = bool(raw.strip()) and is_noise_transcript(raw, event.duration_seconds or 0)
            heard = bool(raw.strip()) and not noise
            cleaned = ''
            if heard and event.transcript_revision == event.polished_revision:
                cleaned = store.read_polished_transcript(event.id) or ''
            issue = polish_quality_issue(raw, cleaned) if heard and cleaned else None
            if event.id not in chunk_data_by_id:
                chunk_data_by_id[event.id] = (event, raw, cleaned, noise, issue)
            transcribed += int(event.asr_status == 'completed' and heard)
            empty_transcript += int(event.asr_status == 'completed' and not raw.strip())
            noise_transcript += int(event.asr_status == 'completed' and noise)
            transcription_pending += int(event.asr_status in {'pending', 'running'})
            asr_failed += int(event.asr_status == 'failed')
            # Silence and leftover microphone noise are not cleanup work.
            if heard:
                cleanup_failed += int(event.polish_status == 'failed' or bool(issue))
                guarded = event.lm_version == 'quality_rejected' or bool(issue)
                provider_failed = (
                    event.polish_status == 'failed'
                    and event.lm_version in PROVIDER_POLISH_FAILURES
                )
                if guarded:
                    cleanup_guard += 1
                elif provider_failed:
                    cleanup_provider_failed += 1
                cleanup_pending += int(
                    event.asr_status == 'completed'
                    and event.polish_status in {'pending', 'running'}
                )
            if event.chunk_index is not None and 0 <= event.chunk_index < 10000:
                indices.append(event.chunk_index)
            if include_text:
                chunk_views.append(
                    SessionChunkView(
                        id=event.id,
                        chunk_index=event.chunk_index,
                        asr_status=event.asr_status,
                        polish_status=event.polish_status,
                        lm_version=event.lm_version,
                        duration_seconds=event.duration_seconds or 0,
                        skip_merge=is_noise_transcript(
                            raw or "", event.duration_seconds or 0
                        ),
                        raw_transcript=raw,
                        cleanup_issue=issue,
                    )
                )
            duration += event.duration_seconds or 0
            state = event.state.value
            n = rank.get(state, 1)
            if n > worst_n:
                worst_n = n
                worst = state
            if event.last_error:
                last_error = event.last_error
        if not chunks:
            worst = session.status if session.status == "open" else "completed"
        if not chunks:
            polish_status = "pending"
        elif cleanup_failed:
            polish_status = "failed"
        elif all(
            e.polish_status == "completed"
            and e.polished_revision == e.transcript_revision
            for e in chunks
        ):
            polish_status = "completed"
        elif any(e.polish_status == "running" for e in chunks):
            polish_status = "running"
        else:
            polish_status = "pending"
        ordered = sorted(
            chunk_data_by_id.values(),
            key=lambda item: (
                item[0].chunk_index if item[0].chunk_index is not None else 10**9,
                item[0].created_at,
                item[0].id,
            ),
        )
        raw_parts: list[str] = []
        polished_parts: list[str] = []
        draft_ids: list[str] = []
        for ev, raw, cleaned, noise, issue in ordered:
            if raw.strip():
                raw_parts.append(raw.strip())
            if not is_noise_transcript(raw, ev.duration_seconds or 0):
                if raw:
                    draft_ids.append(ev.id)
                chosen = raw if issue else (cleaned or raw)
                if chosen.strip():
                    polished_parts.append(chosen.strip())
        raw_text = "\n\n".join(raw_parts).strip()
        polished_text = "\n\n".join(polished_parts).strip()
        polish_available = bool(
            polish_status == "completed"
            and polished_text
            and all(
                e.lm_version
                not in {
                    "timeout",
                    "error",
                    "empty",
                    "provider_unavailable",
                    "model_unavailable",
                }
                for e in chunks
            )
        )
        polish_ready = bool(
            polish_available and polished_text.strip() != raw_text.strip()
        )
        next_index = max(indices, default=-1) + 1
        expected = max(session.expected_chunk_count, next_index)
        present = set(indices)
        result = SessionView(
            revision=session.revision,
            id=session.id,
            created_at=session.created_at,
            ended_at=session.ended_at,
            course=session.course,
            title=session.title,
            status=session.status,
            privacy_scope=session.privacy_scope,
            chunk_count=len(session.chunk_ids),
            duration_seconds=duration,
            state=worst,
            polish_status=polish_status,
            polish_available=polish_available,
            polish_ready=polish_ready,
            polish_skipped=bool(cleanup_failed),
            cleanup_provider_available=bool(provider.get("available", True)),
            cleanup_cooldown_seconds=int(provider.get("cooldown_remaining_seconds") or 0),
            cleanup_provider_detail=provider.get("last_detail"),
            transcribed_chunks=transcribed,
            empty_transcript_chunks=empty_transcript,
            noise_transcript_chunks=noise_transcript,
            transcription_pending_chunks=transcription_pending,
            asr_failed_chunks=asr_failed,
            cleanup_failed_chunks=cleanup_failed,
            cleanup_guard_chunks=cleanup_guard,
            cleanup_provider_failed_chunks=cleanup_provider_failed,
            cleanup_pending_chunks=cleanup_pending,
            missing_chunk_indices=[i for i in range(expected) if i not in present],
            duplicate_chunk_indices=sorted(i for i in present if indices.count(i) > 1),
            next_chunk_index=max(next_index, session.expected_chunk_count),
            expected_chunk_count=expected,
            completeness_known=bool(session.expected_chunk_count and len(indices) == len(chunks)),
            display_text=store.session_display_text(session_id) if include_text else None,
            raw_transcript=raw_text if include_text else None,
            polished_transcript=polished_text if include_text else None,
            listener_notes=store.read_listener_notes(session_id) if include_text else None,
            latest_question=store.latest_question(session_id) if include_text else None,
            latest_question_suggestion=store.latest_question_suggestion(session_id) if include_text else None,
            chunks=chunk_views,
            draft_chunk_ids=draft_ids,
            last_error=last_error,
        )
        if not include_text:
            store.index.set_session_summary(session_id, result.model_dump())
        return result

    @app.get("/", response_class=HTMLResponse)
    def index():
        html = STATIC_DIR / "index.html"
        return HTMLResponse(
            html.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/health")
    def health():
        polish = pipe.polish_provider_status()
        from speech_tool.calendar_local import helper_present

        return {
            "ok": True,
            "app": "speech-tool",
            "protocol": 2,
            "audio_archive_protocol": 1,
            "asr": pipe.asr_status(),
            "polish": polish,
            "calendar_helper": helper_present(),
            "index": store.index.stats(),
            "deployment_log": {
                "enabled": True,
                "file": ACTIVITY_LOG_NAME,
            },
        }

    @app.post("/api/telemetry")
    async def ingest_telemetry(request: Request):
        raw = await request.body()
        if not raw or len(raw) > 65536:
            return {"ok": True, "accepted": 0}
        try:
            payload = json.loads(raw.decode("utf-8", errors="ignore"))
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(400, "Invalid telemetry payload")
        items = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else [payload]
        accepted = 0
        for item in items[:50]:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            kind = str(item.get("kind") or "action")
            level = str(item.get("level") or ("error" if kind == "error" else "info"))
            activity_log.record(
                name=name,
                kind=kind,
                source="client",
                level=level,
                session_id=item.get("session_id"),
                event_id=item.get("event_id"),
                meta=item.get("meta") if isinstance(item.get("meta"), dict) else None,
            )
            accepted += 1
        return {"ok": True, "accepted": accepted}

    @app.get("/api/telemetry/summary")
    def telemetry_summary(
        days: float = Query(default=7.0, gt=0.0, le=365.0),
        release: Optional[str] = Query(default=None),
    ):
        return activity_log.summarize(days=days, release_id=release or None)

    @app.get("/api/telemetry/recent")
    def telemetry_recent(
        limit: int = Query(default=50, ge=1, le=500),
        kind: Optional[str] = Query(default=None),
        level: Optional[str] = Query(default=None),
        source: Optional[str] = Query(default=None),
        release: Optional[str] = Query(default=None),
    ):
        return {
            "entries": activity_log.recent(
                limit=limit,
                kind=kind or None,
                level=level or None,
                source=source or None,
                release_id=release or None,
            )
        }

    @app.get("/api/stream")
    def event_stream(once: bool = False):
        """Server-Sent Events stream replacing high-frequency client polling."""

        def generate():
            q = store.broadcaster.subscribe()
            try:
                hello = {"kind": "hello", "ts": round(time.time(), 3)}
                yield f"event: connected\ndata: {json.dumps(hello)}\n\n"
                if once:
                    return
                while True:
                    try:
                        payload = q.get(timeout=15.0)
                        yield f"event: change\ndata: {json.dumps(payload)}\n\n"
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                store.broadcaster.unsubscribe(q)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/context/search")
    def search_context_api(
        q: str = Query(default=""),
        kinds: Optional[str] = Query(default=None),
        limit: int = Query(default=10, ge=1, le=50),
    ):
        started = time.monotonic()
        kind_list = [k.strip() for k in (kinds or "").split(",") if k.strip()] or None
        results = store.index.search(
            q, kinds=kind_list, limit=limit, exclude_private=True
        )
        if q.strip():
            activity_log.record(
                name="context_search",
                kind="action",
                source="server",
                level="info",
                meta={
                    "query_len": len(q.strip()),
                    "result_count": len(results),
                    "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                },
            )
        return {
            "query": q,
            "results": results,
        }

    @app.post("/api/context/inbox")
    def ingest_context_inbox(body: InboxSnippetCreate):
        from speech_tool.chatgpt_import import ingest_memory_snippet
        from speech_tool.config import context_hub_dir
        from speech_tool.context_hub import ContextHub

        hub = ContextHub(context_hub_dir(), index=store.index)
        try:
            return ingest_memory_snippet(
                body.text,
                hub=hub,
                index=store.index,
                title=body.title,
                tags=body.tags,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/sessions/{session_id}/distill")
    def distill_session_api(session_id: str):
        from speech_tool.config import context_hub_dir
        from speech_tool.context_hub import ContextHub
        from speech_tool.llm import OpenCodeGoClient, OpenCodeGoPolisher, resolve_opencode_api_key

        try:
            store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        hub = ContextHub(context_hub_dir(), index=store.index)
        client = (
            pipe.polisher.client
            if isinstance(pipe.polisher, OpenCodeGoPolisher)
            else (OpenCodeGoClient() if resolve_opencode_api_key() else None)
        )
        return hub.distill_session(store, session_id, llm_client=client)

    @app.get("/api/calendar/suggest")
    def calendar_suggest():
        """Suggest course/title from the local macOS Calendar event overlapping now."""
        from speech_tool.calendar_local import suggest_from_calendar

        return suggest_from_calendar()


    @app.get("/api/notes")
    def list_notes():
        store._ensure_legacy_notes()
        provider = pipe.polish_provider_status()
        rows = store.index.list_note_summary_rows()
        out: list[NoteView] = []
        for note_id, cached in rows:
            if cached is not None:
                cached["cleanup_provider_available"] = bool(provider.get("available", True))
                cached["cleanup_cooldown_seconds"] = int(
                    provider.get("cooldown_remaining_seconds") or 0
                )
                out.append(NoteView.model_validate(cached))
            else:
                try:
                    out.append(note_view(note_id))
                except FileNotFoundError:
                    store.index.delete_note(note_id)
        return out

    @app.post("/api/notes")
    def create_note(body: NoteCreate):
        note = store.create_note(
            body.title,
            privacy_scope=body.privacy_scope,
            capture_mode=body.capture_mode,
            source_device=body.source_device,
        )
        return note_view(note.id, include_turns=True)

    @app.patch("/api/notes/{note_id}/meta")
    def update_note_meta(note_id: str, body: NoteMetaUpdate):
        try:
            store.update_note_meta(
                note_id,
                title=body.title,
                privacy_scope=body.privacy_scope,
            )
            return note_view(note_id, include_turns=True)
        except FileNotFoundError:
            raise HTTPException(404, "Note not found")

    @app.get("/api/notes/{note_id}")
    def get_note(note_id: str):
        try:
            return note_view(note_id, include_turns=True)
        except FileNotFoundError:
            raise HTTPException(404, "Note not found")

    @app.patch("/api/notes/{note_id}")
    def update_note_final(note_id: str, body: NoteFinalUpdate):
        try:
            text, revision = store.update_note_final(
                note_id,
                body.base_revision,
                body.base_text,
                body.text,
            )
            return {"id": note_id, "final_text": text, "final_revision": revision}
        except FileNotFoundError:
            raise HTTPException(404, "Note not found")
        except NoteRevisionConflict as exc:
            raise HTTPException(
                409,
                {
                    "message": str(exc),
                    "final_text": exc.text,
                    "final_revision": exc.revision,
                },
            )

    @app.post("/api/notes/{note_id}/turns")
    async def create_note_turn(note_id: str, file: UploadFile = File(...)):
        payload = await file.read()
        tmp = store.events_path / "_incoming"
        tmp.mkdir(exist_ok=True)
        incoming = tmp / f"{uuid4()}-{file.filename or 'audio.webm'}"
        incoming.write_bytes(payload)
        try:
            event_id = pipe.ingest_audio(
                payload,
                file.filename or "audio.webm",
                incoming,
                note_id=note_id,
            )
            return turn_view(event_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Note not found")
        except Exception as exc:
            raise HTTPException(400, public_client_message(exc, AUDIO_STORE_FAILURE)) from exc
        finally:
            incoming.unlink(missing_ok=True)

    @app.get("/api/notes/{note_id}/turns/{event_id}")
    def get_note_turn(note_id: str, event_id: str):
        try:
            note = store.get_note(note_id)
            if event_id not in note.turn_ids:
                raise FileNotFoundError(event_id)
            return turn_view(event_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Turn not found")

    @app.patch("/api/events/{event_id}/drafts/{branch}")
    def update_turn_draft(
        event_id: str,
        branch: str,
        body: TurnDraftUpdate,
    ):
        try:
            store.write_turn_draft(event_id, branch, body.text)
            return turn_view(event_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Turn not found")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/notes/{note_id}/copy")
    def copy_note(note_id: str):
        try:
            return store.record_note_copy(note_id)
        except FileNotFoundError:
            raise HTTPException(404, "Note not found")

    @app.delete("/api/notes/{note_id}")
    def delete_note(note_id: str):
        try:
            store.delete_note(note_id)
        except FileNotFoundError:
            raise HTTPException(404, "Note not found")
        return {"ok": True}

    @app.get("/api/events")
    def list_events():
        return [
            view(e.id)
            for e in store.list_events()
            if e.kind in {"note", "note_turn"}
        ]

    @app.get("/api/sessions")
    def list_sessions():
        provider = pipe.polish_provider_status()
        rows = store.index.list_session_summary_rows()
        out: list[SessionView] = []
        for session_id, cached in rows:
            if cached is not None:
                cached["cleanup_provider_available"] = bool(provider.get("available", True))
                cached["cleanup_cooldown_seconds"] = int(
                    provider.get("cooldown_remaining_seconds") or 0
                )
                cached["cleanup_provider_detail"] = provider.get("last_detail")
                out.append(SessionView.model_validate(cached))
            else:
                try:
                    out.append(session_view(session_id))
                except FileNotFoundError:
                    store.index.delete_session(session_id)
        return out

    @app.post("/api/sessions")
    def create_session(body: SessionCreate):
        session = store.create_session(
            course=body.course,
            title=body.title,
            privacy_scope=body.privacy_scope,
            capture_mode=body.capture_mode,
            source_device=body.source_device,
        )
        return session_view(session.id)

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str):
        try:
            return session_view(session_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    @app.patch("/api/sessions/{session_id}")
    def update_session_text(session_id: str, body: SessionPatch):
        try:
            store.patch_session(session_id, **body.model_dump())
            return session_view(session_id, include_text=True)
        except SessionRevisionConflict as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    @app.post("/api/sessions/{session_id}/copy")
    def copy_session(session_id: str, body: CopyPayload):
        try:
            return store.record_session_copy(session_id, body.text)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    @app.post("/api/sessions/{session_id}/end")
    def end_session(session_id: str, body: SessionEnd | None = None):
        try:
            store.end_session(session_id, body.expected_chunk_count if body else None)
            return session_view(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    @app.post("/api/sessions/{session_id}/transcript-path")
    def session_transcript_path(session_id: str):
        """Refresh the session-level full ASR transcript file and return its path."""
        try:
            return store.materialize_session_raw_transcript(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    @app.post("/api/sessions/{session_id}/reopen")
    def reopen_session(session_id: str):
        try:
            store.reopen_session(session_id)
            return session_view(session_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    @app.post("/api/sessions/{session_id}/retry-polish")
    def retry_session_polish(session_id: str):
        try:
            session = store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        for event_id in session.chunk_ids:
            event = store.get(event_id)
            suspect = polish_quality_issue(store.read_raw_transcript(event_id) or '', store.current_polished_transcript(event_id) or '')
            if event.polish_status not in {'pending', 'running'} and (suspect or event.polish_status == 'failed'):
                try:
                    pipe.retry_polish(event_id)
                except Exception:
                    continue
        return session_view(session_id, include_text=True)

    @app.post('/api/sessions/{session_id}/retry-transcription')
    def retry_session_transcription(session_id: str):
        try:
            session = store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, 'Session not found')
        for event_id in session.chunk_ids:
            if store.get(event_id).asr_status == 'failed':
                pipe.retry_asr(event_id)
        return session_view(session_id, include_text=True)

    @app.post("/api/sessions/{session_id}/questions")
    def draft_session_question(session_id: str, body: QuestionRequest):
        from datetime import datetime, timezone

        from speech_tool.question import draft_question, relevant_context_indices

        try:
            session = store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        source_chunks = store.session_chunks(session_id)
        confusion = body.confusion.strip() or store.read_listener_notes(session_id)

        def lecture_context_text(event) -> str:
            raw = store.read_raw_transcript(event.id) or ""
            # Mic noise stays in the raw file. It is not lecture context.
            if is_noise_transcript(raw, event.duration_seconds or 0):
                return ""
            return raw

        context_source = "Selected lecture anchor"
        if body.anchor_chunk_id:
            ids = [e.id for e in source_chunks]
            if body.anchor_chunk_id not in ids:
                raise HTTPException(400, "Question anchor belongs to another lecture")
            source_chunks = source_chunks[max(0, ids.index(body.anchor_chunk_id) - 1):ids.index(body.anchor_chunk_id) + 1]
        else:
            indices, context_source = relevant_context_indices(
                [lecture_context_text(event) for event in source_chunks], confusion)
            source_chunks = [source_chunks[i] for i in indices]
        lecture = "\n\n".join(
            text for event in source_chunks if (text := lecture_context_text(event).strip())
        )
        if body.lecture_excerpt.strip():
            lecture = body.lecture_excerpt[:6000]
            source_chunks = []  # Editable selected text has no exact raw-event attribution.
            context_source = "Selected lecture text"
        previous_saved_question = store.latest_question(session_id)
        if not body.use_context:
            lecture, source_chunks, context_source = "", [], "Your question only"
        request_id = str(uuid4())
        started = time.monotonic()
        logger = logging.getLogger("speech_tool.questions")
        log_event(
            logger,
            logging.INFO,
            "question started",
            stage="question",
            session_id=session_id,
            request_id=request_id,
            result="started",
        )
        try:
            result = draft_question(
                confusion=confusion,
                lecture=lecture,
                memory="",
                prior_question=body.prior_question,
                refine=body.refine,
                polisher=pipe.polisher,
                mode=body.mode,
            )
        except ValueError as exc:
            log_event(
                logger,
                logging.WARNING,
                "question invalid",
                stage="question",
                session_id=session_id,
                request_id=request_id,
                result="invalid",
                error=str(exc),
            )
            raise HTTPException(400, str(exc))
        except Exception as exc:
            log_event(
                logger,
                logging.ERROR,
                "question failed",
                stage="question",
                session_id=session_id,
                request_id=request_id,
                elapsed_s=time.monotonic() - started,
                result="error",
                error=str(exc),
                exc_info=True,
            )
            raise HTTPException(502, f"Question generation failed (reference {request_id})")
        if result.version in {
            "timeout",
            "error",
            "empty",
            "provider_unavailable",
            "model_unavailable",
        } or not result.text.strip():
            log_event(
                logger,
                logging.WARNING,
                f"question {result.version}",
                stage="question",
                session_id=session_id,
                request_id=request_id,
                elapsed_s=time.monotonic() - started,
                model=result.model,
                result=result.version,
                error=getattr(result, "detail", None),
            )
            provider_down = result.version in {"provider_unavailable", "model_unavailable"}
            raise HTTPException(
                504 if result.version == "timeout" else 502,
                (
                    "Question helper is unavailable right now"
                    if provider_down
                    else (
                        "AI took too long"
                        if result.version == "timeout"
                        else "AI did not return a usable question"
                    )
                )
                + f" (reference {request_id})",
            )
        log_event(
            logger,
            logging.INFO,
            "question ready",
            stage="question",
            session_id=session_id,
            request_id=request_id,
            elapsed_s=time.monotonic() - started,
            model=result.model,
            result="ok",
        )
        activity_log.record(
            name="question_crafted",
            kind="action",
            source="server",
            level="info",
            session_id=session_id,
            meta={
                "mode": body.mode,
                "used_context": bool(body.use_context),
                "has_anchor": bool(body.anchor_chunk_id),
                "has_refine": bool((body.refine or "").strip()),
                "model": result.model,
                "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            },
        )
        return store.append_question(
            session_id,
            {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "session_id": session_id,
                "source_event_ids": [e.id for e in source_chunks],
                "lecture_excerpt": body.lecture_excerpt,
                "confusion": confusion,
                "refine": body.refine,
                "question": result.text,
                "model": result.model,
                "version": result.version,
                "context_source": context_source,
                "mode": body.mode,
                "request_id": request_id,
                "elapsed_seconds": round(time.monotonic() - started, 2),
                "display": not body.preserve_draft and store.latest_question(session_id) == previous_saved_question,
            },
        )

    @app.post("/api/sessions/{session_id}/questions/edit")
    def save_question_edit(session_id: str, body: CopyPayload):
        from datetime import datetime, timezone
        try:
            return store.append_question(session_id, {"question": body.text, "source": "user_edit",
                "created_at": datetime.now(timezone.utc).isoformat(), "session_id": session_id})
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")

    def _session_speech_segments(session_id: str) -> list[str]:
        segments: list[str] = []
        for event in store.session_chunks(session_id):
            raw = (store.read_raw_transcript(event.id) or "").strip()
            if not raw or is_noise_transcript(raw, event.duration_seconds or 0):
                continue
            segments.append(raw)
        return segments

    def _ideas_response_view(session_id: str, state: dict, segments: list[str], *, cached: bool = False) -> dict:
        import hashlib

        full_text = "\n\n".join(segments)
        current_hash = hashlib.sha1(full_text.encode("utf-8")).hexdigest()[:16] if full_text else ""
        prev_chunks = int(state.get("chunk_count") or 0)
        new_chunks = max(0, len(segments) - prev_chunks) if state.get("updated_at") else len(segments)
        has_new = bool(full_text) and (current_hash != (state.get("transcript_hash") or ""))
        return {
            "session_id": session_id,
            "ideas": list(state.get("ideas") or []),
            "updated_at": state.get("updated_at"),
            "model": state.get("model") or "",
            "version": state.get("version") or "",
            "chunk_count": prev_chunks,
            "current_speech_chunks": len(segments),
            "new_speech_chunks": new_chunks if has_new else 0,
            "has_new_transcript": has_new,
            "cached": cached,
        }

    @app.get("/api/sessions/{session_id}/question-ideas")
    def get_session_question_ideas(session_id: str):
        try:
            store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        segments = _session_speech_segments(session_id)
        state = store.read_question_ideas(session_id)
        return _ideas_response_view(session_id, state, segments, cached=True)

    @app.post("/api/sessions/{session_id}/question-ideas")
    def propose_session_question_ideas(session_id: str, body: QuestionIdeasRequest):
        from datetime import datetime, timezone
        import hashlib

        from speech_tool.question import propose_question_ideas

        try:
            session = store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        if session.privacy_scope == "private":
            raise HTTPException(
                400,
                "Private (local only) is enabled for this session. Turn off Private to propose questions with AI.",
            )
        segments = _session_speech_segments(session_id)
        if not segments:
            raise HTTPException(
                400,
                "Wait until at least one spoken segment is transcribed first.",
            )
        full_text = "\n\n".join(segments)
        transcript_hash = hashlib.sha1(full_text.encode("utf-8")).hexdigest()[:16]
        cached_state = store.read_question_ideas(session_id)
        if (
            not body.force
            and cached_state.get("ideas")
            and cached_state.get("transcript_hash") == transcript_hash
        ):
            activity_log.record(
                name="question_ideas_cache_hit",
                kind="metric",
                source="server",
                level="info",
                session_id=session_id,
                meta={"trigger": body.trigger, "speech_chunks": len(segments)},
            )
            return _ideas_response_view(session_id, cached_state, segments, cached=True)

        recent_segments = segments[-6:]
        earlier_segments = segments[:-6]
        recent_transcript = "\n\n".join(recent_segments)
        earlier_transcript = "\n\n".join(earlier_segments)
        existing_questions = [
            str(item.get("question") or "")
            for item in (cached_state.get("ideas") or [])
            if isinstance(item, dict)
        ]
        dismissed_questions = list(cached_state.get("dismissed") or [])
        request_id = str(uuid4())
        started = time.monotonic()
        logger = logging.getLogger("speech_tool.questions")
        log_event(
            logger,
            logging.INFO,
            "question ideas started",
            stage="question_ideas",
            session_id=session_id,
            request_id=request_id,
            trigger=body.trigger,
            speech_chunks=len(segments),
            result="started",
        )
        try:
            result = propose_question_ideas(
                recent_transcript,
                earlier_transcript=earlier_transcript,
                course=session.course or "",
                existing_questions=existing_questions,
                dismissed_questions=dismissed_questions,
                polisher=pipe.polisher,
                count=body.count,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:
            log_event(
                logger,
                logging.ERROR,
                "question ideas failed",
                stage="question_ideas",
                session_id=session_id,
                request_id=request_id,
                elapsed_s=time.monotonic() - started,
                result="error",
                error=str(exc),
                exc_info=True,
            )
            raise HTTPException(502, f"Question proposal failed (reference {request_id})")
        if result.version in {
            "timeout",
            "error",
            "empty",
            "provider_unavailable",
            "model_unavailable",
        } or not result.ideas:
            log_event(
                logger,
                logging.WARNING,
                f"question ideas {result.version}",
                stage="question_ideas",
                session_id=session_id,
                request_id=request_id,
                elapsed_s=time.monotonic() - started,
                model=result.model,
                result=result.version,
                error=result.detail,
            )
            provider_down = result.version in {"provider_unavailable", "model_unavailable"}
            raise HTTPException(
                504 if result.version == "timeout" else 502,
                (
                    "Question helper is unavailable right now"
                    if provider_down
                    else (
                        "AI took too long"
                        if result.version == "timeout"
                        else "AI did not return usable question ideas"
                    )
                )
                + f" (reference {request_id})",
            )
        saved = store.write_question_ideas(
            session_id,
            {
                "ideas": result.ideas,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "chunk_count": len(segments),
                "transcript_hash": transcript_hash,
                "model": result.model,
                "version": result.version,
            },
        )
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        log_event(
            logger,
            logging.INFO,
            "question ideas ready",
            stage="question_ideas",
            session_id=session_id,
            request_id=request_id,
            elapsed_s=time.monotonic() - started,
            model=result.model,
            count=len(result.ideas),
            result="ok",
        )
        activity_log.record(
            name="question_ideas_proposed",
            kind="action",
            source="server",
            level="info",
            session_id=session_id,
            meta={
                "trigger": body.trigger,
                "force": bool(body.force),
                "count": len(result.ideas),
                "speech_chunks": len(segments),
                "model": result.model,
                "elapsed_ms": elapsed_ms,
            },
        )
        return _ideas_response_view(session_id, saved, segments, cached=False)

    @app.delete("/api/sessions/{session_id}/question-ideas/{idea_id}")
    def dismiss_session_question_idea(session_id: str, idea_id: str):
        try:
            store.get_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        updated = store.dismiss_question_idea(session_id, idea_id)
        segments = _session_speech_segments(session_id)
        activity_log.record(
            name="question_idea_dismissed",
            kind="action",
            source="server",
            level="info",
            session_id=session_id,
            meta={"remaining": len(updated.get("ideas") or [])},
        )
        return _ideas_response_view(session_id, updated, segments, cached=True)

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str):
        try:
            store.delete_session(session_id)
        except FileNotFoundError:
            raise HTTPException(404, "Session not found")
        return {"ok": True}

    @app.get("/api/events/{event_id}")
    def get_event(event_id: str):
        try:
            return view(event_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Event not found")

    @app.get("/api/events/{event_id}/audio")
    def get_audio(event_id: str):
        try:
            event = store.get(event_id)
        except FileNotFoundError:
            raise HTTPException(404, "Event not found")
        try:
            path = store.audio_path(event)
        except (ValueError, OSError):
            raise HTTPException(503, "Audio reference is missing or failed integrity verification")
        return FileResponse(path, filename=path.name)

    @app.post("/api/events")
    async def create_event(
        file: UploadFile = File(...),
        append_to: Optional[str] = None,
        note_id: Optional[str] = None,
        session_id: Optional[str] = None,
        chunk_index: Optional[int] = None,
        capture_id: Optional[str] = None,
    ):
        payload = await file.read()
        tmp = store.events_path / "_incoming"
        tmp.mkdir(exist_ok=True)
        incoming = tmp / f"{uuid4()}-{file.filename or 'audio.webm'}"
        incoming.write_bytes(payload)
        try:
            event_id = pipe.ingest_audio(
                payload,
                file.filename or "audio.webm",
                incoming,
                append_to=append_to,
                note_id=note_id,
                session_id=session_id,
                chunk_index=chunk_index,
                capture_id=capture_id,
            )
        except CaptureConflict as exc:
            incoming.unlink(missing_ok=True)
            detail = public_client_message(exc, "This recording conflicts with one already stored")
            activity_log.record(
                name="event_ingest_rejected",
                kind="error",
                source="server",
                level="warning",
                session_id=session_id,
                meta={"status_code": 409, "error_code": type(exc).__name__, "error_detail": detail},
            )
            raise HTTPException(409, detail) from exc
        except Exception as exc:
            incoming.unlink(missing_ok=True)
            detail = public_client_message(exc, AUDIO_STORE_FAILURE)
            activity_log.record(
                name="event_ingest_rejected",
                kind="error",
                source="server",
                level="warning",
                session_id=session_id,
                meta={"status_code": 400, "error_code": type(exc).__name__, "error_detail": detail},
            )
            raise HTTPException(400, detail) from exc
        incoming.unlink(missing_ok=True)
        return view(event_id)

    @app.patch("/api/events/{event_id}")
    def update_text(event_id: str, body: TextUpdate):
        try:
            store.write_edited_transcript(
                event_id,
                body.text,
                transcript_revision=body.transcript_revision,
            )
            return view(event_id, include_text=True)
        except FileNotFoundError:
            raise HTTPException(404, "Event not found")
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/events/{event_id}/copy")
    def copy_event(event_id: str, body: CopyPayload):
        try:
            return store.record_copy_correction(event_id, body.text)
        except FileNotFoundError:
            raise HTTPException(404, "Event not found")
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/events/{event_id}/retry-asr")
    def retry_asr(event_id: str):
        try:
            pipe.retry_asr(event_id)
            return view(event_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/events/{event_id}/retranscribe")
    def retranscribe(event_id: str):
        try:
            pipe.retranscribe(event_id)
            return view(event_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/events/{event_id}/retry-polish")
    def retry_polish(event_id: str):
        try:
            pipe.retry_polish(event_id)
            return view(event_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/events/{event_id}")
    def delete_event(event_id: str):
        try:
            store.delete(event_id)
        except FileNotFoundError:
            raise HTTPException(404, "Event not found")
        return {"ok": True}

    app.state.store = store
    app.state.pipeline = pipe
    return app
