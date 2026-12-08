"""Active deployment activity and error telemetry for Speech Tool.

Writes privacy-safe, structured JSONL records to
``<data-dir>/runtime/logs/deployment_activity.jsonl`` (rotating, local-only,
never committed to Git). Records user actions, browser/server errors,
recording/ASR quality outcomes, and release deployments so product iteration
can be grounded in real usage and failure hotspots.

Privacy boundary:
- Never stores transcripts, notes, questions, search queries, course/session
  titles, prompts, credentials, or user home directory names.
- Allowlists scalar metadata values, strips blocked content keys, redacts
  token-like values, and scrubs home paths before writing.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from speech_tool.logging_setup import detect_release_info, log_event, logs_dir, redact

ACTIVITY_LOG_NAME = "deployment_activity.jsonl"
ACTIVITY_MAX_BYTES = 5 * 1024 * 1024
ACTIVITY_BACKUPS = 10

_VALID_SOURCES = {"client", "server", "pipeline", "deploy"}
_VALID_KINDS = {"action", "error", "deploy", "metric"}
_VALID_LEVELS = {"info", "warning", "error"}
_NAME_RE = re.compile(r"[^a-z0-9_.:-]+")
_HOME_PATH_RE = re.compile(r"/(?:Users|home)/[^/\s\"']+")
_CALENDAR_TITLE_RE = re.compile(r"(?i)(course from calendar\s*[·:-]\s*).*$")
_UUID_SEG_RE = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)

# Keys that could carry personal text or credentials are dropped unconditionally.
_BLOCKED_META_KEYS = {
    "text",
    "transcript",
    "raw_transcript",
    "polished_transcript",
    "display_text",
    "notes",
    "listener_notes",
    "final_text",
    "question",
    "suggested_question",
    "confusion",
    "refine",
    "refinement",
    "query",
    "search",
    "course",
    "title",
    "prompt",
    "body",
    "content",
    "snippet",
    "excerpt",
    "lecture_excerpt",
    "authorization",
    "cookie",
    "token",
    "api_key",
    "secret",
    "password",
    "passwd",
}

_MAX_META_KEYS = 16
_MAX_STRING_LEN = 200


def _sanitize_name(value: str, fallback: str = "unknown") -> str:
    cleaned = _NAME_RE.sub("_", (value or "").strip().lower()).strip("_")
    return cleaned[:64] or fallback


def _sanitize_text(value: str, max_len: int = _MAX_STRING_LEN) -> str:
    text = redact(value or "")
    text = _HOME_PATH_RE.sub("<home>", text)
    text = _CALENDAR_TITLE_RE.sub(r"\1[redacted]", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def normalize_api_path(path: str) -> str:
    """Replace UUID path segments with {id} so API routes group cleanly."""
    clean = (path or "/").split("?", 1)[0]
    clean = _UUID_SEG_RE.sub("/{id}", clean)
    return _sanitize_text(clean, max_len=120)


def sanitize_meta(meta: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only bounded, privacy-safe scalar metadata fields."""
    if not isinstance(meta, dict):
        return {}
    out: dict[str, Any] = {}
    for raw_key, value in meta.items():
        if len(out) >= _MAX_META_KEYS:
            break
        key = _sanitize_name(str(raw_key), fallback="")
        if not key or key in _BLOCKED_META_KEYS:
            continue
        if value is None or isinstance(value, bool):
            out[key] = value
        elif isinstance(value, int):
            out[key] = value
        elif isinstance(value, float):
            out[key] = round(value, 3)
        elif isinstance(value, str):
            sanitized = _sanitize_text(value)
            if sanitized:
                out[key] = sanitized
    return out


def _sanitize_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s or len(s) > 64 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", s):
        return None
    return s


class DeploymentLog:
    """Thread-safe rotating JSONL logger for active deployment actions and errors."""

    def __init__(
        self,
        log_dir: Path | None = None,
        *,
        max_bytes: int = ACTIVITY_MAX_BYTES,
        backups: int = ACTIVITY_BACKUPS,
        mirror_to_logger: bool = True,
    ) -> None:
        self._explicit_dir = Path(log_dir) if log_dir is not None else None
        self.max_bytes = max_bytes
        self.backups = backups
        self.mirror_to_logger = mirror_to_logger
        self._lock = threading.Lock()
        self._release_info: dict[str, str] | None = None

    @property
    def directory(self) -> Path:
        if self._explicit_dir is not None:
            self._explicit_dir.mkdir(parents=True, exist_ok=True)
            return self._explicit_dir
        return logs_dir()

    @property
    def path(self) -> Path:
        return self.directory / ACTIVITY_LOG_NAME

    def _release(self) -> dict[str, str]:
        if self._release_info is None:
            self._release_info = detect_release_info()
        return self._release_info

    def _rotate_if_needed(self, target: Path) -> None:
        try:
            if not target.exists() or target.stat().st_size < self.max_bytes:
                return
        except OSError:
            return
        for idx in range(self.backups - 1, 0, -1):
            src = target.with_name(f"{target.name}.{idx}")
            dst = target.with_name(f"{target.name}.{idx + 1}")
            if src.exists():
                try:
                    src.replace(dst)
                except OSError:
                    pass
        try:
            target.replace(target.with_name(f"{target.name}.1"))
        except OSError:
            pass

    def record(
        self,
        *,
        name: str,
        kind: str = "action",
        source: str = "server",
        level: str = "info",
        session_id: str | None = None,
        event_id: str | None = None,
        meta: dict[str, Any] | None = None,
        release_id: str | None = None,
        git_commit: str | None = None,
        ts: str | None = None,
    ) -> dict[str, Any]:
        rel = self._release()
        clean_source = source if source in _VALID_SOURCES else "server"
        clean_kind = kind if kind in _VALID_KINDS else "action"
        clean_level = level if level in _VALID_LEVELS else ("error" if clean_kind == "error" else "info")
        entry: dict[str, Any] = {
            "ts": ts or datetime.now(timezone.utc).isoformat(),
            "release_id": _sanitize_id(release_id) or rel.get("release_id", "dev"),
            "git_commit": _sanitize_id(git_commit) or rel.get("git_commit", "unknown"),
            "source": clean_source,
            "kind": clean_kind,
            "name": _sanitize_name(name),
            "level": clean_level,
            "session_id": _sanitize_id(session_id),
            "event_id": _sanitize_id(event_id),
            "meta": sanitize_meta(meta),
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._lock:
            target = self.path
            self._rotate_if_needed(target)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(line)
        if self.mirror_to_logger and clean_level in {"warning", "error"}:
            logger = logging.getLogger("speech_tool.telemetry")
            py_level = logging.ERROR if clean_level == "error" else logging.WARNING
            log_event(
                logger,
                py_level,
                f"{clean_source} {entry['name']}",
                stage=f"telemetry.{clean_source}",
                kind=clean_kind,
                release=entry["release_id"],
                session_id=entry["session_id"],
                event_id=entry["event_id"],
                error_code=entry["meta"].get("error_code"),
                error_detail=entry["meta"].get("error_detail"),
                status_code=entry["meta"].get("status_code"),
                route=entry["meta"].get("route"),
            )
        return entry

    def _log_files_chronological(self) -> list[Path]:
        target = self.path
        files: list[Path] = []
        for idx in range(self.backups, 0, -1):
            rotated = target.with_name(f"{target.name}.{idx}")
            if rotated.is_file():
                files.append(rotated)
        if target.is_file():
            files.append(target)
        return files

    def iter_entries(
        self,
        *,
        since: datetime | None = None,
        release_id: str | None = None,
        kind: str | None = None,
        level: str | None = None,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for file_path in self._log_files_chronological():
            try:
                text = file_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for raw_line in text.splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    item = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(item, dict):
                    continue
                if release_id and item.get("release_id") != release_id:
                    continue
                if kind and item.get("kind") != kind:
                    continue
                if level and item.get("level") != level:
                    continue
                if source and item.get("source") != source:
                    continue
                if since is not None:
                    ts_raw = item.get("ts")
                    if not isinstance(ts_raw, str):
                        continue
                    try:
                        parsed = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=timezone.utc)
                        if parsed < since:
                            continue
                    except ValueError:
                        continue
                entries.append(item)
        return entries

    def recent(
        self,
        *,
        limit: int = 50,
        kind: str | None = None,
        level: str | None = None,
        source: str | None = None,
        release_id: str | None = None,
    ) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        items = self.iter_entries(
            kind=kind, level=level, source=source, release_id=release_id
        )
        return items[-bounded:]

    def summarize(
        self,
        *,
        days: float = 7.0,
        release_id: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        since = now - timedelta(days=max(0.01, float(days)))
        entries = self.iter_entries(since=since, release_id=release_id)

        deployments: list[dict[str, Any]] = []
        actions: Counter[str] = Counter()
        actions_by_source: Counter[str] = Counter()
        audio_sources: Counter[str] = Counter()
        asr_outcomes: Counter[str] = Counter()
        error_groups: dict[tuple[str, str, str], dict[str, Any]] = {}
        releases_seen: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"events": 0, "actions": 0, "errors": 0, "first_seen": None, "last_seen": None}
        )

        for item in entries:
            rel = str(item.get("release_id") or "unknown")
            ts = str(item.get("ts") or "")
            kind = str(item.get("kind") or "")
            source = str(item.get("source") or "")
            name = str(item.get("name") or "")
            level = str(item.get("level") or "info")
            meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}

            rel_stat = releases_seen[rel]
            rel_stat["events"] += 1
            if rel_stat["first_seen"] is None or ts < rel_stat["first_seen"]:
                rel_stat["first_seen"] = ts
            if rel_stat["last_seen"] is None or ts > rel_stat["last_seen"]:
                rel_stat["last_seen"] = ts

            if kind == "deploy":
                if meta.get("role") == "retention":
                    continue
                deployments.append(
                    {
                        "ts": ts,
                        "name": name,
                        "release_id": rel,
                        "git_commit": item.get("git_commit"),
                        "meta": meta,
                    }
                )
            elif kind == "action":
                rel_stat["actions"] += 1
                actions[name] += 1
                actions_by_source[f"{source}:{name}"] += 1
                if name == "record_start" and meta.get("audio_source"):
                    audio_sources[str(meta["audio_source"])] += 1
            elif kind == "metric":
                if name == "asr_completed" and meta.get("outcome"):
                    asr_outcomes[str(meta["outcome"])] += 1

            if kind == "error" or level == "error":
                detail_raw = str(meta.get("error_detail") or "")
                if name == "capture_notice" and detail_raw.lower().startswith("course from calendar"):
                    continue
                rel_stat["errors"] += 1
                signature = str(
                    meta.get("error_code")
                    or meta.get("status_code")
                    or meta.get("route")
                    or meta.get("error_detail")
                    or "-"
                )
                key = (source, name, signature)
                group = error_groups.get(key)
                if group is None:
                    group = {
                        "source": source,
                        "name": name,
                        "signature": signature,
                        "sample_detail": meta.get("error_detail") or meta.get("route") or "",
                        "count": 0,
                        "releases": set(),
                        "first_seen": ts,
                        "last_seen": ts,
                    }
                    error_groups[key] = group
                group["count"] += 1
                group["releases"].add(rel)
                if ts > group["last_seen"]:
                    group["last_seen"] = ts

        top_errors = sorted(
            (
                {
                    **g,
                    "releases": sorted(g["releases"]),
                }
                for g in error_groups.values()
            ),
            key=lambda g: (-g["count"], g["last_seen"]),
        )[:25]

        current = self._release()
        return {
            "window_days": days,
            "generated_at": now.isoformat(),
            "active_release": current,
            "log_path": str(self.path),
            "total_events": len(entries),
            "deployments": deployments[-20:],
            "releases": dict(releases_seen),
            "top_actions": [
                {"name": name, "count": count} for name, count in actions.most_common(30)
            ],
            "recording_sources": dict(audio_sources),
            "asr_outcomes": dict(asr_outcomes),
            "error_hotspots": top_errors,
        }


def format_summary_text(summary: dict[str, Any]) -> str:
    """Render a concise human-readable product iteration digest."""
    rel = summary.get("active_release") or {}
    lines = [
        f"Speech Tool Deployment Log Digest (last {summary.get('window_days', 7):g} days)",
        f"Active release: {rel.get('release_id', 'dev')} (commit {rel.get('git_commit', 'unknown')})",
        f"Events recorded: {summary.get('total_events', 0)}",
    ]

    deployments = summary.get("deployments") or []
    if deployments:
        lines.append("\nDeployments & Starts:")
        for d in deployments[-8:]:
            commit = (d.get("git_commit") or "")[:7]
            lines.append(
                f"  - {d.get('ts', '')[:19]}  {d.get('name')}  release={d.get('release_id')} commit={commit}"
            )

    sources = summary.get("recording_sources") or {}
    asr = summary.get("asr_outcomes") or {}
    if sources or asr:
        lines.append("\nRecording & ASR Funnel:")
        if sources:
            lines.append("  Sources: " + ", ".join(f"{k}={v}" for k, v in sorted(sources.items())))
        if asr:
            lines.append("  ASR chunks: " + ", ".join(f"{k}={v}" for k, v in sorted(asr.items())))

    top_actions = summary.get("top_actions") or []
    if top_actions:
        lines.append("\nTop User Actions:")
        for item in top_actions[:15]:
            lines.append(f"  - {item['name']}: {item['count']}")

    errors = summary.get("error_hotspots") or []
    if errors:
        lines.append("\nError Hotspots (prioritize for iteration):")
        for err in errors[:15]:
            detail = f" — {err['sample_detail']}" if err.get("sample_detail") else ""
            lines.append(
                f"  - [{err['source']}] {err['name']} ({err['signature']}): "
                f"{err['count']}x (last {str(err.get('last_seen', ''))[:19]}){detail}"
            )
    else:
        lines.append("\nError Hotspots: none in this window.")

    return "\n".join(lines)


_default_log: DeploymentLog | None = None


def get_deployment_log(log_dir: Path | None = None) -> DeploymentLog:
    global _default_log
    if log_dir is not None:
        return DeploymentLog(log_dir=log_dir)
    if _default_log is None:
        _default_log = DeploymentLog()
    return _default_log


def record_activity(**kwargs: Any) -> dict[str, Any]:
    """Convenience helper writing to the active DeploymentLog."""
    return get_deployment_log().record(**kwargs)


__all__ = [
    "ACTIVITY_BACKUPS",
    "ACTIVITY_LOG_NAME",
    "ACTIVITY_MAX_BYTES",
    "DeploymentLog",
    "format_summary_text",
    "get_deployment_log",
    "normalize_api_path",
    "record_activity",
    "sanitize_meta",
]
