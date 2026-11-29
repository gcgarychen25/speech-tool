from __future__ import annotations

import importlib.metadata
import os
import time
import wave
from dataclasses import dataclass
from pathlib import Path

from speech_tool.config import (
    DEFAULT_ASR_DTYPE,
    DEFAULT_ASR_MODEL,
    DEFAULT_WHISPER_ASR_MODEL,
)
from speech_tool.lexicon import qwen_asr_context, whisper_initial_prompt
from speech_tool.media import ensure_wav_16k
from speech_tool.textnorm import to_simplified


@dataclass
class AsrResult:
    text: str
    model: str
    version: str
    elapsed_seconds: float
    rtf: float


class AsrBackend:
    def transcribe(self, audio_path: Path, *, kind: str | None = None) -> AsrResult:
        raise NotImplementedError


class FailingAsr(AsrBackend):
    def transcribe(self, audio_path: Path, *, kind: str | None = None) -> AsrResult:
        raise RuntimeError("Injected ASR failure")


def _normalize_asr_dtype_name(name: str) -> str:
    key = (
        name.strip()
        .lower()
        .replace("fp16", "float16")
        .replace("fp32", "float32")
        .replace("bf16", "bfloat16")
    )
    if key not in {"float16", "float32", "bfloat16"}:
        raise ValueError(
            f"Unsupported SPEECH_TOOL_ASR_DTYPE={name!r}; use fp16, float16, bf16, or float32"
        )
    return key


def _resolve_mlx_dtype(name: str):
    import mlx.core as mx

    return {
        "float16": mx.float16,
        "float32": mx.float32,
        "bfloat16": mx.bfloat16,
    }[_normalize_asr_dtype_name(name)]


def _wav_duration_seconds(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            if rate <= 0:
                return 0.0
            return handle.getnframes() / float(rate)
    except Exception:
        return 0.0


def _prepare_wav(audio_path: Path) -> tuple[Path, Path | None]:
    if audio_path.suffix.lower() == ".wav":
        return audio_path, None
    wav = audio_path.with_suffix(".asr.wav")
    ensure_wav_16k(audio_path, wav)
    return wav, wav


class MlxQwen3Asr(AsrBackend):
    def __init__(self, model: str | None = None, dtype: str | None = None):
        self.model = model or DEFAULT_ASR_MODEL
        self.dtype_name = dtype or DEFAULT_ASR_DTYPE
        self._session = None
        self._warm = False

    def _ensure_session(self):
        if self._session is not None:
            return self._session
        try:
            from mlx_qwen3_asr import Session
        except Exception as exc:
            raise RuntimeError(
                "mlx-qwen3-asr is not available. Install with: pip install mlx-qwen3-asr"
            ) from exc
        self._session = Session(
            model=self.model, dtype=_resolve_mlx_dtype(self.dtype_name)
        )
        return self._session

    def warmup(self) -> None:
        import numpy as np

        session = self._ensure_session()
        silence = np.zeros(16000, dtype=np.float32)
        session.transcribe(silence, context="")
        self._warm = True

    def transcribe(
        self, audio_path: Path, *, kind: str | None = None, course: str | None = None
    ) -> AsrResult:
        session = self._ensure_session()
        started = time.perf_counter()
        work, cleanup = _prepare_wav(audio_path)
        try:
            out = session.transcribe(
                str(work),
                context=qwen_asr_context(kind, course) or "",
            )
            elapsed = time.perf_counter() - started
            duration = _wav_duration_seconds(work)
            text = to_simplified((getattr(out, "text", None) or "").strip())
            rtf = elapsed / duration if duration > 0 else elapsed
            return AsrResult(
                text=text,
                model=self.model,
                version=_pkg_version("mlx-qwen3-asr"),
                elapsed_seconds=elapsed,
                rtf=rtf,
            )
        finally:
            if cleanup and cleanup.exists():
                cleanup.unlink(missing_ok=True)


class MlxWhisperAsr(AsrBackend):
    def __init__(self, model: str | None = None):
        if model is not None:
            self.model = model
        elif "SPEECH_TOOL_ASR_MODEL" in os.environ:
            self.model = os.environ["SPEECH_TOOL_ASR_MODEL"]
        else:
            self.model = DEFAULT_WHISPER_ASR_MODEL
        self._warm = False

    def warmup(self) -> None:
        import numpy as np

        silence = np.zeros(16000, dtype=np.float32)
        self._transcribe_array(silence)
        self._warm = True

    def transcribe(
        self, audio_path: Path, *, kind: str | None = None, course: str | None = None
    ) -> AsrResult:
        try:
            import mlx_whisper  # noqa: F401
        except Exception as exc:
            raise RuntimeError(
                "mlx-whisper is not available. Install with: pip install mlx-whisper"
            ) from exc

        started = time.perf_counter()
        work, cleanup = _prepare_wav(audio_path)
        try:
            out = self._run(str(work), kind=kind, course=course)
            elapsed = time.perf_counter() - started
            return self._to_result(out, elapsed)
        finally:
            if cleanup and cleanup.exists():
                cleanup.unlink(missing_ok=True)

    def _transcribe_array(self, audio, *, kind: str | None = None) -> AsrResult:
        started = time.perf_counter()
        out = self._run(audio, kind=kind)
        elapsed = time.perf_counter() - started
        return self._to_result(out, elapsed)

    def _run(self, audio, *, kind: str | None = None, course: str | None = None):
        import mlx_whisper

        return mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=self.model,
            word_timestamps=False,
            condition_on_previous_text=False,
            hallucination_silence_threshold=2.0,
            initial_prompt=whisper_initial_prompt(kind, course) or None,
            verbose=None,
        )

    def _to_result(self, out: dict, elapsed: float) -> AsrResult:
        text = to_simplified((out.get("text") or "").strip())
        duration = 0.0
        for segment in out.get("segments") or []:
            duration = max(duration, float(segment.get("end") or 0))
        rtf = elapsed / duration if duration > 0 else elapsed
        version = _pkg_version("mlx-whisper")
        return AsrResult(
            text=text,
            model=self.model,
            version=version,
            elapsed_seconds=elapsed,
            rtf=rtf,
        )


def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def default_asr() -> AsrBackend:
    kind = os.environ.get("SPEECH_TOOL_ASR_BACKEND", "mlx-qwen3").strip().lower()
    if kind == "fail":
        return FailingAsr()
    if kind in {"mlx-whisper", "mlx", "whisper"}:
        return MlxWhisperAsr()
    if kind in {"mlx-qwen3", "qwen3", "qwen"}:
        return MlxQwen3Asr()
    raise ValueError(
        f"Unknown SPEECH_TOOL_ASR_BACKEND={kind!r}; use mlx-qwen3 or mlx-whisper"
    )
