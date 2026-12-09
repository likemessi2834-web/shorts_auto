"""WhisperX 어댑터: 단어 단위 타임스탬프 + 화자 분리 → transcript (schemas/analysis.schema.json).

설정(인자 > 환경변수 > config/analysis.json의 whisper·device):
  model        ANALYZE_WHISPER_MODEL   기본 large-v3 (CPU면 small/medium 권장)
  device       ANALYZE_DEVICE          null이면 cuda 가능하면 cuda, 아니면 cpu
  compute_type ANALYZE_WHISPER_COMPUTE null이면 cuda=float16, cpu=int8
  language     (--language)            null이면 WhisperX 자동 감지
  diarize      HF_TOKEN 있으면 pyannote 화자 분리 (Hugging Face 토큰, 모델 약관 동의 필요)
"""

import os

from .common import INSTALL_HINT, missing_modules, resolve_device, round_s, setting


def available():
    missing = missing_modules("whisperx", "torch")
    if missing:
        return False, f"{', '.join(missing)} 미설치 ({INSTALL_HINT})"
    note = "" if os.environ.get("HF_TOKEN") else " / HF_TOKEN 없음 → 화자 분리 생략"
    return True, "WhisperX" + note


def _vad_safe_globals():
    """torch 2.6+ weights_only 로딩에서 whisperx 동봉 pyannote VAD 체크포인트가 쓰는 클래스만 허용한다(#77)."""
    import collections
    import contextlib
    import typing

    import torch
    ser = getattr(torch, "serialization", None)
    if ser is None or not hasattr(ser, "safe_globals"):
        return contextlib.nullcontext()
    allowed = [typing.Any, list, dict, int, collections.defaultdict]
    try:
        import torch.torch_version
        from omegaconf.base import ContainerMetadata, Metadata
        from omegaconf.dictconfig import DictConfig
        from omegaconf.listconfig import ListConfig
        from omegaconf.nodes import AnyNode
        allowed += [torch.torch_version.TorchVersion, ContainerMetadata, Metadata, DictConfig, ListConfig, AnyNode]
        from pyannote.audio.core.model import Introspection
        from pyannote.audio.core.task import Problem, Resolution, Specifications
        allowed += [Introspection, Problem, Resolution, Specifications]
    except ImportError:
        pass
    return ser.safe_globals(allowed)


def _diarization_pipeline(whisperx, token, device):
    try:
        from whisperx.diarize import DiarizationPipeline
    except ImportError:
        DiarizationPipeline = whisperx.DiarizationPipeline
    try:
        return DiarizationPipeline(use_auth_token=token, device=device)
    except TypeError:  # 최신 whisperx는 token= 인자
        return DiarizationPipeline(token=token, device=device)


def run(video, workdir, audio=None, model=None, device=None, compute_type=None, language=None,
        batch_size=8, diarize=True, hf_token=None, **_):
    """{"transcript": {...}, "notes": [..]}. audio = 16k 모노 WAV (없으면 video를 직접 읽음)."""
    import whisperx  # 지연 import (torch 포함, 무거움)

    device = resolve_device(device)
    model = setting("whisper", "model", model, "ANALYZE_WHISPER_MODEL")
    language = setting("whisper", "language", language)
    compute_type = setting("whisper", "compute_type", compute_type, "ANALYZE_WHISPER_COMPUTE") or (
        "float16" if device == "cuda" else "int8")
    notes = [f"whisperx model={model} device={device} compute={compute_type}"]

    audio_arr = whisperx.load_audio(str(audio or video))
    with _vad_safe_globals():  # VAD 모델은 load_model·transcribe 중에 torch.load된다
        asr = whisperx.load_model(model, device, compute_type=compute_type, language=language)
        result = asr.transcribe(audio_arr, batch_size=batch_size)
    lang = result.get("language") or language or "und"
    if result.get("segments"):
        align_model, meta = whisperx.load_align_model(language_code=lang, device=device)
        result = whisperx.align(result["segments"], align_model, meta, audio_arr, device,
                                return_char_alignments=False)

    token = hf_token or os.environ.get("HF_TOKEN")
    if diarize and token and result.get("segments"):
        diar = _diarization_pipeline(whisperx, token, device)
        result = whisperx.assign_word_speakers(diar(audio_arr), result)
    elif diarize:
        notes.append("화자 분리 생략: HF_TOKEN 없음")
    return {"transcript": normalize(result, lang), "notes": notes}


def normalize(result, language):
    """WhisperX 결과 → schema transcript. 시각이 빠진 단어(숫자 등)는 이웃 단어로 보간한다."""
    words = []
    for seg in result.get("segments", []):
        seg_start, seg_end = seg.get("start"), seg.get("end")
        seg_words = seg.get("words") or []
        for k, w in enumerate(seg_words):
            text = str(w.get("word", w.get("text", ""))).strip()
            if not text:
                continue
            start, end = w.get("start"), w.get("end")
            if start is None:
                start = words[-1]["end"] if words else (seg_start or 0.0)
            if end is None:
                nxt = next((x.get("start") for x in seg_words[k + 1:] if x.get("start") is not None), None)
                end = nxt if nxt is not None else (seg_end if seg_end is not None else start)
            item = {"text": text, "start": round_s(max(0.0, start)), "end": round_s(max(start, end))}
            speaker = w.get("speaker") or seg.get("speaker")
            if speaker:
                item["speaker"] = str(speaker)
            if w.get("score") is not None:
                item["score"] = round(min(1.0, max(0.0, float(w["score"]))), 3)
            words.append(item)
    transcript = {"language": language if len(str(language)) >= 2 else "und", "words": words}
    speakers = sorted({w["speaker"] for w in words if "speaker" in w})
    if speakers:
        transcript["speakers"] = speakers
    return transcript
