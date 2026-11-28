"""Localhost-only JSON-RPC 2.0 MCP server (stdio) for multi-agent context sharing.

Shared across Antigravity, Cursor, Codex, and Qoder with zero third-party MCP
SDK dependency. Enforces privacy_scope filtering at every read boundary and
automatically syncs global agent rule blocks when preferences change.
"""
from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from speech_tool.agent_sync import sync_agent_rules
from speech_tool.context_hub import ContextHub
from speech_tool.store import EventStore

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "speech-context", "version": "0.1.0"}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_my_profile",
        "description": (
            "Return the user's unified ground-truth style, preferences, and "
            "personal technical glossary from the Personal Context Hub."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "update_my_preference",
        "description": (
            "Update a preference, communication style rule, or glossary term in "
            "the unified Personal Context Hub, commit atomically to Git (for undo), "
            "and immediately sync global rules across Antigravity, Cursor, Codex, and Qoder."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "description": "Markdown section heading (e.g. 'Coding', 'Writing', 'Workflow').",
                },
                "change": {
                    "type": "string",
                    "description": "Concise preference or rule to store.",
                },
                "reason": {
                    "type": "string",
                    "description": "Optional brief context for the Git commit message.",
                },
                "actor": {
                    "type": "string",
                    "description": "Agent name making the update (e.g. 'cursor', 'antigravity', 'codex', 'qoder').",
                },
                "target": {
                    "type": "string",
                    "enum": ["preferences", "style", "glossary"],
                    "description": "Which profile file to update (default: preferences).",
                },
            },
            "required": ["section", "change"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_working_context",
        "description": (
            "Return the compact rolling working context across recent Speech Tool "
            "recordings, ChatGPT imports, and cross-agent notes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_chars": {
                    "type": "integer",
                    "description": "Maximum character budget (default 4500).",
                    "default": 4500,
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "search_context",
        "description": (
            "Search across distilled personal capsules, non-private Speech Tool "
            "lectures/meetings/notes, and imported ChatGPT conversations (supports English & Chinese)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (English or Chinese)."},
                "kinds": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional filter: session, note, capsule, profile, chatgpt.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max results to return (1-25, default 8).",
                    "default": 8,
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_transcript_excerpt",
        "description": (
            "Read a bounded excerpt from a non-private Speech Tool session transcript "
            "or note by ID for progressive disclosure."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_kind": {
                    "type": "string",
                    "enum": ["session", "note", "hub"],
                    "description": "Source type (default: session).",
                    "default": "session",
                },
                "source_id": {
                    "type": "string",
                    "description": "Session ID, note ID, or hub relative path.",
                },
                "start_char": {
                    "type": "integer",
                    "description": "Character offset into the text (default 0).",
                    "default": 0,
                },
                "max_chars": {
                    "type": "integer",
                    "description": "Maximum characters to return (default 3000).",
                    "default": 3000,
                },
            },
            "required": ["source_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "record_context_note",
        "description": (
            "Save a cross-agent handoff note or decision into the unified Personal "
            "Context Hub so Antigravity, Cursor, Codex, and Qoder all see it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short descriptive title."},
                "summary": {"type": "string", "description": "Concise markdown summary of decisions or context."},
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional tags/project slugs.",
                },
                "source_refs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional provenance references (session IDs, commits, etc.).",
                },
                "actor": {
                    "type": "string",
                    "description": "Agent name recording this note (e.g. 'cursor', 'antigravity', 'codex', 'qoder').",
                },
            },
            "required": ["title", "summary"],
            "additionalProperties": False,
        },
    },
]

RESOURCE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "uri": "context://profile",
        "name": "Personal Ground Truth Profile",
        "description": "Unified style, preferences, and glossary",
        "mimeType": "text/markdown",
    },
    {
        "uri": "context://working-context",
        "name": "Working Context",
        "description": "Rolling active context across speech and coding agents",
        "mimeType": "text/markdown",
    },
]


class SpeechContextMcpServer:
    """In-process MCP JSON-RPC dispatcher backed by EventStore + ContextHub."""

    def __init__(
        self,
        store: EventStore,
        hub: ContextHub,
        *,
        sync_targets: dict[str, dict[str, Any]] | None = None,
        enable_rule_sync: bool = True,
    ):
        self.store = store
        self.hub = hub
        self.hub.index = store.index
        self._sync_targets = sync_targets
        self._enable_rule_sync = enable_rule_sync
        self.hub.ensure_initialized()
        self.hub.sync_index(self.store.index)

    def handle_request(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        req_id = message.get("id")
        params = message.get("params") or {}

        # Notifications have no id and expect no response.
        if method == "notifications/initialized" or (req_id is None and str(method).startswith("notifications/")):
            return None

        try:
            if method == "initialize":
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                        },
                        "serverInfo": SERVER_INFO,
                    },
                )
            if method == "ping":
                return self._ok(req_id, {})
            if method == "tools/list":
                return self._ok(req_id, {"tools": TOOL_DEFINITIONS})
            if method == "tools/call":
                name = str(params.get("name") or "")
                args = params.get("arguments") or {}
                if not isinstance(args, dict):
                    return self._err(req_id, -32602, "Tool arguments must be an object")
                payload = self.call_tool(name, args)
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(payload, ensure_ascii=False, indent=2),
                            }
                        ],
                        "isError": False,
                    },
                )
            if method == "resources/list":
                return self._ok(req_id, {"resources": RESOURCE_DEFINITIONS})
            if method == "resources/read":
                uri = str(params.get("uri") or "")
                text = self._read_resource(uri)
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {"uri": uri, "mimeType": "text/markdown", "text": text}
                        ]
                    },
                )
            return self._err(req_id, -32601, f"Method not found: {method}")
        except ValueError as exc:
            if method == "tools/call":
                return self._ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                )
            return self._err(req_id, -32602, str(exc))
        except Exception as exc:
            return self._err(req_id, -32603, f"Internal error: {exc}")

    def _read_resource(self, uri: str) -> str:
        if uri == "context://profile":
            profile = self.hub.read_profile()
            return "\n\n---\n\n".join(
                part.strip() for part in profile.values() if part.strip()
            )
        if uri == "context://working-context":
            return self.hub.get_working_context()
        raise ValueError(f"Unknown resource URI: {uri}")

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_my_profile":
            return self.hub.read_profile()

        if name == "update_my_preference":
            section = str(args.get("section") or "").strip()
            change = str(args.get("change") or "").strip()
            if not section or not change:
                raise ValueError("Both 'section' and 'change' are required")
            result = self.hub.update_preference(
                section=section,
                change=change,
                reason=str(args.get("reason") or ""),
                actor=str(args.get("actor") or "agent"),
                target=str(args.get("target") or "preferences"),
            )
            synced: list[dict[str, Any]] = []
            if self._enable_rule_sync:
                synced = sync_agent_rules(
                    self.hub,
                    targets=self._sync_targets,
                    apply=True,
                )
            return {**result, "synced_agents": synced}

        if name == "get_working_context":
            max_chars = max(500, min(int(args.get("max_chars") or 4500), 12000))
            return {
                "working_context": self.hub.get_working_context(max_chars=max_chars),
                "recent_commits": self.hub.recent_commits(limit=5),
            }

        if name == "search_context":
            query = str(args.get("query") or "")
            kinds = args.get("kinds")
            if kinds is not None and not isinstance(kinds, list):
                raise ValueError("'kinds' must be a list of strings")
            limit = max(1, min(int(args.get("limit") or 8), 25))
            hits = self.store.index.search(
                query,
                kinds=[str(k) for k in kinds] if kinds else None,
                limit=limit,
                exclude_private=True,
            )
            return {"query": query, "count": len(hits), "results": hits}

        if name == "get_transcript_excerpt":
            kind = str(args.get("source_kind") or "session")
            source_id = str(args.get("source_id") or "").strip()
            if not source_id:
                raise ValueError("'source_id' is required")
            start = max(0, int(args.get("start_char") or 0))
            max_chars = max(200, min(int(args.get("max_chars") or 3000), 12000))
            return self._excerpt(kind, source_id, start, max_chars)

        if name == "record_context_note":
            title = str(args.get("title") or "").strip()
            summary = str(args.get("summary") or "").strip()
            if not title or not summary:
                raise ValueError("Both 'title' and 'summary' are required")
            tags = args.get("tags") or []
            refs = args.get("source_refs") or []
            return self.hub.record_context_note(
                title=title,
                summary=summary,
                category="agent_notes",
                tags=[str(t) for t in tags] if isinstance(tags, list) else [],
                source_refs=[str(r) for r in refs] if isinstance(refs, list) else [],
                actor=str(args.get("actor") or "agent"),
            )

        raise ValueError(f"Unknown tool: {name}")

    def _excerpt(
        self, kind: str, source_id: str, start: int, max_chars: int
    ) -> dict[str, Any]:
        if kind == "session":
            try:
                session = self.store.get_session(source_id)
            except FileNotFoundError:
                raise ValueError(f"Session not found: {source_id}")
            if session.privacy_scope == "private":
                raise ValueError("Access denied: session is marked private (local-only)")
            full = (
                self.store.session_polished_text(source_id)
                or self.store.session_raw_text(source_id, skip_noise=True)
            )
            return {
                "source_kind": "session",
                "source_id": source_id,
                "title": session.title,
                "course": session.course,
                "total_chars": len(full),
                "start_char": start,
                "text": full[start : start + max_chars],
            }
        if kind == "note":
            try:
                note = self.store.get_note(source_id)
            except FileNotFoundError:
                raise ValueError(f"Note not found: {source_id}")
            if note.privacy_scope == "private":
                raise ValueError("Access denied: note is marked private (local-only)")
            full, _ = self.store.read_note_final(source_id)
            return {
                "source_kind": "note",
                "source_id": source_id,
                "title": note.title,
                "total_chars": len(full),
                "start_char": start,
                "text": full[start : start + max_chars],
            }
        if kind == "hub":
            rel = source_id.removeprefix("hub:").lstrip("/")
            if ".." in rel.split("/"):
                raise ValueError("Invalid hub path")
            full = self.hub.read_file(rel)
            if not full:
                raise ValueError(f"Hub document not found: {rel}")
            return {
                "source_kind": "hub",
                "source_id": rel,
                "total_chars": len(full),
                "start_char": start,
                "text": full[start : start + max_chars],
            }
        raise ValueError(f"Unsupported source_kind: {kind}")

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    def serve_stdio(
        self,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = self._err(None, -32700, f"Parse error: {exc}")
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue
            if not isinstance(req, dict):
                resp = self._err(None, -32600, "Invalid Request")
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue
            resp = self.handle_request(req)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
