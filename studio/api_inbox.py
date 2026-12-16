"""소재 인박스 HTTP 경로 (T-19, #94, FR-02, UI 2번 /inbox).

- 저장소: media/inbox.json(download/inbox.py), 캡처 이미지: media/inbox/captures/ (captures.save_to 규칙 재사용:
  png·jpg·webp, 파일당 10MB, 한 번에 20개, 하나라도 틀리면 아무것도 저장 안 함).
- 캡처 → 카드: 이미지 저장 → download/sources/capture.import_captures(Claude 비전, kind=datalab|advisor)
  → 후보 → inbox.merge(id 중복은 건너뜀). Claude 호출자는 app.state.caller(없으면 기본 llm 창구). 테스트는 가짜를 넣는다.
- 수동 투입: manual.from_input(URL 또는 자유 명령) → merge.
- 뉴스 RSS는 이번 범위가 아님(T-23에서 다시 결정): /inbox/news는 자리표시자만.
- 바뀌면 SSE "inbox" 이벤트.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "download"))
import captures  # noqa: E402
import inbox as store  # noqa: E402  (download/inbox.py)
from job_store import JobError, media_root  # noqa: E402
from sources import capture as capture_src  # noqa: E402
from sources import manual  # noqa: E402

router = APIRouter(prefix="/inbox", tags=["inbox"])

NEWS_NOTE = "뉴스 RSS는 학습 단계(T-23)에서 다시 결정"


class InputIn(BaseModel):
    text: str


def inbox_path(request: Request) -> Path:
    return media_root(request.app.state.index) / "inbox.json"


@router.get("")
def list_inbox(request: Request, source: Optional[str] = None, q: Optional[str] = None,
               limit: Optional[int] = None) -> Dict[str, Any]:
    """카드 목록(최신순). source(naver_datalab·creator_advisor·manual…)·q(제목·키워드 포함)로 거른다."""
    all_items = store.load(inbox_path(request))["items"]
    sources: Dict[str, int] = {}
    for i in all_items:
        sources[i.get("source", "?")] = sources.get(i.get("source", "?"), 0) + 1
    items = all_items
    if source:
        items = [i for i in items if i.get("source") == source]
    if q:
        ql = q.lower()
        items = [i for i in items if ql in i.get("title", "").lower()
                 or any(ql in k.lower() for k in i.get("keywords", []))]
    items = sorted(items, key=lambda i: i.get("collected_at") or "", reverse=True)
    if limit:
        items = items[:limit]
    return {"count": len(items), "sources": sources, "items": items}


@router.get("/news")
def news() -> Dict[str, Any]:
    return {"enabled": False, "note": NEWS_NOTE}


def _merge(request: Request, cands: List[dict]) -> Dict[str, Any]:
    added, dup = store.merge(cands, inbox_path(request))
    ids = {c["id"] for c in cands}
    cards = [i for i in store.load(inbox_path(request))["items"] if i["id"] in ids]
    if added:
        request.app.state.bus.publish("inbox", None, action="added", added=added, ids=sorted(ids))
    return {"added": added, "duplicate": dup, "cards": cards}


@router.post("/captures")
async def upload_captures(request: Request, kind: str = Form(...),
                          files: List[UploadFile] = File(...)) -> Dict[str, Any]:
    """데이터랩·어드바이저 캡처 → 카드. kind=datalab|advisor."""
    if kind not in capture_src.KINDS:
        raise HTTPException(422, f"kind는 {', '.join(capture_src.KINDS)} 중 하나")
    if len(files) > captures.MAX_FILES:
        raise JobError(f"캡처는 한 번에 {captures.MAX_FILES}개까지 (지금 {len(files)}개)")
    items = [{"filename": f.filename, "data": await f.read(captures.MAX_BYTES + 1)} for f in files]
    root = media_root(request.app.state.index)
    with request.app.state.lock:
        saved = captures.save_to(root / "inbox" / "captures", root, items)
        try:
            cands, reason = capture_src.import_captures([root / s["path"] for s in saved], kind,
                                                        request.app.state.caller)
        except Exception as e:  # Claude 호출 실패: 이미지는 저장돼 있다. 다시 올리면 같은 파일.
            raise HTTPException(502, f"캡처 읽기 실패: {type(e).__name__}") from e
        out = _merge(request, cands)
    return {"kind": kind, "saved": saved, "skipped_reason": reason, **out}


@router.post("/input")
def add_input(body: InputIn, request: Request) -> Dict[str, Any]:
    """URL 또는 자유 명령 한 줄 → 카드(같은 입력은 중복으로 센다)."""
    try:
        cand = manual.from_input(body.text)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    with request.app.state.lock:
        return _merge(request, [cand])
