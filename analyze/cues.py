"""측정 기반 신호 추출: 효과음·사운드 컷·Audio Swell(BGM/SFX 스템 음량), 흑백 전환(채도).

의미 분류(ASMR인지, 무슨 소리인지, 장르·무드)는 하지 않는다. 그 부분은 Gemini 웹/에이전트 단계 몫이며,
여기서는 시각과 종류만 측정해 '자동 감지' 라벨로 남긴다.
임계값(sfx_jump_db·silent_db·swell_rise_db)의 기본값은 config/analysis.json의 cues.
"""

import math
from statistics import median

from . import ffmpeg_tool
from .common import round_s, settings

POINT_LABEL = "미분류 타격음(자동 감지)"
CUT_LABEL = "Music Drop(자동 감지)"
DESAT_NOTE = "채도 급감 구간 — 흑백 전환(Desaturate) 추정 (FFmpeg signalstats 측정)"


def available():
    return ffmpeg_tool.available()


def _cfg(key, value):
    return settings("cues")[key] if value is None else value


def detect_sfx(env, win, jump_db=None, floor_db=-40.0, silent_db=None, min_cut=0.2, merge=0.3):
    """음량 포락선에서 point_sfx(급상승)와 sound_cut(갑작스런 무음)을 찾는다."""
    jump_db, silent_db = _cfg("sfx_jump_db", jump_db), _cfg("silent_db", silent_db)
    events, look = [], max(1, int(0.5 / win))
    i, last_hit = look, -1e9
    while i < len(env):
        base = median(env[i - look:i])
        t = i * win
        if env[i] > floor_db and base > silent_db and env[i] - base >= jump_db and t - last_hit >= merge:
            j = i
            while j < len(env) and env[j] - base >= jump_db / 2:
                j += 1
            events.append({"at": round_s(t), "kind": "point_sfx", "label": POINT_LABEL,
                           "duration_sec": round_s((j - i) * win)})
            last_hit = t
            i = j
            continue
        if env[i] < silent_db and base > floor_db:
            j = i
            while j < len(env) and env[j] < silent_db:
                j += 1
            if (j - i) * win >= min_cut:
                events.append({"at": round_s(t), "kind": "sound_cut", "label": CUT_LABEL,
                               "duration_sec": round_s((j - i) * win)})
            i = max(j, i + 1)
            continue
        i += 1
    return events


def _power_db(values):
    p = sum(10 ** (v / 10) for v in values) / len(values)
    return 10 * math.log10(p + 1e-12)


def detect_swells(env, win, span=1.5, rise_db=None, min_after=-30.0, silent_db=None, gap=2.0):
    """span초 전후 평균 음량 차이가 rise_db 이상인 지점(클라이맥스 급상승)."""
    rise_db, silent_db = _cfg("swell_rise_db", rise_db), _cfg("silent_db", silent_db)
    n = max(1, int(span / win))
    cands = []
    for i in range(n, len(env) - n + 1):
        before, after = _power_db(env[i - n:i]), _power_db(env[i:i + n])
        if after > min_after and before > silent_db and after - before >= rise_db:
            cands.append((after - before, i * win))
    points = []
    for _, t in sorted(cands, reverse=True):
        if all(abs(t - p) >= gap for p in points):
            points.append(t)
    return sorted(round_s(p) for p in points)


def detect_desaturation(series, duration, ratio=0.25, min_len=0.5, min_median=10.0):
    """채도가 영상 중앙값의 ratio 미만으로 떨어진 구간 → variations(desaturate)."""
    if not series:
        return []
    med = median(s for _, s in series)
    if med < min_median:
        return []  # 원래 무채색 영상이면 '전환'이 아니다
    step = series[1][0] - series[0][0] if len(series) > 1 else 0.2
    runs, start, prev = [], None, None
    for t, s in series:
        if s < med * ratio:
            start = t if start is None else start
            prev = t
        elif start is not None:
            runs.append((start, prev + step))
            start = None
    if start is not None:
        runs.append((start, prev + step))
    return [{"element": "desaturate", "start": round_s(a), "end": round_s(min(b, duration)),
             "description": DESAT_NOTE} for a, b in runs if b - a >= min_len]


def run(video, workdir, duration, bgm_stem=None, win=0.05, **_):
    """{"sfx_timeline", "swell_points", "variations"} — 측정 못 한 항목은 None."""
    out = {"sfx_timeline": None, "swell_points": None, "variations": []}
    if bgm_stem:
        env = ffmpeg_tool.loudness_envelope(bgm_stem, win=win)
        out["sfx_timeline"] = detect_sfx(env, win)
        out["swell_points"] = detect_swells(env, win)
    out["variations"] = detect_desaturation(ffmpeg_tool.saturation_series(video), duration)
    return out
