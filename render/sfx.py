"""절차 생성(procedural) 효과음 (T-14, #57): numpy로 짧은 효과음을 만들어 media/sfx_cache/에 캐시한다.

저장소에는 효과음 오디오 파일이 없다(미디어는 git 제외). prompts/knowledge/sensory_sfx.json의 모든 id마다 생성기가 하나씩 있고,
런타임에 만들어 WAV로 캐시한다. 같은 id는 항상 같은 소리(고정 시드). 소리는 임시 대역이다 — 실제 CC0 효과음 팩을 넣으면
`media/sfx_cache/<id>_<sr>.wav`를 그 파일로 바꾸면 믹서가 그대로 쓴다(캐시가 있으면 다시 만들지 않는다).
"""

import json
from pathlib import Path

import numpy as np

from .audio_io import read_wav, write_wav
from .common import ROOT

KNOWLEDGE = ROOT / "prompts" / "knowledge" / "sensory_sfx.json"
PEAK = 0.8


def knowledge_items():
    return json.loads(KNOWLEDGE.read_text(encoding="utf-8"))["items"]


def _t(sr, sec):
    return np.arange(int(sr * sec)) / sr


def _rng(name):
    return np.random.default_rng(sum(map(ord, name)))


def _env(t, attack, decay):
    return np.minimum(t / max(attack, 1e-4), 1.0) * np.exp(-t / decay)


def _lowpass(x, cutoff, sr):
    """한 극 저역 통과(cutoff: 스칼라 또는 샘플별 배열 Hz)."""
    a = 1.0 - np.exp(-2 * np.pi * np.broadcast_to(cutoff, x.shape) / sr)
    y, acc = np.empty_like(x), 0.0
    for i in range(len(x)):
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def _highpass(x, cutoff, sr):
    return x - _lowpass(x, cutoff, sr)


def _sweep(t, f0, f1):
    """f0→f1 지수 스윕 사인."""
    k = np.log(f1 / f0) / t[-1]
    return np.sin(2 * np.pi * f0 * (np.exp(k * t) - 1) / k)


def whoosh(sr):
    t = _t(sr, 0.45)
    y = _lowpass(_rng("whoosh").standard_normal(len(t)), 300 + 5000 * np.sin(np.pi * t / t[-1]) ** 2, sr)
    return y * np.sin(np.pi * t / t[-1]) ** 1.5


def pop(sr):
    t = _t(sr, 0.14)
    return _sweep(t, 700, 180) * _env(t, 0.002, 0.04)


def ding(sr):
    t = _t(sr, 0.7)
    return (np.sin(2 * np.pi * 1320 * t) + 0.4 * np.sin(2 * np.pi * 1980 * t)) * _env(t, 0.003, 0.18)


def riser(sr):
    t = _t(sr, 1.5)
    noise = _lowpass(_rng("riser").standard_normal(len(t)), 400 + 4000 * t / t[-1], sr)
    return (0.6 * noise + 0.5 * _sweep(t, 180, 1500)) * (t / t[-1]) ** 2 * np.minimum((t[-1] - t) / 0.03, 1.0)


def click(sr):
    t = _t(sr, 0.05)
    noise = _highpass(_rng("click").standard_normal(len(t)), 1500, sr)
    return (0.5 * noise + np.sin(2 * np.pi * 2800 * t)) * _env(t, 0.0005, 0.006)


def thud(sr):
    """BGM이 뚝 끊기는 지점(사운드 컷)에 낮게 한 번 깔리는 소리."""
    t = _t(sr, 0.4)
    return _sweep(t, 110, 38) * _env(t, 0.002, 0.12)


def explosion(sr):
    t = _t(sr, 1.0)
    boom = _sweep(t, 120, 30) * _env(t, 0.003, 0.25)
    rumble = _lowpass(_rng("explosion").standard_normal(len(t)), 900, sr) * _env(t, 0.002, 0.2)
    return 0.8 * boom + 0.7 * rumble


def crunch(sr):
    t, rng = _t(sr, 0.35), _rng("crunch")
    y = np.zeros(len(t))
    n = int(0.05 * sr)
    for start in (0.0, 0.07, 0.15, 0.22):
        i = int(start * sr)
        y[i:i + n] += _highpass(rng.standard_normal(n), 800, sr) * _env(np.arange(n) / sr, 0.001, 0.012)
    return y


def knife_chop(sr):
    t = _t(sr, 0.18)
    tap = _highpass(_rng("knife").standard_normal(len(t)), 2500, sr) * _env(t, 0.0005, 0.008)
    return tap + 0.7 * _sweep(t, 220, 90) * _env(t, 0.001, 0.03)


def carbonation(sr):
    t, rng = _t(sr, 0.9), _rng("carbonation")
    y = np.zeros(len(t))
    n = int(0.008 * sr)
    for pos in rng.uniform(0, 0.85, 90):
        i = int(pos * sr)
        y[i:i + n] += rng.uniform(0.2, 1.0) * _highpass(rng.standard_normal(n), 3000, sr) * _env(np.arange(n) / sr, 0.0005, 0.002)
    return y * (1 - t / t[-1] * 0.6)


def water_engine(sr):
    t = _t(sr, 1.0)
    water = _lowpass(_rng("water").standard_normal(len(t)), 1400, sr) * (0.6 + 0.4 * np.sin(2 * np.pi * 6 * t))
    engine = np.sin(2 * np.pi * 70 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 11 * t)) * 0.5
    return (water + engine) * np.minimum(np.minimum(t / 0.08, (t[-1] - t) / 0.2), 1.0)


# sensory_sfx.json id → 생성기. ding·riser·click은 믹서 내부 용도의 보조 항목(JSON에 없어도 만든다).
GENERATORS = {
    "whoosh": whoosh,
    "pop": pop,
    "sound_cut_music_drop": thud,
    "crunch": crunch,
    "asmr_water_engine": water_engine,
    "explosion_red_caption": explosion,
    "audio_swell": riser,
    "carbonation_sound": carbonation,
    "knife_chop": knife_chop,
    "point_sfx_contextual": click,
    "ding": ding,
    "riser": riser,
    "click": click,
}


def generate(sfx_id, sample_rate):
    """모노 float32 배열(최대 진폭 PEAK). 모르는 id는 KeyError."""
    y = np.asarray(GENERATORS[sfx_id](int(sample_rate)), dtype=np.float64)
    return (y / max(float(np.max(np.abs(y))), 1e-9) * PEAK).astype(np.float32)


def cache_path(cache_dir, sfx_id, sample_rate):
    return Path(cache_dir) / f"{sfx_id}_{int(sample_rate)}.wav"


def load(sfx_id, cache_dir, sample_rate):
    """캐시(WAV)가 있으면 그것을, 없으면 만들어 쓰고 돌려준다. 캐시는 외부 효과음 파일로 바꿔 끼울 수 있다."""
    path = cache_path(cache_dir, sfx_id, sample_rate)
    if not path.is_file():
        write_wav(path, generate(sfx_id, sample_rate), sample_rate)
    data, sr = read_wav(path)
    if sr != int(sample_rate):
        raise ValueError(f"캐시 샘플레이트 불일치: {path} ({sr} != {sample_rate})")
    return data.mean(axis=1)
