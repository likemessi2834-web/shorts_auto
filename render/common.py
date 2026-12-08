"""render/ 공통 도구: 설정(config/tts.json), 보이스 저장소 경로, WAV 처리(FFmpeg), 원자적 출력.

analyze/common.py의 원자적 쓰기·명령 실행을 그대로 가져다 쓴다(복사하지 않음).
"""

import contextlib
import json
import os
import re
import tempfile
import wave
from pathlib import Path

from analyze.common import ROOT, ToolError, atomic_write_json, run_cmd  # noqa: F401 (재노출)

CONFIG_PATH = ROOT / "config" / "tts.json"
VOICE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def settings(section=None):
    """config/tts.json 기본값 (전체 또는 한 섹션)."""
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return data if section is None else data.get(section, {})


def setting(section, key, given=None, env=None):
    """우선순위: 인자(CLI 옵션) > 환경변수 > config/tts.json. section=None이면 최상위 키."""
    if given is not None:
        return given
    if env and os.environ.get(env):
        return os.environ[env]
    return (settings() if section is None else settings(section)).get(key)


def engine_settings(name):
    return settings("engines").get(name, {})


def resolve_path(path, base=ROOT):
    """상대경로는 base(기본: 저장소 루트) 기준으로 푼다. None은 그대로."""
    if path in (None, ""):
        return None
    p = Path(path).expanduser()
    return p if p.is_absolute() else (Path(base) / p)


def clamp_speed(speed):
    """(배속, 잘렸는지). 범위는 config speed.min~max (docs/04 §1.D: 0.95~1.18x)."""
    cfg = settings("speed")
    lo, hi = float(cfg.get("min", 0.95)), float(cfg.get("max", 1.18))
    value = float(cfg.get("default", 1.0) if speed is None else speed)
    clamped = min(hi, max(lo, value))
    return round(clamped, 3), clamped != value


# ---- 보이스 저장소 (media/voices/<id>/) ----

def voices_dir():
    return Path(os.environ.get("TTS_VOICES_DIR") or ROOT / "media" / "voices")


def check_voice_id(voice_id):
    if not VOICE_ID_RE.match(str(voice_id or "")):
        raise ValueError(f"보이스 id는 영문 소문자·숫자·-·_ 1~64자: {voice_id!r}")
    return voice_id


def voice_dir(voice_id):
    return voices_dir() / check_voice_id(voice_id)


def load_profile(voice_id):
    """profile.json + "dir"(보이스 폴더 경로). 없으면 FileNotFoundError."""
    path = voice_dir(voice_id) / "profile.json"
    if not path.is_file():
        raise FileNotFoundError(f"등록되지 않은 보이스: {voice_id} (python -m render.voices list)")
    profile = json.loads(path.read_text(encoding="utf-8"))
    profile["dir"] = str(path.parent)
    return profile


def list_profiles():
    root = voices_dir()
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and not d.name.startswith(".") and (d / "profile.json").is_file():
            out.append(load_profile(d.name))
    return out


def ref_wav(profile, sample_rate):
    """엔진이 원하는 샘플레이트의 참조 WAV 경로. ref.wav와 다르면 ref_hq.wav에서 만들어 캐시한다."""
    d = Path(profile["dir"])
    if int(profile.get("ref_sample_rate", 0)) == int(sample_rate):
        return d / profile.get("ref_wav", "ref.wav")
    cached = d / f"ref_{int(sample_rate)}.wav"
    if not cached.is_file():
        src = d / profile.get("ref_hq_wav", "ref_hq.wav")
        if not src.is_file():
            src = d / profile.get("ref_wav", "ref.wav")
        to_wav(src, cached, sample_rate)
    return cached


# ---- WAV / FFmpeg ----

@contextlib.contextmanager
def atomic_output(path, suffix=".wav"):
    """같은 폴더의 임시 경로를 넘겨주고, 성공하면 os.replace로 바꿔 끼운다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=suffix)
    os.close(fd)
    try:
        yield Path(tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def media_duration(path):
    out = run_cmd(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                   "-of", "default=nw=1:nk=1", path])
    try:
        return float(out.decode().strip())
    except ValueError as e:
        raise ToolError(f"길이를 읽을 수 없음: {path}") from e


def to_wav(src, out, sample_rate, start=None, duration=None, channels=1):
    """src(영상·오디오) → PCM16 WAV (원자적). start/duration(초)로 구간만 자를 수 있다."""
    args = ["ffmpeg", "-nostdin", "-y", "-v", "error"]
    if start is not None:
        args += ["-ss", f"{float(start):.3f}"]
    args += ["-i", src]
    if duration is not None:
        args += ["-t", f"{float(duration):.3f}"]
    with atomic_output(out) as tmp:
        run_cmd(args + ["-vn", "-ac", channels, "-ar", int(sample_rate), "-c:a", "pcm_s16le",
                        "-f", "wav", tmp])
    return Path(out)


def wav_info(path):
    """{"sample_rate", "channels", "duration_sec"} (PCM WAV만)."""
    with wave.open(str(path), "rb") as w:
        sr, n = w.getframerate(), w.getnframes()
        return {"sample_rate": sr, "channels": w.getnchannels(), "duration_sec": round(n / sr, 3)}


def concat_wavs(items, out, sample_rate):
    """items: [WAV 경로 또는 무음 초(float)] 순서대로 이어 붙인 모노 WAV (원자적)."""
    args, labels = ["ffmpeg", "-nostdin", "-y", "-v", "error"], []
    for item in items:
        if isinstance(item, (int, float)):
            args += ["-f", "lavfi", "-t", f"{float(item):.3f}",
                     "-i", f"anullsrc=r={int(sample_rate)}:cl=mono"]
        else:
            args += ["-i", item]
    for i in range(len(items)):
        labels.append(f"[{i}:a]aresample={int(sample_rate)},"
                      f"aformat=sample_fmts=s16:channel_layouts=mono[a{i}]")
    graph = ";".join(labels) + ";" + "".join(f"[a{i}]" for i in range(len(items)))
    graph += f"concat=n={len(items)}:v=0:a=1[out]"
    with atomic_output(out) as tmp:
        run_cmd(args + ["-filter_complex", graph, "-map", "[out]", "-c:a", "pcm_s16le",
                        "-f", "wav", tmp])
    return Path(out)
