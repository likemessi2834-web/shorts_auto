"""autoclip 구간 선택(T-15 #58): 초별 신호 → 점수 → Peak 1 + End 1(+ 후보), 장면 컷·문장 경계 스냅, Claude 재순위(선택).

Peak = 점수가 가장 높은 창. 절정이 창 앞쪽(peak_lead)에 오게 맞춰 쇼츠 0초에 바로 Peak가 나오게 한다(docs/05 롱폼 접착제형
'0초 Peak 선행 배치'). End = 끝부분(tail)의 마무리 payoff: 점수 + 끝에 가까울수록 가산 + 결론 표현 가산 − 아웃트로 감점,
Peak와 겹치지 않는다. 임계값은 render/autoclip_signals.py DEFAULTS.
"""

import json

import numpy as np

from .autoclip_signals import SIGNALS

LLM_SYSTEM = (
    "너는 롱폼 영상에서 쇼츠용 구간을 고르는 편집자다. 후보마다 시각·측정 점수·근거·자막 발췌가 있다.\n"
    "Peak: 쇼츠 0초에 선행 배치할 가장 강한 순간(반전·웃음·감탄·결정적 장면, 맥락 없이도 바로 꽂히는 구간).\n"
    "End: 영상 끝부분의 마무리 payoff(결론·반전 회수·여운). 구독·좋아요 아웃트로는 고르지 않는다.\n"
    "peak_id는 peak_candidates에서, end_id는 end_candidates에서만 고른다. 이유는 한국어 한 문장.")
LLM_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["peak_id", "end_id", "peak_reason", "end_reason"],
    "properties": {k: {"type": "string"} for k in ("peak_id", "end_id", "peak_reason", "end_reason")},
}
LABELS = {"loud": "음량", "motion": "모션", "cuts": "장면 컷 밀도", "speech": "감탄·웃음·키워드"}


def robust_z(x, floor, clip):
    """중앙값·MAD 기준 양의 이탈만(0~clip). 평탄한 신호는 floor가 분모라 작은 흔들림이 튀지 않는다."""
    x = np.asarray(x, dtype=float)
    med = float(np.median(x))
    mad = float(np.median(np.abs(x - med))) * 1.4826
    return np.clip((x - med) / max(mad, floor), 0.0, clip)


def score_series(sig, cfg):
    """(초별 점수[이동평균], 신호별 z, 정규화 가중치). 없는 신호는 가중치에서 빠진다."""
    zs = {k: robust_z(sig[k], cfg["z_floor"][k], cfg["z_clip"]) for k in SIGNALS if sig.get(k) is not None}
    total = sum(cfg["weights"][k] for k in zs) or 1.0
    weights = {k: round(cfg["weights"][k] / total, 4) for k in zs}
    raw = sum(weights[k] * zs[k] for k in zs) if zs else np.zeros(sig["n"])
    k = max(1, int(cfg["smooth_s"]))
    return np.convolve(raw, np.ones(k) / k, mode="same"), zs, weights


def window_means(score, length):
    c = np.concatenate([[0.0], np.cumsum(score)])
    return (c[length:] - c[:-length]) / length  # 인덱스 = 시작 칸


def nms(values, length, count):
    """겹치지 않는 상위 count개 시작 칸(점수 내림차순)."""
    v, picks = np.array(values, dtype=float), []
    while len(picks) < count and v.size and np.isfinite(v.max()):
        s = int(np.argmax(v))
        picks.append(s)
        v[max(0, s - length + 1):s + length] = -np.inf
    return picks


def align_lead(score, means, s0, length, cfg):
    """동점(tie_ratio 안) 창 중에서 절정이 창의 peak_lead 위치에 오는 시작 칸. (시작 칸, 절정 칸)."""
    climax = s0 + int(np.argmax(score[s0:s0 + length]))
    best = means[s0]
    near = [s for s in range(max(0, s0 - length + 1), min(len(means), s0 + length))
            if means[s] >= best - abs(best) * cfg["tie_ratio"] - 1e-9 and s <= climax < s + length]
    target = climax - cfg["peak_lead"] * length
    return min(near or [s0], key=lambda s: (abs(s - target), s)), climax


def _nearest(t, points, lo, hi, tol):
    ok = [p for p in points if lo - 1e-6 <= p <= hi + 1e-6 and abs(p - t) <= tol]
    return min(ok, key=lambda p: abs(p - t)) if ok else None


def snap(start, end, sig, cfg, latest_start=None):
    """시작은 문장 시작(자막) 또는 장면 컷, 끝은 문장 끝 또는 장면 컷 중 snap_tol 안의 가장 가까운 점으로 옮긴다."""
    tol, lo_len, hi_len, dur = cfg["snap_tol_s"], cfg["min_len_s"], cfg["max_len_s"], sig["duration_sec"]
    how = {"start": None, "end": None}
    hi_s = min(end - lo_len, start + tol if latest_start is None else min(latest_start, start + tol))
    for name, pts in (("sentence", sig["sentence_starts"]), ("cut", sig["cut_times"])):
        p = _nearest(start, pts, max(0.0, end - hi_len), hi_s, tol)
        if p is not None:
            start, how["start"] = p, name
            break
    for name, pts in (("sentence", sig["sentence_ends"]), ("cut", sig["cut_times"])):
        p = _nearest(end, pts, start + lo_len, min(dur, start + hi_len), tol)
        if p is not None:
            end, how["end"] = p, name
            break
    return round(start, 2), round(min(end, dur), 2), how


def reasons(sig, zs, a, b):
    """창 [a, b) 안에서 평균 z가 1 이상인 신호의 사람이 읽는 근거."""
    step = sig["step_s"]
    i, j = int(a / step), max(int(a / step) + 1, int(np.ceil(b / step)))
    out = []
    for k, z in zs.items():
        if float(np.mean(z[i:j])) < 1.0:
            continue
        x = np.asarray(sig[k], dtype=float)
        if k == "loud":
            power = 10 * np.log10(np.mean(10 ** (x[i:j] / 10)) + 1e-12)
            out.append(f"음량 +{power - np.median(x):.1f}dB(영상 중앙값 대비)")
        elif k == "motion":
            out.append(f"모션 {np.mean(x[i:j]) / max(float(np.median(x)), 0.1):.1f}배(영상 중앙값 대비)")
        elif k == "cuts":
            out.append(f"장면 컷 {sum(1 for t in sig['cut_times'] if a <= t < b)}회")
        else:
            parts = [(n, int(np.sum(sig[key][i:j]))) for key, n in
                     (("exclaim", "감탄"), ("laugh", "웃음"), ("keyword", "키워드"))]
            out.append("자막 " + "·".join(f"{n} {c}회" for n, c in parts if c))
    return out or ["뚜렷한 단일 신호 없음(종합 점수 최고 구간)"]


def excerpt(sig, a, b, chars):
    if not sig.get("text"):
        return ""
    step = sig["step_s"]
    text = " ".join(t for t in sig["text"][int(a / step):int(np.ceil(b / step))] if t).strip()
    return text[:chars]


def segment(kind, cid, s_bin, length, score_val, sig, zs, cfg, climax=None):
    step = sig["step_s"]
    a, b = s_bin * step, min(sig["duration_sec"], (s_bin + length) * step)
    latest = None if climax is None else climax * step
    start, end, how = snap(a, b, sig, cfg, latest_start=latest)
    i, j = int(start / step), max(int(start / step) + 1, int(np.ceil(end / step)))
    seg = {"id": cid, "kind": kind, "start": start, "end": end, "duration": round(end - start, 2),
           "score": round(float(score_val), 4),  # 창 점수(스냅 전, End는 가산·감점 포함)
           "signals": {k: round(float(np.mean(z[i:j])), 3) for k, z in zs.items()},
           "reasons": reasons(sig, zs, start, end), "snapped": how,
           "excerpt": excerpt(sig, start, end, cfg["excerpt_chars"])}
    if climax is not None:
        seg["climax"] = round(climax * step, 2)
    return seg


def _bins(seconds, step):
    return max(1, int(round(seconds / step)))


def peak_candidates(score, zs, sig, cfg):
    step = sig["step_s"]
    length = _bins(cfg["peak_len_s"], step)
    means = window_means(score, length)
    segs = []
    for s0 in nms(means, length, 3 * int(cfg["candidates"])):
        s, climax = align_lead(score, means, s0, length, cfg)
        segs.append(segment("peak", "", s, length, means[s], sig, zs, cfg, climax))
    return distinct(segs, int(cfg["candidates"]), "p")


def end_candidates(score, zs, sig, cfg, exclude=None):
    """끝부분 tail에서 마무리 후보(End 점수 내림차순). exclude=(a, b)와 겹치는 창은 뺀다. 없으면 tail 밖으로 넓힌다."""
    step, n, dur = sig["step_s"], sig["n"], sig["duration_sec"]
    length = _bins(cfg["end_len_s"], step)
    means = window_means(score, length)
    tail = max(cfg["end_tail_min_s"], cfg["end_tail_ratio"] * dur)
    starts = np.arange(len(means))
    ends_t = np.minimum((starts + length) * step, dur)
    zero = np.zeros(n)
    conc = window_means(sig.get("conclusion", zero), length) > 0
    outro = window_means(sig.get("outro", zero) > 0, length)
    val = (means + cfg["end_recency_w"] * np.clip(1 - (dur - ends_t) / tail, 0, 1)
           + cfg["end_cue_w"] * conc - cfg["outro_w"] * outro)
    ok = np.ones(len(means), dtype=bool)
    if exclude is not None:
        ok &= (ends_t <= exclude[0] + 1e-6) | (starts * step >= exclude[1] - 1e-6)
    in_tail = ok & (starts * step >= dur - tail - 1e-6)
    mask = in_tail if in_tail.any() else ok
    if not mask.any():
        return []
    v = np.where(mask, val, -np.inf)
    segs = [segment("end", "", s, length, val[s], sig, zs, cfg) for s in nms(v, length, 3 * int(cfg["end_candidates"]))]
    return distinct(segs, int(cfg["end_candidates"]), "e")


def overlaps(a, b):
    return a["start"] < b["end"] - 1e-6 and b["start"] < a["end"] - 1e-6


def distinct(segs, count, prefix):
    """정렬·스냅 뒤 서로 겹치게 된 후보를 빼고 앞에서 count개, id = prefix01…"""
    out = []
    for seg in segs:
        if len(out) < count and not any(overlaps(seg, o) for o in out):
            out.append(dict(seg, id=f"{prefix}{len(out) + 1:02d}"))
    return out


def rerank(peaks, ends, sig, call):
    """Claude(carbon) 의미 재순위. (peak, end, 메모). 실패·범위 밖 id면 신호 순위 그대로."""
    keep = ("id", "start", "end", "score", "reasons", "excerpt")
    user = json.dumps({"duration_sec": sig["duration_sec"],
                       "peak_candidates": [{k: p[k] for k in keep} for p in peaks],
                       "end_candidates": [{k: e[k] for k in keep} for e in ends]}, ensure_ascii=False)
    try:
        out = call(system=LLM_SYSTEM, user=user, schema=LLM_SCHEMA, role="carbon")
    except (RuntimeError, ValueError, OSError) as e:
        return None, None, f"Claude 재순위 실패 → 신호 순위 사용: {e}"
    peak = next((p for p in peaks if p["id"] == out.get("peak_id")), None)
    end = next((e for e in ends if e["id"] == out.get("end_id")), None)
    if peak is not None:
        peak = dict(peak, llm_reason=str(out.get("peak_reason", "")))
    if end is not None:
        end = dict(end, llm_reason=str(out.get("end_reason", "")))
    return peak, end, None


def choose(sig, cfg, call=None):
    """{"peak", "end", "candidates", "end_candidates", "weights", "rank_source", "notes"}."""
    need = cfg["min_len_s"] * 2
    if sig["duration_sec"] < need:
        raise ValueError(f"영상이 너무 짧음: {sig['duration_sec']}초 (Peak+End에 최소 {need}초)")
    score, zs, weights = score_series(sig, cfg)
    peaks = peak_candidates(score, zs, sig, cfg)
    peak = peaks[0]
    ends = end_candidates(score, zs, sig, cfg, exclude=(peak["start"], peak["end"]))
    notes, source = list(sig.get("notes", [])), "signals"
    end = ends[0] if ends else None
    if call is not None and sig.get("text"):
        p2, e2, note = rerank(peaks, ends, sig, call)
        if note:
            notes.append(note)
        else:
            source = "llm"
            peak = p2 or peak
            end = e2 if e2 is not None and not overlaps(e2, peak) else None
    if end is None or overlaps(end, peak):
        rest = end_candidates(score, zs, sig, cfg, exclude=(peak["start"], peak["end"]))
        end = rest[0] if rest else None
    if end is None:
        raise ValueError("Peak와 겹치지 않는 End 구간을 찾지 못함")
    return {"peak": peak, "end": end, "candidates": peaks, "end_candidates": ends, "weights": weights,
            "rank_source": source, "notes": notes, "score_series": [round(float(x), 3) for x in score]}
