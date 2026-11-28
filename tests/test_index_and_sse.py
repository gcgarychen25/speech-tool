from __future__ import annotations

from fastapi.testclient import TestClient

from speech_tool.app import create_app
from speech_tool.pipeline import Pipeline
from speech_tool.polish import PassthroughPolisher
from speech_tool.store import EventStore
from tests.fakes import FakeAsr


def test_sqlite_fts5_bilingual_search_privacy_and_rebuild(tmp_path):
    store = EventStore(tmp_path)

    s_pub = store.create_session(course="Systems", title="Memory Hierarchy")
    c_pub = store.create_from_audio(
        b"pub-audio",
        "pub.wav",
        5.0,
        kind="lecture_chunk",
        session_id=s_pub.id,
        chunk_index=0,
        capture_id="cap-pub-0",
    )
    store.attach_chunk(s_pub.id, c_pub.id)
    store.write_raw_transcript(
        c_pub.id,
        "今天我们讲解虚函数表和动态规划，以及 CUDA kernel fusion 微调策略。",
    )

    s_priv = store.create_session(
        course="HR", title="Private 1on1", privacy_scope="private"
    )
    c_priv = store.create_from_audio(
        b"priv-audio",
        "priv.wav",
        5.0,
        kind="lecture_chunk",
        session_id=s_priv.id,
        chunk_index=0,
    )
    store.attach_chunk(s_priv.id, c_priv.id)
    store.write_raw_transcript(c_priv.id, "Confidential salary review discussion.")

    # O(1) capture_id lookup via SQLite index
    found = store.find_event_by_capture_id("cap-pub-0")
    assert found is not None and found.id == c_pub.id

    # Trigram FTS5 English & Chinese substring search
    en_hits = store.index.search("CUDA kernel")
    assert any(h["source_id"] == s_pub.id for h in en_hits)

    zh_hits = store.index.search("虚函数表")
    assert any(h["source_id"] == s_pub.id for h in zh_hits)

    # 2-char Chinese fallback
    short_hits = store.index.search("微调")
    assert any(h["source_id"] == s_pub.id for h in short_hits)

    # Privacy scope strictly excludes private sessions by default
    priv_hits = store.index.search("salary review", exclude_private=True)
    assert priv_hits == []
    assert len(store.index.search("salary review", exclude_private=False)) == 1

    # Full rebuild from immutable disk files restores everything identically
    store.index.close()
    (tmp_path / "index.sqlite").unlink()
    rebuilt_store = EventStore(tmp_path)
    assert any(h["source_id"] == s_pub.id for h in rebuilt_store.index.search("虚函数表"))
    assert rebuilt_store.index.search("salary review", exclude_private=True) == []


def test_sse_stream_and_context_search_api(tmp_path):
    store = EventStore(tmp_path)
    pipe = Pipeline(store, asr=FakeAsr(), polisher=PassthroughPolisher(), auto_start=False)
    client = TestClient(create_app(store, pipe))

    # Health exposes index stats
    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert "index" in health

    # SSE endpoint emits connected event cleanly
    stream = client.get("/api/stream?once=true")
    assert stream.status_code == 200
    assert "event: connected" in stream.text

    # Note privacy toggle excludes note from search API
    note = client.post("/api/notes", json={"title": "Design note"}).json()
    store.update_note_final(note["id"], 0, "", "Distributed consensus Raft protocol notes")
    hits = client.get("/api/context/search", params={"q": "Raft protocol"}).json()["results"]
    assert any(h["source_id"] == note["id"] for h in hits)

    patched = client.patch(
        f"/api/notes/{note['id']}/meta", json={"privacy_scope": "private"}
    )
    assert patched.status_code == 200
    assert patched.json()["privacy_scope"] == "private"
    after = client.get("/api/context/search", params={"q": "Raft protocol"}).json()["results"]
    assert all(h["source_id"] != note["id"] for h in after)


def test_session_and_note_list_summary_cache_populates_and_invalidates(tmp_path):
    store = EventStore(tmp_path)
    pipe = Pipeline(store, asr=FakeAsr(), polisher=PassthroughPolisher(), auto_start=False)
    client = TestClient(create_app(store, pipe))

    session = store.create_session(course="ML", title="Cache check")
    assert store.index.get_session_summary(session.id) is None

    first_list = client.get("/api/sessions").json()
    assert len(first_list) == 1
    assert first_list[0]["chunk_count"] == 0
    # List call populated SQLite summary cache
    assert store.index.get_session_summary(session.id) is not None

    # Adding a chunk and transcript invalidates cached summary automatically
    ev = store.create_from_audio(
        b"audio", "a.wav", 4.0, kind="lecture_chunk", session_id=session.id, chunk_index=0
    )
    store.attach_chunk(session.id, ev.id)
    store.write_raw_transcript(ev.id, "Fresh lecture chunk content")
    store.update_event(
        ev.id,
        lambda e: (setattr(e, "asr_status", "completed"), setattr(e, "transcript_revision", 1)),
    )
    assert store.index.get_session_summary(session.id) is None

    second_list = client.get("/api/sessions").json()
    assert second_list[0]["chunk_count"] == 1
    assert second_list[0]["transcribed_chunks"] == 1
    assert store.index.get_session_summary(session.id) is not None
