"""감독 에이전트 HTTP 경로 (#129). 검수는 supervisor.py, 체크리스트는 supervisor_checklist.py, RSI는 supervisor_rsi.py.

- POST /jobs/{job}/supervisor/{stage}/review    감독 검토 1회(Claude 1회, 버튼으로만). 실패·형식 오류 → 502, 저장 없음.
- GET  /jobs/{job}/supervisor(?stage=)          판정 전문(이유·문제·체크 결과·근거 없음·확신도)
- POST /jobs/{job}/notes/feedback/{fb}/reactions {kind: agree|disagree, note} — 감독 판정에만(그 밖 409).
  반대 + 메모면 연결된 사용자 피드백(source=supervisor)을 만든다 → 피드백 루프(#132), 응답에 feedback_id.
- GET  /supervisor/checklist                    체크리스트(version·changelog). 바꾸는 길은 제안 승인뿐.
- GET  /supervisor/rsi                          단계별 동의율·놓친 문제·과잉 지적 + 사례
- POST /supervisor/rsi/propose                  개선안 요청(Claude 1회) → 대기 / neon 전달 항목
- GET  /supervisor/proposals(?status=)          제안 목록 + 실행 기록
- POST /supervisor/proposals/{id}/approve|reject {note}
Claude 호출자: app.state.supervisor_caller(None이면 scripts/llm.py 기본 창구). 테스트는 가짜만.
Claude 호출은 서버 잠금 밖에서 하고(수십 초), 저장만 잠금 안에서 한다. 바뀌면 SSE "supervisor" 이벤트.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback  # noqa: E402
import feedback_loop as FL  # noqa: E402
import notes  # noqa: E402
import supervisor as SV  # noqa: E402
import supervisor_checklist as CL  # noqa: E402
import supervisor_rsi as RSI  # noqa: E402
from job_store import JobError  # noqa: E402

router = APIRouter(tags=["supervisor"])


class ReactionIn(BaseModel):
    kind: str
    note: Optional[str] = ""


class DecisionIn(BaseModel):
    note: Optional[str] = ""


def _idx(request: Request) -> Optional[Path]:
    return request.app.state.index


def _emit(request: Request, job_id: Optional[str], action: str, **fields: Any) -> None:
    request.app.state.bus.publish("supervisor", job_id, action=action, **fields)


@router.post("/jobs/{job_id}/supervisor/{stage}/review")
def run_review(job_id: str, stage: str, request: Request) -> Dict[str, Any]:
    """이 단계를 감독이 검수한다(Claude 1회). 같은 job+단계가 이미 검토 중이면 409."""
    try:
        out = SV.review(job_id, stage, request.app.state.supervisor_caller, _idx(request))
    except SV.SupervisorError as e:
        raise HTTPException(502, str(e)) from e
    _emit(request, job_id, "review", stage=stage, verdict=out["review"]["verdict"], ids=[out["feedback"]["id"]])
    return out


@router.get("/jobs/{job_id}/supervisor")
def reviews(job_id: str, request: Request, stage: Optional[str] = None) -> Dict[str, Any]:
    return {"job_id": job_id, "stage": stage, "reviews": SV.list_reviews(job_id, stage, _idx(request))}


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/reactions")
def react(job_id: str, fb_id: str, body: ReactionIn, request: Request) -> Dict[str, Any]:
    """감독 판정에 동의/반대(메모 선택). 사용자 메모에는 불가(409). 감독 RSI 원자료."""
    idx = _idx(request)
    with request.app.state.lock:
        rec = notes._find(feedback.list_feedback(job_id, index=idx), fb_id, "피드백")
        if rec.get("author") != "supervisor":
            raise JobError("감독 판정이 아니면 동의/반대 불가")
        rec = feedback.add_reaction(job_id, fb_id, body.kind, body.note or "", index=idx)
        linked = FL.link_feedback(job_id, rec["stage"], body.note or "", "supervisor",
                                  {"kind": "supervisor", "fb_id": fb_id, "verdict": rec.get("verdict")},
                                  idx) if body.kind == "disagree" else None
    if linked:  # 반대 메모 → 연결된 사용자 피드백(source=supervisor) → 피드백 루프(#132)
        request.app.state.bus.publish("feedback", job_id, action="linked", stage=linked["stage"], ids=[linked["id"]],
                                      status=linked["status"])
        rec = {**rec, "feedback_id": linked["id"]}
    _emit(request, job_id, "reaction", stage=rec["stage"], ids=[fb_id], kind=body.kind)
    return rec


@router.get("/supervisor/checklist")
def checklist(request: Request) -> Dict[str, Any]:
    data = CL.load_checklist(_idx(request))
    return {**data, "max_items": CL.MAX_ITEMS, "stored": CL.checklist_path(_idx(request)).is_file()}


@router.get("/supervisor/rsi")
def rsi(request: Request) -> Dict[str, Any]:
    return RSI.metrics(_idx(request))


@router.post("/supervisor/rsi/propose")
def propose(request: Request) -> Dict[str, Any]:
    """지표·사례로 체크리스트 개선안을 받는다(Claude 1회). 판정 기록이 없으면 409."""
    try:
        out = RSI.propose(request.app.state.supervisor_caller, _idx(request))
    except SV.SupervisorError as e:
        raise HTTPException(502, str(e)) from e
    _emit(request, None, "propose", ids=[p["id"] for p in out["created"]])
    return out


@router.get("/supervisor/proposals")
def proposals(request: Request, status: Optional[str] = None) -> Dict[str, Any]:
    data = RSI._load(_idx(request))
    items = [p for p in data["items"] if status is None or p["status"] == status]
    return {"items": items, "runs": data["runs"][-10:]}


@router.post("/supervisor/proposals/{pid}/approve")
def approve(pid: str, request: Request, body: Optional[DecisionIn] = None) -> Dict[str, Any]:
    """대기 제안을 체크리스트에 적용(version +1·changelog). neon 전달·이미 결정 → 409, 없음 → 404."""
    with request.app.state.lock:
        rec = RSI.approve(pid, (body.note if body else "") or "", _idx(request))
    _emit(request, None, "approve", ids=[pid], version=rec["applied_version"])
    return {"proposal": rec, "checklist": CL.load_checklist(_idx(request))}


@router.post("/supervisor/proposals/{pid}/reject")
def reject(pid: str, request: Request, body: Optional[DecisionIn] = None) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = RSI.reject(pid, (body.note if body else "") or "", _idx(request))
    _emit(request, None, "reject", ids=[pid])
    return {"proposal": rec}
