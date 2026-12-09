"""FFmpeg 어댑터: 길이·fps·크기 측정, 오디오 WAV 추출, 키프레임 추출, 음량·채도 측정.

공통 형태: available() -> (bool, reason), run(video, workdir, **opts) -> dict
"""

import json
import math
import re
import shutil
from array import array
from pathlib import Path

from .common import ToolError, run_cmd


def available():
    missing = [b for b in ("ffmpeg", "ffprobe") if shutil.which(b) is None]
    if missing:
        return False, f"{', '.join(missing)} 없음 (FFmpeg 설치 후 PATH에 추가)"
    return True, shutil.which("ffmpeg")


def _ratio(text):
    try:
        num, _, den = str(text).partition("/")
        val = float(num) / float(den or 1)
        return val if val > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def probe(video):
    """{"duration_sec", "fps", "width", "height", "has_audio"}"""
    out = run_cmd(["ffprobe", "-v", "error", "-print_format", "json",
                   "-show_format", "-show_streams", video])
    info = json.loads(out.decode("utf-8", "replace"))
    streams = info.get("streams", [])
    vid = next((s for s in streams if s.get("codec_type") == "video"), None)
    if vid is None:
        raise ToolError(f"영상 스트림 없음: {video}")
    duration = float(info.get("format", {}).get("duration") or vid.get("duration") or 0)
    if duration <= 0:
        raise ToolError(f"길이를 읽을 수 없음: {video}")
    return {
        "duration_sec": round(duration, 3),
        "fps": round(_ratio(vid.get("avg_frame_rate")) or _ratio(vid.get("r_frame_rate")) or 0, 3),
        "width": int(vid.get("width", 0)),
        "height": int(vid.get("height", 0)),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def extract_audio(video, out_wav, sr=16000, channels=1):
    """PCM WAV 추출. 16k 모노 = WhisperX 입력, 44.1k 스테레오 = Demucs 입력."""
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", video, "-vn",
             "-ac", channels, "-ar", sr, "-c:a", "pcm_s16le", out_wav])
    return out_wav


def extract_frames(video, items, out_dir):
    """items: [{"at": 초, ...}] 각 시각의 JPG를 뽑아 "path"를 채워 돌려준다."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = []
    for i, item in enumerate(items):
        path = out_dir / f"frame_{i:03d}.jpg"
        run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{item['at']:.3f}", "-i", video,
                 "-frames:v", 1, "-q:v", 3, path])
        if path.exists():
            result.append(dict(item, path=str(path)))
    return result


def loudness_envelope(media, win=0.05, sr=16000):
    """창(win초)별 RMS 음량(dBFS) 목록. 무음은 -120 근처."""
    raw = run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-i", media, "-vn",
                   "-ac", 1, "-ar", sr, "-f", "s16le", "-"])
    samples = array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    n = max(1, int(sr * win))
    env = []
    for i in range(0, len(samples), n):
        chunk = samples[i:i + n]
        if len(chunk) < n // 2:
            break
        ms = sum(s * s for s in chunk) / len(chunk) / (32768.0 ** 2)
        env.append(round(10 * math.log10(ms + 1e-12), 2))
    return env


def pcm_samples(media, sr=16000):
    """모노 16bit 샘플(array('h'))과 샘플레이트 — 효과음 종류 분류(스펙트럼 측정)용."""
    raw = run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-i", media, "-vn",
                   "-ac", 1, "-ar", sr, "-f", "s16le", "-"])
    samples = array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    return samples, sr


def saturation_series(video, fps=5):
    """[(초, 평균 채도 SATAVG)] — signalstats로 흑백 전환(Desaturate) 측정용."""
    out = run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-i", video, "-an",
                   "-vf", f"fps={fps},scale=160:-2,signalstats,"
                          "metadata=print:key=lavfi.signalstats.SATAVG:file=-",
                   "-f", "null", "-"])
    series, t = [], None
    for line in out.decode("utf-8", "replace").splitlines():
        m = re.search(r"pts_time:([0-9.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"SATAVG=([0-9.]+)", line)
        if m and t is not None:
            series.append((round(t, 3), float(m.group(1))))
    return series


def frames_array(video, fps=10, width=180, height=320, pix_fmt="rgb24"):
    """한 번의 FFmpeg 디코드로 fps·크기를 줄인 프레임을 numpy로 돌려준다.
    pix_fmt=rgb24 → (N, height, width, 3), gray → (N, height, width). 화면 지표(screen)용."""
    import numpy as np  # 무거운 의존성은 호출 때만 로드
    ch = {"rgb24": 3, "gray": 1}[pix_fmt]
    raw = run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-i", video, "-an",
                   "-vf", f"fps={fps},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", pix_fmt, "-"])
    size = width * height * ch
    n = len(raw) // size
    arr = np.frombuffer(raw[: n * size], dtype=np.uint8)
    return arr.reshape((n, height, width, 3) if ch == 3 else (n, height, width))


def run(video, workdir, sr=16000, **_):
    """측정 + WhisperX용 오디오 추출. {"probe": {...}, "audio": 경로 또는 None}"""
    info = probe(video)
    audio = extract_audio(video, Path(workdir) / "audio.wav", sr=sr) if info["has_audio"] else None
    return {"probe": info, "audio": str(audio) if audio else None}
