"""피드백 루프와 피드백 센터 HTTP 경로 (#132). 저장은 feedback.py, 루프는 feedback_loop.py, 반영은 feedback_apply.py,
센터는 feedback_center.py, 화면은 static/feedback/(센터 페이지 + 대시보드가 같이 쓰는 thread.js).

job 피드백 한 건 (/jobs/{job}/notes/feedback/{fb}…):
  GET  …                     기록(thread 포함)
  POST …/respond             Claude 응답 1회(버튼으로만). 실패·형식 오류 → 502, 저장 없음. 같은 피드백 진행 중 → 409
  POST …/rebut {text}        재반박(응답함 → 열림)      POST …/agree {action?, note}  동의 → 합의
  POST …/apply               반영 실행(합의 → 반영 중/반영됨(확인 대기)), 실패 409(기록은 남김)
  POST …/confirm {note}      확인 → 닫힘    POST …/reopen {note}  다시 열기    POST …/hold {note}  보류
  잘못된 전이 → 409.
센터: GET /feedback(?status&stage&job&source&author&needs_me) · GET /feedback/stats ·
      GET·POST /feedback/groups (묶음 → 규칙 후보 'neon 전달', use_claude면 Claude 1회) · GET /feedback/center(화면)
Claude 호출자: app.state.feedback_caller(None이면 scripts/llm.py 기본 창구). 테스트·데모는 가짜만.
바뀌면 SSE "feedback" 이벤트: {job_id, action, stage, ids, status}.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback as FB  # noqa: E402
import feedback_apply as FA  # noqa: E402
import feedback_center as FC  # noqa: E402
import feedback_loop as FL  # noqa: E402

FEEDBACK_DIR = Path(__file__).resolve().parent / "static" / "feedback"

router = APIRouter(tags=["feedback"])


class TextIn(BaseModel):
    text: str


class NoteIn(BaseModel):
    note: Optional[str] = ""


class AgreeIn(BaseModel):
    action: Optional[Dict[str, Any]] = None
    note: Optional[str] = ""


class GroupIn(BaseModel):
    items: List[Dict[str, str]]
    text: Optional[str] = ""
    title: Optional[str] = ""
    target: Optional[str] = ""
    use_claude: bool = False


def _idx(request: Request) -> Optional[Path]:
    return request.app.state.index


def emit(bus, job_id: Optional[str], action: str, rec: Optional[Dict[str, Any]] = None, **extra: Any) -> None:
    if rec is None:
        bus.publish("feedback", job_id, action=action, **extra)
    else:
        bus.publish("feedback", job_id, action=action, stage=rec.get("stage"), ids=[rec["id"]], status=rec["status"],
                    **extra)


def _step(request: Request, job_id: str, action: str, fn) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = fn(_idx(request))
    emit(request.app.state.bus, job_id, action, rec)
    return rec


@router.get("/jobs/{job_id}/notes/feedback/{fb_id}")
def get_one(job_id: str, fb_id: str, request: Request) -> Dict[str, Any]:
    return FB.get_feedback(job_id, fb_id, _idx(request))


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/respond")
def respond(job_id: str, fb_id: str, request: Request) -> Dict[str, Any]:
    """Claude 응답 1회: 수용·비판·보류 + 근거 ref·반론·확인 방법·반영 방법 제안. 호출은 잠금 밖, 저장만 잠금 안."""
    try:
        rec = FL.respond(job_id, fb_id, request.app.state.feedback_caller, _idx(request))
    except FL.FeedbackError as e:
        raise HTTPException(502, str(e)) from e
    emit(request.app.state.bus, job_id, "respond", rec, stance=FL.last_response(rec)["stance"])
    return rec


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/rebut")
def rebut(job_id: str, fb_id: str, body: TextIn, request: Request) -> Dict[str, Any]:
    return _step(request, job_id, "rebut", lambda idx: FL.rebut(job_id, fb_id, body.text, idx))


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/agree")
def agree(job_id: str, fb_id: str, request: Request, body: Optional[AgreeIn] = None) -> Dict[str, Any]:
    """동의 → 합의. action {type: regenerate|patch|wizard_swap|checklist|rule_candidate|none, target, detail, ops?}
    을 안 주면 Claude가 마지막으로 제안한 방법."""
    body = body or AgreeIn()
    return _step(request, job_id, "agree", lambda idx: FL.agree(job_id, fb_id, body.action, body.note or "", idx))


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/apply")
def apply(job_id: str, fb_id: str, request: Request) -> Dict[str, Any]:
    """합의한 방법을 있는 함수로 실행(재생성은 백그라운드: 끝나면 SSE feedback 'applied')."""
    s = request.app.state
    done = lambda rec: emit(s.bus, job_id, "applied", rec)  # noqa: E731
    try:
        return _step(request, job_id, "apply", lambda idx: FA.apply(job_id, fb_id, idx, s.wizard_gen,
                                                                    s.feedback_patcher, s.lock, done))
    except FA.ApplyFailed:
        emit(s.bus, job_id, "apply_failed", None, ids=[fb_id])
        raise


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/confirm")
def confirm(job_id: str, fb_id: str, request: Request, body: Optional[NoteIn] = None) -> Dict[str, Any]:
    return _step(request, job_id, "confirm", lambda idx: FL.confirm(job_id, fb_id, (body.note if body else "") or "", idx))


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/reopen")
def reopen(job_id: str, fb_id: str, request: Request, body: Optional[NoteIn] = None) -> Dict[str, Any]:
    return _step(request, job_id, "reopen", lambda idx: FL.reopen(job_id, fb_id, (body.note if body else "") or "", idx))


@router.post("/jobs/{job_id}/notes/feedback/{fb_id}/hold")
def hold(job_id: str, fb_id: str, request: Request, body: Optional[NoteIn] = None) -> Dict[str, Any]:
    return _step(request, job_id, "hold", lambda idx: FL.hold(job_id, fb_id, (body.note if body else "") or "", idx))


# ---------- 센터 ----------

@router.get("/feedback")
def center_list(request: Request, status: Optional[str] = None, stage: Optional[str] = None, job: Optional[str] = None,
                source: Optional[str] = None, author: Optional[str] = None, needs_me: bool = False) -> Dict[str, Any]:
    """모든 job·단계의 피드백. needs_me=true: 다음 수가 사용자 몫(응답함·반영됨(확인 대기))."""
    items = FC.all_feedback(status, stage, job, source, author, needs_me, _idx(request))
    mine = FC.all_feedback(author="user", needs_me=True, index=_idx(request))
    return {"count": len(items), "needs_me": len(mine), "statuses": FB.STATUSES, "sources": FB.SOURCES, "items": items}


@router.get("/feedback/stats")
def center_stats(request: Request) -> Dict[str, Any]:
    return FC.stats(_idx(request))


@router.get("/feedback/groups")
def groups(request: Request) -> Dict[str, Any]:
    return {"items": FC.list_rules(_idx(request))}


@router.post("/feedback/groups")
def make_group(body: GroupIn, request: Request) -> Dict[str, Any]:
    """비슷한 피드백 묶음 → 규칙 후보(neon 전달). use_claude=false면 text(규칙 글)를 직접."""
    s = request.app.state
    try:
        rec = FC.group(body.items, body.text or "", body.title or "", body.target or "", body.use_claude,
                       s.feedback_caller, _idx(request))
    except FL.FeedbackError as e:
        raise HTTPException(502, str(e)) from e
    emit(s.bus, None, "group", None, ids=[rec["id"]])
    return rec


@router.get("/feedback/center", include_in_schema=False)
def center_page() -> FileResponse:
    return FileResponse(FEEDBACK_DIR / "index.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache"})
