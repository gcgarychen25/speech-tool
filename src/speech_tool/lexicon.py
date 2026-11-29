from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_LEXICON_PATH = Path(__file__).resolve().parents[2] / "docs" / "asr_lexicon.json"


@lru_cache(maxsize=1)
def load_course_aliases() -> dict[str, tuple[str, ...]]:
    """Load optional personal course aliases from ignored local config or data_dir."""
    from speech_tool.config import data_dir

    candidates = [
        data_dir() / "course_map.json",
        _LEXICON_PATH.with_name("course_map.local.json"),
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        raw_aliases = payload.get("aliases") if isinstance(payload, dict) else None
        if isinstance(raw_aliases, dict):
            parsed: dict[str, tuple[str, ...]] = {}
            for key, vals in raw_aliases.items():
                if isinstance(vals, list):
                    parsed[str(key)] = tuple(str(v).lower() for v in vals if str(v).strip())
                elif isinstance(vals, str) and vals.strip():
                    parsed[str(key)] = (vals.strip().lower(),)
            if parsed:
                return parsed
    return {}


@lru_cache(maxsize=1)
def load_lexicon() -> list[dict]:
    if not _LEXICON_PATH.exists():
        return []
    local = _LEXICON_PATH.with_name("asr_lexicon.local.json")
    data = json.loads((local if local.exists() else _LEXICON_PATH).read_text(encoding="utf-8"))
    return list(data.get("entries") or [])


NOTE_PROMPT = (
    "Mandarin in Simplified Chinese mixed with English. "
    "Terms: Whisper, ASR, CUDA, KV cache, DeepSeek."
)
NOTE_CONTEXT_TERMS = "Whisper ASR CUDA KV cache DeepSeek"


def course_key(course: str) -> str:
    value = re.sub(r"[^a-z0-9]", "", course.lower())
    for key, aliases in load_course_aliases().items():
        if any(alias in value for alias in aliases):
            return key
    return value


def course_entries(course: str | None):
    if course is None:  # Legacy callers can still inspect the whole glossary.
        return load_lexicon()
    key = course_key(course)
    return [entry for entry in load_lexicon() if key and course_key(entry.get("course", "")) == key]


def _intended_terms(course: str | None = None, limit: int = 36) -> list[str]:
    intended: list[str] = []
    seen: set[str] = set()
    for entry in course_entries(course):
        term = str(entry.get("intended") or "").strip()
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        intended.append(term)
        if len(intended) >= limit:
            break
    return intended


def whisper_initial_prompt(kind: str | None = None, course: str | None = None) -> str:
    if kind != "lecture_chunk":
        return NOTE_PROMPT
    intended = _intended_terms(course)
    if not intended:
        return "Lecture in English and Simplified Chinese."
    return (
        "Lecture in English and Simplified Chinese. Technical terms: "
        + ", ".join(intended)
        + "."
    )


def qwen_asr_context(kind: str | None = None, course: str | None = None) -> str:
    """Compact domain vocabulary for mlx-qwen3-asr `context` (system prompt)."""
    if kind != "lecture_chunk":
        return NOTE_CONTEXT_TERMS
    return " ".join(_intended_terms(course))


def polish_lexicon_block(course: str | None = None) -> str:
    lines = []
    for entry in course_entries(course):
        heard = str(entry.get("heard") or "").strip()
        intended = str(entry.get("intended") or "").strip()
        if heard and intended and heard.lower() != intended.lower():
            context = entry.get("context")
            lines.append(f"- {heard} → {intended}" + (f" (only {context})" if context else ""))
    if not lines:
        return ""
    return (
        "Possible ASR confusions — correct only when the surrounding meaning supports it:\n"
        + "\n".join(lines)
        + "\n\n"
    )
