from __future__ import annotations

import json

from fastapi.testclient import TestClient

from speech_tool.app import create_app
from speech_tool.llm import LlmResponse, OpenCodeGoPolisher
from speech_tool.pipeline import Pipeline
from speech_tool.polish import PassthroughPolisher
from speech_tool.question import parse_question_ideas, propose_question_ideas
from speech_tool.store import EventStore
from speech_tool.telemetry import ACTIVITY_LOG_NAME
from tests.fakes import FakeAsr


def test_parse_question_ideas_handles_json_fences_and_bullets():
    fenced = """```json
    [
      {"tag": "Clarify", "question": "Does advantage normalization happen per minibatch or per rollout?", "why": "Re: minibatch scaling"},
      {"tag": "Clarify", "question": "Does advantage normalization happen per minibatch or per rollout?", "why": "Duplicate"},
      {"tag": "Trade-off", "question": "When would KL penalty outperform clipping?", "why": "Re: PPO vs TRPO"}
    ]
    ```"""
    parsed = parse_question_ideas(fenced, limit=4)
    assert len(parsed) == 2
    assert parsed[0]["tag"] == "Clarify"
    assert parsed[1]["tag"] == "Trade-off"
    assert parsed[0]["id"] != parsed[1]["id"]

    wrapped = json.dumps({"ideas": [{"tag": "Edge case", "question": "What happens under sparse rewards?"}]})
    assert len(parse_question_ideas(wrapped)) == 1

    bullets = "1. Why do we freeze the target network every K steps?\n2. How sensitive is convergence to gamma?"
    bullet_parsed = parse_question_ideas(bullets)
    assert len(bullet_parsed) == 2
    assert bullet_parsed[0]["question"].startswith("Why do we freeze")


def test_propose_question_ideas_uses_opencode_go_fast_tier_with_scrub():
    calls = []

    class FakeClient:
        fast_model = "opencode-go/test-flash"

        def complete(self, messages, **kwargs):
            calls.append((messages, kwargs))
            payload = [
                {
                    "tag": "Clarify",
                    "question": "Does minibatch advantage normalization distort the gradient under sparse rewards?",
                    "why": "Re: advantage normalization step",
                },
                {
                    "tag": "Trade-off",
                    "question": "Why choose ratio clipping instead of an adaptive KL coefficient here?",
                    "why": "Re: PPO vs TRPO comparison",
                },
            ]
            return LlmResponse(
                text=json.dumps(payload),
                model="opencode-go/test-flash",
                status="ok",
            )

    polisher = OpenCodeGoPolisher(client=FakeClient())
    res = propose_question_ideas(
        "PPO clips the probability ratio and normalizes advantages per minibatch.",
        earlier_transcript="Earlier we covered vanilla REINFORCE variance.",
        course="RL Theory",
        existing_questions=["Existing question?"],
        dismissed_questions=["Dismissed question?"],
        polisher=polisher,
        count=4,
    )
    assert res.version == "opencode_go"
    assert len(res.ideas) == 2
    assert len(calls) == 1
    messages, kwargs = calls[0]
    assert kwargs["tier"] == "fast"
    assert kwargs["scrub"] is True
    user_prompt = messages[1]["content"]
    assert "Existing question?" in user_prompt
    assert "Dismissed question?" in user_prompt
    assert "RL Theory" in user_prompt


def _add_speech_chunk(store: EventStore, session_id: str, idx: int, text: str) -> str:
    ev = store.create_from_audio(
        b"x" * 64,
        f"c{idx}.wav",
        30.0,
        kind="lecture_chunk",
        session_id=session_id,
        chunk_index=idx,
    )
    store.attach_chunk(session_id, ev.id)
    store.write_raw_transcript(ev.id, text)
    store.update_event(ev.id, lambda e: setattr(e, "asr_status", "completed"))
    return ev.id


def test_question_ideas_api_caching_privacy_dismiss_and_refresh(tmp_path):
    store = EventStore(tmp_path)
    llm_calls = []

    class CountingClient:
        fast_model = "opencode-go/test-flash"

        def complete(self, messages, **kwargs):
            n = len(llm_calls) + 1
            llm_calls.append(n)
            return LlmResponse(
                text=json.dumps(
                    [
                        {
                            "tag": "Clarify",
                            "question": f"Synthetic question A round {n} about clipping stability?",
                            "why": "Re: recent explanation",
                        },
                        {
                            "tag": "Edge case",
                            "question": f"Synthetic question B round {n} about sparse rewards?",
                            "why": "Re: minibatch scaling",
                        },
                    ]
                ),
                model="opencode-go/test-flash",
                status="ok",
            )

    polisher = OpenCodeGoPolisher(client=CountingClient())
    pipe = Pipeline(store, asr=FakeAsr(), polisher=polisher, auto_start=False)
    client = TestClient(create_app(store, pipe))

    session = store.create_session(course="Synthetic Course", title="Lecture 1")

    # Empty session refuses to waste LLM call.
    empty_resp = client.post(f"/api/sessions/{session.id}/question-ideas", json={})
    assert empty_resp.status_code == 400
    assert len(llm_calls) == 0

    _add_speech_chunk(
        store,
        session.id,
        0,
        "PPO replaces the explicit KL constraint with a clipped surrogate objective so updates stay stable.",
    )

    # First manual proposal calls LLM once.
    first = client.post(
        f"/api/sessions/{session.id}/question-ideas",
        json={"trigger": "manual", "force": False},
    )
    assert first.status_code == 200
    data1 = first.json()
    assert data1["cached"] is False
    assert len(data1["ideas"]) == 2
    assert data1["current_speech_chunks"] == 1
    assert data1["new_speech_chunks"] == 0
    assert len(llm_calls) == 1

    # Calling again with unchanged transcript returns cache with ZERO LLM calls.
    second = client.post(
        f"/api/sessions/{session.id}/question-ideas",
        json={"trigger": "auto", "force": False},
    )
    assert second.status_code == 200
    assert second.json()["cached"] is True
    assert len(llm_calls) == 1

    # GET endpoint restores persisted ideas with ZERO LLM calls.
    loaded = client.get(f"/api/sessions/{session.id}/question-ideas")
    assert loaded.status_code == 200
    assert len(loaded.json()["ideas"]) == 2
    assert loaded.json()["has_new_transcript"] is False
    assert len(llm_calls) == 1

    # Dismiss one idea and confirm it persists.
    first_id = data1["ideas"][0]["id"]
    dismissed = client.delete(f"/api/sessions/{session.id}/question-ideas/{first_id}")
    assert dismissed.status_code == 200
    assert len(dismissed.json()["ideas"]) == 1
    assert len(store.read_question_ideas(session.id)["dismissed"]) == 1

    # Adding a new speech chunk shows new_speech_chunks == 1 and triggers fresh proposal.
    _add_speech_chunk(
        store,
        session.id,
        1,
        "Normalizing advantages per minibatch shifts the effective step size whenever rewards are sparse.",
    )
    before_refresh = client.get(f"/api/sessions/{session.id}/question-ideas").json()
    assert before_refresh["new_speech_chunks"] == 1
    assert before_refresh["has_new_transcript"] is True

    refreshed = client.post(
        f"/api/sessions/{session.id}/question-ideas",
        json={"trigger": "manual", "force": False},
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["cached"] is False
    assert len(llm_calls) == 2

    # Force=True triggers fresh angles even without new transcript.
    forced = client.post(
        f"/api/sessions/{session.id}/question-ideas",
        json={"trigger": "manual", "force": True},
    )
    assert forced.status_code == 200
    assert forced.json()["cached"] is False
    assert len(llm_calls) == 3

    # Private session blocks cloud proposals unconditionally.
    private_sess = store.create_session(course="Private", title="Private", privacy_scope="private")
    _add_speech_chunk(
        store,
        private_sess.id,
        0,
        "Private local-only speech must never leave the machine for question proposals.",
    )
    priv_resp = client.post(f"/api/sessions/{private_sess.id}/question-ideas", json={})
    assert priv_resp.status_code == 400
    assert len(llm_calls) == 3

    # Verify telemetry recorded actions without leaking question text.
    log_text = (tmp_path / "runtime" / "logs" / ACTIVITY_LOG_NAME).read_text(encoding="utf-8")
    assert "question_ideas_proposed" in log_text
    assert "question_ideas_cache_hit" in log_text
    assert "Synthetic question A" not in log_text
