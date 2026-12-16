"""보이스 라이브러리 가짜 실행기 (T-22, #140): `--demo`와 테스트가 쓴다. Demucs·WhisperX·TTS 서버·실제 media/voices를 부르지 않는다.

FakeLib(root): VoiceLib와 같은 모양. 보이스 폴더(root) 안에 profile.json + 아주 짧은 wav만 만든다.
  register는 단계 로그(분리 → 받아쓰기 → 문장 맞추기)를 흉내 내며 delay초씩 쉬고, 실패를 흉내 낼 수도 있다(fail).
  tts_ready()는 tts_up 값을 돌려주고, preview는 사인파 wav를 쓴다.
seed(lib): 예시 보이스 2개(메인 1·해설 1).
"""
from __future__ import annotations

import json
import math
import struct
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def write_wav(path: Path, sec: float = 1.0, hz: float = 330.0, rate: int = 16000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * sec)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * hz * i / rate))) for i in range(n)))
    return path


class FakeLib:
    def __init__(self, root: Path, delay: float = 0.0, tts_up: bool = True, fail: Optional[str] = None) -> None:
        self._root = Path(root)
        self.delay, self.tts_up, self.fail = delay, tts_up, fail
        self.registered: List[Dict[str, Any]] = []   # 등록 호출 기록(테스트용)
        self.previews: List[Tuple[str, str]] = []

    def root(self) -> Path:
        return self._root

    def list(self) -> List[Dict[str, Any]]:
        out = []
        if self._root.is_dir():
            for d in sorted(self._root.iterdir()):
                if d.is_dir() and not d.name.startswith(".") and (d / "profile.json").is_file():
                    out.append(self.get(d.name))
        return out

    def get(self, voice_id: str) -> Dict[str, Any]:
        path = self._root / voice_id / "profile.json"
        if not path.is_file():
            raise FileNotFoundError(f"등록되지 않은 보이스: {voice_id}")
        return {**json.loads(path.read_text(encoding="utf-8")), "dir": str(path.parent)}

    def make(self, voice_id: str, name: str, role: str, ref_text: str, source: str = "demo.mp4", sec: float = 5.2,
             engine: str = "gpt_sovits") -> Dict[str, Any]:
        d = self._root / voice_id
        write_wav(d / "ref.wav", min(sec, 1.5))
        prof = {"id": voice_id, "name": name, "role": role, "language": "ko", "source": source,
                "source_duration_sec": 31.4, "separation": {"method": "demucs", "model": "htdemucs"},
                "segment": {"start": 3.1, "end": 3.1 + sec, "duration": sec, "aligned": True}, "ref_wav": "ref.wav",
                "ref_text": ref_text, "ref_text_source": "whisperx", "engine_hints": {"default": engine},
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        (d / "profile.json").write_text(json.dumps(prof, ensure_ascii=False), encoding="utf-8")
        return self.get(voice_id)

    def register(self, source: Path, voice_id: str, name: str, role: str, ref_text: Optional[str],
                 engine: Optional[str], log: Callable[[str], None]) -> Dict[str, Any]:
        self.registered.append({"source": Path(source).name, "exists": Path(source).is_file(), "id": voice_id, "name": name,
                                "role": role, "ref_text": ref_text, "engine": engine})
        log("Demucs로 목소리 분리 중...")
        time.sleep(self.delay)
        if self.fail:
            raise RuntimeError(self.fail)
        if ref_text is None:
            log("WhisperX로 문장 경계 찾는 중...")
            time.sleep(self.delay)
        log("참조 구간: 3.10~8.30초 (5.20초) [문장 경계]")
        time.sleep(self.delay)
        return self.make(voice_id, name, role, ref_text or "안녕하세요, 목소리 시험용 예시 문장입니다.", Path(source).name,
                         engine=engine or "gpt_sovits")

    def delete(self, voice_id: str) -> None:
        import shutil
        if not (self._root / voice_id / "profile.json").is_file():
            raise FileNotFoundError(voice_id)
        shutil.rmtree(self._root / voice_id)

    def tts_ready(self, engine: Optional[str]) -> Tuple[bool, str]:
        return (True, "") if self.tts_up else (False, "연결 거부: 127.0.0.1:9880")

    def preview(self, voice_id: str, text: str, out_wav: Path, engine: Optional[str]) -> str:
        self.previews.append((voice_id, text))
        time.sleep(self.delay)
        write_wav(out_wav, 1.5, 440.0)
        return "가짜 합성 완료"


def seed(lib: FakeLib) -> None:
    lib.make("demo-narrator", "예시 해설 목소리", "narration", "오늘은 호기심을 자극하는 신기한 물건을 소개합니다.", "예시_해설.mp4", 5.2)
    lib.make("demo-main", "예시 메인 목소리", "main", "이 물건 하나가 사람들의 생각을 바꿨습니다.", "예시_메인.mp4", 4.1)
