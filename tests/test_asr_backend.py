from __future__ import annotations

import pytest

from speech_tool.asr import FailingAsr, MlxQwen3Asr, MlxWhisperAsr, default_asr
from speech_tool.config import DEFAULT_ASR_MODEL, DEFAULT_WHISPER_ASR_MODEL


def test_default_asr_selects_qwen(monkeypatch):
    monkeypatch.delenv("SPEECH_TOOL_ASR_BACKEND", raising=False)
    backend = default_asr()
    assert isinstance(backend, MlxQwen3Asr)
    assert backend.model == DEFAULT_ASR_MODEL


def test_default_asr_whisper_fallback(monkeypatch):
    monkeypatch.setenv("SPEECH_TOOL_ASR_BACKEND", "mlx-whisper")
    monkeypatch.delenv("SPEECH_TOOL_ASR_MODEL", raising=False)
    backend = default_asr()
    assert isinstance(backend, MlxWhisperAsr)
    assert backend.model == DEFAULT_WHISPER_ASR_MODEL


def test_default_asr_legacy_mlx_alias(monkeypatch):
    monkeypatch.setenv("SPEECH_TOOL_ASR_BACKEND", "mlx")
    backend = default_asr()
    assert isinstance(backend, MlxWhisperAsr)


def test_default_asr_fail(monkeypatch):
    monkeypatch.setenv("SPEECH_TOOL_ASR_BACKEND", "fail")
    assert isinstance(default_asr(), FailingAsr)


def test_default_asr_unknown(monkeypatch):
    monkeypatch.setenv("SPEECH_TOOL_ASR_BACKEND", "cuda-only")
    with pytest.raises(ValueError, match="Unknown SPEECH_TOOL_ASR_BACKEND"):
        default_asr()


def test_qwen_dtype_aliases():
    from speech_tool.asr import _normalize_asr_dtype_name

    assert _normalize_asr_dtype_name("fp16") == "float16"
    assert _normalize_asr_dtype_name("bf16") == "bfloat16"
    with pytest.raises(ValueError, match="Unsupported"):
        _normalize_asr_dtype_name("q4")


def test_health_exposes_asr_warmup_failure(tmp_path):
    from fastapi.testclient import TestClient

    from speech_tool.app import create_app
    from speech_tool.asr import AsrBackend, AsrResult
    from speech_tool.pipeline import Pipeline
    from speech_tool.polish import PassthroughPolisher
    from speech_tool.store import EventStore

    class BrokenWarmupAsr(AsrBackend):
        model = "broken-asr"

        def warmup(self):
            raise ImportError("scipy library load failed")

        def transcribe(self, audio_path, *, kind=None):
            return AsrResult("", self.model, "0", 0.0, 0.0)

    store = EventStore(tmp_path)
    pipe = Pipeline(store, asr=BrokenWarmupAsr(), polisher=PassthroughPolisher(), auto_start=False)
    client = TestClient(create_app(store, pipe))
    with pytest.raises(ImportError):
        pipe.warmup_asr()
    health = client.get("/api/health").json()
    assert health["asr"]["warmup_state"] == "failed"
    assert health["asr"]["warm"] is False
    assert "scipy" in (health["asr"]["warmup_error"] or "")
