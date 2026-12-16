"""보이스 라이브러리 바깥 실행기 (T-22, #140): render.voices 등록·삭제, render.tts 미리듣기, 백그라운드 작업 하나씩.

VoiceLib: render/ 함수를 부르는 얇은 겹(기본). 테스트·--demo는 같은 모양의 가짜(demo_voices.FakeLib)를 넣는다.
  root() 보이스 폴더 · list() 프로필 목록 · get(id) · register(...) · delete(id) · tts_ready(engine) -> (ok, 이유) · preview(...)
Tasks: 종류(register·preview)마다 한 번에 하나를 백그라운드로. SSE "voice": action task, phase start|progress|done|error,
  kind, step(분리·받아쓰기·문장 맞추기·등록 완료), percent, voice_id, message.
render/·config/는 읽기·호출만 한다(고치지 않음).
"""
from __future__ import annotations

import re
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from job_store import ROOT, JobError, now  # noqa: E402

PHASES = [("분리", 10), ("받아쓰기", 40), ("문장 맞추기", 75), ("등록 완료", 100)]
DONE_PHASE = "등록 완료"
_PHASE_HINTS = [(re.compile(r"Demucs"), "분리"), (re.compile(r"문장 경계 찾는 중|대본 추출"), "받아쓰기"),
                (re.compile(r"참조 구간|문장 경계를 찾지"), "문장 맞추기")]
START_HELP = ("TTS 서버가 꺼져 있습니다. GPT-SoVITS를 먼저 켜 주세요(터미널에서 GPT-SoVITS 폴더의 api_v2.py 실행, "
              "주소 127.0.0.1:9880, docs/tools.md 참고). 이 화면은 서버를 대신 켜지 않습니다.")


class TtsDown(Exception):
    """미리듣기에 쓸 TTS 엔진이 준비되지 않음 → 503."""


def phase_of(message: str) -> Optional[Tuple[str, int]]:
    for rx, name in _PHASE_HINTS:
        if rx.search(message):
            return name, dict(PHASES)[name]
    return None


def _render_on_path() -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


class VoiceLib:
    """진짜 render/ 위에 얹는 기본 구현. 보이스 폴더는 render.common.voices_dir()(환경변수 TTS_VOICES_DIR 우선)."""

    def root(self) -> Path:
        _render_on_path()
        from render import common
        return Path(common.voices_dir())

    def list(self) -> List[Dict[str, Any]]:
        _render_on_path()
        from render import common
        return common.list_profiles()

    def get(self, voice_id: str) -> Dict[str, Any]:
        _render_on_path()
        from render import common
        return common.load_profile(voice_id)

    def register(self, source: Path, voice_id: str, name: str, role: str, ref_text: Optional[str],
                 engine: Optional[str], log: Callable[[str], None]) -> Dict[str, Any]:
        _render_on_path()
        from render import voices
        return voices.register(str(source), voice_id, name=name, role=role, ref_text=ref_text, engine=engine, log=log)

    def delete(self, voice_id: str) -> None:
        _render_on_path()
        from render import voices
        voices.delete(voice_id)

    def tts_ready(self, engine: Optional[str]) -> Tuple[bool, str]:
        _render_on_path()
        from render import engines
        try:
            return engines.get_engine(engine).available()
        except Exception as e:  # noqa: BLE001 — 엔진 이름 오류 등
            return False, f"{type(e).__name__}: {e}"

    def preview(self, voice_id: str, text: str, out_wav: Path, engine: Optional[str]) -> str:
        _render_on_path()
        from render import tts
        eng = tts.ready_engine(engine)
        tts.synthesize_line(eng, text, self.get(voice_id), out_wav)
        return f"{eng.name}로 합성"


class Tasks:
    """종류마다 한 번에 하나. 상태는 프로세스 메모리(재시작하면 비어 있음)."""

    def __init__(self, bus) -> None:
        self.bus = bus
        self.busy: Dict[str, str] = {}
        self.last: Dict[str, Dict[str, Any]] = {}
        self.threads: Dict[str, threading.Thread] = {}
        self._guard = threading.Lock()

    def status(self) -> Dict[str, Any]:
        with self._guard:
            return {"running": dict(self.busy), "last": dict(self.last)}

    def check_idle(self, kind: str) -> None:
        with self._guard:
            if kind in self.busy:
                raise JobError(f"이미 실행 중: {self.busy[kind]} — 끝난 뒤 다시 해 주세요(이미 {kind} 작업이 하나 돌고 있음)")

    def start(self, kind: str, voice_id: str, fn: Callable[[Callable[[str], None]], str],
              after: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
        with self._guard:
            if kind in self.busy:
                raise JobError(f"이미 실행 중: {self.busy[kind]} — 끝난 뒤 다시 해 주세요(이미 {kind} 작업이 하나 돌고 있음)")
            self.busy[kind] = voice_id
        t = threading.Thread(target=self._run, args=(kind, voice_id, fn, after), name=f"voice-{kind}", daemon=True)
        self.threads[kind] = t
        self.bus.publish("voice", "voices", action="task", phase="start", kind=kind, voice_id=voice_id,
                         step=None, percent=0)
        t.start()
        return {"kind": kind, "voice_id": voice_id, "status": "started"}

    def _run(self, kind: str, voice_id: str, fn, after) -> None:
        state = {"step": None, "percent": 0}

        def progress(msg: Any) -> None:
            text = str(msg)
            hit = phase_of(text)
            if hit and hit[1] >= state["percent"]:
                state["step"], state["percent"] = hit
            self.bus.publish("voice", "voices", action="task", phase="progress", kind=kind, voice_id=voice_id,
                             step=state["step"], percent=state["percent"], message=text[:300])

        res: Dict[str, Any] = {"kind": kind, "voice_id": voice_id, "at": now()}
        try:
            summary = fn(progress)
            res.update(status="done", message=str(summary or "완료")[:300])
            if after:
                after()
            self.bus.publish("voice", "voices", action="task", phase="done", kind=kind, voice_id=voice_id,
                             step=DONE_PHASE if kind == "register" else None, percent=100, message=res["message"])
        except Exception as e:  # noqa: BLE001 — 실패는 화면에 그대로 보여 준다
            res.update(status="error", message=f"{type(e).__name__}: {e}"[:500])
            self.bus.publish("voice", "voices", action="task", phase="error", kind=kind, voice_id=voice_id,
                             step=state["step"], percent=state["percent"], message=res["message"])
        finally:
            with self._guard:
                self.busy.pop(kind, None)
                self.last[kind] = res
