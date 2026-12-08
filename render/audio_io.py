"""WAV 읽기·쓰기 (numpy, PCM16). 믹서·효과음 생성기 공용. 디코딩·리샘플은 render/common.py의 FFmpeg 도구를 쓴다."""

import wave
from pathlib import Path

import numpy as np

from .common import atomic_output


def read_wav(path):
    """(float32 배열 [샘플, 채널], 샘플레이트). PCM16 WAV만."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"PCM16 WAV만 지원: {path}")
        ch, sr, raw = w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32).reshape(-1, ch) / 32768.0, sr


def write_wav(path, data, sample_rate):
    """data: 모노 [샘플] 또는 [샘플, 채널] float → PCM16 WAV (원자적). [-1, 1]로 잘라 쓴다."""
    data = np.asarray(data, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    pcm = np.round(np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
    with atomic_output(path) as tmp:
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(pcm.shape[1])
            w.setsampwidth(2)
            w.setframerate(int(sample_rate))
            w.writeframes(pcm.tobytes())
    return Path(path)


def db_to_gain(db):
    return float(10.0 ** (float(db) / 20.0))


def rms_db(x):
    """RMS 레벨(dBFS). 무음은 -120."""
    x = np.asarray(x, dtype=np.float64)
    r = float(np.sqrt(np.mean(x * x))) if x.size else 0.0
    return 20.0 * np.log10(r) if r > 1e-6 else -120.0
