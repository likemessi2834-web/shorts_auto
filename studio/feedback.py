"""노드(단계)별 피드백 저장소 (#128). #129 감독 판정, #132 피드백 루프(수용/비판 → 반영)가 같은 저장소를 쓴다.

저장 위치: media/<job>/notes/feedback.json  {"version": 1, "items": [피드백...]}
피드백 한 건(모양은 #128 그대로, #132는 필드만 더함):
  id(fb-…), stage(flow 노드 id), text, status, author(user|supervisor),
  verdict(None | 통과|주의|반려 — author=supervisor일 때만), applied_to(반영한 곳: 자유 글·링크),
  refs[](관련 첨부 id 등), created_at, updated_at,
  history[{at, by, status, applied_to}](상태 바뀔 때마다), reactions[{id, at, by, kind(agree|disagree), note}],
  (#132) source(node|wizard|timeline|supervisor|center), link(None | 들어온 곳 {kind, …}),
         thread[{id, by(user|claude), kind, text, stance?, evidence_refs[], at, …}], action(합의한 반영 방법 | None).
상태(#132): 열림 → 응답함 → 합의 → 반영 중 → 반영됨(확인 대기) → 닫힘, 그리고 보류.
  예전 상태 '반영함'은 '닫힘'으로 읽는다(LEGACY). 읽을 때만 바꾸고(normalize) 파일은 바뀔 때만 다시 쓴다.
- 사용자 메모: author=user, verdict=None. 감독 판정(#129): author=supervisor, verdict=…, text=이유.
- 상태 전이 규칙과 Claude 응답·반영은 feedback_loop.py·feedback_apply.py. 여기는 저장과 정규화만.
쓰기는 notes._LOCK 안에서 읽고-고치고-원자적 쓰기. 읽기는 파일을 만들지 않는다.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
import notes  # noqa: E402
from job_store import JobError, now, write_json_atomic  # noqa: E402

OPEN, ANSWERED, AGREED, APPLYING, WAIT_CONFIRM, CLOSED, HOLD = (
    "열림", "응답함", "합의", "반영 중", "반영됨(확인 대기)", "닫힘", "보류")
APPLIED = CLOSED  # 예전 이름(#128 '반영함'): 끝난 피드백
LEGACY = {"반영함": CLOSED}
STATUSES = [OPEN, ANSWERED, AGREED, APPLYING, WAIT_CONFIRM, CLOSED, HOLD]
ACTIVE = [OPEN, ANSWERED, AGREED, APPLYING, WAIT_CONFIRM]  # 아직 끝나지 않은(배지에 세는) 상태
MANUAL = [OPEN, HOLD, CLOSED]  # PUT …/feedback/{id}로 직접 바꿀 수 있는 상태(+ 예전 '반영함')
AUTHORS = ["user", "supervisor"]
VERDICTS = ["통과", "주의", "반려"]
REACTIONS = ["agree", "disagree"]
SOURCES = ["node", "wizard", "timeline", "supervisor", "center"]
MAX_TEXT, MAX_APPLIED = 4000, 500


def norm_status(status: Any) -> Any:
    return LEGACY.get(status, status)


def is_active(status: Any) -> bool:
    return norm_status(status) in ACTIVE


def normalize(rec: Dict[str, Any]) -> Dict[str, Any]:
    """예전 기록(#128·#129)을 지금 모양으로(제자리에서). 상태·이력 상태를 바꾸고 빠진 #132 필드를 채운다."""
    rec["status"] = norm_status(rec.get("status", OPEN))
    for h in rec.get("history") or []:
        h["status"] = norm_status(h.get("status"))
    rec.setdefault("history", [])
    rec.setdefault("reactions", [])
    rec.setdefault("source", "supervisor" if rec.get("author") == "supervisor" else "node")
    rec.setdefault("link", None)
    rec.setdefault("action", None)
    if "thread" not in rec:
        rec["thread"] = [] if rec.get("author") == "supervisor" else [
            {"id": f"{rec.get('id')}-0", "by": "user", "kind": "feedback", "text": rec.get("text", ""),
             "evidence_refs": [], "at": rec.get("created_at")}]
    return rec


def feedback_path(job_id: str, index: Optional[Path] = None) -> Path:
    return notes.notes_dir(job_id, index) / "feedback.json"


def _text(text: Any, what: str = "피드백 내용", limit: int = MAX_TEXT, empty_ok: bool = False) -> str:
    if not isinstance(text, str):
        raise JobError(f"{what}은 문자열")
    text = text.strip()
    if not text and not empty_ok:
        raise JobError(f"{what}이 비어 있음")
    if len(text) > limit:
        raise JobError(f"{what}은 {limit}자까지")
    return text


def load_items(job_id: str, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """정규화한 사본 목록(파일은 그대로)."""
    return [normalize(copy.deepcopy(f)) for f in notes._load(feedback_path(job_id, index))["items"]]


def list_feedback(job_id: str, stage: Optional[str] = None, status: Optional[str] = None,
                  author: Optional[str] = None, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    jobs.get_job(job_id, index)
    if stage is not None:
        notes.check_stage(stage)
    status = norm_status(status)
    return [f for f in load_items(job_id, index) if (stage is None or f.get("stage") == stage)
            and (status is None or f.get("status") == status) and (author is None or f.get("author") == author)]


def get_feedback(job_id: str, fb_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    jobs.get_job(job_id, index)
    return notes._find(load_items(job_id, index), fb_id, "피드백")


def add_feedback(job_id: str, stage: str, text: str, author: str = "user", verdict: Optional[str] = None,
                 applied_to: Optional[str] = None, refs: Optional[List[str]] = None, source: Optional[str] = None,
                 link: Optional[Dict[str, Any]] = None, index: Optional[Path] = None) -> Dict[str, Any]:
    jobs.get_job(job_id, index)
    notes.check_stage(stage)
    if author not in AUTHORS:
        raise JobError(f"author는 {', '.join(AUTHORS)} 중 하나")
    if verdict is not None and (author != "supervisor" or verdict not in VERDICTS):
        raise JobError(f"verdict는 감독(supervisor)만, {', '.join(VERDICTS)} 중 하나")
    if refs is not None and (not isinstance(refs, list) or not all(isinstance(r, str) for r in refs)):
        raise JobError("refs는 문자열 목록")
    source = source or ("supervisor" if author == "supervisor" else "node")
    if source not in SOURCES:
        raise JobError(f"source는 {', '.join(SOURCES)} 중 하나")
    at = now()
    rec = normalize({"id": notes.new_id("fb"), "stage": stage, "text": _text(text), "status": OPEN, "author": author,
                     "verdict": verdict, "applied_to": _text(applied_to or "", "반영한 곳", MAX_APPLIED, True),
                     "refs": list(refs or []), "created_at": at, "updated_at": at,
                     "history": [{"at": at, "by": author, "status": OPEN, "applied_to": ""}], "reactions": [],
                     "source": source, "link": link})
    with notes._LOCK:
        path = feedback_path(job_id, index)
        data = notes._load(path)
        data["items"].append(rec)
        write_json_atomic(path, data)
    return copy.deepcopy(rec)


def mutate(job_id: str, fb_id: str, fn: Callable[[Dict[str, Any]], Any], by: str = "user",
           index: Optional[Path] = None) -> Dict[str, Any]:
    """잠금 안에서 기록 하나를 정규화하고 fn(rec)로 고친 뒤 쓴다. 상태나 반영한 곳이 바뀌면 history에 한 줄.
    fn이 예외를 내면 아무것도 쓰지 않는다."""
    jobs.get_job(job_id, index)
    with notes._LOCK:
        path = feedback_path(job_id, index)
        data = notes._load(path)
        rec = normalize(notes._find(data["items"], fb_id, "피드백"))
        before = (rec["status"], rec.get("applied_to"))
        fn(rec)
        rec["updated_at"] = now()
        if (rec["status"], rec.get("applied_to")) != before:
            rec["history"].append({"at": rec["updated_at"], "by": by, "status": rec["status"],
                                   "applied_to": rec.get("applied_to", "")})
        write_json_atomic(path, data)
        return copy.deepcopy(rec)


def update_feedback(job_id: str, fb_id: str, status: Optional[str] = None, text: Optional[str] = None,
                    applied_to: Optional[str] = None, by: str = "user", index: Optional[Path] = None) -> Dict[str, Any]:
    """직접 고치기: 상태(열림|보류|닫힘, 예전 '반영함'=닫힘)·내용·반영한 곳. 루프 단계 상태는 feedback_loop로만."""
    status = norm_status(status)
    if status is not None and status not in MANUAL:
        raise JobError(f"상태는 {', '.join(MANUAL)} 중 하나 (응답·합의·반영은 피드백 루프 버튼으로)")
    if by not in AUTHORS:
        raise JobError(f"by는 {', '.join(AUTHORS)} 중 하나")
    new_text = _text(text) if text is not None else None
    new_applied = _text(applied_to, "반영한 곳", MAX_APPLIED, True) if applied_to is not None else None

    def fn(rec: Dict[str, Any]) -> None:
        if new_text is not None:
            rec["text"] = new_text
        if new_applied is not None:
            rec["applied_to"] = new_applied
        if status is not None:
            rec["status"] = status
    return mutate(job_id, fb_id, fn, by, index)


def add_reaction(job_id: str, fb_id: str, kind: str, note: str = "", by: str = "user",
                 index: Optional[Path] = None) -> Dict[str, Any]:
    """감독 판정에 대한 동의/반대 기록(#129가 HTTP로 연다). 같은 사람의 이전 반응은 남겨 둔다(이력)."""
    if kind not in REACTIONS:
        raise JobError(f"kind는 {', '.join(REACTIONS)} 중 하나")
    note = _text(note, "메모", MAX_APPLIED, True)
    return mutate(job_id, fb_id, lambda rec: rec["reactions"].append(
        {"id": notes.new_id("re"), "at": now(), "by": by, "kind": kind, "note": note}), by, index)


def stage_counts(job_id: str, index: Optional[Path] = None) -> Dict[str, Dict[str, int]]:
    """단계별 {attachments, feedback, feedback_open}(사용자 피드백만). 대시보드 배지·overview 집계용(읽기 전용)."""
    out: Dict[str, Dict[str, int]] = {}
    for a in notes._load(notes.attachments_path(job_id, index))["items"]:
        out.setdefault(a.get("stage"), {"attachments": 0, "feedback": 0, "feedback_open": 0})["attachments"] += 1
    for f in notes._load(feedback_path(job_id, index))["items"]:
        if f.get("author") == "supervisor":  # 감독 판정(#129)은 사용자 피드백 개수에서 뺀다
            continue
        c = out.setdefault(f.get("stage"), {"attachments": 0, "feedback": 0, "feedback_open": 0})
        c["feedback"] += 1
        c["feedback_open"] += is_active(f.get("status"))
    return out


def attach_notes(job_id: str, index: Optional[Path], nodes: List[Dict[str, Any]]) -> None:
    """flow 노드마다 첨부·피드백(#128)과 배지 개수(flow.py에서 옮김). 메모 파일이 깨져도 흐름 상태는 그대로."""
    try:
        atts, fbs, err = notes.list_attachments(job_id, None, index), list_feedback(job_id, index=index), None
    except (JobError, OSError, ValueError) as e:
        atts, fbs, err = [], [], f"메모 읽기 실패: {type(e).__name__}"
    for n in nodes:
        a = [x for x in atts if x.get("stage") == n["id"]]
        f = [x for x in fbs if x.get("stage") == n["id"]]
        u = [x for x in f if x.get("author") != "supervisor"]  # 감독 판정(#129)은 사용자 피드백 배지에 넣지 않는다
        n["notes"] = {"attachments": a, "feedback": f, "error": err, "counts": {
            "attachments": len(a), "feedback": len(u), "feedback_open": sum(is_active(x["status"]) for x in u)}}
