"""YouTube Studio 캡처본 저장 (T-18, #93, FR-10). 분석은 T-23이 한다.

- 저장 위치: media/<job id>/captures/<안전한 이름>-<내용 sha256 앞 12자>.<png|jpg|webp>
  같은 이미지를 다시 올리면 같은 파일이 된다(중복 저장 없음). 날짜·라운드는 이름에 넣지 않는다.
- 허용 형식: PNG·JPEG·WebP. 확장자와 파일 앞부분(매직 바이트)이 모두 맞아야 한다.
- 크기 제한: 파일당 MAX_BYTES, 요청당 MAX_FILES개. 빈 파일은 거부.
- 업로드 완료(status 완료) job에도 올릴 수 있다(FR-10: 업로드 뒤 성과 캡처).
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
from job_store import JobError, media_root  # noqa: E402

MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 20
EXTS = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".webp": "webp"}
_STEM_BAD = re.compile(r"[^A-Za-z0-9_-]+")


class CaptureTooLarge(JobError):
    """파일이 MAX_BYTES를 넘음 (서버가 413으로 돌려준다)."""


def captures_dir(job_id: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id / "captures"


def sniff(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def safe_name(filename: Optional[str], data: bytes) -> str:
    """원래 이름은 확장자와 영문·숫자·_·- 부분만 쓴다(경로·점 파일 불가)."""
    name = Path((filename or "").replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    if ext not in EXTS:
        raise JobError(f"캡처 형식은 png·jpg·webp만: {filename!r}")
    kind = sniff(data)
    if kind != EXTS[ext]:
        raise JobError(f"{filename!r}: 파일 내용이 {EXTS[ext]} 이미지가 아님")
    stem = _STEM_BAD.sub("_", Path(name).stem).strip("_-")[:40] or "capture"
    return f"{stem}-{hashlib.sha256(data).hexdigest()[:12]}.{kind}"


def save_captures(job_id: str, files: List[Dict[str, Any]], index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """files = [{"filename", "data": bytes}]. 하나라도 틀리면 아무것도 저장하지 않는다.
    돌려주는 path는 media 폴더 기준 상대 경로(posix)."""
    jobs.get_job(job_id, index)  # 없으면 JobError(job 없음)
    return save_to(captures_dir(job_id, index), media_root(index), files)


def save_to(folder: Path, root: Path, files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """검증 후 folder에 저장(job 없는 인박스 캡처도 같은 규칙, #94). path는 root 기준 상대 경로."""
    if not files:
        raise JobError("캡처 파일이 없음")
    if len(files) > MAX_FILES:
        raise JobError(f"캡처는 한 번에 {MAX_FILES}개까지 (지금 {len(files)}개)")
    planned = []
    for f in files:
        data = f["data"]
        if len(data) > MAX_BYTES:
            raise CaptureTooLarge(f"{f['filename']!r}: {MAX_BYTES // (1024 * 1024)}MB 초과")
        if not data:
            raise JobError(f"{f['filename']!r}: 빈 파일")
        planned.append((safe_name(f["filename"], data), data, f["filename"]))
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for name, data, original in planned:
        path = folder / name
        if not path.exists():
            tmp = path.with_name(f".{name}.tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        out.append({"path": path.relative_to(root).as_posix(), "filename": original, "bytes": len(data)})
    return out


def list_captures(job_id: str, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    jobs.get_job(job_id, index)
    folder = captures_dir(job_id, index)
    root = media_root(index)
    if not folder.is_dir():
        return []
    return [{"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size}
            for p in sorted(folder.iterdir()) if p.is_file() and p.suffix in (".png", ".jpg", ".webp")]
