"""화면 지표 어댑터 (#110): 값싼 FFmpeg/numpy/cv2 측정으로 화면 연출 4종을 후보로 잡는다.

공통 형태: available() -> (bool, reason), run(video, workdir, **opts) -> dict
의미 판단(자막 색 전반·박스·클로즈업·화살표 CTA·쇼핑 스티커)은 Gemini 초안이 정본이고, 여기서는 측정 가능한 것만 낸다.

- 자동 루프: 처음 0.3초와 끝 0.3초 화면(그레이 차이·히스토그램)과 음량이 이어지면 → visual_notes tags ["loop"]
- 상하 분할: 가로 경계선이 같은 y에 유지되고 위·아래가 각자 움직이면 → visual_notes tags ["layout:split_h"] + 구간
- 줌 리플레이: 컷 직후 화면이 직전 화면의 확대(배율 ZOOM_MIN_SCALE 이상)로 맞으면 → variations element "zoom_replay"
- 빨강 글자 후보: 자막대의 채도 높은 빨강 픽셀이 얇은 획(글자)으로 있으면 → visual_notes tags ["red_text_candidate"] (후보만)

디코드는 FFmpeg 한 번(frames_array: 10fps, 180x320 RGB)으로 하고 오디오 음량만 따로 읽는다.
시각은 프레임 번호 / FPS 이므로 ±0.1초 오차가 있다.
"""

import numpy as np

from . import ffmpeg_tool
from .common import INSTALL_HINT, missing_modules

FPS = 10
FRAME_W, FRAME_H = 180, 320

# 자동 루프: 첫·끝 구간 길이(초), 그레이 평균 절대차 상한(0~255), 히스토그램 상관 하한, 음량(dBFS) 차 상한과 무음 하한
LOOP_SEC = 0.3
LOOP_MAX_DIFF = 30.0
LOOP_MIN_HIST_CORR = 0.97
LOOP_MAX_DB_GAP = 8.0
LOOP_MIN_DB = -45.0

# 상하 분할: 경계선 후보 높이 범위(전체 대비), 한 열이 "경계"로 보는 세로 단차, 경계가 걸친 열 비율 하한,
# 판정 창(프레임), 위·아래 움직임(평균 프레임 차) 하한, 경계가 풀려도 이어 보는 열 비율, 최소 지속(초), 병합 간격(초)
SPLIT_Y_RANGE = (0.15, 0.85)
SPLIT_STEP = 20.0
SPLIT_COL_FRAC = 0.7
SPLIT_WIN = 5
SPLIT_MIN_MOTION = 3.0
SPLIT_EXTEND_FRAC = 0.5
SPLIT_MIN_SEC = 1.5
SPLIT_MERGE_GAP = 1.0

# 줌 리플레이: 컷(평균 프레임 차 하한), 시험 배율 범위(×STEP씩), 최소 배율, 상관 하한, 다른 배율 대비 상관 우위 하한,
# 끝을 못 찾을 때 길이(초), 끝을 찾는 최대 거리(초)
ZOOM_CUT_DIFF = 35.0
ZOOM_SCALES = [1.25 * 1.08 ** k for k in range(17)]
ZOOM_MIN_SCALE = 2.0
ZOOM_MIN_CORR = 0.6
ZOOM_MIN_MARGIN = 0.15
ZOOM_DEFAULT_SEC = 1.0
ZOOM_END_SEARCH_SEC = 1.5
ZOOM_MIN_TEMPLATE = 30
DYN_STD = 10.0
DYN_COVER = 0.5

# 빨강 글자 후보: 자막대(전체 높이 비율), HSV(OpenCV H 0~179) 조건, 최소 픽셀, 침식 후 남는 비율 상한(얇은 획),
# 최소 지속(초), 병합 간격(프레임)
RED_BAND = (0.2, 0.8)
RED_HUE_LOW, RED_HUE_HIGH = 6, 174
RED_MIN_SAT, RED_MIN_VAL = 200, 200
RED_MIN_PX = 30
RED_MAX_SOLID = 0.6
RED_MIN_SEC = 0.3
# #118 오검출 억제: 글자는 한 줄(가로 띠)에 모인다 → 빨강 픽셀의 세로 표준편차가 이 범위(프레임 px, 320 기준)여야 한다.
# 위쪽은 음식·옷·후미등처럼 세로로 넓게 퍼진 덩어리(>12), 아래쪽은 한 점(<0.5) 제외(06의 3px 높이 빨강 외곽선은 통과).
# 빨강 무게중심이 좌우 가장자리 RED_EDGE_PX 안이면 자막이 아니라 화면 끝에 걸친 물체(04 가장자리 빨강)라 제외.
RED_Y_STD = (0.5, 12.0)
RED_EDGE_PX = 10
RED_GAP_FRAMES = 2


def available():
    missing = missing_modules("numpy", "cv2")
    if missing:
        return False, f"{', '.join(missing)} 미설치 ({INSTALL_HINT})"
    ok, reason = ffmpeg_tool.available()
    return (True, "FFmpeg+cv2 화면 지표(루프·상하 분할·줌 리플레이·빨강 글자 후보)") if ok else (False, reason)


def _t(i):
    return round(i / FPS, 2)


def _runs(flags, gap=0):
    """불리언 열 → [(시작 인덱스, 끝 인덱스 포함)] (gap 프레임 이하의 빈틈은 이어 붙인다)."""
    out, start, last = [], None, None
    for i, f in enumerate(flags):
        if f:
            if start is None:
                start = i
            last = i
        elif start is not None and i - last > gap:
            out.append((start, last))
            start = None
    if start is not None:
        out.append((start, last))
    return out


def _gray(frames):
    import cv2
    return np.stack([cv2.cvtColor(f, cv2.COLOR_RGB2GRAY) for f in frames])


# ── 자동 루프 ────────────────────────────────────────────────────────────

def _edge_db(video, has_audio):
    """(처음 LOOP_SEC 평균 dB, 끝 LOOP_SEC 평균 dB). 오디오가 없거나 읽지 못하면 None."""
    if not has_audio:
        return None
    try:
        env = ffmpeg_tool.loudness_envelope(video, win=0.05)
    except Exception:
        return None
    n = max(1, round(LOOP_SEC / 0.05))
    if len(env) < 2 * n:
        return None
    return float(np.mean(env[:n])), float(np.mean(env[-n:]))


def detect_loop(gray, duration, db=None):
    """처음/끝 LOOP_SEC 화면·음량이 이어지면 visual_notes 항목을 돌려준다. 아니면 None."""
    import cv2
    n = max(1, round(LOOP_SEC * FPS))
    if len(gray) < 2 * n:
        return None
    first, last = gray[:n].astype(np.float32).mean(0), gray[-n:].astype(np.float32).mean(0)
    diff = float(np.abs(first - last).mean())
    hist = lambda g: cv2.calcHist([np.clip(g, 0, 255).astype("uint8")], [0], None, [32], [0, 256]).ravel()  # noqa: E731
    corr = float(cv2.compareHist(hist(first), hist(last), cv2.HISTCMP_CORREL))
    if diff > LOOP_MAX_DIFF or corr < LOOP_MIN_HIST_CORR:
        return None
    audio = "오디오 없음(화면만 판단)"
    if db is not None:
        gap = abs(db[0] - db[1])
        if min(db) < LOOP_MIN_DB or gap > LOOP_MAX_DB_GAP:
            return None
        audio = f"처음/끝 음량 차 {gap:.1f}dB"
    return {"start": round(max(0.0, duration - LOOP_SEC), 2), "end": round(duration, 2),
            "note": f"자동 루프 후보: 끝과 처음 {LOOP_SEC}초 화면이 이어짐(평균 차 {diff:.0f}, 히스토그램 상관 {corr:.2f}), {audio}",
            "tags": ["loop"]}


# ── 상하 분할 ────────────────────────────────────────────────────────────

def detect_split_h(gray, duration):
    """같은 y에 가로 경계선이 유지되고 위·아래가 각자 움직이는 구간 → visual_notes 목록."""
    g = gray.astype(np.float32)
    n, height = g.shape[0], g.shape[1]
    if n < SPLIT_WIN + 2:
        return []
    frac = (np.abs(np.diff(g, axis=1)) > SPLIT_STEP).mean(2)  # (n, H-1) 그 행 경계에 걸친 열 비율
    motion = np.abs(np.diff(g, axis=0)).mean(2)  # (n-1, H) 행별 프레임 차
    lo, hi = int(height * SPLIT_Y_RANGE[0]), int(height * SPLIT_Y_RANGE[1])
    hits = []  # (시작 프레임, 끝 프레임(포함), y)
    for s in range(0, n - SPLIT_WIN, 2):
        pers = frac[s:s + SPLIT_WIN + 1].min(0)
        for y in range(lo, hi):
            if pers[y] < SPLIT_COL_FRAC:
                continue
            top = np.median(motion[s:s + SPLIT_WIN, :y - 1].mean(1))
            bottom = np.median(motion[s:s + SPLIT_WIN, y + 2:].mean(1))
            if top >= SPLIT_MIN_MOTION and bottom >= SPLIT_MIN_MOTION:
                hits.append((s, s + SPLIT_WIN, y))
                break
    spans = []  # [시작, 끝, y]
    for s, e, y in sorted(hits):
        if spans and abs(spans[-1][2] - y) <= 3 and s - spans[-1][1] <= SPLIT_MERGE_GAP * FPS:
            spans[-1][1] = max(spans[-1][1], e)
        else:
            spans.append([s, e, y])
    notes = []
    for s, e, y in spans:
        while s > 0 and frac[s - 1, max(0, y - 1):y + 2].max() >= SPLIT_EXTEND_FRAC:
            s -= 1
        while e < n - 1 and frac[e + 1, max(0, y - 1):y + 2].max() >= SPLIT_EXTEND_FRAC:
            e += 1
        if (e - s + 1) / FPS < SPLIT_MIN_SEC:
            continue
        notes.append({"start": _t(s), "end": _t(min(e + 1, n)),
                      "note": f"상하 분할 화면 후보: 가로 경계가 y≈{y / height:.0%}에 고정, 위·아래 화면이 각자 움직임",
                      "tags": ["layout:split_h"]})
    return notes


# ── 줌 리플레이 ──────────────────────────────────────────────────────────

def _dynamic_box(gray):
    """항상 같은 자리에 있는 막대·제목을 뺀, 움직이는 영상 영역 (r0, r1, c0, c1). 못 찾으면 전체."""
    dyn = gray.astype(np.float32).std(0) > DYN_STD
    rows, cols = np.where(dyn.mean(1) > DYN_COVER)[0], np.where(dyn.mean(0) > DYN_COVER)[0]
    if len(rows) < 50 or len(cols) < 50:
        return 0, gray.shape[1], 0, gray.shape[2]
    return rows[0], rows[-1] + 1, cols[0], cols[-1] + 1


def _zoom_match(prev, cur):
    """cur가 prev의 일부를 확대한 것인지 배율을 바꿔 가며 템플릿 매칭. (최고 상관, 배율, 다른 배율 최고 대비 우위, 최고 위치)
    ORB+estimateAffinePartial2D는 180x320에서 인라이어가 6~24개뿐이라 확대 컷을 안정적으로 못 잡아 이 방식을 쓴다."""
    import cv2
    h, w = cur.shape
    corr = []
    for s in ZOOM_SCALES:
        tw, th = int(w / s), int(h / s)
        if tw < ZOOM_MIN_TEMPLATE or th < ZOOM_MIN_TEMPLATE:
            corr.append(-1.0)
            continue
        t = cv2.resize(cur, (tw, th), interpolation=cv2.INTER_AREA)
        corr.append(-1.0 if t.std() < 4 else float(cv2.matchTemplate(prev, t, cv2.TM_CCOEFF_NORMED).max()))
    k = int(np.argmax(corr))
    far = [c for j, c in enumerate(corr) if abs(j - k) >= 3 and c > -1]
    return corr[k], ZOOM_SCALES[k], corr[k] - (max(far) if far else 0.0), k


def detect_zoom_replay(gray, duration):
    """컷 직후 화면이 직전 화면의 확대본이면 variations(zoom_replay). 끝은 다음 컷(없으면 ZOOM_DEFAULT_SEC 뒤)."""
    import cv2
    if len(gray) < 3:
        return []
    r0, r1, c0, c1 = _dynamic_box(gray)
    box = np.stack([cv2.GaussianBlur(g[r0:r1, c0:c1], (3, 3), 0) for g in gray])
    diffs = np.abs(np.diff(box.astype(np.int16), axis=0)).mean((1, 2))  # diffs[i-1] = 프레임 i-1 → i
    cuts = [i for i in range(1, len(box)) if diffs[i - 1] >= ZOOM_CUT_DIFF]
    out = []
    for i in cuts:
        corr, scale, margin, k = _zoom_match(box[i - 1], box[i])
        if not (0 < k < len(ZOOM_SCALES) - 1):  # 시험 범위 끝에서 최고면 배율이 아니라 우연한 상관
            continue
        if scale < ZOOM_MIN_SCALE or corr < ZOOM_MIN_CORR or margin < ZOOM_MIN_MARGIN:
            continue
        end = next((j for j in cuts if j > i and (j - i) / FPS <= ZOOM_END_SEARCH_SEC), None)
        end_t = _t(end) if end is not None else min(duration, _t(i) + ZOOM_DEFAULT_SEC)
        out.append({"element": "zoom_replay", "start": _t(i), "end": round(end_t, 2),
                    "description": f"컷 직후 직전 화면의 같은 장면을 약 {scale:.1f}배 확대해 다시 보여 줌 "
                                   f"(템플릿 상관 {corr:.2f}, 다른 배율 대비 +{margin:.2f}) — 끝은 다음 컷 기준"})
    return out


# ── 빨강 글자 후보 ───────────────────────────────────────────────────────

def detect_red_text(rgb):
    """자막대에 채도 높은 빨강이 얇은 획으로, 한 줄 띠 안에 모여 있는 구간 → visual_notes 목록(후보만)."""
    import cv2
    h = rgb.shape[1]
    r0, r1 = int(h * RED_BAND[0]), int(h * RED_BAND[1])
    kernel = np.ones((3, 3), np.uint8)
    flags = []
    for f in rgb:
        hsv = cv2.cvtColor(f[r0:r1], cv2.COLOR_RGB2HSV)
        red = (((hsv[..., 0] <= RED_HUE_LOW) | (hsv[..., 0] >= RED_HUE_HIGH))
               & (hsv[..., 1] >= RED_MIN_SAT) & (hsv[..., 2] >= RED_MIN_VAL)).astype(np.uint8)
        n = int(red.sum())
        ok = n >= RED_MIN_PX and cv2.erode(red, kernel).sum() / n <= RED_MAX_SOLID
        if ok:
            ys = np.nonzero(red)[0]
            xm = float(np.nonzero(red)[1].mean())
            ok = RED_Y_STD[0] <= float(ys.std()) <= RED_Y_STD[1] and RED_EDGE_PX <= xm <= rgb.shape[2] - RED_EDGE_PX
        flags.append(ok)
    return [{"start": _t(s), "end": _t(e + 1),
             "note": "빨강 글자 후보: 자막대에 채도 높은 빨강이 얇은 획으로 나타남(확정은 Gemini 초안)",
             "tags": ["red_text_candidate"]}
            for s, e in _runs(flags, RED_GAP_FRAMES) if (e + 1 - s) / FPS >= RED_MIN_SEC]


# ── 어댑터 진입점 ────────────────────────────────────────────────────────

def run(video, workdir, duration=None, has_audio=True, **_):
    """{"visual_notes": [...], "variations": [...]} — 시작 시각 순. duration을 안 주면 프레임 수로 계산한다."""
    rgb = ffmpeg_tool.frames_array(video, fps=FPS, width=FRAME_W, height=FRAME_H, pix_fmt="rgb24")
    if len(rgb) == 0:
        return {"visual_notes": [], "variations": []}
    duration = duration or len(rgb) / FPS
    gray = _gray(rgb)
    notes = []
    loop = detect_loop(gray, duration, _edge_db(video, has_audio))
    if loop:
        notes.append(loop)
    notes += detect_split_h(gray, duration)
    notes += detect_red_text(rgb)
    notes.sort(key=lambda n: (n["start"], n["tags"][0]))
    return {"visual_notes": notes, "variations": detect_zoom_replay(gray, duration)}
