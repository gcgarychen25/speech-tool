from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from speech_tool.app import create_app
from speech_tool.asr import FailingAsr
from speech_tool.cli import main as cli_main
from speech_tool.logging_setup import configure_logging, log_startup
from speech_tool.pipeline import Pipeline
from speech_tool.polish import PassthroughPolisher
from speech_tool.store import EventStore
from speech_tool.telemetry import (
    ACTIVITY_LOG_NAME,
    DeploymentLog,
    format_summary_text,
    normalize_api_path,
)
from tests.fakes import FakeAsr


def test_deployment_log_scrubs_personal_content_secrets_and_paths(tmp_path):
    dlog = DeploymentLog(log_dir=tmp_path / "logs", mirror_to_logger=False)
    entry = dlog.record(
        name="capture_error",
        kind="error",
        source="client",
        level="error",
        release_id="rel-abc123",
        git_commit="abcdef1",
        meta={
            "audio_source": "meeting",
            "error_code": "NotAllowedError",
            "error_detail": "Failed at " + "/".join(["", "Users", "exampleuser", "secret.webm"]) + " Bearer " + "Z" * 24,
            "transcript": "private lecture speech must never be logged",
            "question": "private question must never be logged",
            "course": "Private Course Name",
            "query": "private search query",
            "token": "sk-" + "x" * 24,
        },
    )
    meta = entry["meta"]
    assert meta["audio_source"] == "meeting"
    assert meta["error_code"] == "NotAllowedError"
    assert "<home>" in meta["error_detail"]
    assert "exampleuser" not in meta["error_detail"]
    assert "Z" * 24 not in meta["error_detail"]
    assert "[redacted]" in meta["error_detail"]
    for blocked in ("transcript", "question", "course", "query", "token"):
        assert blocked not in meta

    raw_file = (tmp_path / "logs" / ACTIVITY_LOG_NAME).read_text(encoding="utf-8")
    assert "private lecture speech" not in raw_file
    assert "Private Course Name" not in raw_file
    assert "private search query" not in raw_file


def test_deployment_log_rotates_and_summarizes_by_release(tmp_path):
    dlog = DeploymentLog(
        log_dir=tmp_path / "logs", max_bytes=400, backups=3, mirror_to_logger=False
    )
    dlog.record(
        name="release_installed",
        kind="deploy",
        source="deploy",
        release_id="rel-1",
        git_commit="1111111",
    )
    dlog.record(
        name="record_start",
        kind="action",
        source="client",
        release_id="rel-1",
        meta={"audio_source": "meeting"},
    )
    dlog.record(
        name="record_start",
        kind="action",
        source="client",
        release_id="rel-2",
        meta={"audio_source": "microphone"},
    )
    dlog.record(
        name="capture_error",
        kind="error",
        source="client",
        level="error",
        release_id="rel-1",
        meta={"error_code": "NotAllowedError", "error_detail": "Permission denied"},
    )
    dlog.record(
        name="capture_error",
        kind="error",
        source="client",
        level="error",
        release_id="rel-2",
        meta={"error_code": "NotAllowedError", "error_detail": "Permission denied"},
    )
    dlog.record(
        name="asr_completed",
        kind="metric",
        source="pipeline",
        release_id="rel-2",
        meta={"outcome": "speech"},
    )
    dlog.record(
        name="asr_completed",
        kind="metric",
        source="pipeline",
        release_id="rel-2",
        level="warning",
        meta={"outcome": "empty"},
    )

    assert (tmp_path / "logs" / f"{ACTIVITY_LOG_NAME}.1").exists()
    summary = dlog.summarize(days=7)
    assert summary["total_events"] == 7
    assert summary["recording_sources"] == {"meeting": 1, "microphone": 1}
    assert summary["asr_outcomes"] == {"speech": 1, "empty": 1}
    assert len(summary["deployments"]) == 1
    assert summary["error_hotspots"][0]["count"] == 2
    assert summary["error_hotspots"][0]["releases"] == ["rel-1", "rel-2"]

    rel2_only = dlog.summarize(days=7, release_id="rel-2")
    assert rel2_only["total_events"] == 4
    text = format_summary_text(summary)
    assert "Error Hotspots" in text
    assert "NotAllowedError" in text
    assert "record_start: 2" in text


def test_api_telemetry_endpoints_middleware_and_pipeline_hooks(tmp_path):
    store = EventStore(tmp_path)
    pipe = Pipeline(store, asr=FakeAsr(), polisher=PassthroughPolisher(), auto_start=False)
    client = TestClient(create_app(store, pipe))

    health = client.get("/api/health").json()
    assert health["deployment_log"]["enabled"] is True
    assert health["deployment_log"]["file"] == ACTIVITY_LOG_NAME

    # Client batch ingestion (including sendBeacon text/plain JSON body).
    batch_body = json.dumps(
        {
            "events": [
                {
                    "name": "catch_up_now",
                    "kind": "action",
                    "meta": {"chunk_index": 2, "transcript": "must-be-dropped"},
                },
                {
                    "name": "js_error",
                    "kind": "error",
                    "level": "error",
                    "meta": {"error_code": "TypeError", "error_detail": "cannot read x"},
                },
            ]
        }
    )
    resp = client.post(
        "/api/telemetry",
        content=batch_body,
        headers={"Content-Type": "text/plain"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "accepted": 2}

    # Mutating API action + 404 client error captured by middleware.
    created = client.post("/api/sessions", json={"course": "Synthetic Course", "title": "Lecture 1"})
    assert created.status_code == 200
    sid = created.json()["id"]
    missing_id = "-".join(["0" * 8, "0" * 4, "0" * 4, "0" * 4, "0" * 12])
    missing = client.get(f"/api/sessions/{missing_id}")
    assert missing.status_code == 404

    # Search logs only query_len and result_count, never query text.
    search_resp = client.get("/api/context/search", params={"q": "synthetic-secret-term"})
    assert search_resp.status_code == 200

    # Pipeline records ASR speech outcome cleanly.
    ev = store.create_from_audio(
        b"a" * 64, "c1.wav", 12.0, kind="lecture_chunk", session_id=sid, chunk_index=0
    )
    pipe._run_asr(ev.id)

    # Failing ASR records pipeline error cleanly.
    fail_pipe = Pipeline(store, asr=FailingAsr(), polisher=PassthroughPolisher(), auto_start=False)
    ev2 = store.create_from_audio(
        b"b" * 64, "c2.wav", 12.0, kind="lecture_chunk", session_id=sid, chunk_index=1
    )
    fail_pipe._run_asr(ev2.id)

    summary = client.get("/api/telemetry/summary?days=7").json()
    action_names = {item["name"] for item in summary["top_actions"]}
    assert "catch_up_now" in action_names
    assert "api_post" in action_names
    assert "context_search" in action_names
    assert summary["asr_outcomes"].get("speech", 0) >= 1

    hotspot_names = {item["name"] for item in summary["error_hotspots"]}
    assert "js_error" in hotspot_names
    assert "api_client_error" in hotspot_names
    assert "asr_failed" in hotspot_names

    recent_errors = client.get("/api/telemetry/recent?limit=20&kind=error").json()["entries"]
    assert any(e["name"] == "js_error" for e in recent_errors)
    assert any(
        e["name"] == "api_client_error" and e["meta"].get("route") == "/api/sessions/{id}"
        for e in recent_errors
    )

    log_blob = (tmp_path / "runtime" / "logs" / ACTIVITY_LOG_NAME).read_text(encoding="utf-8")
    assert "must-be-dropped" not in log_blob
    assert "synthetic-secret-term" not in log_blob
    assert "Synthetic Course" not in log_blob


def test_startup_and_cli_telemetry_subcommand(tmp_path, capsys):
    log_dir = tmp_path / "runtime" / "logs"
    configure_logging(role="server", log_dir=log_dir, stream=False, force=True)
    log_startup(role="server", log_dir=log_dir)
    log_startup(role="retention", log_dir=log_dir)

    cli_main(["telemetry", "--data-dir", str(tmp_path), "--days", "7", "--json"])
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert any(d["name"] == "service_started" for d in payload["deployments"])
    # Hourly retention cron runs must not crowd out real deployments.
    assert all(d.get("meta", {}).get("role") != "retention" for d in payload["deployments"])

    cli_main(["telemetry", "--data-dir", str(tmp_path), "--recent", "5"])
    recent_out = capsys.readouterr().out
    assert "service_started" in recent_out
    sample_uuid = "-".join(["12345678", "1234", "1234", "1234", "1234567890ab"])
    assert normalize_api_path(f"/api/sessions/{sample_uuid}/questions") == "/api/sessions/{id}/questions"


def test_calendar_notice_redacted_and_excluded_from_error_hotspots(tmp_path):
    dlog = DeploymentLog(log_dir=tmp_path / "logs", mirror_to_logger=False)
    entry = dlog.record(
        name="capture_notice",
        kind="error",
        source="client",
        level="warning",
        meta={"error_detail": "Course from Calendar · Secret Seminar Title"},
    )
    assert "Secret Seminar Title" not in entry["meta"]["error_detail"]
    assert "[redacted]" in entry["meta"]["error_detail"]
    summary = dlog.summarize(days=7)
    assert summary["error_hotspots"] == []
