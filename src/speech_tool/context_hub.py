"""Unified Git-backed Personal Context Hub and post-session distillation.

Stores distilled, scrubbed Markdown context in a private Git workspace (outside
the application source repo) with atomic commits for instant `git revert` undo.
Raw audio, raw unredacted transcripts, and index.sqlite stay strictly local
under Speech Tool's data_dir and are never written here.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from speech_tool.config import context_hub_dir, privacy_blocklist_path
from speech_tool.index import SearchIndex
from speech_tool.llm import OpenCodeGoClient
from speech_tool.logging_setup import log_event
from speech_tool.privacy import PrivacyScrubber, sanitize_for_hub

log = logging.getLogger(__name__)

_HUB_GITIGNORE = """# Strictly keep raw audio, local databases, and secrets out of the hub
*.wav
*.webm
*.flac
*.mp3
*.m4a
*.ogg
*.opus
*.sqlite
*.sqlite3
*.db
.env
.env.*
!.env.example
secrets.*
auth.json
credentials.json
privacy_blocklist.json
.hub_audit.jsonl
.DS_Store
"""

_DEFAULT_STYLE = """# Communication & Writing Style

## General
- Concise, direct, and structured.
"""

_DEFAULT_PREFERENCES = """# Personal Preferences & Ground Truth

## Coding
- Keep changes modular, well-tested, and grounded in existing code invariants.

## Workflow
- Preserve source data; derive indexes and summaries cleanly.
"""

_DEFAULT_GLOSSARY = """# Personal Technical Glossary

- Add recurring domain terms, project names, and preferred spellings here.
"""

_DEFAULT_WORKING_CONTEXT = """# Working Context

_Rolling active context across Speech Tool recordings, ChatGPT imports, and coding agents._
"""

_CAPSULE_CATEGORIES = {"meetings", "lectures", "chatgpt", "agent_notes", "inbox"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(text: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "-", (text or "").strip().lower())
    cleaned = cleaned.strip("-")
    if not cleaned:
        return "note"
    return cleaned[:max_len].strip("-") or "note"


def _yaml_escape(value: str) -> str:
    compact = " ".join((value or "").split())
    return json.dumps(compact, ensure_ascii=False)


class ContextHub:
    """Manages a single unified private Git Personal Context Hub."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        index: SearchIndex | None = None,
        scrubber: PrivacyScrubber | None = None,
        auto_push: bool = False,
    ):
        self.root = (root or context_hub_dir()).expanduser().resolve()
        self.index = index
        self._explicit_scrubber = scrubber
        self.auto_push = auto_push
        self._lock = threading.RLock()

    def _scrubber(self) -> PrivacyScrubber:
        if self._explicit_scrubber is not None:
            return self._explicit_scrubber
        return PrivacyScrubber.from_file(privacy_blocklist_path())

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            check=check,
        )

    def ensure_initialized(self) -> Path:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            for sub in (
                "profile",
                "capsules/meetings",
                "capsules/lectures",
                "capsules/chatgpt",
                "capsules/agent_notes",
                "inbox",
            ):
                (self.root / sub).mkdir(parents=True, exist_ok=True)

            is_new_git = not (self.root / ".git").exists()
            if is_new_git:
                self._git("init")
                # Ensure commits never fail or leak personal email on fresh clones
                name = self._git("config", "--get", "user.name", check=False).stdout.strip()
                email = self._git("config", "--get", "user.email", check=False).stdout.strip()
                if not name:
                    self._git("config", "user.name", "Personal Context Hub")
                if not email:
                    self._git(
                        "config",
                        "user.email",
                        "context-hub@users.noreply.github.com",
                    )

            defaults = {
                ".gitignore": _HUB_GITIGNORE,
                "profile/style.md": _DEFAULT_STYLE,
                "profile/preferences.md": _DEFAULT_PREFERENCES,
                "profile/glossary.md": _DEFAULT_GLOSSARY,
                "working_context.md": _DEFAULT_WORKING_CONTEXT,
            }
            created: list[str] = []
            for rel, content in defaults.items():
                path = self.root / rel
                if not path.exists():
                    path.write_text(content, encoding="utf-8")
                    created.append(rel)

            if created:
                self._git("add", "--", *created)
                status = self._git("status", "--porcelain", "--", *created).stdout.strip()
                if status:
                    self._git(
                        "commit",
                        "-m",
                        "chore(hub): initialize unified personal context hub",
                    )
            return self.root

    def _atomic_write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def write_and_commit(
        self,
        relative_path: str,
        content: str,
        *,
        message: str,
        actor: str = "speech-tool",
        index_kind: str = "capsule",
        index_title: str = "",
        index_tags: str = "",
    ) -> dict[str, Any]:
        """Privacy-check, atomically write, Git-commit, and FTS-index a hub file."""
        self.ensure_initialized()
        clean_rel = relative_path.replace("\\", "/").lstrip("/")
        scrubbed_text, redacted_categories = sanitize_for_hub(
            clean_rel, content, scrubber=self._scrubber()
        )
        with self._lock:
            dest = self.root / clean_rel
            previous = dest.read_text(encoding="utf-8") if dest.exists() else None
            changed = previous != scrubbed_text
            commit_sha = ""
            if changed:
                self._atomic_write(dest, scrubbed_text)
                self._git("add", "--", clean_rel)
                porcelain = self._git(
                    "status", "--porcelain", "--", clean_rel
                ).stdout.strip()
                if porcelain:
                    self._git("commit", "-m", message)
                commit_sha = self._git("rev-parse", "HEAD").stdout.strip()
                self._append_audit(
                    {
                        "at": _now_iso(),
                        "actor": actor,
                        "path": clean_rel,
                        "commit": commit_sha,
                        "message": message,
                        "redacted_categories": redacted_categories,
                    }
                )
                if self.auto_push:
                    self._push_async()
            else:
                rev = self._git("rev-parse", "HEAD", check=False)
                commit_sha = rev.stdout.strip() if rev.returncode == 0 else ""

            if self.index is not None:
                self.index.upsert_document(
                    doc_id=f"hub:{clean_rel}",
                    source_kind=index_kind,
                    source_id=clean_rel,
                    title=index_title or Path(clean_rel).stem,
                    tags=index_tags or index_kind,
                    body=scrubbed_text,
                    privacy_scope="shared",
                    created_at=_now_iso(),
                    snippet_ref=f"hub:{clean_rel}",
                )

            return {
                "path": clean_rel,
                "changed": changed,
                "commit": commit_sha,
                "redacted_categories": redacted_categories,
            }

    def _append_audit(self, row: dict[str, Any]) -> None:
        audit = self.root / ".hub_audit.jsonl"
        with audit.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _push_async(self) -> None:
        remotes = self._git("remote", check=False).stdout.strip()
        if not remotes:
            return

        def _do_push() -> None:
            res = self._git("push", check=False)
            if res.returncode != 0:
                log_event(
                    log,
                    logging.WARNING,
                    "context hub push failed",
                    stage="hub",
                    result="error",
                    error=(res.stderr or res.stdout).strip()[:200],
                )

        threading.Thread(target=_do_push, daemon=True).start()

    def read_file(self, relative_path: str) -> str:
        self.ensure_initialized()
        clean_rel = relative_path.replace("\\", "/").lstrip("/")
        path = self.root / clean_rel
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")

    def read_profile(self) -> dict[str, str]:
        self.ensure_initialized()
        return {
            "style": self.read_file("profile/style.md"),
            "preferences": self.read_file("profile/preferences.md"),
            "glossary": self.read_file("profile/glossary.md"),
        }

    def update_preference(
        self,
        section: str,
        change: str,
        *,
        reason: str = "",
        actor: str = "agent",
        target: str = "preferences",
    ) -> dict[str, Any]:
        """Atomically add/update a preference rule under a markdown section."""
        self.ensure_initialized()
        target_map = {
            "preferences": "profile/preferences.md",
            "style": "profile/style.md",
            "glossary": "profile/glossary.md",
        }
        rel = target_map.get(target, "profile/preferences.md")
        clean_section = " ".join((section or "General").split()).strip("# ") or "General"
        clean_change = " ".join((change or "").split()).lstrip("-* ").strip()
        if not clean_change:
            raise ValueError("Preference change must not be empty")

        current = self.read_file(rel)
        updated = _upsert_markdown_bullet(current, clean_section, clean_change)
        msg = f"chore(profile): update {clean_section} via {actor}"
        if reason.strip():
            msg += f" ({' '.join(reason.split())[:80]})"
        return self.write_and_commit(
            rel,
            updated,
            message=msg,
            actor=actor,
            index_kind="profile",
            index_title=f"Profile · {target}",
            index_tags=f"profile,{target},{clean_section.lower()}",
        )

    def get_working_context(self, *, max_chars: int = 4500) -> str:
        self.ensure_initialized()
        text = self.read_file("working_context.md").strip()
        if len(text) <= max_chars:
            return text
        return text[:max_chars].rstrip() + "\n…(truncated)"

    def append_working_context_entry(
        self,
        *,
        title: str,
        summary: str,
        source_ref: str,
        actor: str = "speech-tool",
        max_entries: int = 12,
    ) -> dict[str, Any]:
        """Prepend a concise rolling working-context bullet and cap total size."""
        self.ensure_initialized()
        current = self.read_file("working_context.md")
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        short_summary = " ".join((summary or "").split())[:280]
        entry = f"- **[{stamp}] {title.strip()}** (`{source_ref}`): {short_summary}"

        existing_entries = [
            line.strip()
            for line in current.splitlines()
            if line.strip().startswith("- **[")
        ]
        deduped = [e for e in existing_entries if f"(`{source_ref}`)" not in e]
        kept = [entry, *deduped][:max_entries]
        body = (
            "# Working Context\n\n"
            "_Rolling active context across Speech Tool recordings, ChatGPT imports, "
            "and coding agents._\n\n"
            + "\n".join(kept)
            + "\n"
        )
        return self.write_and_commit(
            "working_context.md",
            body,
            message=f"chore(working): refresh working context ({source_ref}) via {actor}",
            actor=actor,
            index_kind="working_context",
            index_title="Working Context",
            index_tags="working_context,recent",
        )

    def record_context_note(
        self,
        title: str,
        summary: str,
        *,
        category: str = "agent_notes",
        tags: list[str] | None = None,
        source_refs: list[str] | None = None,
        actor: str = "agent",
        filename_slug: str | None = None,
    ) -> dict[str, Any]:
        """Write a provenance-linked capsule and refresh working_context.md."""
        self.ensure_initialized()
        cat = category if category in _CAPSULE_CATEGORIES else "agent_notes"
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        slug = filename_slug or _slugify(title)
        rel = f"capsules/{cat}/{today}-{slug}.md"
        tag_list = [t.strip() for t in (tags or []) if t and t.strip()]
        ref_list = [r.strip() for r in (source_refs or []) if r and r.strip()]
        frontmatter = (
            "---\n"
            f"title: {_yaml_escape(title)}\n"
            f"category: {cat}\n"
            f"actor: {_yaml_escape(actor)}\n"
            f"created_at: {_now_iso()}\n"
            f"tags: {json.dumps(tag_list, ensure_ascii=False)}\n"
            f"source_refs: {json.dumps(ref_list, ensure_ascii=False)}\n"
            "privacy_scope: shared\n"
            "---\n\n"
            f"# {title.strip()}\n\n"
            f"{summary.strip()}\n"
        )
        commit_res = self.write_and_commit(
            rel,
            frontmatter,
            message=f"feat(context): record {cat} '{title.strip()[:60]}' via {actor}",
            actor=actor,
            index_kind="capsule",
            index_title=title.strip(),
            index_tags=",".join([cat, *tag_list]),
        )
        self.append_working_context_entry(
            title=title.strip(),
            summary=summary.strip(),
            source_ref=rel,
            actor=actor,
        )
        return commit_res

    def distill_session(
        self,
        store,
        session_id: str,
        *,
        llm_client: OpenCodeGoClient | None = None,
    ) -> dict[str, Any]:
        """Distill a non-private Speech Tool session into a compact hub capsule."""
        session = store.get_session(session_id)
        if session.privacy_scope == "private":
            return {
                "skipped": True,
                "reason": "private_local_only",
                "session_id": session_id,
            }
        transcript = (
            store.session_polished_text(session_id)
            or store.session_raw_text(session_id, skip_noise=True)
        ).strip()
        notes = store.read_listener_notes(session_id).strip()
        if not transcript and not notes:
            return {
                "skipped": True,
                "reason": "empty_session",
                "session_id": session_id,
            }

        combined = transcript
        if notes:
            combined = f"Listener notes:\n{notes}\n\nTranscript:\n{transcript}".strip()
        scrubbed = self._scrubber().scrub(combined).scrubbed_text

        distilled = ""
        model_used = "extractive"
        if llm_client is not None:
            prompt = (
                "Distill the following speech recording transcript into a compact, "
                "high-signal personal context capsule in Markdown.\n"
                "Rules:\n"
                "- Preserve the speaker's original language (English / Simplified Chinese / code-switching).\n"
                "- Include short sections: `## Summary`, `## Key Points & Decisions`, "
                "`## Action Items`, and `## Open Questions` (omit empty sections).\n"
                "- Do not invent facts or include filler.\n"
                "- Keep total output concise (under 400 words).\n\n"
                f"<recording course={json.dumps(session.course)} title={json.dumps(session.title)}>\n"
                f"{scrubbed[:16000]}\n"
                "</recording>"
            )
            resp = llm_client.complete(
                [
                    {
                        "role": "system",
                        "content": "You distill transcripts into crisp Markdown capsules.",
                    },
                    {"role": "user", "content": prompt},
                ],
                tier="deep",
                timeout=60.0,
                temperature=0.1,
                scrub=False,  # already scrubbed above
            )
            if resp.status == "ok" and resp.text.strip():
                distilled = resp.text.strip()
                model_used = resp.model

        if not distilled:
            # Deterministic extractive fallback when offline or API key is absent
            excerpt = scrubbed[:1600].strip()
            parts = ["## Summary\n", excerpt]
            if notes:
                parts.extend(["\n\n## Listener Notes\n", self._scrubber().scrub(notes).scrubbed_text[:800]])
            distilled = "".join(parts)

        category = "meetings" if session.capture_mode == "meeting" else "lectures"
        title = (
            f"{session.course} — {session.title}".strip(" —")
            if session.course
            else (session.title or f"Session {session.id[:8]}")
        )
        tags = [t for t in [category, session.course] if t]
        result = self.record_context_note(
            title=title,
            summary=distilled,
            category=category,
            tags=tags,
            source_refs=[f"session:{session.id}"],
            actor=f"speech-tool:{model_used}",
            filename_slug=_slugify(f"{session.id[:8]}-{title}"),
        )
        return {**result, "skipped": False, "model": model_used, "session_id": session_id}

    def revert_commit(self, commit_sha: str) -> dict[str, Any]:
        """Undo a hub commit cleanly using git revert and re-sync the local FTS index."""
        self.ensure_initialized()
        sha = (commit_sha or "").strip()
        if not re.fullmatch(r"[0-9a-fA-F]{6,40}", sha):
            raise ValueError("Invalid commit SHA")
        with self._lock:
            res = self._git("revert", "--no-edit", sha, check=False)
            if res.returncode != 0:
                self._git("revert", "--abort", check=False)
                raise RuntimeError(
                    f"git revert failed: {(res.stderr or res.stdout).strip()[:240]}"
                )
            new_head = self._git("rev-parse", "HEAD").stdout.strip()
            if self.index is not None:
                self.sync_index(self.index)
            return {"reverted": sha, "new_head": new_head}

    def recent_commits(self, limit: int = 10) -> list[dict[str, str]]:
        self.ensure_initialized()
        res = self._git(
            "log",
            f"-n{max(1, min(limit, 50))}",
            "--format=%H%x1f%aI%x1f%s",
            check=False,
        )
        if res.returncode != 0:
            return []
        rows: list[dict[str, str]] = []
        for line in res.stdout.splitlines():
            parts = line.split("\x1f", 2)
            if len(parts) == 3:
                rows.append({"commit": parts[0], "at": parts[1], "subject": parts[2]})
        return rows

    def sync_index(self, index: SearchIndex) -> int:
        """Index all Markdown docs in profile/ and capsules/ into SQLite FTS5."""
        self.ensure_initialized()
        count = 0
        for folder, kind in (
            ("profile", "profile"),
            ("capsules", "capsule"),
        ):
            base = self.root / folder
            if not base.exists():
                continue
            for md in sorted(base.rglob("*.md")):
                rel = md.relative_to(self.root).as_posix()
                text = md.read_text(encoding="utf-8")
                title = md.stem
                for line in text.splitlines():
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
                index.upsert_document(
                    doc_id=f"hub:{rel}",
                    source_kind=kind,
                    source_id=rel,
                    title=title,
                    tags=f"{kind},{md.parent.name}",
                    body=text,
                    privacy_scope="shared",
                    created_at=datetime.fromtimestamp(
                        md.stat().st_mtime, tz=timezone.utc
                    ).isoformat(),
                    snippet_ref=f"hub:{rel}",
                )
                count += 1
        wc = self.root / "working_context.md"
        if wc.is_file():
            index.upsert_document(
                doc_id="hub:working_context.md",
                source_kind="working_context",
                source_id="working_context.md",
                title="Working Context",
                tags="working_context,recent",
                body=wc.read_text(encoding="utf-8"),
                privacy_scope="shared",
                created_at=datetime.fromtimestamp(
                    wc.stat().st_mtime, tz=timezone.utc
                ).isoformat(),
                snippet_ref="hub:working_context.md",
            )
            count += 1
        return count


def _upsert_markdown_bullet(document: str, section: str, bullet_text: str) -> str:
    """Insert a bullet under `## <section>` cleanly, avoiding duplicate entries."""
    lines = document.splitlines()
    heading = f"## {section}"
    bullet = f"- {bullet_text}"

    # Avoid exact case-insensitive duplicate anywhere under the target section
    start_idx = None
    end_idx = len(lines)
    for i, line in enumerate(lines):
        if line.strip().lower() == heading.lower():
            start_idx = i
            continue
        if start_idx is not None and line.startswith("## "):
            end_idx = i
            break

    if start_idx is None:
        base = document.rstrip()
        sep = "\n\n" if base else ""
        return f"{base}{sep}{heading}\n{bullet}\n"

    section_lines = lines[start_idx + 1 : end_idx]
    for existing in section_lines:
        if existing.strip().lower() == bullet.lower():
            return document if document.endswith("\n") else document + "\n"

    insert_at = end_idx
    while insert_at > start_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, bullet)
    return "\n".join(lines).rstrip() + "\n"
