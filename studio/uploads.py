"""참고 자료 업로드 검사·저장 (#128). captures.save_to(T-18) 규칙을 형식 표로 넓힌 것.

- 허용 형식(TYPES): 확장자 → (분류, MIME, 파일당 최대 크기). 분류별 크기: 이미지 10MB, 문서 20MB, 오디오 50MB, 영상 300MB.
- 내용 검사: 확장자와 파일 앞부분(매직 바이트)이 맞아야 한다. txt·md는 UTF-8 전체 검사(NUL 바이트 거부).
- 큰 파일은 메모리에 다 올리지 않는다: CHUNK씩 같은 폴더의 임시 파일(.이름.tmp)로 흘려 쓰며 크기·sha256을 잰다.
- 요청 하나에 MAX_FILES개까지. 하나라도 틀리면 그 요청의 임시 파일을 모두 지운다(아무것도 저장 안 함).
- 최종 이름: <안전한 이름>-<sha256 앞 12자>.<확장자> — 같은 내용은 같은 파일(중복 저장 없음).
- URL은 http·https만, 가져오지 않고 주소만 저장한다.
"""
from __future__ import annotations

import codecs
import hashlib
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captures  # noqa: E402
from job_store import JobError  # noqa: E402

MB = 1024 * 1024
LIMITS = {"image": 10 * MB, "doc": 20 * MB, "audio": 50 * MB, "video": 300 * MB}
MAX_FILES = 20
CHUNK = 1 * MB
MAX_URL = 2000
TYPES: Dict[str, Tuple[str, str]] = {  # 확장자 → (분류, MIME)
    "png": ("image", "image/png"), "jpg": ("image", "image/jpeg"), "jpeg": ("image", "image/jpeg"),
    "webp": ("image", "image/webp"), "gif": ("image", "image/gif"),
    "mp4": ("video", "video/mp4"), "mov": ("video", "video/quicktime"),
    "mp3": ("audio", "audio/mpeg"), "wav": ("audio", "audio/wav"), "m4a": ("audio", "audio/mp4"),
    "pdf": ("doc", "application/pdf"), "txt": ("doc", "text/plain; charset=utf-8"),
    "md": ("doc", "text/markdown; charset=utf-8"),
}
TEXT = {"txt", "md"}
_STEM_BAD = re.compile(r"[^A-Za-z0-9가-힣_-]+")


class TooLarge(captures.CaptureTooLarge):
    """파일이 형식별 최대 크기를 넘음 → 413."""


def ext_of(filename: Optional[str]) -> str:
    name = Path((filename or "").replace("\\", "/")).name
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in TYPES:
        raise JobError(f"허용하지 않는 형식: {filename!r} (가능: {', '.join(sorted(TYPES))})")
    return "jpg" if ext == "jpeg" else ext


def mime_of(ext: str) -> str:
    return TYPES[ext][1]


def limit_of(ext: str) -> int:
    return LIMITS[TYPES[ext][0]]


def sniff_ok(ext: str, head: bytes) -> bool:
    """앞부분이 확장자와 맞는지. 텍스트는 여기서 통과시키고 UTF-8 검사를 따로 한다."""
    if ext in TEXT:
        return True
    if ext in ("png", "jpg", "webp"):
        return captures.sniff(head) == ext
    if ext == "gif":
        return head[:6] in (b"GIF87a", b"GIF89a")
    if ext in ("mp4", "m4a"):
        return head[4:8] == b"ftyp"
    if ext == "mov":
        return head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")
    if ext == "mp3":
        return head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if ext == "wav":
        return head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if ext == "pdf":
        return head[:5] == b"%PDF-"
    return False


def safe_stem(filename: Optional[str], fallback: str = "file") -> str:
    """원래 이름에서 영문·숫자·한글·_·-만 남긴다(경로·점 파일 불가)."""
    stem = Path(Path((filename or "").replace("\\", "/")).name).stem
    return _STEM_BAD.sub("_", stem).strip("_-")[:40] or fallback


def display_name(filename: Optional[str]) -> str:
    return Path((filename or "").replace("\\", "/")).name[:120] or "file"


def check_url(url: str) -> str:
    url = (url or "").strip()
    if not url or len(url) > MAX_URL or any(c in url for c in "\r\n\t "):
        raise JobError("URL이 비었거나 너무 길거나 공백이 있음")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise JobError(f"URL은 http·https만: {url[:80]!r}")
    return url


@dataclass
class Staged:
    tmp: Path
    filename: str
    ext: str
    bytes: int
    sha: str

    @property
    def kind(self) -> str:
        return TYPES[self.ext][0]

    @property
    def mime(self) -> str:
        return mime_of(self.ext)

    def final_name(self) -> str:
        return f"{safe_stem(self.filename)}-{self.sha[:12]}.{self.ext}"


def stage_stream(src: BinaryIO, filename: Optional[str], folder: Path) -> Staged:
    """src를 CHUNK씩 folder/.<임의>.tmp로 쓰며 검사한다. 틀리면 임시 파일을 지우고 JobError."""
    ext = ext_of(filename)
    limit = limit_of(ext)
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".up-", suffix=".tmp")
    h, size, head = hashlib.sha256(), 0, b""
    dec = codecs.getincrementaldecoder("utf-8")() if ext in TEXT else None
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise TooLarge(f"{filename!r}: {TYPES[ext][0]} 파일은 {limit // MB}MB까지")
                if len(head) < 64:
                    head = (head + chunk)[:64]
                    if len(head) >= 16 and not sniff_ok(ext, head):
                        raise JobError(f"{filename!r}: 파일 내용이 {ext} 형식이 아님")
                if dec is not None:
                    if b"\x00" in chunk:
                        raise JobError(f"{filename!r}: 텍스트 파일에 NUL 바이트")
                    dec.decode(chunk)
                h.update(chunk)
                out.write(chunk)
            if dec is not None:
                dec.decode(b"", final=True)
        if size == 0:
            raise JobError(f"{filename!r}: 빈 파일")
        if not sniff_ok(ext, head):
            raise JobError(f"{filename!r}: 파일 내용이 {ext} 형식이 아님")
    except UnicodeDecodeError:
        _unlink(Path(tmp))
        raise JobError(f"{filename!r}: UTF-8 텍스트가 아님") from None
    except BaseException:
        _unlink(Path(tmp))
        raise
    return Staged(Path(tmp), display_name(filename), ext, size, h.hexdigest())


def stage_all(items: List[Tuple[BinaryIO, Optional[str]]], folder: Path) -> List[Staged]:
    """[(스트림, 파일 이름)] 전부 검사. 하나라도 틀리면 이미 쓴 임시 파일도 지운다."""
    if not items:
        raise JobError("파일이 없음")
    if len(items) > MAX_FILES:
        raise JobError(f"한 번에 {MAX_FILES}개까지 (지금 {len(items)}개)")
    done: List[Staged] = []
    try:
        for src, name in items:
            done.append(stage_stream(src, name, folder))
    except BaseException:
        discard(done)
        _rmdir_if_empty(folder)
        raise
    return done


def commit(st: Staged, folder: Path) -> Tuple[Path, bool]:
    """임시 파일을 최종 이름으로. 같은 이름(같은 내용)이 이미 있으면 임시 파일만 지운다. (경로, 새로 씀)"""
    path = folder / st.final_name()
    if path.exists():
        _unlink(st.tmp)
        return path, False
    os.replace(st.tmp, path)
    return path, True


def discard(staged: List[Staged]) -> None:
    for st in staged:
        _unlink(st.tmp)


def _unlink(p: Path) -> None:
    try:
        p.unlink()
    except FileNotFoundError:
        pass


def _rmdir_if_empty(folder: Path) -> None:
    try:
        folder.rmdir()
    except OSError:
        pass
