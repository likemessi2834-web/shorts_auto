"""장면 분할 어댑터: PySceneDetect(ContentDetector) 우선, 없으면 FFmpeg scene 필터로 대체.

출력 scenes: [{"id": "sc_01", "start": 0.0, "end": 3.2}, ...] (schemas/analysis.schema.json)
"""

import re
import shutil

from .common import has_module, round_s, run_cmd


def available():
    if has_module("scenedetect") and has_module("cv2"):
        return True, "PySceneDetect(ContentDetector)"
    if shutil.which("ffmpeg"):
        return True, "PySceneDetect 미설치 → FFmpeg scene 필터 대체"
    return False, "PySceneDetect·FFmpeg 모두 없음"


def _seconds(tc):
    for attr in ("seconds", "get_seconds"):
        val = getattr(tc, attr, None)
        if val is not None:
            return float(val() if callable(val) else val)
    return float(tc)


def detect_pyscenedetect(video, threshold=27.0, min_scene_len=10):
    """컷 시각(초) 목록."""
    from scenedetect import ContentDetector, detect  # 지연 import
    scene_list = detect(str(video), ContentDetector(threshold=threshold, min_scene_len=min_scene_len))
    return [_seconds(start) for start, _ in scene_list[1:]]


def detect_ffmpeg(video, threshold=0.3):
    """FFmpeg select='gt(scene,X)' + showinfo로 컷 시각(초)을 읽는다."""
    out = run_cmd(["ffmpeg", "-nostdin", "-v", "info", "-i", video, "-an",
                   "-vf", f"select='gt(scene,{threshold})',metadata=print:file=-",
                   "-f", "null", "-"])
    return [float(m) for m in re.findall(r"pts_time:([0-9.]+)", out.decode("utf-8", "replace"))]


def to_scenes(cuts, duration, min_len=0.2):
    """컷 시각을 0~duration을 빈틈없이 덮는 장면 목록으로 바꾼다."""
    bounds = [0.0]
    for c in sorted(cuts):
        if min_len <= c <= duration - min_len and c - bounds[-1] >= min_len:
            bounds.append(c)
    bounds.append(float(duration))
    return [{"id": f"sc_{i + 1:02d}", "start": round_s(a), "end": round_s(b)}
            for i, (a, b) in enumerate(zip(bounds, bounds[1:]))]


def run(video, workdir, duration, backend="auto", threshold=27.0, ffmpeg_threshold=0.3, **_):
    """{"scenes": [...], "backend": "pyscenedetect"|"ffmpeg"}"""
    use_psd = backend == "pyscenedetect" or (backend == "auto" and has_module("scenedetect"))
    if use_psd:
        cuts, used = detect_pyscenedetect(video, threshold=threshold), "pyscenedetect"
    else:
        cuts, used = detect_ffmpeg(video, threshold=ffmpeg_threshold), "ffmpeg"
    return {"scenes": to_scenes(cuts, duration), "backend": used}
