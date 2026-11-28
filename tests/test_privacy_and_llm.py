from __future__ import annotations

import json
import httpx
import pytest

from speech_tool.llm import OpenCodeGoClient, OpenCodeGoPolisher
from speech_tool.models import EventState
from speech_tool.pipeline import Pipeline
from speech_tool.polish import OpencodePolisher, default_polisher
from speech_tool.privacy import (
    PrivacyScrubber,
    PrivacyViolationError,
    inspect_hub_path,
    sanitize_for_hub,
)
from speech_tool.store import EventStore
from tests.fakes import FakeAsr
from tests.test_store_pipeline import wait_state


def test_privacy_scrubber_masks_secrets_emails_paths_and_blocklist(tmp_path):
    blocklist = tmp_path / "privacy_blocklist.json"
    blocklist.write_text(
        json.dumps({"terms": ["ProjectOrion"], "regexes": [r"\bACCT-\d{4}\b"]}),
        encoding="utf-8",
    )
    scrubber = PrivacyScrubber.from_file(blocklist)

    fake_key = "sk-" + "a" * 28
    fake_email = "alice" + "@" + "corp.invalid"
    fake_home = "/Users" + "/alice/secret/doc.txt"
    sample = (
        f"Discuss ProjectOrion ACCT-9912 with {fake_email} using {fake_key} "
        f"and file {fake_home}."
    )
    res = scrubber.scrub(sample)
    assert fake_key not in res.scrubbed_text
    assert fake_email not in res.scrubbed_text
    assert fake_home not in res.scrubbed_text
    assert "ProjectOrion" not in res.scrubbed_text
    assert "ACCT-9912" not in res.scrubbed_text
    assert res.redaction_count == 5
    assert "credential_token" in res.categories
    assert "email" in res.categories
    assert "home_path" in res.categories
    assert "blocklist_term" in res.categories
    assert "blocklist_regex" in res.categories
    # Non-secret custom terms can be restored locally, secrets never can
    restored = res.restore_custom_terms(res.scrubbed_text)
    assert "ProjectOrion" in restored
    assert fake_key not in restored


def test_hub_privacy_guard_rejects_unsafe_paths_and_scrubs_content():
    assert inspect_hub_path("../escape.md")
    assert inspect_hub_path("events/123/audio.wav")
    assert inspect_hub_path("profile/auth.json")
    assert not inspect_hub_path("profile/preferences.md")

    with pytest.raises(PrivacyViolationError):
        sanitize_for_hub("events/clip.wav", "hello")
    with pytest.raises(PrivacyViolationError):
        sanitize_for_hub("profile/preferences.md", "bad\x00binary")

    fake_token = "ghp_" + "z" * 28
    cleaned, cats = sanitize_for_hub(
        "capsules/agent_notes/note.md", f"Remember token {fake_token}"
    )
    assert fake_token not in cleaned
    assert "credential_token" in cats


def test_opencode_go_client_scrubs_before_sending_and_routes_tiers():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append({"url": str(request.url), "auth": request.headers.get("authorization"), "body": body})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Cleaned text output."}}]},
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = OpenCodeGoClient(
        api_key="test-go-key",
        base_url="https://opencode.ai/zen/go/v1",
        fast_model="fast-model-x",
        deep_model="deep-model-y",
        scrubber=PrivacyScrubber(blocklist_terms=["SecretClient"]),
        http_client=http,
    )
    fake_secret = "sk-" + "b" * 28
    fast_resp = client.complete(
        [{"role": "user", "content": f"Notes for SecretClient with {fake_secret}"}],
        tier="fast",
    )
    assert fast_resp.status == "ok"
    assert fast_resp.text == "Cleaned text output."
    assert fast_resp.redaction_count == 2
    assert captured[0]["url"] == "https://opencode.ai/zen/go/v1/chat/completions"
    assert captured[0]["auth"] == "Bearer test-go-key"
    assert captured[0]["body"]["model"] == "fast-model-x"
    sent_content = captured[0]["body"]["messages"][0]["content"]
    assert fake_secret not in sent_content
    assert "SecretClient" not in sent_content

    deep_resp = client.complete([{"role": "user", "content": "Distill me"}], tier="deep")
    assert deep_resp.status == "ok"
    assert captured[1]["body"]["model"] == "deep-model-y"


def test_opencode_go_client_classifies_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        if "404" in request.content.decode("utf-8"):
            return httpx.Response(404, text="model not found")
        return httpx.Response(429, text="rate limited")

    client = OpenCodeGoClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    r429 = client.complete([{"role": "user", "content": "hi"}])
    assert r429.status == "provider_unavailable"
    r404 = client.complete([{"role": "user", "content": "trigger 404"}])
    assert r404.status == "model_unavailable"


def test_private_session_never_calls_external_polisher_and_passes_previous_tail(tmp_path):
    store = EventStore(tmp_path)
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Polished chunk text."}}]},
        )

    client = OpenCodeGoClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    polisher = OpenCodeGoPolisher(client)
    pipe = Pipeline(store, asr=FakeAsr(), polisher=polisher, auto_start=False)

    # 1) Private session must NEVER make an outbound HTTP call
    priv_session = store.create_session(course="Confidential", privacy_scope="private")
    priv_ev = store.create_from_audio(
        b"audio-priv", "p.wav", 5.0, kind="lecture_chunk", session_id=priv_session.id, chunk_index=0
    )
    store.attach_chunk(priv_session.id, priv_ev.id)
    store.write_raw_transcript(priv_ev.id, "Confidential roadmap details for Q4.")
    store.update_event(
        priv_ev.id,
        lambda e: (setattr(e, "asr_status", "completed"), setattr(e, "transcript_revision", 1)),
    )
    pipe.enqueue_polish(priv_ev.id, revision=1)
    done_priv = wait_state(store, priv_ev.id, EventState.COMPLETED)
    assert done_priv.lm_version == "private_local_only"
    assert len(calls) == 0

    # 2) Shared session chunk 1 receives chunk 0's trailing context
    shared = store.create_session(course="Systems", privacy_scope="shared")
    c0 = store.create_from_audio(
        b"audio-0", "c0.wav", 5.0, kind="lecture_chunk", session_id=shared.id, chunk_index=0
    )
    c1 = store.create_from_audio(
        b"audio-1", "c1.wav", 5.0, kind="lecture_chunk", session_id=shared.id, chunk_index=1
    )
    store.attach_chunk(shared.id, c0.id)
    store.attach_chunk(shared.id, c1.id)
    store.write_raw_transcript(c0.id, "Earlier we introduced FlashAttention and paged KV cache.")
    store.update_event(
        c0.id,
        lambda e: (setattr(e, "asr_status", "completed"), setattr(e, "transcript_revision", 1)),
    )
    store.write_raw_transcript(c1.id, "Now let us measure memory bandwidth for that kernel.")
    store.update_event(
        c1.id,
        lambda e: (setattr(e, "asr_status", "completed"), setattr(e, "transcript_revision", 1)),
    )
    pipe.enqueue_polish(c1.id, revision=1)
    done_c1 = wait_state(store, c1.id, EventState.COMPLETED)
    assert done_c1.lm_version == "opencode_go"
    assert len(calls) == 1
    user_prompt = calls[0]["messages"][1]["content"]
    assert "<previous_context>" in user_prompt
    assert "FlashAttention" in user_prompt


def test_default_polisher_selection(monkeypatch):
    monkeypatch.delenv("SPEECH_TOOL_POLISHER", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("SPEECH_TOOL_OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("SPEECH_TOOL_OPENCODE_KEY_FILE", raising=False)
    assert isinstance(default_polisher(), OpencodePolisher)

    monkeypatch.setenv("OPENCODE_API_KEY", "go-test-key")
    assert isinstance(default_polisher(), OpenCodeGoPolisher)

    monkeypatch.setenv("SPEECH_TOOL_POLISHER", "opencode")
    assert isinstance(default_polisher(), OpencodePolisher)
