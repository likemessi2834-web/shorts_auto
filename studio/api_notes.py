"""노드별 첨부·피드백과 참고 자료 서랍 HTTP 경로 (#128). 저장은 notes.py·feedback.py, 검사는 uploads.py.

- 첨부: GET /jobs/{job}/notes(?stage=), POST /jobs/{job}/notes/{stage}/files(멀티파트 files[] + tags·memo),
        POST …/{stage}/urls, POST …/{stage}/library-links, PUT·DELETE /jobs/{job}/notes/attachments/{id},
        GET /jobs/{job}/notes/attachments/{id}/file (미리보기·내려받기, ?download=1)
- 피드백: POST /jobs/{job}/notes/{stage}/feedback, PUT /jobs/{job}/notes/feedback/{id} (상태 열림|보류|닫힘(예전 반영함)·반영한 곳)
  응답·합의·반영 루프는 api_feedback.py(#132).
- 서랍: GET /library(?tag=&q=), POST /library/files·/library/urls, PUT·DELETE /library/{id}, GET /library/{id}/file
- 파일은 id로만 찾는다(경로를 받지 않음). 실제 경로가 media 폴더 밖이면 404. 응답에 nosniff·sandbox CSP.
- 업로드는 UploadFile 스트림을 1MB씩 임시 파일로 옮기며 검사한다(300MB 영상도 메모리에 다 올리지 않음).
- 바뀌면 SSE "note" 이벤트: {job_id, action, stage, ids} (서랍은 job_id 없음, action library_*).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback  # noqa: E402
import notes  # noqa: E402
import uploads  # noqa: E402
from job_store import JobError  # noqa: E402

router = APIRouter(tags=["notes"])


class UrlIn(BaseModel):
    url: str
    name: Optional[str] = None
    tags: Optional[List[str]] = None
    memo: Optional[str] = None


class MetaIn(BaseModel):
    tags: Optional[List[str]] = None
    memo: Optional[str] = None
    name: Optional[str] = None


class LinkIn(BaseModel):
    library_id: str
    memo: Optional[str] = None


class FeedbackIn(BaseModel):
    text: str
    applied_to: Optional[str] = None


class FeedbackUpdate(BaseModel):
    status: Optional[str] = None
    text: Optional[str] = None
    applied_to: Optional[str] = None


def _idx(request: Request) -> Optional[Path]:
    return request.app.state.index


def _emit(request: Request, job_id: Optional[str], action: str, stage: Optional[str], ids: List[str]) -> None:
    request.app.state.bus.publish("note", job_id, action=action, stage=stage, ids=ids)


def _streams(files: List[UploadFile]) -> List[Any]:
    if len(files) > uploads.MAX_FILES:
        raise JobError(f"한 번에 {uploads.MAX_FILES}개까지 (지금 {len(files)}개)")
    return [(f.file, f.filename) for f in files]


def _file_response(path: Path, rec: Dict[str, Any], download: bool) -> FileResponse:
    ext = path.suffix.lower().lstrip(".")
    mime = uploads.mime_of(ext) if ext in uploads.TYPES else "application/octet-stream"
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
               "Cache-Control": "no-cache"}
    return FileResponse(path, media_type=mime, headers=headers, filename=rec.get("name") or path.name,
                        content_disposition_type="attachment" if download else "inline")


# ---------- job+단계 ----------

@router.get("/jobs/{job_id}/notes")
def list_notes(job_id: str, request: Request, stage: Optional[str] = None) -> Dict[str, Any]:
    """첨부와 피드백(stage를 주면 그 단계만)."""
    idx = _idx(request)
    return {"job_id": job_id, "stage": stage, "attachments": notes.list_attachments(job_id, stage, idx),
            "feedback": feedback.list_feedback(job_id, stage, index=idx)}


@router.post("/jobs/{job_id}/notes/{stage}/files")
def add_files(job_id: str, stage: str, request: Request, files: List[UploadFile] = File(...),
              tags: str = Form(""), memo: str = Form("")) -> Dict[str, Any]:
    """파일 첨부(png·jpg·webp·gif·mp4·mov·mp3·wav·m4a·pdf·txt·md). 하나라도 틀리면 아무것도 저장 안 함."""
    with request.app.state.lock:
        saved = notes.add_files(job_id, stage, _streams(files), tags, memo, index=_idx(request))
    _emit(request, job_id, "attached", stage, [s["id"] for s in saved])
    return {"job_id": job_id, "stage": stage, "saved": saved}


@router.post("/jobs/{job_id}/notes/{stage}/urls")
def add_url(job_id: str, stage: str, body: UrlIn, request: Request) -> Dict[str, Any]:
    """URL 첨부(http·https만, 가져오지 않고 주소만 저장)."""
    with request.app.state.lock:
        rec = notes.add_url(job_id, stage, body.url, body.name, body.tags, body.memo, index=_idx(request))
    _emit(request, job_id, "attached", stage, [rec["id"]])
    return rec


@router.post("/jobs/{job_id}/notes/{stage}/library-links")
def link_library(job_id: str, stage: str, body: LinkIn, request: Request) -> Dict[str, Any]:
    """서랍 자료를 이 job+단계에 연결(복사 없음)."""
    with request.app.state.lock:
        rec = notes.link_library(job_id, stage, body.library_id, body.memo, index=_idx(request))
    _emit(request, job_id, "linked", stage, [rec["id"]])
    return rec


@router.put("/jobs/{job_id}/notes/attachments/{att_id}")
def update_attachment(job_id: str, att_id: str, body: MetaIn, request: Request) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = notes.update_attachment(job_id, att_id, body.tags, body.memo, index=_idx(request))
    _emit(request, job_id, "attachment_updated", rec.get("stage"), [att_id])
    return rec


@router.delete("/jobs/{job_id}/notes/attachments/{att_id}")
def delete_attachment(job_id: str, att_id: str, request: Request) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = notes.delete_attachment(job_id, att_id, index=_idx(request))
    _emit(request, job_id, "detached", rec.get("stage"), [att_id])
    return {"deleted": att_id, "stage": rec.get("stage")}


@router.get("/jobs/{job_id}/notes/attachments/{att_id}/file", response_class=FileResponse)
def attachment_file(job_id: str, att_id: str, request: Request, download: bool = False) -> FileResponse:
    path, rec = notes.attachment_file(job_id, att_id, index=_idx(request))
    return _file_response(path, rec, download)


@router.post("/jobs/{job_id}/notes/{stage}/feedback")
def add_feedback(job_id: str, stage: str, body: FeedbackIn, request: Request) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = feedback.add_feedback(job_id, stage, body.text, applied_to=body.applied_to, index=_idx(request))
    request.app.state.bus.publish("feedback", job_id, action="added", stage=stage, ids=[rec["id"]], status=rec["status"])
    _emit(request, job_id, "feedback_added", stage, [rec["id"]])
    return rec


@router.put("/jobs/{job_id}/notes/feedback/{fb_id}")
def update_feedback(job_id: str, fb_id: str, body: FeedbackUpdate, request: Request) -> Dict[str, Any]:
    """상태(열림|보류|닫힘, 예전 '반영함'=닫힘)·내용·반영한 곳. 상태나 반영한 곳이 바뀌면 history에 남는다."""
    with request.app.state.lock:
        rec = feedback.update_feedback(job_id, fb_id, body.status, body.text, body.applied_to, index=_idx(request))
    _emit(request, job_id, "feedback_updated", rec["stage"], [fb_id])
    return rec


# ---------- 전역 서랍 ----------

@router.get("/library")
def list_library(request: Request, tag: Optional[str] = None, q: Optional[str] = None) -> Dict[str, Any]:
    items = notes.list_library(tag, q, index=_idx(request))
    tags: Dict[str, int] = {}
    for i in notes.list_library(index=_idx(request)):
        for t in i.get("tags", []):
            tags[t] = tags.get(t, 0) + 1
    return {"count": len(items), "tags": tags, "items": items}


@router.post("/library/files")
def library_files(request: Request, files: List[UploadFile] = File(...), tags: str = Form(""),
                  memo: str = Form("")) -> Dict[str, Any]:
    with request.app.state.lock:
        saved = notes.library_add_files(_streams(files), tags, memo, index=_idx(request))
    _emit(request, None, "library_added", None, [s["id"] for s in saved])
    return {"saved": saved}


@router.post("/library/urls")
def library_url(body: UrlIn, request: Request) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = notes.library_add_url(body.url, body.name, body.tags, body.memo, index=_idx(request))
    _emit(request, None, "library_added", None, [rec["id"]])
    return rec


@router.put("/library/{lib_id}")
def library_update(lib_id: str, body: MetaIn, request: Request) -> Dict[str, Any]:
    with request.app.state.lock:
        rec = notes.library_update(lib_id, body.tags, body.memo, body.name, index=_idx(request))
    _emit(request, None, "library_updated", None, [lib_id])
    return rec


@router.delete("/library/{lib_id}")
def library_delete(lib_id: str, request: Request) -> Dict[str, Any]:
    """연결된 job이 있으면 409(먼저 연결을 끊는다)."""
    with request.app.state.lock:
        notes.library_delete(lib_id, index=_idx(request))
    _emit(request, None, "library_deleted", None, [lib_id])
    return {"deleted": lib_id}


@router.get("/library/{lib_id}/file", response_class=FileResponse)
def library_file(lib_id: str, request: Request, download: bool = False) -> FileResponse:
    path, rec = notes.library_file(lib_id, index=_idx(request))
    return _file_response(path, rec, download)
