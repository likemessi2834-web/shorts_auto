"""보이스 라이브러리 HTTP 경로와 화면 (T-22, #140, FR-06, UI 4번). 로직은 render/voices.py·tts.py, 바깥 실행기는 voices_run.py.

- GET    /voices                  브라우저 주소창(Accept: text/html)이면 화면, 그 밖(JSON)이면 등록된 보이스 목록·진행 중 작업.
                                  목록 항목은 허용 필드만(경로·내부 설정 제외): id·name·role·engine·ref_duration_sec·ref_text·created_at·source·used_by.
                                  used_by는 config/channels.json 기본 보이스(voice.main·narration)를 읽기만 해서 채운다.
- POST   /voices                  multipart: file(mp4·mov·wav·mp3) + name·role(main|narration)·ref_text(선택)·engine(선택).
                                  업로드 검사(uploads: 형식·매직 바이트·영상 300MB·오디오 50MB) 뒤 임시 폴더에 두고 등록을 백그라운드로(202).
                                  진행은 SSE "voice": 분리 → 받아쓰기 → 문장 맞추기 → 등록 완료(또는 error). 이미 등록 중이면 409.
- GET    /voices/{id}/ref         참조 음성 wav(보이스 폴더 안만, 경로를 받지 않음)
- POST   /voices/{id}/preview {text, engine?}   짧은 샘플 합성(백그라운드 202). TTS 서버가 꺼져 있으면 503 + 켜는 방법(자동으로 켜지 않음)
- GET    /voices/{id}/preview.wav 마지막 미리듣기 파일
- DELETE /voices/{id}             삭제. 채널 기본 보이스로 쓰이면 409(채널 설정을 먼저 바꿔야 함).
다른 크리에이터 목소리는 시험·비교용: 실제 채널 사용은 사용자가 따로 결정한다(화면 문구).
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "config"))
import channels_loader as CL  # noqa: E402
import uploads  # noqa: E402
import voices_run as VR  # noqa: E402
from job_store import JobError  # noqa: E402

VOICES_DIR = HERE / "static" / "voices"
VOICE_EXTS = ("mp4", "mov", "wav", "mp3")
ROLES = ("main", "narration")
ENGINES = ("cosyvoice2", "gpt_sovits")
MAX_PREVIEW_CHARS = 120
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
router = APIRouter(tags=["voices"])


class PreviewIn(BaseModel):
    text: str
    engine: Optional[str] = None


def _lib(request: Request):
    return request.app.state.voice_lib


def _staging(request: Request) -> Path:
    p = Path(request.app.state.voices_staging or Path(tempfile.gettempdir()) / "shorts_auto_studio_voices")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _channel_uses(request: Request) -> Dict[str, List[Dict[str, str]]]:
    """{보이스 id: [{channel, display_name, slot}]} — channels.json 읽기 전용. 못 읽으면 500(삭제 판단을 틀리게 하지 않음)."""
    try:
        chs = CL.load_channels(**(request.app.state.channel_paths or {}))
    except (CL.ChannelConfigError, OSError, ValueError) as e:
        raise HTTPException(500, f"채널 설정을 읽지 못함: {type(e).__name__}") from e
    out: Dict[str, List[Dict[str, str]]] = {}
    for ch in chs:
        v = ch.get("voice") or {}
        for slot in ("main", "narration"):
            if v.get(slot):
                out.setdefault(v[slot], []).append({"channel": ch["channel_name"], "display_name": ch.get("display_name"), "slot": slot})
    return out


def voice_out(p: Dict[str, Any], uses: Dict[str, List[Dict[str, str]]]) -> Dict[str, Any]:
    seg, sep = p.get("segment") or {}, p.get("separation") or {}
    return {"id": p["id"], "name": p.get("name"), "role": p.get("role"),
            "engine": (p.get("engine_hints") or {}).get("default"),
            "ref_duration_sec": seg.get("duration"), "ref_text": p.get("ref_text"), "created_at": p.get("created_at"),
            "source": {"name": p.get("source"), "duration_sec": p.get("source_duration_sec"),
                       "separation": sep.get("method"), "ref_text_source": p.get("ref_text_source"),
                       "aligned": seg.get("aligned")},
            "used_by": uses.get(p["id"], [])}


def _check_id(voice_id: str) -> str:
    if not ID_RE.match(voice_id):
        raise HTTPException(404, f"등록되지 않은 보이스: {voice_id!r}")
    return voice_id


def _profile(request: Request, voice_id: str) -> Dict[str, Any]:
    _check_id(voice_id)
    try:
        return _lib(request).get(voice_id)
    except FileNotFoundError:
        raise HTTPException(404, f"등록되지 않은 보이스: {voice_id}") from None


def _inside(root: Path, path: Path) -> Path:
    """path가 root 안의 실제 파일일 때만 돌려준다(심볼릭 링크·.. 방지)."""
    rp, rr = path.resolve(), root.resolve()
    if rr not in rp.parents or not rp.is_file():
        raise HTTPException(404, "파일 없음")
    return rp


def _wav(path: Path) -> FileResponse:
    return FileResponse(path, media_type="audio/wav", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"})


def make_id(name: str, existing: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "voice"
    cand, n = base, 1
    while cand in existing or not ID_RE.match(cand):
        n += 1
        cand = f"{base}-{n}"
    return cand


@router.get("/voices", responses={200: {"content": {"application/json": {}, "text/html": {}}}})
def voices_list(request: Request):
    """Accept: text/html(브라우저 주소창)이면 보이스 화면, 아니면 목록 JSON."""
    if "text/html" in request.headers.get("accept", ""):
        return FileResponse(VOICES_DIR / "index.html", media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
    uses = _channel_uses(request)
    return JSONResponse({"voices": [voice_out(p, uses) for p in _lib(request).list()], "tasks": request.app.state.voice_tasks.status()})


@router.post("/voices", status_code=202)
def voices_register(request: Request, file: UploadFile = File(...), name: str = Form(""), role: str = Form("main"),
                    ref_text: str = Form(""), engine: str = Form("")) -> Dict[str, Any]:
    """MP4·MOV·WAV·MP3 한 개를 올려 보이스로 등록(백그라운드 202). 진행: SSE voice."""
    s = request.app.state
    tasks: VR.Tasks = s.voice_tasks
    if role not in ROLES:
        raise JobError(f"role은 {'|'.join(ROLES)}: {role!r}")
    if engine and engine not in ENGINES:
        raise JobError(f"engine은 {'|'.join(ENGINES)}: {engine!r}")
    ext = uploads.ext_of(file.filename)
    if ext not in VOICE_EXTS:
        raise JobError(f"보이스 등록은 {', '.join(VOICE_EXTS)}만: {file.filename!r}")
    name = (name or "").strip()[:40] or Path(uploads.display_name(file.filename)).stem[:40]
    tasks.check_idle("register")
    voice_id = make_id(name, {p["id"] for p in _lib(request).list()})
    work = Path(tempfile.mkdtemp(dir=_staging(request), prefix="reg-"))
    try:
        st = uploads.stage_stream(file.file, file.filename, work)
        src = work / f"{uploads.safe_stem(file.filename, 'voice')}.{ext}"
        os.replace(st.tmp, src)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    lib, bus = _lib(request), s.bus

    def run(progress):
        try:
            p = lib.register(src, voice_id, name, role, ref_text.strip() or None, engine or None, progress)
            return f"{p.get('name') or voice_id} 등록 완료 (참조 {(p.get('segment') or {}).get('duration', '?')}초)"
        finally:
            shutil.rmtree(work, ignore_errors=True)

    try:
        out = tasks.start("register", voice_id, run, after=lambda: bus.publish("voice", "voices", action="registered", voice_id=voice_id))
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return {**out, "name": name, "role": role, "size_bytes": st.bytes}


@router.get("/voices/{voice_id}/ref")
def voice_ref(voice_id: str, request: Request) -> FileResponse:
    p = _profile(request, voice_id)
    root = _lib(request).root() / voice_id
    return _wav(_inside(root, root / Path(p.get("ref_wav") or "ref.wav").name))


@router.post("/voices/{voice_id}/preview", status_code=202)
def voice_preview(voice_id: str, body: PreviewIn, request: Request) -> Dict[str, Any]:
    """짧은 샘플 합성(백그라운드). TTS 서버가 꺼져 있으면 503(자동으로 켜지 않음)."""
    _profile(request, voice_id)
    text = (body.text or "").strip()
    if not text:
        raise JobError("미리듣기 문장이 비어 있음")
    if len(text) > MAX_PREVIEW_CHARS:
        raise JobError(f"미리듣기 문장은 {MAX_PREVIEW_CHARS}자까지 (지금 {len(text)}자)")
    if body.engine and body.engine not in ENGINES:
        raise JobError(f"engine은 {'|'.join(ENGINES)}: {body.engine!r}")
    lib, tasks = _lib(request), request.app.state.voice_tasks
    tasks.check_idle("preview")
    ok, why = lib.tts_ready(body.engine)
    if not ok:
        raise HTTPException(503, f"{VR.START_HELP} (상세: {why})")
    out = _staging(request) / "previews" / f"{voice_id}.wav"
    out.parent.mkdir(parents=True, exist_ok=True)

    def run(progress):
        progress("합성 중")
        return lib.preview(voice_id, text, out, body.engine) or "미리듣기 준비됨"

    return {**tasks.start("preview", voice_id, run), "url": f"/voices/{voice_id}/preview.wav"}


@router.get("/voices/{voice_id}/preview.wav")
def voice_preview_file(voice_id: str, request: Request) -> FileResponse:
    _check_id(voice_id)
    d = _staging(request) / "previews"
    return _wav(_inside(d, d / f"{voice_id}.wav"))


@router.delete("/voices/{voice_id}")
def voice_delete(voice_id: str, request: Request) -> Dict[str, Any]:
    p = _profile(request, voice_id)
    s = request.app.state
    used = _channel_uses(request).get(voice_id, [])
    if used:
        who = ", ".join(f"{u['display_name'] or u['channel']}({u['slot']})" for u in used)
        raise HTTPException(409, f"채널 기본 보이스로 쓰는 중이라 지울 수 없음: {who}. 채널 설정(config/channels.json)을 먼저 바꿔 주세요.")
    with s.lock:
        _lib(request).delete(voice_id)
    try:
        (_staging(request) / "previews" / f"{voice_id}.wav").unlink()
    except OSError:
        pass
    s.bus.publish("voice", "voices", action="deleted", voice_id=voice_id)
    return {"deleted": voice_id, "name": p.get("name")}
