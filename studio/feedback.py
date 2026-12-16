"""노드(단계)별 피드백 저장소 (#128). #129 감독 에이전트가 같은 저장소에 판정을 쌓는다.

저장 위치: media/<job>/notes/feedback.json  {"version": 1, "items": [피드백...]}
피드백 한 건:
  id(fb-…), stage(flow 노드 id), text, status(열림|반영함|보류), author(user|supervisor),
  verdict(None | 통과|주의|반려 — author=supervisor일 때만), applied_to(반영한 곳: 자유 글·링크),
  refs[](관련 첨부 id 등), created_at, updated_at,
  history[{at, by, status, applied_to}](상태 바뀔 때마다), reactions[{id, at, by, kind(agree|disagree), note}].
- 사용자 메모: author=user, verdict=None. 감독 판정(#129): author=supervisor, verdict=…, text=이유.
- 사용자의 동의/반대(#129): add_reaction(kind=agree|disagree) — 감독 RSI(동의율·과잉 지적)의 원자료.
쓰기는 notes._LOCK 안에서 읽고-고치고-원자적 쓰기. 읽기는 파일을 만들지 않는다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
import notes  # noqa: E402
from job_store import JobError, now, write_json_atomic  # noqa: E402

OPEN, APPLIED, HOLD = "열림", "반영함", "보류"
STATUSES = [OPEN, APPLIED, HOLD]
AUTHORS = ["user", "supervisor"]
VERDICTS = ["통과", "주의", "반려"]
REACTIONS = ["agree", "disagree"]
MAX_TEXT, MAX_APPLIED = 4000, 500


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


def list_feedback(job_id: str, stage: Optional[str] = None, status: Optional[str] = None,
                  author: Optional[str] = None, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    jobs.get_job(job_id, index)
    if stage is not None:
        notes.check_stage(stage)
    items = notes._load(feedback_path(job_id, index))["items"]
    return [f for f in items if (stage is None or f.get("stage") == stage)
            and (status is None or f.get("status") == status) and (author is None or f.get("author") == author)]


def add_feedback(job_id: str, stage: str, text: str, author: str = "user", verdict: Optional[str] = None,
                 applied_to: Optional[str] = None, refs: Optional[List[str]] = None,
                 index: Optional[Path] = None) -> Dict[str, Any]:
    jobs.get_job(job_id, index)
    notes.check_stage(stage)
    if author not in AUTHORS:
        raise JobError(f"author는 {', '.join(AUTHORS)} 중 하나")
    if verdict is not None and (author != "supervisor" or verdict not in VERDICTS):
        raise JobError(f"verdict는 감독(supervisor)만, {', '.join(VERDICTS)} 중 하나")
    if refs is not None and (not isinstance(refs, list) or not all(isinstance(r, str) for r in refs)):
        raise JobError("refs는 문자열 목록")
    at = now()
    rec = {"id": notes.new_id("fb"), "stage": stage, "text": _text(text), "status": OPEN, "author": author,
           "verdict": verdict, "applied_to": _text(applied_to or "", "반영한 곳", MAX_APPLIED, True),
           "refs": list(refs or []), "created_at": at, "updated_at": at,
           "history": [{"at": at, "by": author, "status": OPEN, "applied_to": ""}], "reactions": []}
    with notes._LOCK:
        path = feedback_path(job_id, index)
        data = notes._load(path)
        data["items"].append(rec)
        write_json_atomic(path, data)
    return rec


def update_feedback(job_id: str, fb_id: str, status: Optional[str] = None, text: Optional[str] = None,
                    applied_to: Optional[str] = None, by: str = "user", index: Optional[Path] = None) -> Dict[str, Any]:
    """상태(열림|반영함|보류)·내용·반영한 곳을 바꾼다. 상태나 반영한 곳이 바뀌면 history에 한 줄."""
    jobs.get_job(job_id, index)
    if status is not None and status not in STATUSES:
        raise JobError(f"상태는 {', '.join(STATUSES)} 중 하나")
    if by not in AUTHORS:
        raise JobError(f"by는 {', '.join(AUTHORS)} 중 하나")
    with notes._LOCK:
        path = feedback_path(job_id, index)
        data = notes._load(path)
        rec = notes._find(data["items"], fb_id, "피드백")
        changed = False
        if text is not None:
            rec["text"] = _text(text)
        if applied_to is not None:
            new = _text(applied_to, "반영한 곳", MAX_APPLIED, True)
            changed |= new != rec.get("applied_to")
            rec["applied_to"] = new
        if status is not None and status != rec["status"]:
            rec["status"], changed = status, True
        rec["updated_at"] = now()
        if changed:
            rec["history"].append({"at": rec["updated_at"], "by": by, "status": rec["status"],
                                   "applied_to": rec["applied_to"]})
        write_json_atomic(path, data)
    return rec


def add_reaction(job_id: str, fb_id: str, kind: str, note: str = "", by: str = "user",
                 index: Optional[Path] = None) -> Dict[str, Any]:
    """감독 판정에 대한 동의/반대 기록(#129가 HTTP로 연다). 같은 사람의 이전 반응은 남겨 둔다(이력)."""
    jobs.get_job(job_id, index)
    if kind not in REACTIONS:
        raise JobError(f"kind는 {', '.join(REACTIONS)} 중 하나")
    with notes._LOCK:
        path = feedback_path(job_id, index)
        data = notes._load(path)
        rec = notes._find(data["items"], fb_id, "피드백")
        rec["reactions"].append({"id": notes.new_id("re"), "at": now(), "by": by, "kind": kind,
                                 "note": _text(note, "메모", MAX_APPLIED, True)})
        rec["updated_at"] = rec["reactions"][-1]["at"]
        write_json_atomic(path, data)
    return rec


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
        c["feedback_open"] += f.get("status") == OPEN
    return out
