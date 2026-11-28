"""Auto-sync managed personal profile blocks & MCP config across coding agents.

Supports Antigravity, Cursor, Codex, and Qoder. Never touches user-authored
instructions outside the fenced `BEGIN/END SPEECH_PERSONAL_PROFILE` markers,
and creates a one-time backup before modifying any existing instruction file.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from speech_tool.config import agent_sync_config_path, context_hub_dir, data_dir
from speech_tool.context_hub import ContextHub

BEGIN_MARKER = "<!-- BEGIN SPEECH_PERSONAL_PROFILE -->"
END_MARKER = "<!-- END SPEECH_PERSONAL_PROFILE -->"


def default_agent_targets(home: Path | None = None) -> dict[str, dict[str, Any]]:
    """Default global rule file locations for Antigravity, Cursor, Codex, Qoder."""
    base = home or Path.home()
    return {
        "antigravity": {
            "enabled": True,
            "rules_path": str(base / ".gemini" / "GEMINI.md"),
            "create_if_parent_exists": True,
        },
        "codex": {
            "enabled": True,
            "rules_path": str(base / ".codex" / "AGENTS.md"),
            "create_if_parent_exists": True,
        },
        "cursor": {
            "enabled": True,
            "rules_path": str(base / ".cursor" / "rules" / "personal-context.mdc"),
            "create_if_parent_exists": True,
        },
        "qoder": {
            "enabled": True,
            "rules_path": str(base / ".qoder" / "rules" / "personal-context.md"),
            "create_if_parent_exists": True,
        },
    }


def load_agent_targets(config_path: Path | None = None) -> dict[str, dict[str, Any]]:
    path = config_path or agent_sync_config_path()
    defaults = default_agent_targets()
    if not path.is_file():
        return defaults
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults
    if not isinstance(loaded, dict):
        return defaults
    targets = loaded.get("targets") if isinstance(loaded.get("targets"), dict) else loaded
    merged = dict(defaults)
    for name, spec in targets.items():
        if isinstance(spec, dict) and spec.get("rules_path"):
            merged[str(name)] = {
                "enabled": bool(spec.get("enabled", True)),
                "rules_path": str(spec["rules_path"]),
                "create_if_parent_exists": bool(spec.get("create_if_parent_exists", True)),
            }
    return merged


def render_managed_block(hub: ContextHub, *, max_chars: int = 3200) -> str:
    """Build the compact, token-bounded personal profile block synced to all agents."""
    profile = hub.read_profile()
    parts = [
        BEGIN_MARKER,
        "## Shared Personal Context & Preferences (Synced via Speech Tool)",
        "",
        "You have access to the local `speech-context` MCP server shared across "
        "Antigravity, Cursor, Codex, and Qoder.",
        "- When the user expresses a lasting style, workflow, or coding preference, "
        "call `update_my_preference` so it immediately syncs to all other agents.",
        "- Call `get_working_context` or `search_context` when past meetings, "
        "lectures, ChatGPT history, or cross-agent notes are relevant.",
        "",
    ]
    body_sections: list[str] = []
    for label, key in (
        ("Style", "style"),
        ("Preferences", "preferences"),
        ("Glossary", "glossary"),
    ):
        text = (profile.get(key) or "").strip()
        if text:
            body_sections.append(f"### {label}\n{text}")
    joined_body = "\n\n".join(body_sections)
    budget = max(400, max_chars - 500)
    if len(joined_body) > budget:
        joined_body = joined_body[:budget].rstrip() + "\n…(use MCP get_my_profile for full text)"
    parts.append(joined_body)
    parts.append(END_MARKER)
    return "\n".join(parts) + "\n"


def splice_managed_block(existing: str, block: str) -> str:
    """Replace ONLY the fenced managed block; preserve all other user content."""
    clean_block = block.strip()
    start = existing.find(BEGIN_MARKER)
    end = existing.find(END_MARKER)
    if start != -1 and end != -1 and end > start:
        end_pos = end + len(END_MARKER)
        before = existing[:start].rstrip()
        after = existing[end_pos:].lstrip("\n")
        pieces = []
        if before:
            pieces.append(before)
        pieces.append(clean_block)
        if after:
            pieces.append(after.rstrip())
        return "\n\n".join(pieces).rstrip() + "\n"
    base = existing.rstrip()
    if not base:
        return clean_block + "\n"
    return f"{base}\n\n{clean_block}\n"


def sync_agent_rules(
    hub: ContextHub,
    *,
    targets: dict[str, dict[str, Any]] | None = None,
    config_path: Path | None = None,
    apply: bool = True,
    backup_dir: Path | None = None,
    create_parents: bool = False,
) -> list[dict[str, Any]]:
    """Sync the managed profile block into every enabled agent's global rules file."""
    resolved_targets = targets if targets is not None else load_agent_targets(config_path)
    block = render_managed_block(hub)
    results: list[dict[str, Any]] = []

    for name, spec in resolved_targets.items():
        if not spec.get("enabled", True):
            results.append({"agent": name, "status": "disabled", "path": spec.get("rules_path")})
            continue
        path = Path(str(spec["rules_path"])).expanduser()
        exists = path.is_file()
        parent_ready = path.parent.exists() or path.parent.parent.exists()
        if not exists and not create_parents and not (
            spec.get("create_if_parent_exists", True) and parent_ready
        ):
            results.append(
                {
                    "agent": name,
                    "status": "skipped_agent_not_installed",
                    "path": str(path),
                }
            )
            continue

        current = path.read_text(encoding="utf-8") if exists else ""
        updated = splice_managed_block(current, block)
        changed = updated != current
        if not apply:
            results.append(
                {
                    "agent": name,
                    "status": "would_update" if changed else "up_to_date",
                    "path": str(path),
                    "changed": changed,
                }
            )
            continue

        if changed:
            path.parent.mkdir(parents=True, exist_ok=True)
            if exists and BEGIN_MARKER not in current:
                bdir = backup_dir or (data_dir() / "backups" / "agent_rules")
                bdir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, bdir / f"{name}-{path.name}.bak")
            tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
            tmp.write_text(updated, encoding="utf-8")
            os.replace(tmp, path)
        results.append(
            {
                "agent": name,
                "status": "updated" if changed else "up_to_date",
                "path": str(path),
                "changed": changed,
            }
        )
    return results


def _default_pythonpath(data_root: Path) -> str:
    current_src = data_root / "runtime" / "current" / "src"
    if current_src.is_dir():
        return str(current_src)
    return str(Path(__file__).resolve().parent.parent)


def build_mcp_server_entry(
    *,
    python_bin: str | None = None,
    data_root: Path | None = None,
    hub_root: Path | None = None,
    pythonpath: str | None = None,
) -> dict[str, Any]:
    """Return a portable stdio MCP server config object for agent clients."""
    py = python_bin or sys.executable
    resolved_data = (data_root or data_dir()).resolve()
    resolved_hub = (hub_root or context_hub_dir()).resolve()
    resolved_pypath = pythonpath or _default_pythonpath(resolved_data)
    return {
        "command": py,
        "args": ["-m", "speech_tool", "mcp"],
        "env": {
            "PYTHONPATH": resolved_pypath,
            "SPEECH_TOOL_DATA_DIR": str(resolved_data),
            "SPEECH_TOOL_CONTEXT_HUB": str(resolved_hub),
        },
    }


def render_agent_mcp_instructions(
    *,
    python_bin: str | None = None,
    data_root: Path | None = None,
    hub_root: Path | None = None,
    pythonpath: str | None = None,
) -> dict[str, Any]:
    """Generate ready-to-use MCP config snippets for Antigravity, Cursor, Codex, Qoder."""
    entry = build_mcp_server_entry(
        python_bin=python_bin,
        data_root=data_root,
        hub_root=hub_root,
        pythonpath=pythonpath,
    )
    json_snippet = {"mcpServers": {"speech-context": entry}}
    codex_toml = (
        "[mcp_servers.speech-context]\n"
        f'command = {json.dumps(entry["command"])}\n'
        f'args = {json.dumps(entry["args"])}\n'
        f'env = {{ PYTHONPATH = {json.dumps(entry["env"]["PYTHONPATH"])}, '
        f'SPEECH_TOOL_DATA_DIR = {json.dumps(entry["env"]["SPEECH_TOOL_DATA_DIR"])}, '
        f'SPEECH_TOOL_CONTEXT_HUB = {json.dumps(entry["env"]["SPEECH_TOOL_CONTEXT_HUB"])} }}\n'
    )
    return {
        "json_mcp_config": json_snippet,
        "codex_toml": codex_toml,
    }
