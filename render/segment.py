"""참조 구간 선택: 클린 음성에서 가장 깨끗한 5~15초 연속 발화 구간을 고른다 (FR-06).

측정(measure)은 FFmpeg(silencedetect + RMS 음량 곡선), 선택(pick_segment)은 측정값만 보는 순수 함수다.
규칙(config/tts.json reference): min_sec·max_sec·target_sec, min_level_db(발화 평균 음량 하한),
max_silence_ratio(구간 안 무음 비율 상한), silence_db·silence_min_sec(무음 판정),
break_silence_sec(이 길이 이상 무음이면 발화가 끊긴 것으로 본다).
"""

import re

from analyze import ffmpeg_tool

from .common import media_duration, run_cmd, settings


def rules(**override):
    out = dict(settings("reference"))
    out.update({k: v for k, v in override.items() if v is not None})
    return out


def detect_silences(audio, silence_db, min_sec, duration):
    """[(start, end)] — FFmpeg silencedetect 메타데이터를 stdout으로 받아 읽는다."""
    out = run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-i", audio, "-vn", "-af",
                   f"silencedetect=n={silence_db}dB:d={min_sec},ametadata=mode=print:file=-",
                   "-f", "null", "-"]).decode("utf-8", "replace")
    silences, start = [], None
    for key, val in re.findall(r"lavfi\.silence_(start|end)=(-?[0-9.]+)", out):
        if key == "start":
            start = max(0.0, float(val))
        elif start is not None:
            silences.append((start, float(val)))
            start = None
    if start is not None:  # 파일 끝까지 무음이면 end가 찍히지 않는다
        silences.append((start, duration))
    return silences


def measure(audio, rule=None):
    """{"duration", "silences", "envelope", "win"} — pick_segment 입력."""
    rule = rule or rules()
    duration = media_duration(audio)
    win = float(rule["envelope_win_sec"])
    return {
        "duration": duration,
        "silences": detect_silences(audio, rule["silence_db"], rule["silence_min_sec"], duration),
        "envelope": ffmpeg_tool.loudness_envelope(audio, win=win),
        "win": win,
    }


def speech_runs(duration, silences, break_sec):
    """무음의 여집합 = 발화 조각. break_sec보다 짧은 무음으로만 떨어진 조각은 한 run으로 묶는다.
    [(run_start, run_end, [(piece_start, piece_end), ...])]"""
    pieces, t = [], 0.0
    for s, e in sorted(silences):
        s, e = max(0.0, s), min(duration, e)
        if s - t > 1e-3:
            pieces.append((t, s))
        t = max(t, e)
    if duration - t > 1e-3:
        pieces.append((t, duration))
    runs = []
    for p in pieces:
        if runs and p[0] - runs[-1][-1][1] < break_sec:
            runs[-1].append(p)
        else:
            runs.append([p])
    return [(r[0][0], r[-1][1], r) for r in runs]


def _overlap(silences, start, end):
    return sum(max(0.0, min(e, end) - max(s, start)) for s, e in silences)


def _percentile(values, q):
    vals = sorted(values)
    return vals[min(len(vals) - 1, int(q * len(vals)))]


def window_stats(start, end, silences, envelope, win, silence_db, global_noise):
    """구간 지표: silence_ratio, mean_db(발화 프레임 평균), std_db, snr_db(발화 - 구간 무음 바닥)."""
    frames = envelope[int(start / win):max(int(start / win) + 1, int(end / win))]
    speech = [v for v in frames if v > silence_db] or [silence_db]
    quiet = [v for v in frames if v <= silence_db]
    mean = sum(speech) / len(speech)
    std = (sum((v - mean) ** 2 for v in speech) / len(speech)) ** 0.5
    noise = _percentile(quiet, 0.5) if quiet else global_noise
    return {"silence_ratio": round(_overlap(silences, start, end) / (end - start), 3),
            "mean_db": round(mean, 2), "std_db": round(std, 2), "snr_db": round(mean - noise, 2)}


def score(stats, duration, cut, rule):
    span = max(1e-6, float(rule["max_sec"]) - float(rule["min_sec"]))
    dur_score = 1.0 - abs(duration - float(rule["target_sec"])) / span
    snr_term = min(1.0, max(0.0, stats["snr_db"] / 40.0))
    return round(snr_term + 0.5 * dur_score - stats["silence_ratio"]
                 - 0.5 * min(1.0, stats["std_db"] / 10.0) - (0.2 if cut else 0.0), 4)


def pick_segment(duration, silences, envelope, win, rule):
    """가장 점수가 높은 구간 dict(start, end, duration, 지표, score, cut) 또는 None.

    후보 시작점 = 발화 조각의 시작(말 머리), 끝점 = 조각의 끝(말 끝) 중 min~max초 거리.
    run이 max보다 길면 start+target 지점에서 자르는 후보도 넣는다(cut, 감점).
    거르기: mean_db < min_level_db, silence_ratio > max_silence_ratio.
    """
    lo, hi, target = float(rule["min_sec"]), float(rule["max_sec"]), float(rule["target_sec"])
    sil_db = float(rule["silence_db"])
    quiet_all = [v for v in envelope if v <= sil_db]
    global_noise = _percentile(quiet_all, 0.5) if quiet_all else sil_db
    best = None
    for run_start, run_end, pieces in speech_runs(duration, silences, float(rule["break_silence_sec"])):
        if run_end - run_start < lo - 1e-6:
            continue
        for ps, _ in pieces:
            ends = [(pe, False) for _, pe in pieces if lo - 1e-6 <= pe - ps <= hi + 1e-6]
            if run_end - ps > hi:
                ends.append((ps + target, True))
            for pe, cut in ends:
                st = window_stats(ps, pe, silences, envelope, win, sil_db, global_noise)
                if st["mean_db"] < float(rule["min_level_db"]):
                    continue
                if st["silence_ratio"] > float(rule["max_silence_ratio"]):
                    continue
                cand = dict(st, start=round(ps, 3), end=round(pe, 3), duration=round(pe - ps, 3),
                            cut=cut, score=score(st, pe - ps, cut, rule))
                if best is None or cand["score"] > best["score"]:
                    best = cand
    return best


# ---- 문장 경계 맞추기 (#88) -------------------------------------------------------------
# 규칙(단어 사이 경계 = 앞 단어 끝 ~ 뒤 단어 시작):
#   1) 앞 단어가 문장부호(. ? ! … 。)로 끝나면 경계
#   2) 단어 사이 간격이 PAUSE_SEC(0.35초) 이상이면 경계
#   3) 앞 단어가 종결 어미 글자(다 요 까 죠 네 군)로 끝나고 간격이 0.08초 이상이면 경계
#   단, 앞 단어가 연결 어미(…는데 …고 …서 …면 …지 …며 …니 …만)로 끝나면 부호·쉼이 있어도 경계가 아니다.
#   받아쓰기가 '건지.'처럼 마침표를 붙여도 말은 이어지므로, 참조 대본 뒷말이 합성에 새어 나온다(실측 #88).
# 구간의 시작은 "경계 바로 뒤 단어", 끝은 "경계 바로 앞 단어"여야 한다(문장 중간 절단 금지).
# 분석 범위의 맨 앞·맨 뒤 단어는 파일 끝에 닿을 때만 경계로 본다(범위가 잘렸을 수 있으므로).
PAUSE_SEC = 0.35
SOFT_GAP_SEC = 0.08
SENTENCE_PUNCT = ".?!…。"
SENTENCE_END_CHARS = "다요까죠네군"
CONNECTIVE_END_CHARS = "데고서면지며니만"
EDGE_PAD_SEC = 0.1


def _is_boundary(prev, nxt):
    gap = nxt["start"] - prev["end"]
    text = prev["text"].strip().rstrip("\"')」』”’ ")
    core = text.rstrip(SENTENCE_PUNCT + ",， ")
    if core and core[-1] in CONNECTIVE_END_CHARS:
        return False
    if text and text[-1] in SENTENCE_PUNCT:
        return True
    if gap >= PAUSE_SEC:
        return True
    return bool(text) and text[-1] in SENTENCE_END_CHARS and gap >= SOFT_GAP_SEC


def snap_to_sentences(words, start, end, lo, hi, target, at_file_start=False, at_file_end=False):
    """words[{text,start,end}](초, 파일 기준)로 [start,end] 구간을 문장 경계에 맞춘다.

    문장 경계에서 시작·끝나고 길이가 lo~hi초인 (첫 단어, 끝 단어) 조합 중 원래 구간과 가장 가깝고
    target 길이에 가까운 것을 고른다. 반환: {"start","end","duration","words":[...]} 또는 None.
    구간 가장자리는 이웃 단어와의 간격 절반(최대 EDGE_PAD_SEC)만큼 여유를 둔다.
    """
    words = sorted((w for w in words if w.get("text", "").strip()), key=lambda w: w["start"])
    n = len(words)
    if n == 0:
        return None
    ok_start = [(i == 0 and at_file_start) or (i > 0 and _is_boundary(words[i - 1], words[i]))
                for i in range(n)]
    ok_end = [(i == n - 1 and at_file_end) or (i < n - 1 and _is_boundary(words[i], words[i + 1]))
              for i in range(n)]

    def edge(i, side):
        w = words[i]
        if side < 0:
            room = (w["start"] - words[i - 1]["end"]) / 2 if i > 0 else EDGE_PAD_SEC
            return max(0.0, w["start"] - min(EDGE_PAD_SEC, max(0.0, room)))
        room = (words[i + 1]["start"] - w["end"]) / 2 if i < n - 1 else EDGE_PAD_SEC
        return w["end"] + min(EDGE_PAD_SEC, max(0.0, room))

    best = None
    for i in range(n):
        if not ok_start[i]:
            continue
        s = edge(i, -1)
        for j in range(i, n):
            e = edge(j, 1)
            if e - s > hi + 1e-6:
                break
            if not ok_end[j] or e - s < lo - 1e-6:
                continue
            cost = abs(s - start) + abs(e - end) + 0.3 * abs((e - s) - target)
            if best is None or cost < best[0]:
                best = (cost, i, j, s, e)
    if best is None:
        return None
    _, i, j, s, e = best
    return {"start": round(s, 3), "end": round(e, 3), "duration": round(e - s, 3), "words": words[i:j + 1]}
