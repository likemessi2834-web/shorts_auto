"""타임라인 3지선다·Rollback·최종 승인 HTTP 경로 (T-18, #93). 로직은 timeline.py.

모든 경로는 ?variant=<이름>을 받는다: 없으면 A(원본), 있으면 B버전(media/<job>/ab/<variant>/timeline/).
variant 이름은 timeline.check_variant로 검사한다(틀리면 422).
server.create_app()이 app.state에 index·bus(이벤트)·lock을 넣고 이 router를 붙인다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Request
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timeline as T  # noqa: E402

router = APIRouter(prefix="/jobs/{job_id}/timeline", tags=["timeline"])


class PatchIn(BaseModel):
    instruction: str
    timeline: Dict[str, Any]
    ops: Optional[List[str]] = None


class ReviseIn(BaseModel):
    instruction: str


class RollbackIn(BaseModel):
    to_revision: int


def _ctx(request: Request, variant: Optional[str]):
    T.check_variant(variant)
    s = request.app.state
    return s.index, s.bus, s.lock


def _publish(bus, job_id: str, variant: Optional[str], action: str, tl: Dict[str, Any], **extra: Any) -> None:
    bus.publish("timeline", job_id, variant=variant, action=action, revision=tl["revision"], **extra)


@router.get("")
def get_timeline(job_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    idx, _, _ = _ctx(request, variant)
    return T.get_timeline(job_id, idx, variant)


@router.post("")
def init_timeline(job_id: str, request: Request, timeline: Dict[str, Any] = Body(...),
                  variant: Optional[str] = None) -> Dict[str, Any]:
    """첫 타임라인 등록(revision 0, patches []). 같은 내용이면 그대로, 다르면 409."""
    idx, bus, lock = _ctx(request, variant)
    with lock:
        tl = T.init_timeline(job_id, timeline, idx, variant)
    _publish(bus, job_id, variant, "init", tl)
    return tl


@router.get("/snapshots/{revision}")
def get_snapshot(job_id: str, revision: int, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    idx, _, _ = _ctx(request, variant)
    return T.get_snapshot(job_id, revision, idx, variant)


@router.get("/rollback-points")
def rollback_points(job_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    """현재 리비전과 되돌릴 수 있는 지점(lineage[1:], 가까운 순). 지점마다 그 판을 만든 패치 지시를 붙인다."""
    idx, _, _ = _ctx(request, variant)
    tl = T.get_timeline(job_id, idx, variant)
    made_by = {p["result_revision"]: p for p in tl["patches"]}
    points = []
    for rev in T.lineage(tl)[1:]:
        p = made_by.get(rev)
        points.append({"revision": rev, "patch_id": p["id"] if p else None,
                       "instruction": p["instruction"] if p else None})
    return {"revision": tl["revision"], "points": points}


@router.post("/patches")
def propose_patch(job_id: str, body: PatchIn, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    """패치 엔진 결과를 '대기' 패치로 올린다. 대기 패치가 이미 있으면 409."""
    idx, bus, lock = _ctx(request, variant)
    with lock:
        rec = T.propose_patch(job_id, body.instruction, body.timeline, body.ops, idx, variant)
        tl = T.get_timeline(job_id, idx, variant)
    _publish(bus, job_id, variant, "proposed", tl, patch_id=rec["id"])
    return rec


def _decision(job_id: str, request: Request, variant: Optional[str], action: str, fn, *args) -> Dict[str, Any]:
    idx, bus, lock = _ctx(request, variant)
    with lock:
        p = fn(job_id, *args, idx, variant)
        tl = T.get_timeline(job_id, idx, variant)
    _publish(bus, job_id, variant, action, tl, patch_id=p["id"])
    return {"patch": p, "timeline": tl}


@router.post("/patches/{patch_id}/approve")
def approve(job_id: str, patch_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    """승인: 패치 결과 리비전 유지."""
    return _decision(job_id, request, variant, "approved", T.approve, patch_id)


@router.post("/patches/{patch_id}/revise")
def revise(job_id: str, patch_id: str, body: ReviseIn, request: Request,
           variant: Optional[str] = None) -> Dict[str, Any]:
    """수정: 재지시를 기록하고 base 리비전으로 되돌린다. 재지시 결과는 /patches로 다시 올린다.
    재지시는 연결된 피드백(source=timeline, 단계 approval)으로도 남는다 → 피드백 루프(#132), 응답에 feedback_id."""
    import feedback_loop as FL
    out = _decision(job_id, request, variant, "revised", T.revise, patch_id, body.instruction)
    idx, bus, lock = _ctx(request, variant)
    with lock:
        fb = FL.link_feedback(job_id, "approval", body.instruction, "timeline",
                              {"kind": "timeline", "patch_id": patch_id, "variant": variant}, idx)
    if fb:
        out["feedback_id"] = fb["id"]
        bus.publish("feedback", job_id, action="linked", stage=fb["stage"], ids=[fb["id"]], status=fb["status"])
    return out


@router.post("/patches/{patch_id}/reject")
def reject(job_id: str, patch_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    """거부(Revoke): base 리비전으로 되돌린다."""
    return _decision(job_id, request, variant, "rejected", T.reject, patch_id)


@router.post("/rollback")
def rollback(job_id: str, body: RollbackIn, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    """스냅샷 복원: 현재 리비전의 이전 지점(rollback-points)으로 되돌린 타임라인을 돌려준다."""
    idx, bus, lock = _ctx(request, variant)
    with lock:
        tl = T.rollback(job_id, body.to_revision, idx, variant)
    _publish(bus, job_id, variant, "rolled_back", tl)
    return tl


@router.post("/final-approve")
def final_approve(job_id: str, request: Request, variant: Optional[str] = None) -> Dict[str, Any]:
    """최종 승인: approved_revision·approved_at 기록. 대기 패치가 있으면 409. (승인 뒤 B버전 제안은 T-21)"""
    idx, bus, lock = _ctx(request, variant)
    with lock:
        tl = T.final_approve(job_id, idx, variant)
    _publish(bus, job_id, variant, "final_approved", tl, approved_revision=tl["approved_revision"])
    return tl
