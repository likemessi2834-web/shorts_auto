"""Demucs 어댑터: vocals.wav(클린 음성, FR-06 보이스 등록용) + no_vocals.wav(BGM·효과음).

Demucs는 CLI(`python -m demucs`)로 별도 프로세스에서 돌린다 — torch 메모리를 파이프라인과 분리.
설정(인자 > 환경변수 > config/analysis.json): model(ANALYZE_DEMUCS_MODEL, demucs.model),
      device(ANALYZE_DEVICE, device — null이면 Demucs가 고른다).
출력: <workdir>/stems/vocals.wav, <workdir>/stems/no_vocals.wav  (workdir = media/<id>/analysis/)
"""

import shutil
import sys
import tempfile
from pathlib import Path

from . import ffmpeg_tool
from .common import INSTALL_HINT, ToolError, missing_modules, run_cmd, setting

STEMS = ("vocals", "no_vocals")


def available():
    missing = missing_modules("demucs", "torch")
    if missing:
        return False, f"{', '.join(missing)} 미설치 ({INSTALL_HINT})"
    return True, "Demucs"


def run(video, workdir, model=None, device=None, timeout=1800, **_):
    """{"vocals": 경로, "no_vocals": 경로}"""
    model = setting("demucs", "model", model, "ANALYZE_DEMUCS_MODEL")
    device = setting(None, "device", device, "ANALYZE_DEVICE")
    stems_dir = Path(workdir) / "stems"
    stems_dir.mkdir(parents=True, exist_ok=True)
    # Demucs는 44.1kHz 스테레오로 학습됐다 → 원본 음질 그대로 넘긴다.
    mix = ffmpeg_tool.extract_audio(video, stems_dir / "mix_44k.wav", sr=44100, channels=2)
    try:
        with tempfile.TemporaryDirectory(dir=stems_dir, prefix=".demucs-") as tmp:
            cmd = [sys.executable, "-m", "demucs", "--two-stems", "vocals", "-n", model,
                   "-o", tmp, "--filename", "{stem}.{ext}"]
            if device:
                cmd += ["-d", device]
            run_cmd(cmd + [mix], timeout=timeout)
            out = {}
            for stem in STEMS:
                src = Path(tmp) / model / f"{stem}.wav"
                if not src.exists():
                    raise ToolError(f"Demucs 출력 없음: {model}/{stem}.wav")
                dst = stems_dir / f"{stem}.wav"
                shutil.move(str(src), dst)  # 같은 파일시스템 → rename
                out[stem] = str(dst)
    finally:
        mix.unlink(missing_ok=True)
    return out
