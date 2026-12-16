"""측정 기반 신호 추출: 효과음·사운드 컷·Audio Swell(BGM/SFX 스템 음량), 흑백 전환(채도).

의미 분류(ASMR인지, 무슨 소리인지, 장르·무드)는 하지 않는다. 그 부분은 Gemini 웹/에이전트 단계 몫이며,
여기서는 시각과 종류만 측정해 '자동 감지' 라벨로 남긴다.
임계값(sfx_jump_db·silent_db·swell_rise_db)의 기본값은 config/analysis.json의 cues.
"""

import math
from statistics import median

from . import ffmpeg_tool
from .common import round_s, settings

POINT_LABEL = "기타 효과음(자동 감지)"   # 종류를 못 정할 때의 정직한 라벨
CUT_LABEL = "Music Drop(자동 감지)"
DESAT_NOTE = "채도 급감 구간 — 흑백 전환(Desaturate) 추정 (FFmpeg signalstats 측정)"

# 효과음 과검출 억제(#108). config/analysis.json은 건드리지 않고 모듈 상수로 둔다(sfx_jump_db·silent_db는 config 값 그대로).
SFX_MIN_GAP_SEC = 1.0          # 이 안의 두 히트는 하나로 합친다(더 센 쪽만 남김)
SFX_PEAK_ABOVE_P90_DB = 3.0    # BGM이 있는 스템: 정점이 스템 상위 10% 음량보다 이만큼 커야 효과음(그 이하는 BGM 드럼·리듬)
SFX_STRONG_JUMP_DB = 20.0      # 위 조건 미달이어도 직전 대비 이만큼 이상 튀면 인정
SFX_BGM_BURSTY_DB = 12.0       # 75% 지점 - 중앙값이 이보다 크면 BGM 없는 '효과음뿐' 스템 → 상대 필터 생략
SFX_BGM_FLOOR_DB = -65.0       # 중앙값이 이보다 작으면 BGM 없음으로 본다

# 효과음 종류 분류(#108): 스펙트럼 3가지 수치만 쓴다(ML 없음). 애매하면 '기타'.
SFX_LOW_HZ, SFX_HIGH_HZ = 250.0, 2000.0
SFX_LOW_SHARE = 0.6            # 250Hz 미만 에너지 비율 ≥ 이 값 → 저음 타격·폭발
SFX_HIT_MAX_SEC = 2.0          # 저음이어도 이보다 길면 타격이 아니라 지속음(웅웅·험) → 기타
SFX_HIGH_SHARE = 0.3           # 2kHz 초과 에너지 비율 ≥ 이 값(또는 무게중심 ≥ 2kHz) → 고음
SFX_CLICK_MAX_SEC = 0.3        # 고음이면서 이보다 짧으면 클릭·팝, 길면 기타
SFX_SWOOSH_MIN_SEC = 0.3       # 휙: 이 이상 길고
SFX_SWOOSH_SHIFT = 1.8         # 앞 1/3 대비 뒤 1/3 무게중심이 이 배수 이상 오르거나 내려감
# 후속(#114): Music Drop은 '지속되던 BGM이 갑자기 끊김'만. 효과음뿐인 스템(08)의 소리 사이 무음은 제외.
CUT_PRE_SEC = 0.5              # 끊기기 직전 이 시간 동안 계속 소리(silent_db 초과)가 이어져야 한다
CUT_PRE_BLOCK_SEC = 0.1        # 위 지속 확인은 이 블록 중앙값으로(1프레임 스파이크 제외)
CUT_PRE_MIN_FRAC = 0.8         # 블록 중 이 비율 이상이 소리가 있어야 한다(#118: 07처럼 BGM이 출렁이다 끊기면 직전에 한 블록쯤 얕게 빠진다). 끊기기 바로 앞 블록은 반드시 소리 있음
# 지속음(ASMR 추정, #114): BGM 스템에서 중앙값보다 SUSTAIN_DIP_DB 이상 낮지만 무음은 아닌 소리가 SUSTAIN_MIN_SEC 이상 이어지고
# 양옆(SUSTAIN_SIDE_SEC 안)에 BGM이 SUSTAIN_SIDE_DB 이상 더 크게 있는 구간(BGM이 빠지고 질감 있는 소리만 남은 틈). 시작·끝에 걸린 구간(페이드)은 제외.
SUSTAIN_DIP_DB = 6.0
SUSTAIN_MIN_SEC = 1.5
SUSTAIN_BLOCK_SEC = 0.25
SUSTAIN_SIDE_SEC = 1.5
SUSTAIN_SIDE_DB = 8.0
SUSTAIN_LABEL = "ASMR·지속음(자동 감지)"
SFX_LABELS = {"hit": "저음 타격·폭발(자동 감지)", "click": "클릭·팝(자동 감지)", "swoosh": "휙(자동 감지)",
              "other": POINT_LABEL}


def available():
    return ffmpeg_tool.available()


def _cfg(key, value):
    return settings("cues")[key] if value is None else value


def _has_bgm(env):
    """스템에 지속되는 BGM이 있는가 — 대부분 조용하고 짧은 소리뿐인 스템(효과음 전용)은 아니다."""
    med = median(env)
    return med > SFX_BGM_FLOOR_DB and _percentile(env, 0.75) - med < SFX_BGM_BURSTY_DB


def _sustained_before(env, i, win, silent_db):
    """i 직전 CUT_PRE_SEC 동안 짧은 블록 중앙값이 (거의) 모두 silent_db를 넘는가. 바로 앞 블록은 반드시 넘어야 한다."""
    blk = max(1, int(CUT_PRE_BLOCK_SEC / win))
    n = max(1, int(CUT_PRE_SEC / win) // blk)
    if i < n * blk:
        return False
    loud = [median(env[i - (k + 1) * blk:i - k * blk]) > silent_db for k in range(n)]
    return loud[0] and sum(loud) >= math.ceil(n * CUT_PRE_MIN_FRAC)


def detect_sustained(env, win, silent_db=None):
    """BGM 스템에서 'BGM이 빠지고 작은 소리만 이어지는' 구간 → point_sfx(지속음) 목록. BGM 없는 스템이면 빈 목록."""
    silent_db = _cfg("silent_db", silent_db)
    if not env or not _has_bgm(env):
        return []
    med = median(env)
    blk = max(1, int(SUSTAIN_BLOCK_SEC / win))
    bm = [median(env[k:k + blk]) for k in range(0, len(env) - blk + 1, blk)]
    side = max(1, int(SUSTAIN_SIDE_SEC / (blk * win)))
    out, start = [], None
    for k, v in enumerate(bm + [1e9]):
        inside = silent_db < v < med - SUSTAIN_DIP_DB
        if inside and start is None:
            start = k
        if not inside and start is not None:
            a, b, start = start, k, None
            if (b - a) * blk * win < SUSTAIN_MIN_SEC or a < 1 or b >= len(bm):
                continue
            level = median(bm[a:b])
            if max(bm[max(0, a - side):a]) >= level + SUSTAIN_SIDE_DB and max(bm[b:b + side]) >= level + SUSTAIN_SIDE_DB:
                out.append({"at": round_s(a * blk * win), "kind": "point_sfx", "label": SUSTAIN_LABEL,
                            "duration_sec": round_s((b - a) * blk * win)})
    return out


def detect_sfx(env, win, jump_db=None, floor_db=-40.0, silent_db=None, min_cut=0.2, merge=0.3,
               min_gap=SFX_MIN_GAP_SEC, peak_above_p90=SFX_PEAK_ABOVE_P90_DB):
    """음량 포락선에서 point_sfx(급상승)와 sound_cut(갑작스런 무음)을 찾는다.

    point_sfx는 (1) 직전 0.5초 중앙값 대비 jump_db 이상 급상승 (2) BGM 있는 스템이면 정점이 스템 상위 10%
    음량 + peak_above_p90 이상(또는 SFX_STRONG_JUMP_DB 이상 급상승) — BGM 드럼·리듬 제외
    (3) min_gap초 안에 둘이면 센 쪽만 남김. 라벨은 classify_sfx가 붙이기 전까지 '기타'.
    sound_cut(Music Drop)은 BGM 있는 스템에서, 끊기기 직전 CUT_PRE_SEC 동안 소리가 이어지던 경우만(#114).
    BGM 있는 스템에서 스파이크 기준을 못 넘는 지속음(BGM이 빠진 틈의 질감 소리)은 detect_sustained가 따로 찾아 합친다.
    """
    jump_db, silent_db = _cfg("sfx_jump_db", jump_db), _cfg("silent_db", silent_db)
    has_bgm = bool(env) and _has_bgm(env)
    events, look = [], max(1, int(0.5 / win))
    i, last_hit = look, -1e9
    while i < len(env):
        base = median(env[i - look:i])
        t = i * win
        if env[i] > floor_db and base > silent_db and env[i] - base >= jump_db and t - last_hit >= merge:
            j = i
            while j < len(env) and env[j] - base >= jump_db / 2:
                j += 1
            peak = max(env[i:j + 1])
            events.append({"at": round_s(t), "kind": "point_sfx", "label": POINT_LABEL,
                           "duration_sec": round_s((j - i) * win), "_peak": peak, "_jump": peak - base})
            last_hit = t
            i = j
            continue
        if env[i] < silent_db and base > floor_db:
            j = i
            while j < len(env) and env[j] < silent_db:
                j += 1
            if (j - i) * win >= min_cut and has_bgm and _sustained_before(env, i, win, silent_db):
                events.append({"at": round_s(t), "kind": "sound_cut", "label": CUT_LABEL,
                               "duration_sec": round_s((j - i) * win)})
            i = max(j, i + 1)
            continue
        i += 1
    if has_bgm:
        p90 = _percentile(env, 0.9)
        events = [e for e in events if e["kind"] != "point_sfx" or e["_peak"] >= p90 + peak_above_p90
                  or e["_jump"] >= SFX_STRONG_JUMP_DB]
    kept, last = [], None
    for e in events:  # min_gap 병합: 시간순으로 훑으며 가까운 히트는 정점이 큰 쪽만
        if e["kind"] == "point_sfx":
            if last is not None and e["at"] - last["at"] < min_gap:
                if e["_peak"] <= last["_peak"]:
                    continue
                kept.remove(last)
            last = e
        kept.append(e)
    for e in detect_sustained(env, win, silent_db):  # 스파이크 아닌 지속음: 근처(±min_gap)에 이미 히트가 있으면 생략
        if all(abs(e["at"] - k["at"]) >= min_gap for k in kept if k["kind"] == "point_sfx"):
            kept.append(e)
    kept.sort(key=lambda e: e["at"])
    for e in kept:
        e.pop("_peak", None)
        e.pop("_jump", None)
    return kept


def _band_shares(seg, sr):
    """(무게중심 Hz, 저음 비율, 고음 비율) — Hann 창 FFT 파워 기준."""
    import numpy as np
    n = max(512, len(seg))
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n)) ** 2
    f = np.fft.rfftfreq(n, 1.0 / sr)
    tot = sp.sum()
    if tot <= 0:
        return 0.0, 0.0, 0.0
    return float((sp * f).sum() / tot), float(sp[f < SFX_LOW_HZ].sum() / tot), float(sp[f > SFX_HIGH_HZ].sum() / tot)


def classify_sfx_segment(seg, sr, dur):
    """한 히트의 샘플 → 'hit'|'click'|'swoosh'|'other'. dur은 포락선에서 잰 길이(초)."""
    if len(seg) < 64:
        return "other"
    cent, low, high = _band_shares(seg, sr)
    if low >= SFX_LOW_SHARE:
        return "hit" if dur <= SFX_HIT_MAX_SEC else "other"
    if dur >= SFX_SWOOSH_MIN_SEC and len(seg) >= sr * 0.3:
        third = len(seg) // 3
        c0, c1 = _band_shares(seg[:third], sr)[0], _band_shares(seg[-third:], sr)[0]
        if c0 > 0 and c1 > 0 and max(c1 / c0, c0 / c1) >= SFX_SWOOSH_SHIFT:
            return "swoosh"
    if high >= SFX_HIGH_SHARE or cent >= SFX_HIGH_HZ:
        return "click" if dur <= SFX_CLICK_MAX_SEC else "other"
    return "other"


def classify_sfx(events, samples, sr):
    """point_sfx 라벨을 스펙트럼 분류로 채운다(제자리 수정). numpy가 없으면 '기타' 그대로."""
    try:
        import numpy as np
    except ImportError:
        return events
    x = np.asarray(samples, dtype=np.float64) / 32768.0
    for e in events:
        if e["kind"] != "point_sfx" or e["label"] == SUSTAIN_LABEL:
            continue
        a = max(0, int((e["at"] - 0.02) * sr))
        b = min(len(x), a + int(min(max(e["duration_sec"], 0.1) + 0.05, 1.0) * sr))
        e["label"] = SFX_LABELS[classify_sfx_segment(x[a:b], sr, e["duration_sec"])]
    return events


def _power_db(values):
    p = sum(10 ** (v / 10) for v in values) / len(values)
    return 10 * math.log10(p + 1e-12)


# Swell 전용 기본값(#97). 절대 음량이 아니라 스템 자신의 음량 분포를 기준으로 삼는다.
SWELL_AFTER_ABOVE_MEDIAN_DB = 1.0   # 오른 뒤 음량이 스템 중앙값보다 이만큼 커야 함
SWELL_BEFORE_BELOW_P10_DB = 6.0     # 오르기 전 음량이 스템 하위 10% 음량보다 이 이상 낮으면 무음 취급
SWELL_FLOOR_DB = -80.0              # 이보다 작은 스템은 사실상 무음 — 비교하지 않는다
SWELL_VERY_QUIET_DB = -65.0         # 중앙값이 이보다 작으면 BGM이 아니라 잔향·누설뿐이라 판단해 건너뜀
SWELL_QUIET_DB = -50.0              # 중앙값이 이보다 작으면 말소리 누설 가능성 → 보컬 휴지 확인
SWELL_ONSET_SEC = 0.5               # 조용한 스템: 정점이 후보 시각에서 이 안에 있어야(뒤쪽 소리가 평균을 끌어올린 것 제외)
SWELL_VOCAL_DIP_DB = 6.0            # 조용한 스템: 정점 순간 보컬이 보컬 중앙값보다 이만큼 낮아야(말 쉬는 틈) 인정
SWELL_SUSTAIN_SEC = 0.5             # 오른 뒤 음량이(오르기 전 + rise/2)를 이 시간 이상 이어서 넘겨야 함(1~2프레임 스파이크 제외, #107)
SWELL_SUSTAIN_BLOCK_SEC = 0.25      # 지속 확인은 이 길이 블록의 중앙값으로 판정(스파이크 한두 프레임에 속지 않음)
SWELL_BURSTY_DB = 12.0              # 스템의 75% 지점 음량 - 중앙값이 이보다 크면 '대부분 조용 + 짧은 소리뿐' → BGM 없음으로 보고 건너뜀(#107)
SWELL_VOCAL_MARGIN_DB = 0.5         # 보컬이 함께 올라도 BGM 상승폭이 보컬 상승폭을 rise*이 비율만큼 넘으면 누설이 아니라 진짜 상승(#107)


def _percentile(values, q):
    s = sorted(values)
    return s[int(q * (len(s) - 1))]


def detect_swells(env, win, span=1.5, rise_db=None, min_after=None, silent_db=None, gap=2.0, vocals_env=None):
    """span초 전후 평균 음량 차이가 rise_db 이상인 지점(클라이맥스 급상승).

    음량 기준은 스템 자신의 분포에 상대적이다(절대 -30/-50dBFS 고정은 작게 마스터링된 스템을 놓쳤다, #97).
    - 오른 뒤(after) > 스템 중앙값 + SWELL_AFTER_ABOVE_MEDIAN_DB, 오르기 전(before) > 하위 10% - SWELL_BEFORE_BELOW_P10_DB.
    - min_after·silent_db를 직접 넘기면 예전처럼 절대 기준(dBFS)을 추가로 건다. 기본(None)은 상대 기준만 쓴다.
    - 스템 중앙값이 SWELL_VERY_QUIET_DB보다 작으면 BGM이 없는 것으로 보고 빈 목록을 돌려준다.
    말소리 누설 방어(vocals_env = 같은 win의 보컬 스템 포락선, 선택):
    - 보컬이 같은 시점에 rise_db/2 이상 함께 오르면 말소리가 새어 든 것이므로 제외한다.
    - 중앙값이 SWELL_QUIET_DB보다 작은 아주 조용한 스템은 누설이 쉬워서 두 조건을 더 건다: (1) after 구간의 가장 큰
      순간이 후보 시각에서 SWELL_ONSET_SEC 안에 있어야 한다(뒤쪽의 다른 소리가 평균을 끌어올린 경우 제외),
      (2) 그 순간의 보컬 음량이 보컬 중앙값보다 SWELL_VOCAL_DIP_DB 이상 낮아야 한다(말이 쉬는 틈에 터진 소리).
    vocals_env가 없으면 이 두 검사는 건너뛴다.
    보컬이 함께 올라도 BGM 상승폭이 보컬 상승폭보다 rise_db * SWELL_VOCAL_MARGIN_DB 이상 크면 누설이 아니다(#107, 말과 함께 BGM이 커지는 경우).
    #107 추가: (1) 지속 — after 음량이 (before + rise_db/2)를 SWELL_SUSTAIN_SEC 이상 이어서 넘어야 한다(짧은 스파이크 제외).
    (2) 스템 75% 음량 - 중앙값이 SWELL_BURSTY_DB보다 크면 BGM이 없고 효과음 터짐뿐인 스템이라 빈 목록.
    """
    rise_db = _cfg("swell_rise_db", rise_db)
    n = max(1, int(span / win))
    if len(env) < 2 * n:
        return []
    med, p10 = median(env), _percentile(env, 0.1)
    if med < SWELL_VERY_QUIET_DB:
        return []
    if _percentile(env, 0.75) - med > SWELL_BURSTY_DB:
        return []
    blk = max(1, int(SWELL_SUSTAIN_BLOCK_SEC / win))
    need = max(1, round(SWELL_SUSTAIN_SEC / (blk * win)))
    voc = vocals_env if vocals_env and len(vocals_env) >= len(env) else None
    voc_med = median(voc) if voc else None
    quiet = med < SWELL_QUIET_DB
    cands = []
    for i in range(n, len(env) - n + 1):
        before, after = _power_db(env[i - n:i]), _power_db(env[i:i + n])
        if after - before < rise_db or after < SWELL_FLOOR_DB:
            continue
        if after <= med + SWELL_AFTER_ABOVE_MEDIAN_DB or before <= p10 - SWELL_BEFORE_BELOW_P10_DB:
            continue
        if min_after is not None and after <= min_after:
            continue
        if silent_db is not None and before <= silent_db:
            continue
        ok = 0
        while ok < need and i + (ok + 1) * blk <= len(env) and median(env[i + ok * blk:i + (ok + 1) * blk]) > before + rise_db / 2:
            ok += 1
        if ok < need:
            continue
        if voc:
            voc_rise = _power_db(voc[i:i + n]) - _power_db(voc[i - n:i])
            if voc_rise >= rise_db / 2 and (after - before) - voc_rise < rise_db * SWELL_VOCAL_MARGIN_DB:
                continue
            if quiet:
                peak = max(range(i, i + n), key=env.__getitem__)
                if (peak - i) * win > SWELL_ONSET_SEC:
                    continue
                if min(voc[max(0, peak - 1):peak + 2]) > voc_med - SWELL_VOCAL_DIP_DB:
                    continue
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


def run(video, workdir, duration, bgm_stem=None, win=0.05, vocals_stem=None, **_):
    """{"sfx_timeline", "swell_points", "variations"} — 측정 못 한 항목은 None."""
    out = {"sfx_timeline": None, "swell_points": None, "variations": []}
    if bgm_stem:
        env = ffmpeg_tool.loudness_envelope(bgm_stem, win=win)
        out["sfx_timeline"] = detect_sfx(env, win)
        if any(e["kind"] == "point_sfx" for e in out["sfx_timeline"]):
            samples, sr = ffmpeg_tool.pcm_samples(bgm_stem)
            classify_sfx(out["sfx_timeline"], samples, sr)
        vocals_env = ffmpeg_tool.loudness_envelope(vocals_stem, win=win) if vocals_stem else None
        out["swell_points"] = detect_swells(env, win, vocals_env=vocals_env)
    out["variations"] = detect_desaturation(ffmpeg_tool.saturation_series(video), duration)
    return out
