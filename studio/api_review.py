"""9:16 프리뷰·3지선다 검토 화면 HTTP 경로와 화면 (T-21, #137). 로직은 review.py, 바깥 실행기는 review_run.py.

- GET  /studio/{job_id}/review[?variant=<변주>]  검토 화면(정적 HTML·CSS·JS). /review/assets/*는 server.py가 붙인다.
- GET  /jobs/{job_id}/review?variant=            화면 상태: 최신 렌더 영상·타임라인 요약·대기 패치 변경 요약·되돌릴 지점·Revoke·B버전 목록
- GET  /jobs/{job_id}/review/video?which=latest|before&variant=   렌더 mp4(job 폴더 안 최신 렌더·직전 렌더 고정, 경로를 받지 않음)
- POST /jobs/{job_id}/review/approve             승인: 대기 패치가 있으면 그 패치, 없으면 최종 승인(+Revoke 기록)
- POST /jobs/{job_id}/review/revise {instruction, ops?}  수정: 일상어 지시 → op → 패치 제안(되묻기면 질문만, 아무것도 안 씀),
      대기 패치가 있으면 그 패치를 '수정'으로 닫고 새로 제안. 연결된 피드백(#132) 생성. A면 미리보기 렌더를 백그라운드로 시작.
- POST /jobs/{job_id}/review/reject {reason?, to_revision?}   거부: 대기 패치 Revoke 또는 고른 지점으로 Rollback(+사유 → 피드백)
- POST /jobs/{job_id}/review/revoke              승인 취소: 마지막 승인을 그대로 되돌림(승인 뒤 바뀌었으면 409)
- POST /jobs/{job_id}/review/render?variant=     미리보기 다시 렌더(202, 바쁘면 409, 실행기 없으면 501). 진행은 SSE wizard(A)·review(B)
- GET  /jobs/{job_id}/review/ab                  B버전 제안(질문 + 변주 3종 + 이미 만든 것)
- POST /jobs/{job_id}/review/ab {kind}           B버전 만들기(202). 끝나면 SSE timeline ab_created → B 검토 화면 링크
모두 ?variant=<변주>(B버전)를 받는다(A/B 만들기 제외). 바뀌면 SSE "timeline"(proposed·revised·approved·final_approved·revoked·rolled_back…).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review as R  # noqa: E402
import review_run as RR  # noqa: E402
import timeline as T  # noqa: E402
from job_store import JobError  # noqa: E402
from wizard_run import NoGenerator  # noqa: E402

REVIEW_DIR = HERE / "static" / "review"
router = APIRouter(tags=["review"])


class ReviseIn(BaseModel):
    instruction: str
    ops: Optional[List[Dict[str, Any]]] = None


class RejectIn(BaseModel):
    reason: Optional[str] = None
    to_revision: Optional[int] = None


class AbIn(BaseModel):
    kind: str


def _ctx(request: Request, variant: Optional[str]):
    T.check_variant(variant)
    s = request.app.state
    return s.index, s.bus, s.lock, s


def _hook(s, name: str):
    return (s.review_hooks or {}).get(name) or RR.DEFAULTS[name]


def _publish(bus, job_id: str, variant: Optional[str], action: str, tl: Dict[str, Any], **extra: Any) -> None:
    bus.publish("timeline", job_id, variant=variant, action=action, revision=tl["revision"], **extra)


def _feedback_event(bus, job_id: str, fb: Optional[Dict[str, Any]]) -> None:
    if fb:
        bus.publish("feedback", job_id, action="linked", stage=fb["stage"], ids=[fb["id"]], status=fb["status"])


@router.get("/studio/{job_id}/review", include_in_schema=False)
def review_page(job_id: str) -> FileResponse:
    return FileResponse(REVIEW_DIR / "index.html", media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/jobs/{job_id}/review")
def review_state(job_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    idx, _, _, s = _ctx(request, variant)
    out = R.state(job_id, idx, variant)
    out["generation"] = s.wizard_gen.status(job_id)
    out["tasks"] = s.review_tasks.status(job_id)
    return out


@router.get("/jobs/{job_id}/review/video", response_class=FileResponse)
def review_video(job_id: str, request: Request, which: str = "latest", variant: Optional[str] = None) -> FileResponse:
    idx, _, _, _ = _ctx(request, variant)
    if which not in ("latest", "before"):
        raise JobError(f"which는 latest|before: {which!r}")
    f = R.video_file(job_id, which, idx, variant)
    if f is None or not f.is_file():
        raise HTTPException(404, f"영상 없음: {which}")
    return FileResponse(f, media_type="video/mp4", headers={"Cache-Control": "no-cache"})


@router.post("/jobs/{job_id}/review/approve")
def review_approve(job_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    idx, bus, lock, _ = _ctx(request, variant)
    with lock:
        out = R.approve(job_id, idx, variant)
        state = R.state(job_id, idx, variant)
    _publish(bus, job_id, variant, "approved" if out["action"] == "patch" else "final_approved", out["timeline"],
             patch_id=out["patch_id"])
    return {"action": out["action"], "patch_id": out["patch_id"], "offer_ab": variant is None, "state": state}


@router.post("/jobs/{job_id}/review/revoke")
def review_revoke(job_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    idx, bus, lock, _ = _ctx(request, variant)
    with lock:
        out = R.revoke(job_id, idx, variant)
        state = R.state(job_id, idx, variant)
    _publish(bus, job_id, variant, "revoked", out["timeline"], undone=out["action"])
    return {"action": out["action"], "label": out["label"], "state": state}


@router.post("/jobs/{job_id}/review/reject")
def review_reject(job_id: str, body: RejectIn, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    idx, bus, lock, _ = _ctx(request, variant)
    with lock:
        out = R.reject(job_id, body.to_revision, idx, variant)
        fb = R.link(job_id, body.reason or "", out["patch_id"], variant, "reject", idx)
        state = R.state(job_id, idx, variant)
    _publish(bus, job_id, variant, "rejected" if out["action"] == "revoke" else "rolled_back", out["timeline"],
             patch_id=out["patch_id"])
    _feedback_event(bus, job_id, fb)
    return {"action": out["action"], "patch_id": out["patch_id"], "feedback_id": fb["id"] if fb else None, "state": state}


def _start_render(s, job_id: str, variant: Optional[str]) -> Dict[str, Any]:
    """미리보기 렌더 시작. A는 위자드 실행기('렌더'), B는 hooks.render_variant. 시작 못 하면 JobError·NoRunner."""
    if variant is None:
        try:
            return s.wizard_gen.start(job_id, "렌더")
        except NoGenerator as e:
            raise RR.NoRunner(str(e)) from e
    fn = (s.review_hooks or {}).get("render_variant")
    if fn is None:
        raise RR.NoRunner("B버전 미리보기 렌더 실행기가 아직 없음 — render/가 변주 타임라인 렌더를 지원해야 함")
    idx = s.index
    return s.review_tasks.start(job_id, f"render:{variant}", "render", lambda progress: R.with_preview_record(
        job_id, idx, variant, lambda: fn(job_id, variant, idx, progress)))


@router.post("/jobs/{job_id}/review/revise")
def review_revise(job_id: str, body: ReviseIn, request: Request, variant: Optional[str] = None) -> Any:
    """수정 지시 → 패치 제안. 되묻기면 {"status": "needs_clarification", "questions": [...]}만 돌려주고 아무것도 쓰지 않는다."""
    idx, bus, lock, s = _ctx(request, variant)
    instr = (body.instruction or "").strip()
    if not instr:
        raise JobError("수정 지시가 필요함")
    ops = body.ops
    if ops is None:
        tl = T.get_timeline(job_id, idx, variant)
        try:
            got = _hook(s, "instruct")(instr, tl)
        except JobError:
            raise
        except Exception as e:  # noqa: BLE001 — Claude 호출 실패
            raise HTTPException(502, f"지시를 편집 용어로 바꾸지 못함: {type(e).__name__}: {e}"[:400])
        if got.get("status") == RR.NEEDS:
            return {"status": RR.NEEDS, "instruction": instr, "questions": got["questions"]}
        ops = got["ops"]
    with lock:
        pend = R.pending(T.get_timeline(job_id, idx, variant))
        out = _hook(s, "patcher")(job_id, instr, ops, idx, variant, pend["id"] if pend else None)
        if out.get("status") == RR.NEEDS:
            return {"status": RR.NEEDS, "instruction": instr, "questions": out["questions"]}
        fb = R.link(job_id, instr, (pend or out)["id"], variant, "revise", idx)
        tl = T.get_timeline(job_id, idx, variant)
    _publish(bus, job_id, variant, "revised" if pend else "proposed", tl, patch_id=out["id"])
    _feedback_event(bus, job_id, fb)
    render: Dict[str, Any]
    try:
        render = {"started": True, **_start_render(s, job_id, variant)}
    except (JobError, RR.NoRunner) as e:
        render = {"started": False, "reason": str(e)}
    with lock:
        state = R.state(job_id, idx, variant)
    return {"status": "proposed", "patch": out, "revised_patch_id": pend["id"] if pend else None,
            "feedback_id": fb["id"] if fb else None, "render": render, "state": state}


@router.post("/jobs/{job_id}/review/render", status_code=202)
def review_render(job_id: str, request: Request, variant: Optional[str] = None) -> Any:
    idx, _, _, s = _ctx(request, variant)
    T.get_timeline(job_id, idx, variant)
    try:
        return _start_render(s, job_id, variant)
    except RR.NoRunner as e:
        return JSONResponse({"detail": str(e)}, status_code=501)


# ---------- A/B 배너 ----------

def _ab_options(s, job_id: str, idx) -> Dict[str, Any]:
    note = None
    try:
        got = _hook(s, "ab_propose")(job_id, idx)
        by = {v["type"]: v for v in got["variants"]}
        question = got.get("question")
    except Exception as e:  # noqa: BLE001 — 제안을 못 읽어도 종류 설명은 보여 준다(만들 때 다시 검사)
        by, question, note = {}, None, f"{type(e).__name__}: {e}"[:300]
    done = {v["variant"]: v for v in R.ab_list(job_id, idx)}
    out = []
    for kind in R.KINDS:
        label, text = R.KIND_INFO[kind]
        v = by.get(kind, {})
        out.append({"type": kind, "label": label, "help": text, "available": v.get("available"),
                    "description": v.get("description") or text, "exists": kind in done or bool(v.get("exists")),
                    "review_url": done[kind]["review_url"] if kind in done else None})
    return {"job_id": job_id, "question": question or "이 영상의 B버전을 만들어 볼까요?", "variants": out, "note": note}


@router.get("/jobs/{job_id}/review/ab")
def review_ab(job_id: str, request: Request) -> Dict[str, Any]:
    idx, _, _, s = _ctx(request, None)
    T.get_timeline(job_id, idx)
    out = _ab_options(s, job_id, idx)
    out["tasks"] = s.review_tasks.status(job_id)
    return out


@router.post("/jobs/{job_id}/review/ab", status_code=202)
def review_ab_create(job_id: str, body: AbIn, request: Request) -> Dict[str, Any]:
    """B버전 만들기(백그라운드). 변주 종류마다 1개만, 대기 패치가 있으면 409."""
    idx, bus, lock, s = _ctx(request, None)
    if body.kind not in R.KINDS:
        raise JobError(f"알 수 없는 변주: {body.kind} (가능: {', '.join(R.KINDS)})")
    with lock:
        tl = T.get_timeline(job_id, idx)
        pend = R.pending(tl)
        if pend:
            raise JobError(f"대기 중인 패치 {pend['id']}를 먼저 승인/수정/거부해야 B버전 제안 가능")
        if any(v["variant"] == body.kind for v in R.ab_list(job_id, idx)):
            raise JobError(f"{body.kind} B버전이 이미 있음 — 변주 종류마다 1개만")
    create = _hook(s, "ab_create")
    kind = body.kind
    return s.review_tasks.start(
        job_id, f"ab:{kind}", "ab", lambda progress: create(job_id, kind, idx, progress),
        after=lambda: bus.publish("timeline", job_id, variant=kind, action="ab_created", revision=0))
