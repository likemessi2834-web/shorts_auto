"""TTS 내레이션 vs 실제 음성 판별 어댑터 (#109): transcript.words[].speaker, variations(element=voice).

동작: ASR 단어 → 발화 구간(segment) → 보컬 스템에서 구간별 CAM++ 화자 임베딩(onnxruntime) → 코사인 군집화
→ 군집별 음향 지표(단어 사이 잡음·잔향 꼬리, 12kHz 이상 에너지, 음량 편차, L/R 상관, F0 범위, 떨어진 시각의 재등장)
→ 가중 점수 p → tts(≥TTS_P) / live(≤LIVE_P) / unknown.

p는 보정(calibrated)된 확률이 아니다. 지표별 투표(-1=실제 음성 쪽, +1=TTS 쪽)의 가중 평균을 0~1로 옮긴 휴리스틱 점수이고,
앵커 값(*_ANCHORS)은 레퍼런스 10편에서 눈으로 잡은 값이다. 임베딩 모델(ONNX)이 없으면 군집 없이 구간별 음향 지표만으로
판정하고 report에 status=degraded로 남긴다.

설정: 임베딩 모델 경로 = 환경변수 ANALYZE_SPK_ONNX > 기본 경로(저장소 밖, CosyVoice2의 campplus.onnx, Apache-2.0).
출력은 transcript 단어별 speaker(tts_1/live_1…), transcript.speakers, variations(voice), report용 점수.
"""

import math
import os
from pathlib import Path

from .common import INSTALL_HINT, ToolError, missing_modules, round_s

DEFAULT_SPK_ONNX = r"C:\Users\korea\tools\CosyVoice\pretrained_models\CosyVoice2-0.5B\campplus.onnx"

# 발화 구간 만들기
SEG_JOIN_GAP_SEC = 0.3         # 단어 사이 이 값 미만이면 같은 구간
SEG_MIN_SEC = 0.8              # 이보다 짧은 구간은 가까운 이웃 구간에 붙인다
SEG_MAX_SEC = 4.0              # 이보다 긴 구간은 가장 큰 단어 틈에서 쪼갠다(한 구간에 화자가 둘 섞이는 것 방지)
# 군집화
CLUSTER_COS_DIST = 0.5         # 코사인 거리가 이 값 이하면 같은 화자 군집(average linkage)
EMB_SR = 16000
EMB_MEL_BINS = 80
# 판정
TTS_P = 0.6                    # p ≥ 이 값 → tts
LIVE_P = 0.4                   # p ≤ 이 값 → live, 사이는 unknown
SPLIT_DIP_DB = 12.0            # 구간 안에서 음량이 발화 수준(90백분위)-이 값 아래로 내려간 프레임 = 쉼
SPLIT_PAUSE_SEC = 0.2          # 쉼이 이 이상 이어지면 구간을 쪼갠다(ASR 단어 시각이 부정확해도 에너지로 경계를 잡는다)
PIECE_MIN_SEC = 0.3            # 쪼갠 조각이 이보다 짧으면 이웃에 붙인다
# 구간 자체 점수(p_own)와 군집 점수(p_cluster)를 섞는 비율: 구간이 짧을수록 군집 라벨에 묻히지 않게 자체 점수를 더 믿는다.
# (길이 상한 초, 자체 점수 비중) 순서로 처음 맞는 값, 모두 넘으면 OWN_W_LONG.
OWN_WEIGHTS = ((2.0, 0.85), (4.0, 0.6))
OWN_W_LONG = 0.4
VOICE_SPAN_JOIN_SEC = 1.0      # tts 구간 사이 이 값 미만이면 variations 한 구간으로 합친다
# 음향 지표 (구간 안 단어 시각 기준)
GAP_MIN_SEC = 0.12             # 이 이상 비는 틈에서만 잡음·꼬리를 잰다
GAP_TRIM_SEC = 0.03            # 틈 양끝(단어 경계 오차) 제외
GAP_MAX_SEC = 0.6              # 틈은 이 길이까지만 본다(그 뒤는 다른 소리가 섞일 수 있음)
ENV_HOP_SEC, ENV_WIN_SEC = 0.01, 0.02
GAP_FLOOR_PCT = 20             # 틈 프레임 음량의 이 백분위수를 '잡음 바닥'으로(ASR 시각 오차로 낀 말꼬리 영향 감소)
DECAY_FROM_DB, DECAY_TO_DB = 15.0, 35.0  # 발화 수준-15dB 아래로 내려간 시점 ~ -35dB 아래까지 걸린 시간 = 잔향 감쇠
HF_LOW_HZ, HF_HIGH_HZ = 12000.0, 20000.0
HF_REF_LOW_HZ, HF_REF_HIGH_HZ = 300.0, 4000.0
FRAME_SEC = 0.025
F0_MIN_HZ, F0_MAX_HZ = 70.0, 400.0
MIN_RECUR_SEGMENTS = 3
MIN_RECUR_SPAN_SEC = 6.0

# 지표별 (실제 음성 쪽 값, TTS 쪽 값) 앵커 — 값이 이 사이를 선형으로 -1~+1 투표로 바뀐다(범위 밖은 고정).
ANCHORS = {
    "gap_db": (-8.0, -40.0),       # 틈 잡음 바닥 - 발화 수준(dB). TTS는 틈이 거의 디지털 무음, 실제 녹음은 주변 소리가 남는다
    "decay_sec": (0.30, 0.06),     # 단어 끝에서 -15dB→-35dB까지 걸린 시간(초). 잔향·배경이 있으면 길다
    "hf_db": (-34.0, -48.0),       # 12kHz 이상 - 0.3~4kHz 에너지(dB). TTS는 대역 제한이 잦다
    "loud_std_db": (7.5, 5.0),     # 프레임 음량 표준편차(dB). TTS는 일정한 편
    "lr_corr": (0.5, 0.99),        # 좌우 상관. 스테레오 녹음(낮은 상관)은 실제 음성 증거, 모노는 어느 쪽도 아님(ONE_SIDED)
    "f0_std_st": (6.5, 3.5),       # F0 표준편차(반음). TTS는 좁은 편
}
WEIGHTS = {"gap_db": 2.0, "decay_sec": 1.0, "hf_db": 0.5, "loud_std_db": 0.25, "lr_corr": 1.0, "f0_std_st": 0.75}
ONE_SIDED = {"lr_corr"}        # 이 지표는 실제 음성 쪽(음수) 투표만 센다 — 모노 영상은 TTS가 아니어도 흔하다
RECUR_WEIGHT = 0.25            # 군집이 떨어진 시각에 반복 등장하면 TTS 쪽으로 약하게 가산


def spk_onnx_path():
    return os.environ.get("ANALYZE_SPK_ONNX") or DEFAULT_SPK_ONNX


def available():
    missing = missing_modules("numpy", "scipy", "soundfile", "librosa")
    if missing:
        return False, f"{', '.join(missing)} 미설치 ({INSTALL_HINT})"
    if missing_modules("onnxruntime", "torchaudio", "sklearn") or not Path(spk_onnx_path()).is_file():
        return True, "음향 지표만(화자 임베딩 모델/onnxruntime 없음 → degraded)"
    return True, "CAM++ 임베딩 + 음향 지표"


# ---- 구간 -----------------------------------------------------------------

def _split_long(words, seg, min_sec, max_sec):
    """긴 구간을 가장 큰 단어 틈에서 둘로(양쪽 모두 min_sec 이상일 때만) 쪼갠다. 재귀."""
    idx = seg["idx"]
    if seg["end"] - seg["start"] <= max_sec or len(idx) < 2:
        return [seg]
    best, best_gap = None, 0.0
    for k in range(1, len(idx)):
        a, b = words[idx[k - 1]], words[idx[k]]
        gap = b["start"] - a["end"]
        if gap > best_gap and a["end"] - seg["start"] >= min_sec and seg["end"] - b["start"] >= min_sec:
            best, best_gap = k, gap
    if best is None:
        return [seg]
    left = {"start": seg["start"], "end": words[idx[best - 1]]["end"], "idx": idx[:best]}
    right = {"start": words[idx[best]]["start"], "end": seg["end"], "idx": idx[best:]}
    return _split_long(words, left, min_sec, max_sec) + _split_long(words, right, min_sec, max_sec)


def segment_words(words, join_gap=SEG_JOIN_GAP_SEC, min_sec=SEG_MIN_SEC, max_sec=SEG_MAX_SEC):
    """단어 → 발화 구간 [{start, end, idx:[단어 번호]}]. 같은 호흡(틈<join_gap)은 합치고, max_sec보다 길면
    가장 큰 틈에서 쪼개고, min_sec보다 짧은 구간은 틈이 작은 쪽 이웃에 붙인다."""
    segs = []
    for i, w in enumerate(words):
        if segs and w["start"] - segs[-1]["end"] < join_gap:
            segs[-1]["end"] = max(segs[-1]["end"], w["end"])
            segs[-1]["idx"].append(i)
        else:
            segs.append({"start": w["start"], "end": w["end"], "idx": [i]})
    segs = [part for seg in segs for part in _split_long(words, seg, min_sec, max_sec)]
    while len(segs) > 1:
        k = next((k for k, s in enumerate(segs) if s["end"] - s["start"] < min_sec), None)
        if k is None:
            break
        left = segs[k]["start"] - segs[k - 1]["end"] if k > 0 else math.inf
        right = segs[k + 1]["start"] - segs[k]["end"] if k + 1 < len(segs) else math.inf
        a, b = (k - 1, k) if left <= right else (k, k + 1)
        segs[a] = {"start": segs[a]["start"], "end": max(segs[a]["end"], segs[b]["end"]),
                   "idx": segs[a]["idx"] + segs[b]["idx"]}
        del segs[b]
    return segs


def own_weight(sec):
    """구간 길이 → 구간 자체 점수의 비중(짧을수록 크다)."""
    for limit, w in OWN_WEIGHTS:
        if sec < limit:
            return w
    return OWN_W_LONG


def energy_split(words, segs, env, hop_s, dip_db=SPLIT_DIP_DB, pause_sec=SPLIT_PAUSE_SEC, min_piece=PIECE_MIN_SEC):
    """ASR 구간을 보컬 스템 음량(env, dB 프레임)의 쉼에서 더 쪼갠다. 단어 시각이 틀려 한 단어가 수 초로 잡힌 경우
    (예: 한국어 TTS + 독일어 원음이 한 구간)도 에너지 경계로 나뉜다. 쪼개진 조각은 spans(말한 시각)를 갖고,
    단어는 겹침이 가장 큰 조각에 속한다. 쉼이 없는 구간은 그대로 둔다."""
    import numpy as np
    out = []
    for si, seg in enumerate(segs):
        a, b = seg["start"], seg["end"]
        sel = _idx(env, hop_s, a, b)
        if len(sel) < 3 or b - a < 2 * min_piece + pause_sec:
            out.append(seg)
            continue
        e = env[sel]
        quiet = e < float(np.percentile(e, 90)) - dip_db
        runs, k = [], 0
        while k < len(quiet):  # 연속 쉼 구간 [i, j)
            if quiet[k]:
                j = k
                while j < len(quiet) and quiet[j]:
                    j += 1
                if (j - k) * hop_s >= pause_sec and k > 0 and j < len(quiet):  # 양끝 쉼은 구간 경계이므로 제외
                    runs.append((k, j))
                k = j
            else:
                k += 1
        if not runs:
            out.append(seg)
            continue
        edges, last = [], a
        for i, j in runs:
            edges.append((last, float(sel[i]) * hop_s))
            last = float(sel[j]) * hop_s
        edges.append((last, b))
        pieces = []
        for lo, hi in edges:
            if pieces and hi - lo < min_piece:
                pieces[-1] = (pieces[-1][0], hi)
            elif hi - lo < min_piece and not pieces:
                pieces.append((lo, hi))
            else:
                pieces.append((lo, hi))
        if len(pieces) > 1 and pieces[0][1] - pieces[0][0] < min_piece:  # 맨 앞 조각이 짧으면 다음 조각에 붙임
            pieces = [(pieces[0][0], pieces[1][1])] + pieces[2:]
        if len(pieces) < 2:
            out.append(seg)
            continue
        owner = {}
        for wi in seg["idx"]:
            w = words[wi]
            ov = [max(0.0, min(w["end"], hi) - max(w["start"], lo)) for lo, hi in pieces]
            mid = (w["start"] + w["end"]) / 2
            owner[wi] = (max(range(len(pieces)), key=lambda q: ov[q]) if max(ov) > 0
                         else min(range(len(pieces)), key=lambda q: abs((pieces[q][0] + pieces[q][1]) / 2 - mid)))
        for q, (lo, hi) in enumerate(pieces):
            out.append({"start": lo, "end": hi, "idx": [wi for wi in seg["idx"] if owner[wi] == q],
                        "spans": [(lo, hi)], "parent": si})
    return out


# ---- 오디오 -----------------------------------------------------------------

def _load(path):
    import soundfile as sf
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data, sr


def _mono16k(data, sr):
    from scipy.signal import resample_poly
    mono = data.mean(axis=1)
    g = math.gcd(int(sr), EMB_SR)
    return resample_poly(mono, EMB_SR // g, int(sr) // g).astype("float32")


def _db(x, floor=1e-12):
    return 10.0 * math.log10(max(float(x), floor))


def _power(x):
    import numpy as np
    return float(np.mean(np.square(x))) if len(x) else 0.0


def _band_power(x, sr, lo, hi):
    import numpy as np
    if len(x) < 512:
        return 0.0
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    sel = (freqs >= lo) & (freqs < min(hi, sr / 2))
    return float(spec[sel].sum()) if sel.any() else 0.0


def _slice(mono, sr, a, b):
    return mono[max(0, int(a * sr)):max(0, int(b * sr))]


def _envelope_db(x, sr):
    """10ms 간격, 20ms 창의 프레임 음량(dB) 배열과 간격(초)."""
    import numpy as np
    hop, win = int(sr * ENV_HOP_SEC), int(sr * ENV_WIN_SEC)
    if len(x) < win:
        return np.zeros(0), ENV_HOP_SEC
    c = np.concatenate([[0.0], np.cumsum(np.square(x.astype("float64")))])
    starts = np.arange(0, len(x) - win + 1, hop)
    pw = (c[starts + win] - c[starts]) / win
    return 10.0 * np.log10(pw + 1e-12), hop / sr


def _idx(env, hop_s, a, b):
    import numpy as np
    return np.arange(max(0, int(a / hop_s)), min(len(env), int(b / hop_s)))


def _decay_sec(env, hop_s, lvl, a, b):
    """단어 끝(a) 근처에서 음량이 발화 수준-DECAY_FROM_DB 아래로 내려간 시점부터 -DECAY_TO_DB 아래까지 걸린 시간.
    ASR 끝 시각 오차를 감안해 a 주변에서 마지막으로 큰 프레임을 끝으로 삼는다. 끝내 안 내려가면 상한."""
    import numpy as np
    w = _idx(env, hop_s, a - 0.15, min(b, a + 0.3))
    loud = [i for i in w if env[i] > lvl - DECAY_FROM_DB]
    if not loud:
        return None
    i0 = loud[-1]
    stop = min(len(env), int((a + GAP_MAX_SEC) / hop_s), int(b / hop_s))
    for i in range(i0 + 1, stop):
        if env[i] < lvl - DECAY_TO_DB:
            return (i - i0) * hop_s
    return (stop - i0) * hop_s if stop - i0 >= 3 else None


def segment_features(data, sr, words, seg, next_start=None):
    """구간 하나의 음향 지표 dict (잴 수 없는 지표는 None)."""
    import numpy as np
    mono = data.mean(axis=1)
    feats = {k: None for k in ANCHORS}
    spans = list(seg.get("spans") or [(words[i]["start"], words[i]["end"]) for i in seg["idx"]])
    speech = np.concatenate([_slice(mono, sr, a, b) for a, b in spans]) if spans else np.zeros(0)
    if len(speech) < sr * 0.2:
        return feats
    sp_db = _db(_power(speech))

    # 단어 사이 틈(구간 안) + 구간 뒤 틈(다음 구간 시작 전까지)에서 잡음 바닥·잔향 감쇠
    env, hop_s = _envelope_db(mono, sr)
    lvl = float(np.percentile(env[_idx(env, hop_s, seg["start"], seg["end"])], 90)) if len(env) else None
    gaps = [(spans[k][1], spans[k + 1][0]) for k in range(len(spans) - 1)]
    gaps.append((seg["end"], next_start if next_start is not None else seg["end"] + GAP_MAX_SEC))
    floors, decays = [], []
    for a, b in gaps:
        if lvl is None or b - a < GAP_MIN_SEC:
            continue
        sel = env[_idx(env, hop_s, a + GAP_TRIM_SEC, min(b - GAP_TRIM_SEC, a + GAP_MAX_SEC))]
        if len(sel) >= 3:
            floors.append(float(np.percentile(sel, GAP_FLOOR_PCT)) - lvl)
        decays.append(_decay_sec(env, hop_s, lvl, a, b))
    floors = [f for f in floors if f is not None]
    decays = [d for d in decays if d is not None]
    if floors:
        feats["gap_db"] = float(np.median(floors))
    if decays:
        feats["decay_sec"] = float(np.median(decays))

    # 12kHz 이상 에너지: 발화 중 가장 센 프레임들(발화 에너지 상위)에서
    if sr >= 32000:
        hop = int(sr * FRAME_SEC)
        frames = [speech[i:i + hop] for i in range(0, len(speech) - hop, hop)]
        if frames:
            pw = np.array([_power(f) for f in frames])
            keep = [f for f, p in zip(frames, pw) if p >= np.percentile(pw, 50)]
            hf = sum(_band_power(f, sr, HF_LOW_HZ, HF_HIGH_HZ) for f in keep)
            ref = sum(_band_power(f, sr, HF_REF_LOW_HZ, HF_REF_HIGH_HZ) for f in keep)
            if ref > 0:
                feats["hf_db"] = _db(hf) - _db(ref)

    # 프레임 음량 편차(발화 프레임만: 최대치 -35dB 이내)
    hop = int(sr * FRAME_SEC)
    levels = np.array([_db(_power(speech[i:i + hop]), 1e-14) for i in range(0, len(speech) - hop, hop)])
    if len(levels) >= 8:
        voiced = levels[levels > levels.max() - 35.0]
        if len(voiced) >= 8:
            feats["loud_std_db"] = float(voiced.std())

    # L/R 상관 (모노 소스면 1)
    if data.shape[1] >= 2:
        l = np.concatenate([_slice(data[:, 0], sr, a, b) for a, b in spans])
        r = np.concatenate([_slice(data[:, 1], sr, a, b) for a, b in spans])
        if l.std() > 1e-6 and r.std() > 1e-6:
            feats["lr_corr"] = float(np.corrcoef(l, r)[0, 1])
        elif l.std() <= 1e-6 and r.std() <= 1e-6:
            feats["lr_corr"] = None
        else:
            feats["lr_corr"] = 0.0
    else:
        feats["lr_corr"] = 1.0

    # F0 (반음 표준편차)
    try:
        import librosa
        y = _mono16k(speech[:, None], sr)
        f0 = librosa.yin(y, fmin=F0_MIN_HZ, fmax=F0_MAX_HZ, sr=EMB_SR, frame_length=1024)
        rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0][:len(f0)]
        f0 = f0[:len(rms)][rms > rms.max() * 0.2]
        f0 = f0[(f0 > F0_MIN_HZ * 1.05) & (f0 < F0_MAX_HZ * 0.95)]
        if len(f0) >= 10:
            feats["f0_std_st"] = float(np.std(12 * np.log2(f0 / np.median(f0))))
    except Exception:  # F0는 보조 지표: 실패해도 판정은 나머지 지표로
        pass
    return feats


def vote(name, value):
    """지표 값 → -1(실제 음성)~+1(TTS) 투표."""
    live, tts = ANCHORS[name]
    return max(-1.0, min(1.0, 2.0 * (value - live) / (tts - live) - 1.0))


def score(feats, recur=0.0):
    """지표 → (p, votes). 잴 수 있는 지표의 가중 평균. 하나도 없으면 p=0.5. p는 보정된 확률이 아니다."""
    votes = {k: round(vote(k, v), 3) for k, v in feats.items() if v is not None}
    votes = {k: v for k, v in votes.items() if not (k in ONE_SIDED and v > 0)}
    num = sum(WEIGHTS[k] * v for k, v in votes.items()) + RECUR_WEIGHT * recur
    den = sum(WEIGHTS[k] for k in votes) + RECUR_WEIGHT
    return (0.5 + 0.5 * num / den if votes else 0.5), votes


def label_of(p):
    return "tts" if p >= TTS_P else "live" if p <= LIVE_P else "unknown"


# ---- 임베딩·군집 ------------------------------------------------------------

def _embed(session, wav16k):
    import numpy as np
    import torch
    import torchaudio.compliance.kaldi as kaldi
    feat = kaldi.fbank(torch.from_numpy(wav16k)[None] * 32768, num_mel_bins=EMB_MEL_BINS, dither=0.0,
                       sample_frequency=EMB_SR)
    feat = feat - feat.mean(dim=0, keepdim=True)
    emb = session.run(None, {session.get_inputs()[0].name: feat[None].numpy().astype("float32")})[0][0]
    return emb / (np.linalg.norm(emb) + 1e-9)


def cluster_embeddings(embs, cos_dist=CLUSTER_COS_DIST):
    """임베딩(L2 정규화) → 군집 번호 목록. 1개면 [0]."""
    import numpy as np
    if len(embs) < 2:
        return [0] * len(embs)
    from sklearn.cluster import AgglomerativeClustering
    try:
        model = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                        distance_threshold=cos_dist)
    except TypeError:  # sklearn < 1.2
        model = AgglomerativeClustering(n_clusters=None, affinity="cosine", linkage="average",
                                        distance_threshold=cos_dist)
    return [int(x) for x in model.fit_predict(np.asarray(embs))]


def _recurrence(segs, members, duration):
    """군집이 떨어진 시각에 여러 번 나오면 +1(TTS 내레이션 패턴), 한 번뿐이면 0."""
    ss = [segs[i] for i in members]
    if len(ss) < MIN_RECUR_SEGMENTS:
        return 0.0
    span = max(s["end"] for s in ss) - min(s["start"] for s in ss)
    return 1.0 if span >= MIN_RECUR_SPAN_SEC else 0.0


# ---- 실행 -------------------------------------------------------------------

def assign(words, segs, seg_feats, clusters, duration, degraded=False):
    """구간 지표·군집 → (speaker 목록[단어별], 군집 report, variations). 순수 계산(오디오 불필요)."""
    groups = {}
    for i, c in enumerate(clusters):
        groups.setdefault(c, []).append(i)
    seg_scores, cluster_info = {}, {}
    for c, members in groups.items():
        recur = _recurrence(segs, members, duration)
        total = sum(segs[i]["end"] - segs[i]["start"] for i in members)
        for i in members:
            seg_scores[i] = score(seg_feats[i], recur)
        pooled = {}  # 군집 지표 = 구간 지표의 중앙값(BGM·ASR 시각 오차로 튀는 구간에 덜 휘둘린다)
        for k in ANCHORS:
            vals = sorted(seg_feats[i][k] for i in members if seg_feats[i][k] is not None)
            pooled[k] = vals[len(vals) // 2] if len(vals) % 2 else (
                (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2 if vals else None)
        p, votes = score(pooled, recur)
        cluster_info[c] = {"p": round(p, 3), "label": label_of(p), "segments": members,
                           "seconds": round_s(total), "recurrence": recur, "votes": votes,
                           "features": {k: (None if v is None else round(v, 3)) for k, v in pooled.items()}}
    # 구간별 최종 판정: 군집 점수는 사전(prior)일 뿐, 짧은 구간일수록 구간 자체 점수를 더 따른다.
    seg_final = {}
    for c, members in groups.items():
        for i in members:
            w = own_weight(segs[i]["end"] - segs[i]["start"])
            p = w * seg_scores[i][0] + (1 - w) * cluster_info[c]["p"]
            lab = label_of(p)
            if lab == "unknown" and cluster_info[c]["label"] != "unknown":
                lab = cluster_info[c]["label"]  # 히스테리시스: 군집 라벨을 뒤집으려면 반대 문턱(TTS_P/LIVE_P)을 넘어야 한다
            if lab == "tts" and not segs[i]["idx"]:
                lab = "unknown"  # ASR 단어가 하나도 없는 에너지 조각(노래·효과음 잔향 등)은 TTS 내레이션으로 세지 않는다
            seg_final[i] = {"p": round(p, 3), "label": lab, "own_weight": w}
    # 이름 붙이기: (군집, 라벨) 쌍마다 라벨별로 처음 나온 순서대로 번호. degraded(군집 없음)는 라벨당 하나로 모은다.
    names, counter = {}, {}
    for i in sorted(seg_final, key=lambda i: segs[i]["start"]):
        key = (clusters[i], seg_final[i]["label"])
        lab = seg_final[i]["label"]
        if key in names:
            continue
        if degraded and lab in counter:
            names[key] = f"{lab}_1"
        else:
            counter[lab] = counter.get(lab, 0) + 1
            names[key] = f"{lab}_{counter[lab]}"
    for c, info in cluster_info.items():  # 군집 대표 이름: 군집 라벨의 이름 (구간이 하나도 그 라벨이 아니면 새로 붙인다)
        key = (c, info["label"])
        if key not in names:
            counter[info["label"]] = counter.get(info["label"], 0) + 1
            names[key] = f"{info['label']}_{counter[info['label']]}"
        info["speaker"] = names[key]
    for i in seg_final:
        seg_final[i]["speaker"] = names[(clusters[i], seg_final[i]["label"])]
    speaker = [None] * len(words)
    for i in seg_final:
        for wi in segs[i]["idx"]:
            speaker[wi] = seg_final[i]["speaker"]
    # 구간에 못 들어간 단어(길게 잡힌 단어의 일부 등)는 시각이 가장 겹치는 구간의 이름
    for wi, w in enumerate(words):
        if speaker[wi] is None and segs:
            best = max(seg_final, key=lambda i: min(w["end"], segs[i]["end"]) - max(w["start"], segs[i]["start"]))
            speaker[wi] = seg_final[best]["speaker"]
    variations = voice_variations(segs, seg_final)
    return speaker, cluster_info, seg_scores, variations, seg_final


def voice_variations(segs, seg_final):
    spans = []
    for i in sorted(seg_final, key=lambda i: segs[i]["start"]):
        info = seg_final[i]
        if info["label"] != "tts":
            continue
        a, b = segs[i]["start"], segs[i]["end"]
        if spans and a - spans[-1]["end"] < VOICE_SPAN_JOIN_SEC:
            spans[-1]["end"] = max(spans[-1]["end"], b)
            spans[-1]["ps"].append(info["p"])
        else:
            spans.append({"start": a, "end": b, "ps": [info["p"]]})
    return [{"element": "voice", "start": round_s(s["start"]), "end": round_s(s["end"]),
             "description": f"TTS 내레이션 (p={sum(s['ps']) / len(s['ps']):.2f}, 자동 측정)"} for s in spans]


def run(video, workdir, words=None, vocals_stem=None, duration=None, onnx_path=None, **_):
    """{"speakers": [단어별 speaker], "variations": [...], "report": {...}} — 단어가 없으면 빈 결과."""
    words = list(words or [])
    if not words:
        return {"speakers": [], "variations": [], "report": {"segments": 0, "note": "단어 없음"}}
    if not vocals_stem or not Path(vocals_stem).is_file():
        raise ToolError("보컬 스템(vocals.wav) 없음 — separate 단계가 먼저 필요")
    data, sr = _load(vocals_stem)
    duration = duration or (len(data) / sr)
    segs = segment_words(words)
    env, hop_s = _envelope_db(data.mean(axis=1), sr)
    parent_feats = [segment_features(data, sr, words, s, segs[k + 1]["start"] if k + 1 < len(segs) else None)
                    for k, s in enumerate(segs)]
    pieces = energy_split(words, segs, env, hop_s)
    seg_feats = []
    for k, s in enumerate(pieces):
        if "parent" not in s:
            seg_feats.append(parent_feats[segs.index(s)])
            continue
        f = segment_features(data, sr, words, s, pieces[k + 1]["start"] if k + 1 < len(pieces) else None)
        # 쪼갠 경계의 쉼은 쪼개는 기준 자체라 '틈이 조용하다'는 증거가 될 수 없다(보컬 스템은 쉼을 무음으로 만든다):
        # 틈 잡음·잔향 지표는 쪼개기 전 ASR 구간 값을 그대로 쓴다.
        f["gap_db"], f["decay_sec"] = parent_feats[s["parent"]]["gap_db"], parent_feats[s["parent"]]["decay_sec"]
        seg_feats.append(f)
    segs = pieces

    onnx_path = onnx_path or spk_onnx_path()
    degraded, reason, embs = False, None, []
    if missing_modules("onnxruntime", "torchaudio", "sklearn"):
        degraded, reason = True, "onnxruntime/torchaudio/scikit-learn 미설치"
    elif not Path(onnx_path).is_file():
        degraded, reason = True, f"임베딩 모델 없음: {onnx_path}"
    else:
        import onnxruntime as ort
        sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        mono16 = _mono16k(data, sr)
        for s in segs:
            a, b = int(s["start"] * EMB_SR), int(s["end"] * EMB_SR)
            embs.append(_embed(sess, mono16[a:b]) if b - a >= EMB_SR * 0.3 else None)
        if all(e is None for e in embs):
            degraded, reason = True, "임베딩을 만들 수 있는 구간 없음"
    if degraded:
        clusters = list(range(len(segs)))
    else:
        ok = [i for i, e in enumerate(embs) if e is not None]
        lab = cluster_embeddings([embs[i] for i in ok])
        clusters, nxt = [None] * len(segs), max(lab) + 1
        for i, c in zip(ok, lab):
            clusters[i] = c
        for i in range(len(segs)):  # 임베딩 못 만든 아주 짧은 구간은 가장 가까운 이웃 군집
            if clusters[i] is None:
                near = min(ok, key=lambda j: abs(j - i)) if ok else None
                clusters[i] = clusters[near] if near is not None else nxt
    speaker, cinfo, sscores, variations, sfinal = assign(words, segs, seg_feats, clusters, duration, degraded)
    report = {
        "status": "degraded" if degraded else "ok",
        "note": ("화자 임베딩 없이 구간별 음향 지표만 사용: " + reason) if degraded else
                "p는 보정된 확률이 아닌 휴리스틱 점수(tts≥%.1f, live≤%.1f)" % (TTS_P, LIVE_P),
        "segments": len(segs),
        "clusters": {cinfo[c]["speaker"]: {k: v for k, v in cinfo[c].items() if k != "speaker"}
                     for c in sorted(cinfo, key=lambda c: min(cinfo[c]["segments"]))},
        "segment_scores": [
            {"start": round_s(s["start"]), "end": round_s(s["end"]), "cluster": clusters[i],
             "p": round(sscores[i][0], 3), "p_final": sfinal[i]["p"], "label": sfinal[i]["label"],
             "speaker": sfinal[i]["speaker"], "features": {k: (None if v is None else round(v, 3))
                                                          for k, v in seg_feats[i].items()}}
            for i, s in enumerate(segs)],
    }
    return {"speakers": speaker, "variations": variations, "report": report}
