"""autoclip 측정 신호 + 설정값 정본(T-15 #58): 음량·모션·컷 밀도·자막 감탄/웃음/키워드 → 초 단위 배열.

임계값·가중치·길이는 모두 아래 DEFAULTS 한곳에 둔다(나중에 config/로 옮길 수 있게 dict 그대로).
측정은 FFmpeg로 저해상도 PCM·회색 프레임을 받아 numpy로 계산하고, 컷은 analyze/scenes.py(PySceneDetect,
없으면 FFmpeg scene 필터)를 그대로 쓴다. 자막은 schemas/analysis.schema.json transcript(words) 또는 .srt.
"""

import copy
import json
import math
import re
from pathlib import Path

import numpy as np

from analyze import scenes as analyze_scenes

from .common import run_cmd

DEFAULTS = {
    "step_s": 1.0,              # 점수 해상도(초)
    "audio_sr": 8000,           # 음량 측정용 디코딩 샘플레이트
    "motion_fps": 2.0,          # 모션 측정 프레임 샘플링
    "motion_width": 96,         # 모션 측정 프레임 폭(px, 회색)
    "scene_threshold": 27.0,    # PySceneDetect ContentDetector 임계값
    "cut_span_s": 10.0,         # 컷 밀도 = 이 길이 안의 컷 수
    "cue_span_s": 4.0,          # 자막 신호 = 이 길이 안의 감탄·웃음·키워드 수
    "weights": {"loud": 0.35, "motion": 0.25, "cuts": 0.15, "speech": 0.25},
    "z_floor": {"loud": 1.5, "motion": 0.5, "cuts": 1.0, "speech": 0.5},  # 강건 z의 분모 하한
    "z_clip": 4.0,              # 신호 하나가 점수를 독식하지 않게 자르는 상한
    "smooth_s": 3,              # 초 단위 점수 이동평균 폭
    "peak_len_s": 20.0, "min_len_s": 15.0, "max_len_s": 30.0,
    "peak_lead": 0.1,           # Peak 창 안에서 절정이 올 위치(0초 Peak 선행 배치 → 앞쪽, docs/05 롱폼 접착제형)
    "end_len_s": 15.0,
    "end_tail_ratio": 0.2, "end_tail_min_s": 60.0,  # End 탐색 구간 = 끝에서 max(비율×길이, 최소초)
    "end_recency_w": 0.3,       # End 점수의 '끝에 가까울수록' 가산
    "end_cue_w": 0.5, "outro_w": 1.0,  # End: 결론 표현 가산, 구독·좋아요 아웃트로 감점
    "snap_tol_s": 2.5,          # 장면 컷·문장 경계로 붙일 최대 거리
    "sentence_gap_s": 0.6,      # 단어 사이 이만큼 쉬면 문장 경계
    "candidates": 5,            # scan이 내놓는 Peak 후보 수(겹치지 않게)
    "end_candidates": 3,
    "tie_ratio": 0.03,          # 최고 점수와 이 비율 안이면 같은 점수로 보고 절정 위치로 고른다
    "reframe": "safe",          # safe = 확대 상한 크롭 + 흐린 배경(docs/05 Safe Crop), fill = 9:16 꽉 채움
    "safe_zoom": 1.6, "zoom_cap": 1.7,  # docs/05: 60~80% 크롭, 확대 상한 1.4~1.7x
    "face_samples": 6, "motion_min_energy": 2.0,  # 얼굴 탐지 표본 프레임 수, 모션 크롭에 필요한 최소 프레임 차
    "bg_blur": "8:2", "bg_dim": -0.12,             # safe 모드 배경 boxblur(1/4 크기에서)·밝기
    "out_w": 1080, "out_h": 1920, "crf": 20, "preset": "veryfast", "max_fps": 60,
    "audio_bitrate": "160k", "audio_rate": 48000, "fade_in_s": 0.08, "fade_out_s": 0.3,
    "excerpt_chars": 400,       # Claude 재순위에 보내는 후보별 자막 발췌 길이
    "cues": {
        "exclaim": ["와", "우와", "헐", "대박", "미쳤", "세상에", "말도 안", "wow", "omg", "whoa", "insane", "amazing"],
        "laugh": ["ㅋㅋ", "ㅎㅎ", "하하", "(웃음)", "[웃음]", "[laughter]", "(laughs)", "haha", "lol"],
        "conclusion": ["결론", "결국", "정리하면", "요약하면", "마지막으로", "in conclusion", "to sum up", "finally"],
        "outro": ["구독", "좋아요", "알림 설정", "다음 영상", "시청해 주셔서", "subscribe", "thanks for watching"],
    },
}
SIGNALS = ("loud", "motion", "cuts", "speech")
_TERMINAL = re.compile(r"[.?!。？！…]$|(다|요|죠|까)[.?!]?$")


def config(overrides=None):
    """DEFAULTS 사본에 overrides(얕은 dict, weights·z_floor·cues는 키 단위)를 덮는다."""
    cfg = copy.deepcopy(DEFAULTS)
    for k, v in (overrides or {}).items():
        if k not in cfg:
            raise ValueError(f"알 수 없는 autoclip 설정: {k}")
        if isinstance(cfg[k], dict) and isinstance(v, dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def _bins(duration, step):
    return max(1, int(math.ceil(duration / step)))


# ---- 음량 ----

def loudness(video, duration, cfg):
    """초 단위 평균 전력(dBFS). 무음은 -120."""
    sr, step = int(cfg["audio_sr"]), cfg["step_s"]
    raw = run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-i", video, "-vn", "-ac", 1, "-ar", sr,
                   "-f", "s16le", "-"])
    x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    n, per = _bins(duration, step), max(1, int(sr * step))
    out = np.full(n, -120.0)
    for i in range(min(n, int(math.ceil(len(x) / per)))):
        chunk = x[i * per:(i + 1) * per]
        if chunk.size:
            out[i] = 10 * np.log10(float(np.mean(chunk * chunk)) + 1e-12)
    return out


# ---- 모션 ----

def gray_frames(video, info, cfg, start=None, duration=None):
    """(frames[n, h, w] uint8, fps) — 저해상도 회색 프레임. start/duration으로 구간만."""
    fps, w = float(cfg["motion_fps"]), int(cfg["motion_width"])
    h = max(2, int(round(w * info["height"] / max(1, info["width"]) / 2)) * 2)
    args = ["ffmpeg", "-nostdin", "-v", "error"]
    if start is not None:
        args += ["-ss", f"{float(start):.3f}"]
    args += ["-i", video]
    if duration is not None:
        args += ["-t", f"{float(duration):.3f}"]
    raw = run_cmd(args + ["-an", "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-"])
    n = len(raw) // (w * h)
    return np.frombuffer(raw[: n * w * h], dtype=np.uint8).reshape(n, h, w), fps


def motion(video, info, duration, cfg):
    """초 단위 평균 프레임 차(0~255)."""
    frames, fps = gray_frames(video, info, cfg)
    n = _bins(duration, cfg["step_s"])
    out, cnt = np.zeros(n), np.zeros(n)
    if len(frames) < 2:
        return out
    diffs = np.abs(np.diff(frames.astype(np.int16), axis=0)).mean(axis=(1, 2))
    for k, d in enumerate(diffs, 1):
        i = min(n - 1, int((k / fps) / cfg["step_s"]))
        out[i] += d
        cnt[i] += 1
    return np.divide(out, cnt, out=np.zeros(n), where=cnt > 0)


# ---- 컷 ----

def scene_cuts(video, duration, cfg, workdir=None):
    """(컷 시각 목록, backend). analyze/scenes.py 그대로."""
    res = analyze_scenes.run(video, workdir, duration, threshold=cfg["scene_threshold"])
    return [s["start"] for s in res["scenes"][1:]], res["backend"]


def window_count(times, n, step, span):
    """각 초 중심 ±span/2 안의 사건 수."""
    out = np.zeros(n)
    centers = (np.arange(n) + 0.5) * step
    t = np.sort(np.asarray(times, dtype=float))
    if t.size:
        out = (np.searchsorted(t, centers + span / 2) - np.searchsorted(t, centers - span / 2)).astype(float)
    return out


# ---- 자막 ----

def parse_srt(text):
    """.srt → transcript(words). 큐 글자를 단어로 나눠 큐 시간에 고르게 배치한다."""
    words = []
    blocks = re.split(r"\n\s*\n", text.replace("\r", "").strip())
    ts = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    for b in blocks:
        lines = b.strip().split("\n")
        idx = next((i for i, ln in enumerate(lines) if ts.search(ln)), None)
        if idx is None:
            continue
        g = [int(x) for x in ts.search(lines[idx]).groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        z = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        toks = re.sub(r"<[^>]+>", "", " ".join(lines[idx + 1:])).split()
        for k, tok in enumerate(toks):
            s = a + (z - a) * k / len(toks)
            words.append({"text": tok, "start": round(s, 3), "end": round(a + (z - a) * (k + 1) / len(toks), 3)})
    return {"language": "und", "words": words}


def load_transcript(path):
    """.json(transcript 또는 analysis.json) / .srt → {"language", "words": [...]}."""
    p = Path(path)
    if p.suffix.lower() == ".srt":
        return parse_srt(p.read_text(encoding="utf-8", errors="replace"))
    data = json.loads(p.read_text(encoding="utf-8"))
    data = data.get("transcript", data) if isinstance(data, dict) else data
    if not isinstance(data, dict) or not isinstance(data.get("words"), list):
        raise ValueError(f"transcript.words가 없는 자막 파일: {path}")
    return data


def find_sidecar(video):
    """영상 옆 yt-dlp 자막(<id>.ko.srt 등). 한국어 우선, 없으면 None."""
    v = Path(video)
    subs = sorted(v.parent.glob(f"{v.stem}*.srt"))
    ko = [s for s in subs if ".ko" in s.name]
    return (ko or subs or [None])[0]


def per_second_text(transcript, n, step):
    texts = [[] for _ in range(n)]
    for w in (transcript or {}).get("words", []):
        i = int(float(w.get("start", 0)) / step)
        if 0 <= i < n:
            texts[i].append(str(w.get("text", "")))
    return [" ".join(t).lower() for t in texts]


def cue_counts(texts, cues):
    """초별 문자열에서 cue 단어(부분 일치) 수."""
    return np.array([sum(t.count(c.lower()) for c in cues) for t in texts], dtype=float)


def boundaries(transcript, gap_s):
    """(문장 시작 시각들, 문장 끝 시각들): 끝맺음 부호·어미 또는 gap_s 이상 쉼."""
    words = sorted((transcript or {}).get("words", []), key=lambda w: w["start"])
    starts, ends = [], []
    for k, w in enumerate(words):
        nxt = words[k + 1] if k + 1 < len(words) else None
        if k == 0:
            starts.append(float(w["start"]))
        if nxt is None or _TERMINAL.search(str(w["text"]).strip()) or nxt["start"] - w["end"] >= gap_s:
            ends.append(float(w["end"]))
            if nxt is not None:
                starts.append(float(nxt["start"]))
    return starts, ends


def speech_signals(transcript, n, cfg, keywords=()):
    """{"speech": 감탄·웃음·키워드 밀도, "exclaim"/"laugh"/"keyword"/"conclusion"/"outro": 초별 개수, "text"}."""
    texts = per_second_text(transcript, n, cfg["step_s"])
    cues = cfg["cues"]
    out = {k: cue_counts(texts, cues[k]) for k in ("exclaim", "laugh", "conclusion", "outro")}
    out["exclaim"] += np.array([t.count("!") for t in texts], dtype=float)
    out["keyword"] = cue_counts(texts, [k for k in keywords if k]) if keywords else np.zeros(n)
    events = out["exclaim"] + out["laugh"] + out["keyword"]
    half = max(1, int(round(cfg["cue_span_s"] / cfg["step_s"] / 2)))
    out["speech"] = np.convolve(events, np.ones(2 * half + 1), mode="same")
    out["text"] = texts
    return out


def measure(video, info, cfg, transcript=None, keywords=(), workdir=None):
    """모든 신호를 초 단위 배열로. 측정 못 한 신호는 None(가중치에서 빠진다)."""
    duration, step = float(info["duration_sec"]), cfg["step_s"]
    n = _bins(duration, step)
    sig = {"n": n, "step_s": step, "duration_sec": duration, "notes": []}
    sig["loud"] = loudness(video, duration, cfg) if info.get("has_audio") else None
    if sig["loud"] is None:
        sig["notes"].append("오디오 없음 → 음량 신호 제외")
    sig["motion"] = motion(video, info, duration, cfg)
    cuts, backend = scene_cuts(video, duration, cfg, workdir)
    sig["cut_times"], sig["scene_backend"] = cuts, backend
    sig["cuts"] = window_count(cuts, n, step, cfg["cut_span_s"])
    sig["sentence_starts"], sig["sentence_ends"] = boundaries(transcript, cfg["sentence_gap_s"])
    if transcript and transcript.get("words"):
        sig.update(speech_signals(transcript, n, cfg, keywords))
    else:
        sig["speech"], sig["text"] = None, None
        sig["notes"].append("자막 없음 → 감탄·웃음·키워드 신호 제외")
    return sig
