"""순차 위자드 HTTP 경로와 화면 (T-20, #95, PRD UI 3번 /studio/[job_id]). 규칙은 wizard_flow.py, 생성은 wizard_run.py.

- GET /studio/{job_id}: 위자드 화면(정적 HTML·CSS·JS, 빌드·CDN 없음). /studio/assets/*는 server.py가 붙인다.
- GET /jobs/{job_id}/wizard/flow?step=: 전체 단계(상태·잠금·재확인) + 그 단계 상세(1순위·후보·파일) + 생성 상태.
- POST /jobs/{job_id}/wizard/go {step}: 뒤로는 언제나, 앞으로 건너뛰기는 409.
- POST /jobs/{job_id}/wizard/{step}/accept | choose {id, reason?} | reject {reason} | reopen | recheck
  반려 사유·교체 이유는 연결된 피드백(source=wizard)으로도 남는다 → 피드백 루프(#132), 응답에 feedback_id.
- POST /jobs/{job_id}/wizard/{step}/generate {options}: 202, 바쁘면 409, 생성기 없으면 501. 결과는 SSE "wizard".
- GET /jobs/{job_id}/wizard/file?path=: job 폴더 안 파일만(후보·선택·렌더 미리보기). 밖이거나 숨김 파일은 404.
- POST /inbox/{inbox_id}/to-job {channel, date}: job을 만들고(있으면 그대로) media/<job>/source.json에 카드 연결.
같은 job이 생성 중이면 바꾸는 요청(고르기·반려·이동·소재 연결)은 409.
"""
from __future__ import annotations

import mimetypes
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "download"))
import inbox as inbox_store  # noqa: E402  (download/inbox.py)
import feedback_loop as FL  # noqa: E402
import jobs  # noqa: E402
import wizard_flow as WF  # noqa: E402
from job_store import JobError, media_root  # noqa: E402
from wizard_run import NoGenerator  # noqa: E402

WIZARD_DIR = HERE / "static" / "wizard"

router = APIRouter(tags=["wizard"])


class StepIn(BaseModel):
    step: str


class ChoiceIn(BaseModel):
    id: str
    reason: Optional[str] = None  # 교체 이유(선택) → 연결된 피드백(#132)


class ReasonIn(BaseModel):
    reason: str


class GenerateIn(BaseModel):
    options: Dict[str, Any] = {}


class ToJobIn(BaseModel):
    channel: str
    date: str


def _ctx(request: Request):
    s = request.app.state
    return s.index, s.lock, s.bus, s.wizard_gen


def _event(bus, job_id: str, step: str, action: str, out: Dict[str, Any]) -> Dict[str, Any]:
    el = out.get("element")
    if el is not None:
        bus.publish("element", job_id, element=step, action=action, state=el["state"], round=el["round"])
    bus.publish("wizard", job_id, action=action, step=step)
    return out


@router.get("/studio/{job_id}", include_in_schema=False)
def wizard_page(job_id: str) -> FileResponse:
    return FileResponse(WIZARD_DIR / "index.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache"})


@router.get("/jobs/{job_id}/wizard/flow")
def wizard_flow(job_id: str, request: Request, step: Optional[str] = None) -> Dict[str, Any]:
    """전체 단계 + 한 단계 상세(step 없으면 현재 단계) + 생성 상태 {running, last}."""
    idx, _, _, gen = _ctx(request)
    ov = WF.overview(job_id, idx)
    out = WF.detail(job_id, step or ov["current"], idx)
    out["generation"] = gen.status(job_id)
    return out


@router.post("/jobs/{job_id}/wizard/go")
def wizard_go(job_id: str, body: StepIn, request: Request) -> Dict[str, Any]:
    idx, lock, bus, gen = _ctx(request)
    with lock:
        ov = WF.go(job_id, body.step, idx)
    bus.publish("wizard", job_id, action="step", step=ov["current"], position=ov["position"])
    return ov


def _change(request: Request, job_id: str, step: str, action: str, fn, reason: Optional[str] = None,
            link: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """reason이 있으면(반려 사유·교체 이유) 같은 잠금 안에서 연결된 피드백을 만든다 → 피드백 루프(#132)."""
    idx, lock, bus, gen = _ctx(request)
    gen.check_idle(job_id)
    with lock:
        out = fn(idx)
        fb = FL.link_feedback(job_id, FL.stage_for_step(step), reason or "", "wizard",
                              {"kind": "wizard", "step": step, **(link or {})}, idx) if reason else None
    if fb:
        out["feedback_id"] = fb["id"]
        bus.publish("feedback", job_id, action="linked", stage=fb["stage"], ids=[fb["id"]], status=fb["status"])
    return _event(bus, job_id, step, action, out)


@router.post("/jobs/{job_id}/wizard/{step}/accept")
def wizard_accept(job_id: str, step: str, request: Request) -> Dict[str, Any]:
    """에이전트 1순위를 그대로 고른다(이력 '수락'). 다음 단계로 넘어간다."""
    return _change(request, job_id, step, "accepted", lambda idx: WF.choose(job_id, step, None, idx))


@router.post("/jobs/{job_id}/wizard/{step}/choose")
def wizard_choose(job_id: str, step: str, body: ChoiceIn, request: Request) -> Dict[str, Any]:
    """다른 후보로 교체(1순위와 같으면 '수락'). 다시 고르기 뒤 이전과 다르면 뒤 단계에 재확인 표시."""
    return _change(request, job_id, step, "chosen", lambda idx: WF.choose(job_id, step, body.id, idx),
                   body.reason, {"action": "swap", "chosen": body.id})


@router.post("/jobs/{job_id}/wizard/{step}/reject")
def wizard_reject(job_id: str, step: str, body: ReasonIn, request: Request) -> Dict[str, Any]:
    """모든 후보 반려(사유 필수) → 재생성, 재생성 한도를 넘으면 스타일 바꾸기."""
    return _change(request, job_id, step, "rejected", lambda idx: WF.reject(job_id, step, body.reason, idx),
                   body.reason, {"action": "reject"})


@router.post("/jobs/{job_id}/wizard/{step}/reopen")
def wizard_reopen(job_id: str, step: str, request: Request) -> Dict[str, Any]:
    """선택 완료 요소를 다시 고르기(생성 중으로). 이전 선택을 기억해 바뀌면 뒤 단계를 재확인으로 표시."""
    return _change(request, job_id, step, "reopened", lambda idx: WF.reopen(job_id, step, idx))


@router.post("/jobs/{job_id}/wizard/{step}/recheck")
def wizard_recheck(job_id: str, step: str, request: Request) -> Dict[str, Any]:
    """'다시 확인' 표시를 지운다(지금 선택 그대로 두기)."""
    def fn(idx):
        WF.clear_stale(job_id, step, idx)
        return WF.overview(job_id, idx)
    return _change(request, job_id, step, "rechecked", fn)


@router.post("/jobs/{job_id}/wizard/{step}/generate", status_code=202)
def wizard_generate(job_id: str, step: str, request: Request, body: Optional[GenerateIn] = None) -> Any:
    """그 단계 생성기를 백그라운드로 실행. 진행은 SSE wizard(phase start·progress·done·error)."""
    idx, lock, bus, gen = _ctx(request)
    try:
        with lock:
            return gen.start(job_id, step, body.options if body else None)
    except NoGenerator as e:
        return JSONResponse({"detail": str(e)}, status_code=501)


@router.get("/jobs/{job_id}/wizard/file", response_class=FileResponse)
def wizard_file(job_id: str, path: str, request: Request) -> FileResponse:
    """job 폴더(media/<job>/) 안 파일만 돌려준다. 미리보기용."""
    idx = request.app.state.index
    jobs.get_job(job_id, idx)
    base = WF.job_dir(job_id, idx).resolve()
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file() or \
            any(part.startswith(".") for part in target.relative_to(base).parts):
        raise HTTPException(404, f"파일 없음: {path}")
    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if target.suffix == ".json":
        mime = "application/json"
    return FileResponse(target, media_type=mime, headers={"Cache-Control": "no-cache"})


@router.post("/inbox/{inbox_id}/to-job", tags=["inbox"])
def inbox_to_job(inbox_id: str, body: ToJobIn, request: Request) -> Dict[str, Any]:
    """인박스 카드 → job(channel, date). job이 없으면 만들고, source.json에 카드를 적는다.
    이미 다른 카드가 연결돼 있었으면 뒤 단계 중 진행된 것을 재확인으로 표시한다."""
    idx, lock, bus, gen = _ctx(request)
    card = next((i for i in inbox_store.load(media_root(idx) / "inbox.json")["items"] if i.get("id") == inbox_id), None)
    if card is None:
        raise HTTPException(404, f"인박스 카드 없음: {inbox_id}")
    job_id = jobs.job_id_for(body.channel, body.date)
    gen.check_idle(job_id)
    with lock:
        existed = job_id in jobs.load_index(idx)
        job = jobs.create_job(body.channel, body.date, index=idx)
        if job["status"] == jobs.DONE:
            raise JobError(f"{job_id}: 완료된 job은 바꿀 수 없음")
        prev = WF.read_source(job_id, idx)
        src = WF.write_source(job_id, card, idx)
        marked = WF.mark_stale(job_id, WF.SOURCE, idx) if prev and prev.get("inbox_id") != inbox_id else []
        WF.clear_stale(job_id, WF.SOURCE, idx)
    if not existed:
        bus.publish("job", job_id, action="created", status=job["status"])
    bus.publish("wizard", job_id, action="source", step=WF.SOURCE, inbox_id=inbox_id)
    return {"job_id": job_id, "created": not existed, "source": src, "stale_marked": marked,
            "wizard_url": f"/studio/{job_id}"}
