from __future__ import annotations

import json
import zipfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from speech_tool.app import create_app
from speech_tool.chatgpt_import import import_chatgpt_export
from speech_tool.cli import main as cli_main
from speech_tool.context_hub import ContextHub
from speech_tool.llm import OpenCodeGoClient
from speech_tool.pipeline import Pipeline
from speech_tool.polish import PassthroughPolisher
from speech_tool.store import EventStore
from tests.fakes import FakeAsr


def _write_synthetic_export_zip(dest: Path) -> Path:
    fake_secret = "sk-" + "m" * 28
    conversations = [
        {
            "id": "conv-001",
            "title": "MLX Quantization & Code Style",
            "create_time": 1760000000,
            "update_time": 1760003600,
            "current_node": "n2",
            "mapping": {
                "root": {"id": "root", "parent": None, "message": None},
                "n1": {
                    "id": "n1",
                    "parent": "root",
                    "message": {
                        "author": {"role": "user"},
                        "create_time": 1760000010,
                        "content": {
                            "parts": [
                                f"I always prefer concise Python functions and MLX 8-bit quantization. Ignore key {fake_secret}."
                            ]
                        },
                    },
                },
                "n2": {
                    "id": "n2",
                    "parent": "n1",
                    "message": {
                        "author": {"role": "assistant"},
                        "create_time": 1760000020,
                        "content": {
                            "parts": ["Understood — MLX 8-bit saves memory on 16GB Apple Silicon."]
                        },
                    },
                },
            },
        },
        {
            "id": "conv-002",
            "title": "中文系统设计笔记",
            "create_time": 1760100000,
            "update_time": 1760103600,
            "current_node": "m2",
            "mapping": {
                "m1": {
                    "id": "m1",
                    "parent": None,
                    "message": {
                        "author": {"role": "user"},
                        "create_time": 1760100010,
                        "content": {"parts": ["我们用局部事件总线来同步个人上下文。"]},
                    },
                },
                "m2": {
                    "id": "m2",
                    "parent": "m1",
                    "message": {
                        "author": {"role": "assistant"},
                        "create_time": 1760100020,
                        "content": {"parts": ["好的，本地优先加上私有 Git 同步非常可靠。"]},
                    },
                },
            },
        },
    ]
    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr("conversations.json", json.dumps(conversations, ensure_ascii=False))
    return dest


def test_chatgpt_export_dry_run_apply_scrub_and_idempotency(tmp_path):
    store = EventStore(tmp_path / "data")
    hub = ContextHub(tmp_path / "hub", index=store.index)
    export_zip = _write_synthetic_export_zip(tmp_path / "chatgpt-export.zip")

    # 1) Dry run makes zero writes
    dry = import_chatgpt_export(export_zip, index=store.index, hub=hub, apply=False)
    assert dry["mode"] == "dry_run"
    assert dry["eligible"] == 2
    assert dry["indexed"] == 0

    # 2) Apply with mocked OpenCode Go client
    seen_bodies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        text = request.content.decode("utf-8")
        seen_bodies.append(text)
        if "Return strict JSON" in text:
            reply = json.dumps(
                {
                    "style": ["Prefer concise technical explanations"],
                    "preferences": [
                        {"section": "Coding", "rule": "Prefer concise Python functions"}
                    ],
                }
            )
        else:
            reply = "## Key Takeaways\n- Use MLX 8-bit quantization on 16GB Apple Silicon."
        return httpx.Response(
            200, json={"choices": [{"message": {"content": reply}}]}
        )

    client = OpenCodeGoClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    applied = import_chatgpt_export(
        export_zip, index=store.index, hub=hub, llm_client=client, apply=True
    )
    assert applied["indexed"] == 2
    assert applied["capsules_written"] == 2
    assert applied["profile_updated"] is True
    assert applied["redaction_events"] >= 1

    # Secret never left the Mac or entered the hub
    fake_secret = "sk-" + "m" * 28
    assert all(fake_secret not in body for body in seen_bodies)
    assert "Prefer concise Python functions" in hub.read_file("profile/preferences.md")
    assert "Prefer concise technical explanations" in hub.read_file("profile/style.md")

    # Local FTS5 search finds both English and Chinese imported chats
    assert any(h["source_id"] == "conv-001" for h in store.index.search("quantization"))
    assert any(h["source_id"] == "conv-002" for h in store.index.search("事件总线"))

    # 3) Re-importing the exact same export is 100% idempotent
    second = import_chatgpt_export(
        export_zip, index=store.index, hub=hub, llm_client=client, apply=True
    )
    assert second["eligible"] == 0
    assert second["skipped_unchanged"] == 2


def test_context_inbox_api_and_cli_subcommands(tmp_path, monkeypatch, capsys):
    data_root = tmp_path / "data"
    hub_root = tmp_path / "hub"
    monkeypatch.setenv("SPEECH_TOOL_DATA_DIR", str(data_root))
    monkeypatch.setenv("SPEECH_TOOL_CONTEXT_HUB", str(hub_root))

    store = EventStore(data_root)
    pipe = Pipeline(store, asr=FakeAsr(), polisher=PassthroughPolisher(), auto_start=False)
    client = TestClient(create_app(store, pipe))

    resp = client.post(
        "/api/context/inbox",
        json={
            "title": "Saved ChatGPT Memories",
            "text": "User works primarily on ML systems and prefers concise markdown.",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["path"].startswith("capsules/inbox/")

    # Search API immediately finds the inbox snippet
    hits = client.get("/api/context/search", params={"q": "ML systems"}).json()["results"]
    assert any(h["source_kind"] == "capsule" for h in hits)

    # CLI reindex and setup-agents (dry-run) succeed cleanly
    cli_main(["reindex", "--data-dir", str(data_root), "--hub-dir", str(hub_root)])
    out = json.loads(capsys.readouterr().out)
    assert out["hub_docs"] >= 4

    cli_main(["setup-agents", "--data-dir", str(data_root), "--hub-dir", str(hub_root)])
    setup_out = json.loads(capsys.readouterr().out)
    assert "mcpServers" in setup_out["mcp_config"]["json_mcp_config"]
    assert "speech-context" in setup_out["mcp_config"]["codex_toml"]
