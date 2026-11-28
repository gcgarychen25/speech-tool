from __future__ import annotations

import io
import json
import httpx

from speech_tool.agent_sync import BEGIN_MARKER, END_MARKER, sync_agent_rules
from speech_tool.context_hub import ContextHub
from speech_tool.llm import OpenCodeGoClient
from speech_tool.mcp_server import SpeechContextMcpServer
from speech_tool.store import EventStore


def test_context_hub_git_commits_privacy_guard_and_revert(tmp_path):
    store = EventStore(tmp_path / "data")
    hub = ContextHub(tmp_path / "hub", index=store.index)
    hub.ensure_initialized()
    assert (hub.root / ".git").is_dir()
    assert (hub.root / "profile" / "preferences.md").is_file()

    # Automatic commit on preference update + secret scrubbing
    fake_secret = "sk-" + "q" * 28
    res = hub.update_preference(
        section="Coding",
        change=f"Always use strict TypeScript (never paste {fake_secret})",
        reason="user requested in cursor",
        actor="cursor",
    )
    assert res["changed"] is True
    assert res["commit"]
    assert "credential_token" in res["redacted_categories"]
    prefs_text = hub.read_file("profile/preferences.md")
    assert "strict TypeScript" in prefs_text
    assert fake_secret not in prefs_text

    # Git revert cleanly rolls back the preference edit
    reverted = hub.revert_commit(res["commit"])
    assert reverted["reverted"] == res["commit"]
    assert "strict TypeScript" not in hub.read_file("profile/preferences.md")


def test_context_hub_distill_session_respects_privacy_scope(tmp_path):
    store = EventStore(tmp_path / "data")
    hub = ContextHub(tmp_path / "hub", index=store.index)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "## Summary\nDecided to adopt SQLite FTS5 for bilingual search."
                        }
                    }
                ]
            },
        )

    client = OpenCodeGoClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    # Private session must be skipped
    priv = store.create_session(course="Private", privacy_scope="private")
    e_priv = store.create_from_audio(
        b"a", "a.wav", 3.0, kind="lecture_chunk", session_id=priv.id, chunk_index=0
    )
    store.attach_chunk(priv.id, e_priv.id)
    store.write_raw_transcript(e_priv.id, "Sensitive private call")
    skipped = hub.distill_session(store, priv.id, llm_client=client)
    assert skipped["skipped"] is True
    assert skipped["reason"] == "private_local_only"

    # Shared session distills cleanly into capsules/ + working_context.md
    pub = store.create_session(course="Arch", title="Sync", capture_mode="meeting")
    e_pub = store.create_from_audio(
        b"b", "b.wav", 3.0, kind="lecture_chunk", session_id=pub.id, chunk_index=0
    )
    store.attach_chunk(pub.id, e_pub.id)
    store.write_raw_transcript(e_pub.id, "Let us adopt SQLite FTS5 for bilingual search.")
    distilled = hub.distill_session(store, pub.id, llm_client=client)
    assert distilled["skipped"] is False
    assert distilled["path"].startswith("capsules/meetings/")
    assert "SQLite FTS5" in hub.get_working_context()


def test_agent_rule_sync_preserves_user_rules_and_mcp_propagates_preferences(tmp_path):
    store = EventStore(tmp_path / "data")
    hub = ContextHub(tmp_path / "hub", index=store.index)

    # Prepare 4 simulated global rule files (Antigravity, Cursor, Codex, Qoder)
    agents_home = tmp_path / "agents"
    targets = {}
    for name, rel in (
        ("antigravity", ".gemini/GEMINI.md"),
        ("cursor", ".cursor/rules/personal-context.mdc"),
        ("codex", ".codex/AGENTS.md"),
        ("qoder", ".qoder/rules/personal-context.md"),
    ):
        p = agents_home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if name == "codex":
            p.write_text("# My Existing Codex Rules\n- Keep commits tiny.\n", encoding="utf-8")
        targets[name] = {
            "enabled": True,
            "rules_path": str(p),
            "create_if_parent_exists": True,
        }

    # Add a shared and a private session to verify MCP privacy boundary
    s_pub = store.create_session(course="Infra", title="Caching review")
    e_pub = store.create_from_audio(
        b"c", "c.wav", 4.0, kind="lecture_chunk", session_id=s_pub.id, chunk_index=0
    )
    store.attach_chunk(s_pub.id, e_pub.id)
    store.write_raw_transcript(e_pub.id, "We chose Redis Streams over polling for notifications.")

    s_priv = store.create_session(course="Private", title="Secret", privacy_scope="private")
    e_priv = store.create_from_audio(
        b"d", "d.wav", 4.0, kind="lecture_chunk", session_id=s_priv.id, chunk_index=0
    )
    store.attach_chunk(s_priv.id, e_priv.id)
    store.write_raw_transcript(e_priv.id, "Private medical appointment reminder.")

    server = SpeechContextMcpServer(store, hub, sync_targets=targets, enable_rule_sync=True)

    # Simulate stdio JSON-RPC session from Cursor updating a preference
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "update_my_preference",
                "arguments": {
                    "section": "Writing",
                    "change": "Prefer short bullet lists over long paragraphs",
                    "reason": "updated in cursor",
                    "actor": "cursor",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "record_context_note",
                "arguments": {
                    "title": "API Auth Decision",
                    "summary": "Switched local sync to localhost-only stdio MCP.",
                    "tags": ["architecture"],
                    "actor": "cursor",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "search_context",
                "arguments": {"query": "Redis Streams", "limit": 5},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "get_transcript_excerpt",
                "arguments": {"source_kind": "session", "source_id": s_priv.id},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "resources/read",
            "params": {"uri": "context://working-context"},
        },
    ]
    stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    stdout = io.StringIO()
    server.serve_stdio(stdin=stdin, stdout=stdout)

    responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    by_id = {r["id"]: r for r in responses}

    assert by_id[1]["result"]["serverInfo"]["name"] == "speech-context"
    tool_names = {t["name"] for t in by_id[2]["result"]["tools"]}
    assert {"get_my_profile", "update_my_preference", "get_working_context", "search_context", "get_transcript_excerpt", "record_context_note"} <= tool_names

    # Preference update propagated immediately to ALL 4 agents' rule files!
    for name, spec in targets.items():
        content = (agents_home / spec["rules_path"]).read_text(encoding="utf-8")
        assert BEGIN_MARKER in content and END_MARKER in content
        assert "Prefer short bullet lists over long paragraphs" in content
    # Existing user rules in Codex were preserved untouched outside markers!
    codex_text = (agents_home / ".codex/AGENTS.md").read_text(encoding="utf-8")
    assert "# My Existing Codex Rules" in codex_text
    assert "- Keep commits tiny." in codex_text

    # Search found public session and never leaks private session
    search_payload = json.loads(by_id[5]["result"]["content"][0]["text"])
    assert any(r["source_id"] == s_pub.id for r in search_payload["results"])

    # Transcript excerpt strictly rejects private session
    assert by_id[6]["result"]["isError"] is True
    assert "private" in by_id[6]["result"]["content"][0]["text"].lower()

    # Working context resource contains the cross-agent note left by Cursor
    wc_text = by_id[7]["result"]["contents"][0]["text"]
    assert "API Auth Decision" in wc_text

    # Re-running sync_agent_rules in dry-run reports up_to_date
    dry = sync_agent_rules(hub, targets=targets, apply=False)
    assert all(row["status"] == "up_to_date" for row in dry)


def test_mcp_config_includes_runtime_current_pythonpath(tmp_path):
    from speech_tool.agent_sync import render_agent_mcp_instructions

    current_src = tmp_path / "data" / "runtime" / "current" / "src"
    current_src.mkdir(parents=True)
    snippets = render_agent_mcp_instructions(
        python_bin="/usr/bin/python3",
        data_root=tmp_path / "data",
        hub_root=tmp_path / "hub",
    )
    entry = snippets["json_mcp_config"]["mcpServers"]["speech-context"]
    assert entry["env"]["PYTHONPATH"] == str(current_src.resolve())
    assert "PYTHONPATH =" in snippets["codex_toml"]
