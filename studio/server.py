"""studio 로컬 FastAPI 서버 (T-18, #93): job·요소 전이, 타임라인 3지선다·Rollback, 위자드 위치, 캡처 업로드, SSE.

실행: 저장소 루트에서 `python studio/server.py [--port 8765]` → http://127.0.0.1:8765/docs (OpenAPI)
      흐름 대시보드(#126): http://127.0.0.1:8765/dashboard · 순차 위자드(#95): http://127.0.0.1:8765/studio/<job id>
      `--demo`: 임시 폴더에 예시 job 3개를 만들어 그것만 보여 준다(실제 media/는 건드리지 않음, 끝나면 지움).
- 127.0.0.1에만 묶는다. 인증 없음(로컬 전용). Host 헤더는 127.0.0.1·localhost만 받는다(DNS 리바인딩 방지).
  CORS는 와일드카드 없이 로컬 UI 출처(ORIGINS)만 허용한다.
- 로직은 jobs.py·timeline.py·wizard.py·captures.py에 있고, 여기서는 HTTP로 옮기기만 한다.
- JobError → 404(없음) / 409(지금 상태와 충돌) / 422(잘못된 입력), 캡처·첨부 크기 초과 → 413.
- 노드별 첨부·피드백·참고 자료 서랍(#128): api_notes.py. 감독 에이전트·감독 RSI(#129): api_supervisor.py (Claude 실패 → 502).
- 피드백 루프·피드백 센터(#132): api_feedback.py (/feedback/center 화면, Claude 실패 → 502).
- 9:16 프리뷰·3지선다·A/B 배너(#137): api_review.py (/studio/<job>/review 화면, 로직 review.py, 바깥 실행기 review_run.py).
- 보이스 라이브러리(T-22, #140): api_voices.py(/voices 화면·목록·등록 202·미리듣기·삭제), 바깥 실행기 voices_run.py(voice_lib로 교체, --demo는 demo_voices).
- 순차 위자드(#95): api_wizard.py(단계 이동·고르기·생성 202/409/501), 생성 실행기는 wizard_run.py(wizard_runners로 교체).
- 바꾸는 요청은 프로세스 안 잠금 하나로 차례대로 처리하고(index.json 읽고-고치고-쓰기 경합 방지),
  성공하면 events.Broadcaster로 알린다 → GET /events (SSE).
- 테스트·다른 media 폴더: create_app(index=<임시 media/index.json>).
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captures  # noqa: E402
import events  # noqa: E402
import jobs  # noqa: E402
import wizard  # noqa: E402
from api_channels import router as channels_router  # noqa: E402
from api_feedback import FEEDBACK_DIR  # noqa: E402
from api_feedback import router as feedback_router  # noqa: E402
from api_flow import DASHBOARD_DIR  # noqa: E402
from api_flow import router as flow_router  # noqa: E402
from api_inbox import router as inbox_router  # noqa: E402
from api_notes import router as notes_router  # noqa: E402
from api_review import REVIEW_DIR  # noqa: E402
from api_review import router as review_router  # noqa: E402
from api_supervisor import router as supervisor_router  # noqa: E402
from api_voices import VOICES_DIR  # noqa: E402
from api_voices import router as voices_router  # noqa: E402
import voices_run  # noqa: E402
from api_timeline import router as timeline_router  # noqa: E402
from api_wizard import WIZARD_DIR  # noqa: E402
from api_wizard import router as wizard_router  # noqa: E402
from wizard_run import DEFAULT_RUNNERS, Generator  # noqa: E402
import review as review_logic  # noqa: E402
from review_run import Tasks  # noqa: E402
from job_store import JobError  # noqa: E402
from notes import NotFound as NoteNotFound  # noqa: E402

HOST = "127.0.0.1"
PORT = 8765
HEARTBEAT_SEC = 15.0
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000", f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"]

# JobError 메시지 → 상태 코드. 위에서부터 처음 맞는 것. 나머지는 422.
_NOT_FOUND = re.compile(r"job 없음|요소 없음|타임라인 없음|스냅샷 없음|패치 없음")
_CONFLICT = re.compile(r"대기 중인 패치|잘못된 전이|완료된 job|이미 |불가")


def status_for(err: JobError) -> int:
    if isinstance(err, captures.CaptureTooLarge):
        return 413
    if isinstance(err, NoteNotFound):
        return 404
    msg = str(err)
    if _NOT_FOUND.search(msg):
        return 404
    if _CONFLICT.search(msg):
        return 409
    return 422


class JobCreate(BaseModel):
    channel: str
    date: str
    elements: Optional[List[str]] = None


class ElementAdd(BaseModel):
    name: str


class Choice(BaseModel):
    id: str
    label: str


class Ready(BaseModel):
    agent_pick: Optional[Choice] = None
    reason: Optional[str] = None


class Reason(BaseModel):
    reason: str


class WizardStep(BaseModel):
    step: str


def _job_out(job_id: str, job: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": job_id, **job}


def create_app(index: Optional[Path] = None, heartbeat: float = HEARTBEAT_SEC,
               origins: Optional[List[str]] = None, caller: Optional[Callable[..., dict]] = None,
               channel_paths: Optional[Dict[str, Path]] = None,
               supervisor_caller: Optional[Callable[..., dict]] = None,
               wizard_runners: Optional[Dict[str, Callable[..., Any]]] = None,
               feedback_caller: Optional[Callable[..., dict]] = None,
               feedback_patcher: Optional[Callable[..., dict]] = None,
               review_hooks: Optional[Dict[str, Callable[..., Any]]] = None,
               voice_lib: Any = None, voices_staging: Optional[Path] = None) -> FastAPI:
    app = FastAPI(title="shorts_auto studio", version="1.0.0",
                  description="로컬 제작 스튜디오 API (T-18). 127.0.0.1 전용.")
    app.state.index = Path(index) if index else None
    app.state.heartbeat = heartbeat
    app.state.bus = events.Broadcaster()
    app.state.lock = threading.RLock()
    app.state.caller = caller  # 인박스 캡처 읽기용 Claude 호출자(None이면 기본 창구, 테스트는 가짜)
    app.state.supervisor_caller = supervisor_caller  # 감독 검토·개선안용(None이면 기본 창구, 테스트는 가짜)
    app.state.feedback_caller = feedback_caller  # 피드백 루프 응답·묶음용(#132, None이면 기본 창구, 테스트는 가짜)
    app.state.feedback_patcher = feedback_patcher  # 피드백 '패치' 반영(None이면 render.patch.propose)
    app.state.review_hooks = review_hooks  # 검토 화면 바깥 실행기(#137: instruct·patcher·ab_propose·ab_create·render_variant, 테스트·데모는 가짜)
    app.state.voice_lib = voice_lib or voices_run.VoiceLib()  # 보이스 등록·미리듣기(#140, 테스트·데모는 가짜)
    app.state.voices_staging = voices_staging  # 업로드·미리듣기 임시 폴더(None이면 시스템 임시 폴더)
    app.state.channel_paths = channel_paths  # 테스트용 {"channels": Path, "accounts": Path}
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_middleware(CORSMiddleware, allow_origins=origins if origins is not None else ORIGINS,
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type"])

    @app.exception_handler(JobError)
    async def _job_error(request: Request, err: JobError) -> JSONResponse:
        return JSONResponse({"detail": str(err)}, status_code=status_for(err))

    app.include_router(timeline_router)
    app.include_router(channels_router)
    app.include_router(inbox_router)
    app.include_router(flow_router)
    app.include_router(notes_router)
    app.include_router(supervisor_router)
    app.include_router(feedback_router)
    app.include_router(voices_router)  # /voices (#140)
    app.include_router(review_router)  # /studio/{job_id}/review (#137)
    app.include_router(wizard_router)  # /studio/{job_id}는 /studio/selection(channels) 뒤에 붙여야 한다
    app.mount("/dashboard/assets", StaticFiles(directory=DASHBOARD_DIR), name="dashboard-assets")
    app.mount("/studio/assets", StaticFiles(directory=WIZARD_DIR), name="wizard-assets")
    app.mount("/feedback/assets", StaticFiles(directory=FEEDBACK_DIR), name="feedback-assets")
    app.mount("/voices/assets", StaticFiles(directory=VOICES_DIR), name="voices-assets")
    app.mount("/review/assets", StaticFiles(directory=REVIEW_DIR), name="review-assets")
    # 위자드 생성 실행기(테스트·데모는 가짜 실행기, 진짜는 script/·render/ 함수)
    runners = dict(wizard_runners or {})
    render_inner = runners.get("render") or DEFAULT_RUNNERS["render"]
    runners["render"] = lambda ctx: review_logic.with_preview_record(  # 렌더가 끝나면 '이 영상은 리비전 N 기준' 기록(#137)
        ctx.job_id, ctx.index, None, lambda: render_inner(ctx))
    app.state.wizard_gen = Generator(app.state.bus, app.state.lock, app.state.index, runners)
    app.state.review_tasks = Tasks(app.state.bus, app.state.index)
    app.state.voice_tasks = voices_run.Tasks(app.state.bus)
    idx = app.state.index
    bus: events.Broadcaster = app.state.bus
    lock = app.state.lock

    @app.get("/health", tags=["system"])
    def health() -> Dict[str, Any]:
        return {"ok": True, "subscribers": bus.subscribers}

    # ---------- jobs ----------

    @app.get("/jobs", tags=["jobs"])
    def list_jobs(status: Optional[str] = None) -> List[Dict[str, Any]]:
        data = jobs.load_index(idx)
        return [_job_out(j, job) for j, job in sorted(data.items()) if status is None or job["status"] == status]

    @app.post("/jobs", tags=["jobs"])
    def create_job(body: JobCreate) -> Dict[str, Any]:
        with lock:
            job = jobs.create_job(body.channel, body.date, body.elements, index=idx)
            job_id = jobs.job_id_for(body.channel, body.date)
        bus.publish("job", job_id, action="created", status=job["status"])
        return _job_out(job_id, job)

    @app.get("/jobs/unfinished", tags=["jobs"])
    def unfinished(today: str) -> List[str]:
        """today(YYYY-MM-DD) 이전 날짜의 미완료 job id (전날 미완료 경고)."""
        return jobs.unfinished_jobs(today, index=idx)

    @app.get("/restyle-queue", tags=["jobs"])
    def restyle_queue() -> List[Dict[str, Any]]:
        return jobs.restyle_queue(index=idx)

    @app.get("/jobs/{job_id}", tags=["jobs"])
    def get_job(job_id: str) -> Dict[str, Any]:
        return _job_out(job_id, jobs.get_job(job_id, index=idx))

    @app.post("/jobs/{job_id}/complete", tags=["jobs"])
    def complete(job_id: str) -> Dict[str, Any]:
        with lock:
            job = jobs.complete(job_id, index=idx)
        bus.publish("job", job_id, action="completed", status=job["status"])
        return _job_out(job_id, job)

    # ---------- 요소 전이 ----------

    def _element_event(job_id: str, element: str, action: str, el: Dict[str, Any]) -> Dict[str, Any]:
        bus.publish("element", job_id, element=element, action=action, state=el["state"], round=el["round"])
        return el

    @app.post("/jobs/{job_id}/elements", tags=["elements"])
    def add_element(job_id: str, body: ElementAdd) -> Dict[str, Any]:
        with lock:
            el = jobs.add_element(job_id, body.name, index=idx)
        return _element_event(job_id, body.name, "added", el)

    @app.post("/jobs/{job_id}/elements/{element}/ready", tags=["elements"])
    def candidates_ready(job_id: str, element: str, body: Ready) -> Dict[str, Any]:
        pick = body.agent_pick.model_dump() if body.agent_pick else None
        with lock:
            el = jobs.candidates_ready(job_id, element, pick, body.reason, index=idx)
        return _element_event(job_id, element, "ready", el)

    @app.post("/jobs/{job_id}/elements/{element}/select", tags=["elements"])
    def select(job_id: str, element: str, body: Choice) -> Dict[str, Any]:
        with lock:
            el = jobs.select(job_id, element, body.model_dump(), index=idx)
        return _element_event(job_id, element, "selected", el)

    @app.post("/jobs/{job_id}/elements/{element}/reject", tags=["elements"])
    def reject_all(job_id: str, element: str, body: Reason) -> Dict[str, Any]:
        with lock:
            el = jobs.reject_all(job_id, element, body.reason, index=idx)
        return _element_event(job_id, element, "rejected", el)

    @app.post("/jobs/{job_id}/elements/{element}/new-brief", tags=["elements"])
    def new_brief(job_id: str, element: str) -> Dict[str, Any]:
        with lock:
            el = jobs.new_brief(job_id, element, index=idx)
        return _element_event(job_id, element, "new_brief", el)

    # ---------- 위자드 ----------

    @app.get("/jobs/{job_id}/wizard", tags=["wizard"])
    def get_wizard(job_id: str) -> Dict[str, Any]:
        return wizard.get_wizard(job_id, index=idx)

    @app.put("/jobs/{job_id}/wizard", tags=["wizard"])
    def set_wizard(job_id: str, body: WizardStep) -> Dict[str, Any]:
        with lock:
            out = wizard.set_step(job_id, body.step, index=idx)
        bus.publish("wizard", job_id, action="step", step=out["current"], position=out["position"])
        return out

    # ---------- 캡처 업로드 ----------

    @app.get("/jobs/{job_id}/captures", tags=["captures"])
    def list_captures(job_id: str) -> List[Dict[str, Any]]:
        return captures.list_captures(job_id, index=idx)

    @app.post("/jobs/{job_id}/captures", tags=["captures"])
    async def upload_captures(job_id: str, files: List[UploadFile] = File(...)) -> Dict[str, Any]:
        """YouTube Studio 캡처(png·jpg·webp, 파일당 10MB, 한 번에 20개). 하나라도 틀리면 아무것도 저장하지 않는다."""
        if len(files) > captures.MAX_FILES:
            raise JobError(f"캡처는 한 번에 {captures.MAX_FILES}개까지 (지금 {len(files)}개)")
        items = [{"filename": f.filename, "data": await f.read(captures.MAX_BYTES + 1)} for f in files]
        with lock:
            saved = captures.save_captures(job_id, items, index=idx)
        bus.publish("capture", job_id, action="uploaded", paths=[s["path"] for s in saved])
        return {"job_id": job_id, "saved": saved}

    # ---------- SSE ----------

    @app.get("/events", tags=["system"], response_class=StreamingResponse,
             responses={200: {"content": {"text/event-stream": {}}}})
    async def sse(request: Request, job_id: Optional[str] = None) -> StreamingResponse:
        """변경 알림 스트림(text/event-stream). job_id를 주면 그 job만. heartbeat초마다 ': ping'."""
        gen = events.stream(bus, app.state.heartbeat, job_id, request.is_disconnected)
        return StreamingResponse(gen, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app


app = create_app()


def main(argv: Optional[List[str]] = None) -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="shorts_auto studio 로컬 서버 (127.0.0.1 전용)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--demo", action="store_true", help="임시 폴더의 예시 job으로 실행(실제 media/ 안 씀)")
    args = ap.parse_args(argv)
    if not args.demo:
        uvicorn.run(app, host=HOST, port=args.port)
        return
    import demo

    tmp = Path(tempfile.mkdtemp(prefix="studio-demo-"))
    try:
        index = demo.seed(tmp / "media")
        import demo_feedback  # 데모의 피드백 루프 버튼은 가짜 호출자·가짜 패치(Claude 안 부름)
        import demo_review  # 데모의 검토 화면(#137): 가짜 렌더·해석기·B버전 만들기(FFmpeg로 작은 색 영상만)
        import demo_supervisor  # 데모의 감독 버튼은 가짜 호출자(Claude 안 부름)
        import demo_wizard  # 데모의 위자드 생성 버튼은 가짜 실행기(Claude·TTS·FFmpeg 안 부름)
        import demo_voices  # 데모의 보이스 라이브러리(#140): 가짜 등록·미리듣기, 임시 폴더의 작은 wav만

        mid = next(j for j in sorted(jobs.load_index(index)) if j.startswith("soldout-item-"))
        demo_wizard.seed(index, mid)
        demo_feedback.seed(index)
        rv = demo_review.seed(index)
        vlib = demo_voices.FakeLib(tmp / "voices", delay=1.2)
        demo_voices.seed(vlib)
        print(f"[demo] 예시 job {len(jobs.load_index(index))}개 → {index.parent}")
        print(f"[demo] http://{HOST}:{args.port}/dashboard · 위자드 http://{HOST}:{args.port}/studio/{mid}")
        print(f"[demo] 검토 화면(3지선다) http://{HOST}:{args.port}/studio/{rv}/review")
        print(f"[demo] 보이스 라이브러리 http://{HOST}:{args.port}/voices")
        print(f"[demo] 피드백 센터 http://{HOST}:{args.port}/feedback/center")
        uvicorn.run(create_app(index=index, supervisor_caller=demo_supervisor.demo_caller,
                               wizard_runners={**demo_wizard.fake_runners(), "render": demo_review.fake_render()},
                               feedback_caller=demo_feedback.demo_caller, feedback_patcher=demo_feedback.demo_patcher,
                               review_hooks=demo_review.fake_hooks(), voice_lib=vlib, voices_staging=tmp / "voices_staging"), host=HOST, port=args.port)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
