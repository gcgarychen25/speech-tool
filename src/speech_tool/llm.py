"""Direct OpenCode Go HTTP LLM client and low-latency polisher.

Calls OpenCode Go's OpenAI-compatible HTTP endpoint directly with persistent
keep-alive connections instead of spawning a new `opencode run` subprocess on
every chunk. Every outbound user message passes through the local
PrivacyScrubber first.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from speech_tool.config import (
    OPENCODE_GO_BASE_URL,
    OPENCODE_GO_DEEP_MODEL,
    OPENCODE_GO_FAST_MODEL,
    POLISH_TIMEOUT_SECONDS,
    privacy_blocklist_path,
)
from speech_tool.logging_setup import log_event
from speech_tool.privacy import PrivacyScrubber
from speech_tool.textnorm import to_simplified

log = logging.getLogger(__name__)


def resolve_opencode_api_key() -> str:
    """Resolve OpenCode Go API key from env or optional local key file."""
    for name in ("OPENCODE_API_KEY", "SPEECH_TOOL_OPENCODE_API_KEY"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    key_file = os.environ.get("SPEECH_TOOL_OPENCODE_KEY_FILE", "").strip()
    if key_file:
        path = Path(key_file).expanduser()
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
    return ""


def _redact_error_text(raw: str, limit: int = 400) -> str:
    compact = " ".join((raw or "").split())
    compact = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", compact)
    compact = re.sub(
        r"(?i)(authorization|api[_-]?key|token)([\"']?\s*[:=]\s*)\S+",
        r"\1\2[redacted]",
        compact,
    )
    compact = re.sub(r"sk-[A-Za-z0-9_-]{16,}", "[redacted]", compact)
    return compact[:limit] + ("…" if len(compact) > limit else "")


@dataclass
class LlmResponse:
    text: str
    model: str
    status: str  # "ok" | "timeout" | "provider_unavailable" | "model_unavailable" | "empty" | "error"
    detail: str | None = None
    elapsed_seconds: float = 0.0
    redaction_count: int = 0
    redaction_categories: tuple[str, ...] = ()


class OpenCodeGoClient:
    """Thread-safe persistent HTTP client for OpenCode Go's OpenAI-compatible API."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        fast_model: str | None = None,
        deep_model: str | None = None,
        scrubber: PrivacyScrubber | None = None,
        blocklist_path: Path | None = None,
        http_client: httpx.Client | None = None,
    ):
        self._explicit_api_key = api_key
        self.base_url = (base_url or OPENCODE_GO_BASE_URL).rstrip("/")
        self.fast_model = fast_model or OPENCODE_GO_FAST_MODEL
        self.deep_model = deep_model or OPENCODE_GO_DEEP_MODEL
        self._explicit_scrubber = scrubber
        self._blocklist_path = blocklist_path
        self._lock = threading.Lock()
        self._client = http_client
        self._owns_client = http_client is None

    def _get_api_key(self) -> str:
        if self._explicit_api_key is not None:
            return self._explicit_api_key.strip()
        return resolve_opencode_api_key()

    def _get_scrubber(self) -> PrivacyScrubber:
        if self._explicit_scrubber is not None:
            return self._explicit_scrubber
        path = self._blocklist_path or privacy_blocklist_path()
        return PrivacyScrubber.from_file(path)

    def _get_client(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(
                    limits=httpx.Limits(
                        max_connections=8, max_keepalive_connections=4
                    ),
                    follow_redirects=True,
                )
            return self._client

    def close(self) -> None:
        with self._lock:
            if self._client is not None and self._owns_client:
                self._client.close()
                self._client = None

    def model_for_tier(self, tier: str) -> str:
        chosen = self.deep_model if tier == "deep" else self.fast_model
        # Strip opencode CLI provider prefix (e.g. "opencode-go/deepseek-v4.1-flash")
        if chosen.startswith("opencode-go/"):
            return chosen.split("/", 1)[1]
        return chosen

    def list_models(self, timeout: float = 10.0) -> list[str]:
        api_key = self._get_api_key()
        if not api_key:
            return []
        headers = {"Authorization": f"Bearer {api_key}"}
        response = self._get_client().get(
            f"{self.base_url}/models", headers=headers, timeout=timeout
        )
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("data") if isinstance(payload, dict) else []
        return [
            str(item["id"])
            for item in rows
            if isinstance(item, dict) and item.get("id")
        ]

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        tier: str = "fast",
        model: str | None = None,
        timeout: float = 20.0,
        temperature: float = 0.1,
        max_tokens: int | None = None,
        scrub: bool = True,
    ) -> LlmResponse:
        chosen_model = model or self.model_for_tier(tier)
        api_key = self._get_api_key()
        if not api_key:
            return LlmResponse(
                text="",
                model=chosen_model,
                status="provider_unavailable",
                detail="OPENCODE_API_KEY is not configured; raw transcript preserved",
            )

        scrubber = self._get_scrubber() if scrub else None
        redaction_count = 0
        categories: list[str] = []
        sanitized_messages: list[dict[str, str]] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if scrubber is not None and role == "user" and content:
                res = scrubber.scrub(content)
                content = res.scrubbed_text
                redaction_count += res.redaction_count
                for cat in res.categories:
                    if cat not in categories:
                        categories.append(cat)
            sanitized_messages.append({"role": role, "content": content})

        body: dict[str, Any] = {
            "model": chosen_model,
            "messages": sanitized_messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        started = time.monotonic()
        try:
            response = self._get_client().post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=body,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            elapsed = time.monotonic() - started
            return LlmResponse(
                text="",
                model=chosen_model,
                status="timeout",
                detail="OpenCode Go request timed out; raw transcript preserved",
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )
        except httpx.HTTPError as exc:
            elapsed = time.monotonic() - started
            return LlmResponse(
                text="",
                model=chosen_model,
                status="provider_unavailable",
                detail=f"OpenCode Go network error: {_redact_error_text(str(exc))}",
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )

        elapsed = time.monotonic() - started
        if response.status_code in {401, 402, 403, 429, 502, 503, 504}:
            return LlmResponse(
                text="",
                model=chosen_model,
                status="provider_unavailable",
                detail=(
                    f"OpenCode Go HTTP {response.status_code}: "
                    f"{_redact_error_text(response.text)}"
                ),
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )
        if response.status_code == 404 or (
            response.status_code == 400
            and "model" in response.text.lower()
            and "not found" in response.text.lower()
        ):
            return LlmResponse(
                text="",
                model=chosen_model,
                status="model_unavailable",
                detail=(
                    f"OpenCode Go model unavailable ({chosen_model}): "
                    f"{_redact_error_text(response.text)}"
                ),
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )
        if response.status_code >= 400:
            return LlmResponse(
                text="",
                model=chosen_model,
                status="error",
                detail=(
                    f"OpenCode Go HTTP {response.status_code}: "
                    f"{_redact_error_text(response.text)}"
                ),
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )

        try:
            payload = response.json()
        except ValueError:
            return LlmResponse(
                text="",
                model=chosen_model,
                status="error",
                detail="OpenCode Go returned invalid JSON",
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )

        text = _extract_chat_text(payload)
        if not text.strip():
            return LlmResponse(
                text="",
                model=chosen_model,
                status="empty",
                detail="OpenCode Go returned empty content; raw transcript preserved",
                elapsed_seconds=elapsed,
                redaction_count=redaction_count,
                redaction_categories=tuple(categories),
            )

        log_event(
            log,
            logging.INFO,
            "opencode_go completion",
            stage="llm",
            model=chosen_model,
            tier=tier,
            elapsed_s=elapsed,
            redactions=redaction_count,
            result="ok",
        )
        return LlmResponse(
            text=text.strip(),
            model=chosen_model,
            status="ok",
            elapsed_seconds=elapsed,
            redaction_count=redaction_count,
            redaction_categories=tuple(categories),
        )


def _extract_chat_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict):
                content = msg.get("content")
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    parts = [
                        str(block.get("text") or "")
                        for block in content
                        if isinstance(block, dict)
                    ]
                    return "".join(parts)
            text = first.get("text")
            if isinstance(text, str):
                return text
    # Anthropic-style fallback
    content = payload.get("content")
    if isinstance(content, list):
        return "".join(
            str(block.get("text") or "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


class OpenCodeGoPolisher:
    """Drop-in Polisher using direct OpenCode Go HTTP + local privacy scrubbing."""

    def __init__(self, client: OpenCodeGoClient | None = None):
        self.client = client or OpenCodeGoClient()

    @property
    def model(self) -> str:
        return self.client.fast_model

    def polish(
        self,
        raw_text: str,
        timeout: float | None = None,
        course: str | None = None,
        previous_tail: str | None = None,
        privacy_scope: str = "shared",
    ):
        from speech_tool.polish import PolishResult, build_polish_prompt

        if not raw_text.strip():
            return PolishResult(text="", model="none", version="no_speech")
        if privacy_scope == "private":
            return PolishResult(
                text=raw_text.strip(),
                model="none",
                version="private_local_only",
                detail="Marked private (local-only); skipped external cleanup",
            )
        limit = POLISH_TIMEOUT_SECONDS if timeout is None else timeout
        prompt = build_polish_prompt(raw_text, course=course, previous_tail=previous_tail)
        resp = self.client.complete(
            [
                {
                    "role": "system",
                    "content": (
                        "You clean ASR transcripts verbatim. Return only the cleaned "
                        "transcript text with no commentary."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            tier="fast",
            timeout=limit,
            temperature=0.1,
            scrub=True,
        )
        if resp.status != "ok":
            return PolishResult(
                text=raw_text.strip(),
                model=resp.model,
                version=resp.status,
                detail=resp.detail,
            )
        cleaned = to_simplified(resp.text.strip())
        if len(raw_text) > 500 and len(cleaned) < len(raw_text) * 0.25:
            return PolishResult(
                text=raw_text.strip(),
                model=resp.model,
                version="error",
                detail="AI cleanup unexpectedly truncated transcript; raw preserved",
            )
        return PolishResult(
            text=cleaned,
            model=resp.model,
            version="opencode_go",
        )
