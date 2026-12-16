"""노드(단계)별 첨부와 전역 참고 자료 서랍 저장소 (#128). 피드백은 feedback.py.

저장 위치 (media = index.json이 있는 폴더):
  media/<job>/notes/<stage>/<이름>-<sha12>.<ext>   job+단계 첨부 파일
  media/<job>/notes/attachments.json              {"version": 1, "items": [첨부 기록...]}
  media/library/files/<이름>-<sha12>.<ext>         서랍 파일
  media/library/library.json                      {"version": 1, "items": [서랍 기록...]}
stage = 대시보드 노드 id(flow.NODES: inbox·topic·script·…·rsi).

첨부 기록: id(att-…), stage, kind(file|url|library), name, path(media 기준, file만), url(url만), library_id(library만),
          mime, bytes, sha, tags[], memo, added_at, source(upload|url|library|demo|… #129 supervisor).
          kind=library는 복사하지 않고 서랍 기록을 가리킨다(목록에서 서랍 값으로 채움, 서랍에서 지워졌으면 missing).
서랍 기록: id(lib-…), kind(file|url), name, path, url, mime, bytes, sha, tags[], memo, added_at, source.
쓰기는 모듈 잠금(_LOCK) 안에서 읽고-고치고-원자적 쓰기. 같은 단계·서랍에 같은 내용(sha)을 다시 올리면 기존 기록을 돌려준다.
읽기 함수는 파일·폴더를 만들지 않는다(대시보드 읽기 전용 유지).
"""
from __future__ import annotations

import sys
import threading
import uuid
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
import uploads  # noqa: E402
from job_store import JobError, media_root, now, read_json, write_json_atomic  # noqa: E402

_LOCK = threading.RLock()
MAX_TAGS, MAX_TAG, MAX_MEMO = 12, 30, 2000


class NotFound(JobError):
    """첨부·서랍 자료 없음 → 404."""


def stage_ids() -> List[str]:
    import flow  # 지연 import: flow가 이 모듈을 읽는다
    return [n for n, _ in flow.NODES]


def check_stage(stage: str) -> str:
    if stage not in stage_ids():
        raise JobError(f"단계 이름이 올바르지 않음: {stage!r} (가능: {', '.join(stage_ids())})")
    return stage


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def clean_tags(tags: Any) -> List[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = tags.replace("#", " ").replace(",", " ").split()
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise JobError("tags는 문자열 목록")
    out: List[str] = []
    for t in tags:
        t = t.strip().lstrip("#")[:MAX_TAG]
        if t and t not in out:
            out.append(t)
    if len(out) > MAX_TAGS:
        raise JobError(f"태그는 {MAX_TAGS}개까지")
    return out


def clean_memo(memo: Any) -> str:
    if memo is None:
        return ""
    if not isinstance(memo, str):
        raise JobError("memo는 문자열")
    if len(memo) > MAX_MEMO:
        raise JobError(f"메모는 {MAX_MEMO}자까지")
    return memo.strip()


# ---------- 경로·파일 ----------

def notes_dir(job_id: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id / "notes"


def attachments_path(job_id: str, index: Optional[Path] = None) -> Path:
    return notes_dir(job_id, index) / "attachments.json"


def library_dir(index: Optional[Path] = None) -> Path:
    return media_root(index) / "library"


def _load(path: Path) -> Dict[str, Any]:
    data = read_json(path, {"version": 1, "items": []})
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise JobError(f"{path.name} 형식이 올바르지 않음")
    return data


def resolve_file(rel: str, index: Optional[Path] = None) -> Path:
    """기록의 path(media 기준) → 실제 경로. media 폴더 밖·없는 파일이면 NotFound."""
    root = media_root(index).resolve()
    p = (root / rel).resolve()
    if root not in p.parents or not p.is_file():
        raise NotFound("첨부 파일 없음")
    return p


def _save_files(items: List[Tuple[BinaryIO, Optional[str]]], folder: Path, index: Optional[Path],
                existing: List[Dict[str, Any]], same: Any) -> List[Tuple[uploads.Staged, Optional[Dict[str, Any]], str]]:
    """검사 → 최종 파일. [(Staged, 같은 sha의 기존 기록 또는 None, media 기준 path)]."""
    staged = uploads.stage_all(items, folder)
    out = []
    try:
        for st in staged:
            dup = next((r for r in existing if same(r) and r.get("sha") == st.sha and r.get("kind") == "file"), None)
            if dup:  # 같은 내용이 이미 있음: 새 파일을 만들지 않는다
                uploads.discard([st])
                out.append((st, dup, dup["path"]))
                continue
            path, _ = uploads.commit(st, folder)
            out.append((st, dup, path.relative_to(media_root(index)).as_posix()))
    except BaseException:
        uploads.discard(staged)
        raise
    return out


def _file_record(prefix: str, st: uploads.Staged, rel: str, tags: List[str], memo: str, source: str) -> Dict[str, Any]:
    return {"id": new_id(prefix), "kind": "file", "name": st.filename, "path": rel, "url": None, "mime": st.mime,
            "bytes": st.bytes, "sha": st.sha, "tags": tags, "memo": memo, "added_at": now(), "source": source}


def _url_record(prefix: str, url: str, name: Optional[str], tags: List[str], memo: str, source: str) -> Dict[str, Any]:
    return {"id": new_id(prefix), "kind": "url", "name": (name or "").strip()[:120] or url[:120], "path": None,
            "url": uploads.check_url(url), "mime": None, "bytes": None, "sha": None, "tags": tags, "memo": memo,
            "added_at": now(), "source": source}


# ---------- job+단계 첨부 ----------

def list_attachments(job_id: str, stage: Optional[str] = None, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    jobs.get_job(job_id, index)
    if stage is not None:
        check_stage(stage)
    items = _load(attachments_path(job_id, index))["items"]
    lib = {i["id"]: i for i in _load(library_dir(index) / "library.json")["items"]}
    return [_resolve(a, lib) for a in items if stage is None or a.get("stage") == stage]


def _resolve(a: Dict[str, Any], lib: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    if a.get("kind") != "library":
        return dict(a)
    src = lib.get(a.get("library_id"))
    if src is None:
        return {**a, "missing": True}
    merged = {k: src.get(k) for k in ("name", "path", "url", "mime", "bytes", "sha")}
    return {**a, **merged, "library_kind": src["kind"], "library_tags": src.get("tags", []),
            "library_memo": src.get("memo", ""), "missing": False}


def add_files(job_id: str, stage: str, items: List[Tuple[BinaryIO, Optional[str]]], tags: Any = None,
              memo: Any = None, source: str = "upload", index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """파일 여러 개를 job+단계에 첨부. 같은 단계에 같은 내용이 있으면 그 기록을 duplicate=True로 돌려준다."""
    jobs.get_job(job_id, index)
    check_stage(stage)
    tags, memo = clean_tags(tags), clean_memo(memo)
    with _LOCK:
        path = attachments_path(job_id, index)
        data = _load(path)
        saved = _save_files(items, notes_dir(job_id, index) / stage, index, data["items"],
                            lambda r: r.get("stage") == stage)
        out = []
        for st, dup, rel in saved:
            if dup:
                out.append({**dup, "duplicate": True})
                continue
            rec = {"stage": stage, **_file_record("att", st, rel, tags, memo, source), "library_id": None}
            data["items"].append(rec)
            out.append({**rec, "duplicate": False})
        write_json_atomic(path, data)
    return out


def add_url(job_id: str, stage: str, url: str, name: Optional[str] = None, tags: Any = None, memo: Any = None,
            index: Optional[Path] = None) -> Dict[str, Any]:
    jobs.get_job(job_id, index)
    check_stage(stage)
    rec = {"stage": stage, **_url_record("att", url, name, clean_tags(tags), clean_memo(memo), "url"), "library_id": None}
    with _LOCK:
        path = attachments_path(job_id, index)
        data = _load(path)
        data["items"].append(rec)
        write_json_atomic(path, data)
    return rec


def link_library(job_id: str, stage: str, library_id: str, memo: Any = None, index: Optional[Path] = None) -> Dict[str, Any]:
    """서랍 자료를 job+단계에 연결(복사 없음). 이미 연결돼 있으면 그 기록을 돌려준다."""
    jobs.get_job(job_id, index)
    check_stage(stage)
    with _LOCK:
        lib = {i["id"]: i for i in _load(library_dir(index) / "library.json")["items"]}
        if library_id not in lib:
            raise NotFound(f"자료 없음: {library_id!r}")
        path = attachments_path(job_id, index)
        data = _load(path)
        dup = next((a for a in data["items"] if a.get("stage") == stage and a.get("library_id") == library_id), None)
        if dup:
            return {**_resolve(dup, lib), "duplicate": True}
        rec = {"id": new_id("att"), "stage": stage, "kind": "library", "library_id": library_id, "name": None,
               "path": None, "url": None, "mime": None, "bytes": None, "sha": None, "tags": [],
               "memo": clean_memo(memo), "added_at": now(), "source": "library"}
        data["items"].append(rec)
        write_json_atomic(path, data)
    return {**_resolve(rec, lib), "duplicate": False}


def _find(items: List[Dict[str, Any]], item_id: str, what: str) -> Dict[str, Any]:
    rec = next((i for i in items if i.get("id") == item_id), None)
    if rec is None:
        raise NotFound(f"{what} 없음: {item_id!r}")
    return rec


def update_attachment(job_id: str, att_id: str, tags: Any = None, memo: Any = None,
                      index: Optional[Path] = None) -> Dict[str, Any]:
    jobs.get_job(job_id, index)
    with _LOCK:
        path = attachments_path(job_id, index)
        data = _load(path)
        rec = _find(data["items"], att_id, "첨부")
        if tags is not None:
            rec["tags"] = clean_tags(tags)
        if memo is not None:
            rec["memo"] = clean_memo(memo)
        rec["updated_at"] = now()
        write_json_atomic(path, data)
    return rec


def delete_attachment(job_id: str, att_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """기록을 지운다. 파일은 같은 job의 다른 기록이 쓰지 않을 때만 지운다. 서랍 연결은 연결만 끊는다."""
    jobs.get_job(job_id, index)
    with _LOCK:
        path = attachments_path(job_id, index)
        data = _load(path)
        rec = _find(data["items"], att_id, "첨부")
        data["items"] = [i for i in data["items"] if i is not rec]
        if rec.get("kind") == "file" and not any(i.get("path") == rec["path"] for i in data["items"]):
            try:
                resolve_file(rec["path"], index).unlink()
            except NotFound:
                pass
        write_json_atomic(path, data)
    return rec


def attachment_file(job_id: str, att_id: str, index: Optional[Path] = None) -> Tuple[Path, Dict[str, Any]]:
    """내려받기·미리보기용 실제 경로. id로만 찾고, media 밖을 가리키면 404."""
    rec = _find(list_attachments(job_id, None, index), att_id, "첨부")
    if not rec.get("path"):
        raise NotFound("첨부 파일 없음(URL 또는 끊긴 연결)")
    return resolve_file(rec["path"], index), rec


# ---------- 전역 서랍 ----------

def list_library(tag: Optional[str] = None, q: Optional[str] = None, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    items = _load(library_dir(index) / "library.json")["items"]
    if tag:
        items = [i for i in items if tag in i.get("tags", [])]
    if q:
        ql = q.lower()
        items = [i for i in items if ql in (i.get("name") or "").lower() or ql in (i.get("memo") or "").lower()
                 or any(ql in t.lower() for t in i.get("tags", []))]
    return sorted(items, key=lambda i: i.get("added_at") or "", reverse=True)


def library_add_files(items: List[Tuple[BinaryIO, Optional[str]]], tags: Any = None, memo: Any = None,
                      source: str = "upload", index: Optional[Path] = None) -> List[Dict[str, Any]]:
    tags, memo = clean_tags(tags), clean_memo(memo)
    with _LOCK:
        path = library_dir(index) / "library.json"
        data = _load(path)
        saved = _save_files(items, library_dir(index) / "files", index, data["items"], lambda r: True)
        out = []
        for st, dup, rel in saved:
            if dup:
                out.append({**dup, "duplicate": True})
                continue
            rec = _file_record("lib", st, rel, tags, memo, source)
            data["items"].append(rec)
            out.append({**rec, "duplicate": False})
        write_json_atomic(path, data)
    return out


def library_add_url(url: str, name: Optional[str] = None, tags: Any = None, memo: Any = None,
                    index: Optional[Path] = None) -> Dict[str, Any]:
    rec = _url_record("lib", url, name, clean_tags(tags), clean_memo(memo), "url")
    with _LOCK:
        path = library_dir(index) / "library.json"
        data = _load(path)
        data["items"].append(rec)
        write_json_atomic(path, data)
    return rec


def library_update(lib_id: str, tags: Any = None, memo: Any = None, name: Optional[str] = None,
                   index: Optional[Path] = None) -> Dict[str, Any]:
    with _LOCK:
        path = library_dir(index) / "library.json"
        data = _load(path)
        rec = _find(data["items"], lib_id, "자료")
        if tags is not None:
            rec["tags"] = clean_tags(tags)
        if memo is not None:
            rec["memo"] = clean_memo(memo)
        if name is not None and name.strip():
            rec["name"] = name.strip()[:120]
        rec["updated_at"] = now()
        write_json_atomic(path, data)
    return rec


def library_links(lib_id: str, index: Optional[Path] = None) -> List[Dict[str, str]]:
    """이 서랍 자료를 연결한 job+단계 목록."""
    out = []
    for p in sorted(media_root(index).glob("*/notes/attachments.json")):
        for a in _load(p)["items"]:
            if a.get("library_id") == lib_id:
                out.append({"job_id": p.parent.parent.name, "stage": a.get("stage"), "attachment_id": a["id"]})
    return out


def library_delete(lib_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """연결된 job이 있으면 지우지 않는다(409). 먼저 각 job에서 연결을 끊는다."""
    with _LOCK:
        path = library_dir(index) / "library.json"
        data = _load(path)
        rec = _find(data["items"], lib_id, "자료")
        links = library_links(lib_id, index)
        if links:
            raise JobError(f"연결된 job {len(links)}곳이 있어 삭제 불가: " +
                           ", ".join(f"{x['job_id']}/{x['stage']}" for x in links[:5]))
        data["items"] = [i for i in data["items"] if i is not rec]
        if rec.get("kind") == "file":
            try:
                resolve_file(rec["path"], index).unlink()
            except NotFound:
                pass
        write_json_atomic(path, data)
    return rec


def library_file(lib_id: str, index: Optional[Path] = None) -> Tuple[Path, Dict[str, Any]]:
    rec = _find(list_library(index=index), lib_id, "자료")
    if not rec.get("path"):
        raise NotFound("자료 파일 없음(URL)")
    return resolve_file(rec["path"], index), rec
