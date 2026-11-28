"""Inbound ChatGPT Data Export (.zip / conversations.json) distiller & memory inbox.

Parses ChatGPT's official export archive strictly locally, scrubs secrets/PII
before any OpenCode Go API call, indexes sanitized conversations into the local
SQLite FTS5 store (so MCP search_context finds past ChatGPT chats immediately),
and optionally distills topic capsules + initial style/preferences into the
unified Private Git Context Hub.
"""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from speech_tool.config import privacy_blocklist_path
from speech_tool.context_hub import ContextHub, _slugify
from speech_tool.index import SearchIndex
from speech_tool.llm import OpenCodeGoClient
from speech_tool.privacy import PrivacyScrubber


@dataclass
class ChatGptTurn:
    role: str
    text: str
    create_time: float = 0.0


@dataclass
class ChatGptConversation:
    id: str
    title: str
    create_time: float
    update_time: float
    turns: list[ChatGptTurn] = field(default_factory=list)

    @property
    def created_iso(self) -> str:
        ts = self.update_time or self.create_time
        if ts and ts > 0:
            return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        return datetime.now(timezone.utc).isoformat()

    def transcript_text(self, max_chars: int = 24000) -> str:
        lines: list[str] = []
        for turn in self.turns:
            prefix = "User" if turn.role == "user" else "Assistant"
            lines.append(f"{prefix}: {turn.text}")
        joined = "\n\n".join(lines)
        if len(joined) > max_chars:
            return joined[:max_chars] + "\n…(truncated)"
        return joined

    def user_only_text(self, max_chars: int = 8000) -> str:
        text = "\n\n".join(t.text for t in self.turns if t.role == "user")
        return text[:max_chars]


def _extract_message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if not isinstance(content, dict):
        return ""
    parts = content.get("parts")
    if isinstance(parts, list):
        chunks: list[str] = []
        for part in parts:
            if isinstance(part, str) and part.strip():
                chunks.append(part.strip())
            elif isinstance(part, dict):
                txt = part.get("text")
                if isinstance(txt, str) and txt.strip():
                    chunks.append(txt.strip())
        return "\n".join(chunks).strip()
    text = content.get("text")
    return text.strip() if isinstance(text, str) else ""


def _parse_single_conversation(raw: dict[str, Any]) -> ChatGptConversation | None:
    conv_id = str(raw.get("id") or raw.get("conversation_id") or "").strip()
    title = str(raw.get("title") or "Untitled Chat").strip()
    create_time = float(raw.get("create_time") or 0.0)
    update_time = float(raw.get("update_time") or create_time or 0.0)
    mapping = raw.get("mapping")
    if not conv_id or not isinstance(mapping, dict):
        return None

    # Walk active branch from current_node back to root when present.
    ordered_nodes: list[dict[str, Any]] = []
    current_node = raw.get("current_node")
    if isinstance(current_node, str) and current_node in mapping:
        seen: set[str] = set()
        cursor: str | None = current_node
        while cursor and cursor not in seen and cursor in mapping:
            seen.add(cursor)
            node = mapping[cursor]
            if isinstance(node, dict):
                ordered_nodes.append(node)
                parent = node.get("parent")
                cursor = parent if isinstance(parent, str) else None
            else:
                break
        ordered_nodes.reverse()
    else:
        ordered_nodes = [
            node for node in mapping.values() if isinstance(node, dict)
        ]
        ordered_nodes.sort(
            key=lambda n: float(((n.get("message") or {}).get("create_time")) or 0.0)
        )

    turns: list[ChatGptTurn] = []
    for node in ordered_nodes:
        msg = node.get("message")
        if not isinstance(msg, dict):
            continue
        author = msg.get("author") or {}
        role = str(author.get("role") or "").lower()
        if role not in {"user", "assistant"}:
            continue
        text = _extract_message_text(msg)
        if not text:
            continue
        ts = float(msg.get("create_time") or 0.0)
        turns.append(ChatGptTurn(role=role, text=text, create_time=ts))

    if not turns:
        return None
    return ChatGptConversation(
        id=conv_id,
        title=title,
        create_time=create_time,
        update_time=update_time,
        turns=turns,
    )


def load_chatgpt_export(export_path: Path) -> list[ChatGptConversation]:
    """Load conversations from an official ChatGPT export .zip or conversations.json."""
    path = export_path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"ChatGPT export not found: {path}")
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            names = [n for n in zf.namelist() if n.endswith("conversations.json")]
            if not names:
                raise ValueError("Archive does not contain conversations.json")
            raw_list = json.loads(zf.read(names[0]).decode("utf-8"))
    else:
        raw_list = json.loads(path.read_text(encoding="utf-8"))

    if not isinstance(raw_list, list):
        raise ValueError("conversations.json must contain a JSON array")

    conversations: list[ChatGptConversation] = []
    for item in raw_list:
        if isinstance(item, dict):
            parsed = _parse_single_conversation(item)
            if parsed is not None:
                conversations.append(parsed)
    conversations.sort(key=lambda c: c.update_time or c.create_time, reverse=True)
    return conversations


def import_chatgpt_export(
    export_path: Path,
    *,
    index: SearchIndex,
    hub: ContextHub,
    llm_client: OpenCodeGoClient | None = None,
    scrubber: PrivacyScrubber | None = None,
    apply: bool = False,
    distill: bool = True,
    since_iso: str | None = None,
    min_turns: int = 2,
    limit: int = 100,
) -> dict[str, Any]:
    """Dry-run or apply an idempotent ChatGPT Data Export import."""
    active_scrubber = scrubber or PrivacyScrubber.from_file(privacy_blocklist_path())
    all_convs = load_chatgpt_export(export_path)

    since_ts = 0.0
    if since_iso:
        parsed_dt = datetime.fromisoformat(since_iso)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
        since_ts = parsed_dt.timestamp()

    eligible: list[ChatGptConversation] = []
    skipped_unchanged = 0
    skipped_filtered = 0
    for conv in all_convs:
        if len(conv.turns) < max(1, min_turns):
            skipped_filtered += 1
            continue
        ts = conv.update_time or conv.create_time
        if since_ts and ts and ts < since_ts:
            skipped_filtered += 1
            continue
        prior = index.get_chatgpt_import(conv.id)
        if prior and abs(float(prior.get("update_time") or 0.0) - float(ts or 0.0)) < 1.0:
            skipped_unchanged += 1
            continue
        eligible.append(conv)

    if limit and limit > 0:
        eligible = eligible[:limit]

    total_chars = sum(len(c.transcript_text()) for c in eligible)
    summary: dict[str, Any] = {
        "mode": "apply" if apply else "dry_run",
        "total_in_export": len(all_convs),
        "eligible": len(eligible),
        "skipped_unchanged": skipped_unchanged,
        "skipped_filtered": skipped_filtered,
        "estimated_chars": total_chars,
        "estimated_tokens": total_chars // 4,
        "sample_titles": [c.title for c in eligible[:10]],
        "indexed": 0,
        "capsules_written": 0,
        "profile_updated": False,
        "redaction_events": 0,
    }
    if not apply or not eligible:
        return summary

    hub.ensure_initialized()
    hub.index = index
    user_samples_for_profile: list[str] = []

    for conv in eligible:
        raw_transcript = conv.transcript_text()
        scrub_res = active_scrubber.scrub(raw_transcript)
        summary["redaction_events"] += scrub_res.redaction_count

        # 1) Always index scrubbed full chat into Mac-local SQLite FTS5
        index.upsert_document(
            doc_id=f"chatgpt:{conv.id}",
            source_kind="chatgpt",
            source_id=conv.id,
            title=conv.title,
            tags="chatgpt",
            body=scrub_res.scrubbed_text,
            privacy_scope="shared",
            created_at=conv.created_iso,
            snippet_ref=f"chatgpt:{conv.id}",
        )
        summary["indexed"] += 1

        user_samples_for_profile.append(
            f"### {conv.title}\n{active_scrubber.scrub(conv.user_only_text(1200)).scrubbed_text}"
        )

        capsule_path = ""
        if distill:
            capsule_body = ""
            actor = "chatgpt-import:extractive"
            if llm_client is not None:
                resp = llm_client.complete(
                    [
                        {
                            "role": "system",
                            "content": (
                                "Distill a past ChatGPT conversation into a concise, "
                                "high-signal personal context capsule in Markdown."
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                "Summarize this conversation in under 250 words with "
                                "sections `## Key Takeaways`, `## Decisions & Preferences`, "
                                "and `## Open Threads` (omit empty sections). Preserve "
                                "English/Simplified Chinese as spoken.\n\n"
                                f"<conversation title={json.dumps(conv.title)}>\n"
                                f"{scrub_res.scrubbed_text[:12000]}\n"
                                "</conversation>"
                            ),
                        },
                    ],
                    tier="deep",
                    timeout=45.0,
                    temperature=0.1,
                    scrub=False,
                )
                if resp.status == "ok" and resp.text.strip():
                    capsule_body = resp.text.strip()
                    actor = f"chatgpt-import:{resp.model}"

            if not capsule_body:
                capsule_body = (
                    "## Key Takeaways\n\n"
                    + scrub_res.scrubbed_text[:1200].strip()
                )

            res = hub.record_context_note(
                title=conv.title,
                summary=capsule_body,
                category="chatgpt",
                tags=["chatgpt"],
                source_refs=[f"chatgpt:{conv.id}"],
                actor=actor,
                filename_slug=_slugify(f"{conv.id[:8]}-{conv.title}"),
            )
            capsule_path = res["path"]
            summary["capsules_written"] += 1

        index.record_chatgpt_import(
            conv.id, conv.update_time or conv.create_time, conv.title, capsule_path
        )

    # Reduce step: synthesize durable style/preferences from imported user turns if LLM is available
    if distill and llm_client is not None and user_samples_for_profile:
        combined_user = "\n\n".join(user_samples_for_profile[:20])[:14000]
        resp = llm_client.complete(
            [
                {
                    "role": "system",
                    "content": (
                        "Extract durable personal communication style and working "
                        "preferences as a JSON object."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Based on the user's messages below, extract ONLY clear, "
                        "repeated personal preferences and communication style rules. "
                        "Return strict JSON: "
                        '{"style": ["..."], "preferences": [{"section": "Coding|Workflow|General", "rule": "..."}]}. '
                        "Keep each list <= 6 concise items. Never invent preferences.\n\n"
                        f"<user_messages>\n{combined_user}\n</user_messages>"
                    ),
                },
            ],
            tier="deep",
            timeout=45.0,
            temperature=0.1,
            scrub=False,
        )
        if resp.status == "ok" and resp.text.strip():
            extracted = _parse_json_object(resp.text)
            if extracted:
                for rule in extracted.get("style") or []:
                    if isinstance(rule, str) and rule.strip():
                        hub.update_preference(
                            "ChatGPT Distilled Style",
                            rule.strip(),
                            reason="bootstrapped from ChatGPT export",
                            actor="chatgpt-import",
                            target="style",
                        )
                        summary["profile_updated"] = True
                for item in extracted.get("preferences") or []:
                    if isinstance(item, dict) and str(item.get("rule") or "").strip():
                        hub.update_preference(
                            str(item.get("section") or "General"),
                            str(item["rule"]).strip(),
                            reason="bootstrapped from ChatGPT export",
                            actor="chatgpt-import",
                            target="preferences",
                        )
                        summary["profile_updated"] = True

    return summary


def ingest_memory_snippet(
    text: str,
    *,
    hub: ContextHub,
    index: SearchIndex,
    title: str = "ChatGPT Memory Snippet",
    source: str = "chatgpt-inbox",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Quickly ingest a pasted ChatGPT memory dump or manual note into the hub."""
    body = (text or "").strip()
    if not body:
        raise ValueError("Snippet text must not be empty")
    hub.index = index
    return hub.record_context_note(
        title=title.strip() or "ChatGPT Memory Snippet",
        summary=body,
        category="inbox",
        tags=tags or ["chatgpt", "inbox"],
        source_refs=[source],
        actor=source,
    )


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(
            line for line in lines if not line.strip().startswith("```")
        ).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None
