"""제작 흐름 대시보드 HTTP 경로 (#126). 계산은 flow.py, 화면은 static/dashboard/.

- GET /flow/jobs/{job_id}: 노드 11개의 상태(대기·진행·완료·오류·준비 중)·시각·상세. 없는 job → 404.
- GET /flow/overview?limit=20: 최근 job이 노드마다 몇 개, 지금 어디에 머무는지.
- GET /dashboard: n8n 스타일 노드 화면(정적 HTML·CSS·JS, 빌드·CDN 없음). /dashboard/assets/*는 server.py가 붙인다.
모두 읽기 전용이다. 화면은 GET /events(SSE)를 구독해 바뀐 job만 다시 읽는다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow  # noqa: E402

DASHBOARD_DIR = Path(__file__).resolve().parent / "static" / "dashboard"

router = APIRouter(tags=["flow"])


@router.get("/flow/jobs/{job_id}")
def job_flow(job_id: str, request: Request) -> Dict[str, Any]:
    """job 하나가 지나온 노드와 상태·시각·결과물(media 기준 상대 경로)."""
    return flow.job_flow(job_id, request.app.state.index)


@router.get("/flow/overview")
def overview(request: Request, limit: int = 20) -> Dict[str, Any]:
    """최근 job(날짜 내림차순 limit개)의 노드별 상태 개수와 머무는 노드."""
    return flow.overview(request.app.state.index, limit)


@router.get("/dashboard", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(DASHBOARD_DIR / "index.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache"})
