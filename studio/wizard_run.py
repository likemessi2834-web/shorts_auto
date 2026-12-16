"""위자드 단계 생성 실행기 (T-20, #95): 있는 script/·render/ 함수를 백그라운드 스레드에서 부른다.

- job마다 한 번에 하나(바쁘면 JobError '이미 생성 중' → 409). 생성기가 없는 단계·상태는 NoGenerator → 501.
- SSE: type "wizard", action "generate", phase start → progress* → done | error (message 포함).
- 실행기는 이름으로 고른다(resolve). 테스트·--demo는 create_app(wizard_runners={이름: fn})로 가짜를 넣는다.
  fn(ctx: RunCtx) -> str(한 줄 요약). 진짜 실행기는 아래 DEFAULT_RUNNERS(무거운 모듈은 부를 때 import).
- 실행기 자체는 서버 잠금 밖에서 돈다(TTS·렌더는 몇 분). 끝난 뒤 기록(재확인 표시)만 잠금 안에서 한다.
  같은 job의 고르기·반려·이동은 생성 중이면 409로 막는다(api_wizard.py).
"""
from __future__ import annotations

import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
import wizard_flow as WF  # noqa: E402
from job_store import ROOT, JobError, media_root, now, read_json  # noqa: E402

GEN, REGEN, RESTYLE = jobs.GENERATING, jobs.REGENERATE, jobs.RESTYLE


class NoGenerator(Exception):
    """이 단계·상태에 쓸 생성기가 아직 없음 → 501."""


@dataclass
class RunCtx:
    job_id: str
    step: str
    index: Optional[Path]
    options: Dict[str, Any] = field(default_factory=dict)
    progress: Callable[[str], None] = print


# 아직 script/·render/에 없는 생성기: 이름 → 501 안내. 테스트·데모는 가짜 실행기로 채울 수 있다.
MISSING = {
    "source": "소재는 생성기가 없음 — 인박스 카드에서 고르기(POST /inbox/{id}/to-job)",
    "voice_restyle": "음성 스타일 바꾸기 생성기가 아직 없음(script/restyle.py는 글·연출 요소만) — neon이 직접 새 브리프",
    "video_restyle": "영상 소스 스타일 바꾸기 생성기가 아직 없음(script/restyle.py 범위 밖) — neon이 직접 새 브리프",
}


def resolve(step: str, kind: str, state: Optional[str]) -> str:
    """(단계, 상태) → 실행기 이름. 지금 상태로는 생성할 수 없으면 JobError(409)."""
    if step == WF.SOURCE:
        return "source"
    if step == WF.PLAN:
        return "plan"
    if step == WF.RENDER:
        return "render"
    state = state or GEN
    if state in (jobs.READY, jobs.SELECTED):
        raise JobError(f"이미 {step} 후보가 '{state}' 상태 — 반려하거나 다시 고르기 뒤에 생성")
    if state == RESTYLE:
        return {WF.VOICE: "voice_restyle", WF.VIDEO: "video_restyle"}.get(step, "restyle")
    named = {"훅": "plan", "제목": "plan", "상단 캡션": "plan", "대본": "script", WF.VOICE: "voice",
             WF.VIDEO: "video_source"}
    if step in named:
        return named[step]
    return "direction_regen" if state == REGEN else "direction"


# ---------- 진짜 실행기 (script/·render/ 함수 호출만) ----------

def _root_on_path() -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


def _material(ctx: RunCtx) -> Dict[str, Any]:
    src = WF.read_source(ctx.job_id, ctx.index)
    if src and src.get("inbox_id"):
        return {"inbox_id": src["inbox_id"], "inbox_path": media_root(ctx.index) / "inbox.json"}
    mat = (read_json(WF.plan_path(ctx.job_id, ctx.index)) or {}).get("material") or {}
    if mat.get("kind") == "inbox" and mat.get("id"):
        return {"inbox_id": mat["id"], "inbox_path": media_root(ctx.index) / "inbox.json"}
    if mat.get("title"):
        return {"material_text": mat["title"]}
    raise JobError("소재를 먼저 고르세요(인박스 카드 → 이 job)")


def run_plan(ctx: RunCtx) -> str:
    _root_on_path()
    from script import engine
    ctx.progress("전개 플랜·훅·제목·상단 캡션 후보 만드는 중(Claude)")
    data = engine.plan(ctx.job_id, fmt=ctx.options.get("format", "auto"), index=ctx.index, **_material(ctx))
    return f"플랜 {data.get('format')} · {(data.get('structure') or {}).get('name', '')}"


def run_script(ctx: RunCtx) -> str:
    _root_on_path()
    from script import writer
    ctx.progress("대본 후보 만드는 중(Claude)")
    out = writer.draft(ctx.job_id, index=ctx.index)
    return f"대본 후보 {len(out['candidates'])}개, 1순위 {out['agent_pick']['label']}"


def _ensure_timeline(ctx: RunCtx) -> bool:
    """타임라인이 없으면 writer.build_timeline(판 0 + 연출 선제안). 만들었으면 True."""
    import timeline as T
    if (T.timeline_dir(ctx.job_id, ctx.index) / "timeline.json").is_file():
        return False
    _root_on_path()
    from script import writer
    ctx.progress("선택한 대본으로 타임라인 판 0 + 연출 선제안")
    writer.build_timeline(ctx.job_id, index=ctx.index)
    return True


def run_voice(ctx: RunCtx) -> str:
    _ensure_timeline(ctx)
    _root_on_path()
    from render import voice_track
    ctx.progress("음성 합성 중(로컬 TTS)")
    m = voice_track.synth(ctx.job_id, index=ctx.index, log=ctx.progress)
    return f"음성 take {m.get('take')} ({m.get('engine')})"


def run_direction(ctx: RunCtx) -> str:
    if _ensure_timeline(ctx):
        return "타임라인 판 0 + 연출 요소 전체 선제안"
    _root_on_path()
    from script import direction, knowledge
    job = jobs.get_job(ctx.job_id, ctx.index)
    channel = jobs.get_channel(job["channel"])
    preset = next(p for p in channel["presets"] if p["preset_id"] == channel["default_preset"])
    report = direction.preselect(ctx.job_id, knowledge.style_elements(), preset, ctx.index)
    done = [r["element"] for r in report if r["action"] == "선제안"]
    return "선제안: " + (", ".join(done) or "없음")


def run_direction_regen(ctx: RunCtx) -> str:
    """재생성 상태 연출 요소: 반려된 1순위·사유를 반영한 새 후보 + 1순위(script/direction.regenerate, #134)."""
    _root_on_path()
    from script import direction
    ctx.progress(f"{ctx.step} 재생성: 반려 후보·사유 반영해 새 후보 만드는 중")
    r = direction.regenerate(ctx.job_id, ctx.step, index=ctx.index)
    return f"{ctx.step} 재생성 후보 {len(r['candidates'])}개, 1순위 {r['pick']['label']}"


def run_restyle(ctx: RunCtx) -> str:
    _root_on_path()
    from script import restyle
    ctx.progress(f"{ctx.step} 스타일 바꾸기: 새 브리프 쓰는 중(neon)")
    restyle.restyle(ctx.job_id, ctx.step, index=ctx.index)
    return f"{ctx.step} 새 브리프 + 새 후보"


def run_video_source(ctx: RunCtx) -> str:
    rel = ctx.options.get("video")
    if not rel:
        raise JobError("영상 소스 생성에는 원본 영상 경로(options.video, media 기준 상대 경로)가 필요")
    base = media_root(ctx.index).resolve()
    path = (base / rel).resolve()
    if base not in path.parents or not path.is_file():
        raise JobError(f"media 안의 영상 파일이 아님: {rel}")
    _root_on_path()
    from render import autoclip
    autoclip.run_job(ctx.job_id, path, index=ctx.index, log=ctx.progress)
    return "영상 소스 후보 peak·end"


def run_render(ctx: RunCtx) -> str:
    _root_on_path()
    from render import compose, mixer, voice_track
    if not (voice_track.voice_dir(ctx.job_id, ctx.index) / "alignment.json").is_file():
        ctx.progress("음성 정렬(WhisperX)")
        voice_track.align(ctx.job_id, index=ctx.index, log=ctx.progress)
    ctx.progress("BGM 덕킹·효과음 믹스")
    mixer.build_mix(ctx.job_id, index=ctx.index, log=ctx.progress)
    ctx.progress("미리보기 렌더(540x960)")
    outs = compose.render(ctx.job_id, draft=True, index=ctx.index, log=ctx.progress)
    return f"미리보기 렌더 {len(outs)}개"


DEFAULT_RUNNERS: Dict[str, Callable[[RunCtx], str]] = {
    "plan": run_plan, "script": run_script, "voice": run_voice, "direction": run_direction,
    "direction_regen": run_direction_regen,
    "restyle": run_restyle, "video_source": run_video_source, "render": run_render,
}


# ---------- 백그라운드 실행 ----------

class Generator:
    """job마다 한 번에 한 생성. 상태는 프로세스 메모리(재시작하면 비어 있음)."""

    def __init__(self, bus, lock, index: Optional[Path], runners: Optional[Dict[str, Callable]] = None):
        self.bus, self.lock, self.index = bus, lock, index
        self.runners = {**DEFAULT_RUNNERS, **(runners or {})}
        self.busy: Dict[str, str] = {}
        self.last: Dict[str, Dict[str, Any]] = {}
        self.threads: Dict[str, threading.Thread] = {}
        self._guard = threading.Lock()

    def status(self, job_id: str) -> Dict[str, Any]:
        with self._guard:
            return {"running": self.busy.get(job_id), "last": self.last.get(job_id)}

    def check_idle(self, job_id: str) -> None:
        with self._guard:
            if job_id in self.busy:
                raise JobError(f"이미 생성 중: {self.busy[job_id]} — 끝난 뒤 다시")

    def start(self, job_id: str, step: str, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        ov = WF.overview(job_id, self.index)
        if ov["status"] == jobs.DONE:
            raise JobError(f"{job_id}: 완료된 job은 바꿀 수 없음")
        s = next((x for x in ov["steps"] if x["step"] == step), None)
        if s is None:
            raise JobError(f"위자드 단계가 아님: {step!r}")
        if s["locked"]:
            raise JobError(f"건너뛰기 불가: {step} 앞 단계({ov['reach']})를 먼저 끝내야 함")
        name = resolve(step, s["kind"], s["state"])
        if name not in self.runners:
            raise NoGenerator(MISSING.get(name, f"{step}: 생성기 없음({name})"))
        with self._guard:
            if job_id in self.busy:
                raise JobError(f"이미 생성 중: {self.busy[job_id]} — 끝난 뒤 다시")
            self.busy[job_id] = step
        was_done = s["kind"] == "virtual" and s["done"]
        t = threading.Thread(target=self._run, args=(job_id, step, name, dict(options or {}), was_done),
                             name=f"wizard-{job_id}", daemon=True)
        self.threads[job_id] = t
        self.bus.publish("wizard", job_id, action="generate", phase="start", step=step, runner=name)
        t.start()
        return {"job_id": job_id, "step": step, "runner": name, "status": "started"}

    def _run(self, job_id: str, step: str, name: str, options: Dict[str, Any], was_done: bool) -> None:
        def progress(msg: Any) -> None:
            self.bus.publish("wizard", job_id, action="generate", phase="progress", step=step, message=str(msg)[:300])

        result: Dict[str, Any] = {"step": step, "runner": name, "at": now()}
        try:
            summary = self.runners[name](RunCtx(job_id, step, self.index, options, progress))
            with self.lock:
                WF.clear_stale(job_id, step, self.index)
                marked = WF.mark_stale(job_id, step, self.index) if was_done else []
            result.update(status="done", message=str(summary or "완료")[:300], stale_marked=marked)
            self.bus.publish("wizard", job_id, action="generate", phase="done", step=step,
                             message=result["message"], stale_marked=marked)
        except Exception as e:  # noqa: BLE001 — 실패는 화면에 그대로 보여 준다
            result.update(status="error", message=f"{type(e).__name__}: {e}"[:500])
            self.bus.publish("wizard", job_id, action="generate", phase="error", step=step, message=result["message"])
        finally:
            with self._guard:
                self.busy.pop(job_id, None)
                self.last[job_id] = result
