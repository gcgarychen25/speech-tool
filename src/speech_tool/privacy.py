"""Local privacy scrubber and deterministic context-hub publication guard.

All secret/PII scrubbing runs strictly on-device before any text is sent to an
external LLM endpoint (such as OpenCode Go) or committed to the private Git
context hub. Raw secret values are never logged.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath


_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
    r"[\s\S]*?"
    r"-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
)
_CREDENTIAL_TOKEN_RE = re.compile(
    r"(?:"
    r"sk-[A-Za-z0-9_-]{20,}|"
    r"gh[pousr]_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[A-Z0-9]{16}|"
    r"AIza[0-9A-Za-z_-]{35}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r")"
)
_BEARER_RE = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{12,}")
_LITERAL_SECRET_RE = re.compile(
    r"(?i)(\b(?:api[_-]?key|password|passwd|secret|access[_-]?token|auth[_-]?token|private[_-]?token)"
    r"\s*[:=]\s*['\"]?)([A-Za-z0-9_+./~-]{12,})(['\"]?)"
)
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@"
    r"(?!(?:users\.noreply\.github\.com|example\.(?:com|org|net)|localhost)\b)"
    r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_HOME_PATH_RE = re.compile(r"(?:/Users/|/home/)[A-Za-z0-9_.-]+(?:/[^\s'\"`)\]>]*)?")

_HUB_FORBIDDEN_DIRS = {
    "events",
    "audio_archive",
    "runtime",
    "backups",
    ".private",
    ".venv",
    "__pycache__",
}
_HUB_FORBIDDEN_NAMES = {
    "auth.json",
    "credentials.json",
    "token.json",
    "secrets.env",
    "privacy_blocklist.json",
}
_HUB_FORBIDDEN_SUFFIXES = {
    ".wav",
    ".webm",
    ".flac",
    ".mp3",
    ".m4a",
    ".ogg",
    ".opus",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".pem",
    ".key",
    ".p12",
    ".zip",
}


class PrivacyViolationError(ValueError):
    """Raised when a write violates the context-hub privacy boundary."""


@dataclass
class ScrubResult:
    scrubbed_text: str
    redaction_count: int = 0
    categories: list[str] = field(default_factory=list)
    term_placeholders: dict[str, str] = field(default_factory=dict)

    def restore_custom_terms(self, text: str) -> str:
        """Restore non-secret custom placeholder terms if explicitly requested.

        Secrets, keys, emails, and home paths are never stored for restoration.
        """
        restored = text
        for placeholder, original in self.term_placeholders.items():
            restored = restored.replace(placeholder, original)
        return restored


class PrivacyScrubber:
    """Deterministic local scrubber for outbound LLM payloads and hub writes."""

    def __init__(
        self,
        blocklist_terms: list[str] | None = None,
        blocklist_regexes: list[str] | None = None,
    ):
        self.blocklist_terms = [
            term.strip() for term in (blocklist_terms or []) if term and term.strip()
        ]
        self._compiled_regexes: list[re.Pattern[str]] = []
        for pattern in blocklist_regexes or []:
            if pattern and pattern.strip():
                try:
                    self._compiled_regexes.append(re.compile(pattern))
                except re.error:
                    continue

    @classmethod
    def from_file(cls, path: Path | None) -> "PrivacyScrubber":
        if path is None or not path.is_file():
            return cls()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(payload, dict):
            return cls()
        terms = payload.get("terms") if isinstance(payload.get("terms"), list) else []
        regexes = (
            payload.get("regexes") if isinstance(payload.get("regexes"), list) else []
        )
        return cls(
            blocklist_terms=[str(t) for t in terms],
            blocklist_regexes=[str(r) for r in regexes],
        )

    def scrub(self, text: str) -> ScrubResult:
        if not text:
            return ScrubResult(scrubbed_text=text)
        out = text
        count = 0
        categories: list[str] = []
        term_placeholders: dict[str, str] = {}

        def _record(cat: str, delta: int) -> None:
            nonlocal count
            if delta > 0:
                count += delta
                if cat not in categories:
                    categories.append(cat)

        out, n = _PRIVATE_KEY_RE.subn("[REDACTED_PRIVATE_KEY]", out)
        _record("private_key", n)

        out, n = _CREDENTIAL_TOKEN_RE.subn("[REDACTED_SECRET]", out)
        _record("credential_token", n)

        out, n = _BEARER_RE.subn(r"\1[REDACTED_TOKEN]", out)
        _record("bearer_token", n)

        out, n = _LITERAL_SECRET_RE.subn(r"\1[REDACTED_SECRET]\3", out)
        _record("literal_secret", n)

        out, n = _EMAIL_RE.subn("[REDACTED_EMAIL]", out)
        _record("email", n)

        out, n = _HOME_PATH_RE.subn("[REDACTED_PATH]", out)
        _record("home_path", n)

        for idx, term in enumerate(
            sorted(self.blocklist_terms, key=len, reverse=True), start=1
        ):
            placeholder = f"[REDACTED_TERM_{idx}]"
            pattern = re.compile(re.escape(term), re.IGNORECASE)
            out, n = pattern.subn(placeholder, out)
            if n > 0:
                term_placeholders[placeholder] = term
                _record("blocklist_term", n)

        for pattern in self._compiled_regexes:
            out, n = pattern.subn("[REDACTED_CUSTOM]", out)
            _record("blocklist_regex", n)

        return ScrubResult(
            scrubbed_text=out,
            redaction_count=count,
            categories=categories,
            term_placeholders=term_placeholders,
        )


def inspect_hub_path(relative_path: str) -> list[str]:
    """Validate that a relative path is safe for the private Personal Context Hub."""
    issues: list[str] = []
    normalized = relative_path.replace("\\", "/").lstrip("/")
    p = PurePosixPath(normalized)
    if ".." in p.parts or relative_path.startswith(("/", "\\")):
        issues.append("path_traversal")
    if set(p.parts) & _HUB_FORBIDDEN_DIRS:
        issues.append("forbidden_raw_directory")
    if p.name in _HUB_FORBIDDEN_NAMES or (
        p.name.startswith(".env") and p.name != ".env.example"
    ):
        issues.append("forbidden_secret_filename")
    if p.suffix.lower() in _HUB_FORBIDDEN_SUFFIXES:
        issues.append("forbidden_binary_or_audio_suffix")
    return issues


def inspect_hub_content(relative_path: str, content: str) -> list[str]:
    """Check a path + text payload before committing to the Personal Context Hub."""
    issues = inspect_hub_path(relative_path)
    if "\x00" in content:
        issues.append("binary_content")
    if _PRIVATE_KEY_RE.search(content):
        issues.append("private_key")
    if _CREDENTIAL_TOKEN_RE.search(content):
        issues.append("credential_token")
    if _BEARER_RE.search(content):
        issues.append("bearer_token")
    if _LITERAL_SECRET_RE.search(content):
        issues.append("literal_secret")
    if _HOME_PATH_RE.search(content):
        issues.append("home_path")
    return issues


def sanitize_for_hub(
    relative_path: str,
    content: str,
    scrubber: PrivacyScrubber | None = None,
) -> tuple[str, list[str]]:
    """Reject unsafe hub paths and deterministically scrub sensitive content."""
    path_issues = inspect_hub_path(relative_path)
    if path_issues:
        raise PrivacyViolationError(
            f"Refusing to write unsafe hub path {relative_path!r}: {', '.join(path_issues)}"
        )
    if "\x00" in content:
        raise PrivacyViolationError(
            f"Refusing to write binary content to hub path {relative_path!r}"
        )
    active = scrubber or PrivacyScrubber()
    scrubbed = active.scrub(content)
    remaining = inspect_hub_content(relative_path, scrubbed.scrubbed_text)
    if remaining:
        raise PrivacyViolationError(
            f"Privacy guard blocked hub write for {relative_path!r}: {', '.join(remaining)}"
        )
    return scrubbed.scrubbed_text, scrubbed.categories
