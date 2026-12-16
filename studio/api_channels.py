"""채널·프리셋 스위처 HTTP 경로 (T-19, #94, FR-01, UI 1번).

- GET /channels, GET /channels/{name}/presets: config/channels.json(channels_loader)에서 읽는다.
  config/accounts.json의 내용(계정 코드·YouTube 설정)은 응답에 절대 넣지 않는다: 허용 필드만 골라 낸다.
- GET/PUT /studio/selection: 스위처에서 고른 {channel, preset}. media/studio_state.json(studio 소유)에 저장.
  없거나 지금 설정과 안 맞으면 첫 채널의 기본 프리셋. 바뀌면 SSE "selection" 이벤트.
- app.state.channel_paths({"channels": Path, "accounts": Path})로 테스트가 다른 설정을 줄 수 있다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "config"))
import channels_loader as CL  # noqa: E402
from job_store import media_root, now, read_json, write_json_atomic  # noqa: E402

router = APIRouter(tags=["channels"])

STATE_FILE = "studio_state.json"


class SelectionIn(BaseModel):
    channel: str
    preset: Optional[str] = None  # 비우면 그 채널의 기본 프리셋


def _channels(request: Request) -> List[Dict[str, Any]]:
    try:
        return CL.load_channels(**(request.app.state.channel_paths or {}))
    except (CL.ChannelConfigError, OSError, ValueError) as e:
        raise HTTPException(500, f"채널 설정을 읽지 못함: {type(e).__name__}") from e


def preset_out(p: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": p["preset_id"], "label": p.get("label"), "template": p.get("template"),
            "colors": dict(p.get("colors") or {}), "fonts": dict(p.get("fonts") or {})}


def channel_out(ch: Dict[str, Any]) -> Dict[str, Any]:
    """허용 필드만(accounts.json 유래 youtube·account_code는 제외)."""
    return {"channel_name": ch["channel_name"], "display_name": ch.get("display_name"),
            "default_preset": ch["default_preset"], "voice": ch.get("voice"), "ratio": ch.get("ratio"),
            "presets": [preset_out(p) for p in ch["presets"]]}


def _find(chs: List[Dict[str, Any]], name: str) -> Dict[str, Any]:
    for ch in chs:
        if ch["channel_name"] == name:
            return ch
    raise HTTPException(404, f"채널 없음: {name}")


def state_path(request: Request) -> Path:
    return media_root(request.app.state.index) / STATE_FILE


def current_selection(request: Request, chs: List[Dict[str, Any]]) -> Dict[str, Any]:
    saved = (read_json(state_path(request), default={}) or {}).get("selection") or {}
    for ch in chs:
        if ch["channel_name"] == saved.get("channel") and saved.get("preset") in [p["preset_id"] for p in ch["presets"]]:
            return {"channel": ch["channel_name"], "preset": saved["preset"], "saved": True}
    ch = chs[0]
    return {"channel": ch["channel_name"], "preset": ch["default_preset"], "saved": False}


@router.get("/channels")
def list_channels(request: Request) -> List[Dict[str, Any]]:
    return [channel_out(ch) for ch in _channels(request)]


@router.get("/channels/{name}/presets")
def list_presets(name: str, request: Request) -> Dict[str, Any]:
    ch = _find(_channels(request), name)
    return {"channel": name, "default_preset": ch["default_preset"], "presets": [preset_out(p) for p in ch["presets"]]}


@router.get("/studio/selection")
def get_selection(request: Request) -> Dict[str, Any]:
    return current_selection(request, _channels(request))


@router.put("/studio/selection")
def put_selection(body: SelectionIn, request: Request) -> Dict[str, Any]:
    ch = _find(_channels(request), body.channel)
    preset = body.preset or ch["default_preset"]
    if preset not in [p["preset_id"] for p in ch["presets"]]:
        raise HTTPException(422, f"{body.channel}: 프리셋 없음 {preset}")
    with request.app.state.lock:
        path = state_path(request)
        data = read_json(path, default={}) or {}
        data["selection"] = {"channel": body.channel, "preset": preset, "at": now()}
        write_json_atomic(path, data)
    request.app.state.bus.publish("selection", None, channel=body.channel, preset=preset)
    return {"channel": body.channel, "preset": preset, "saved": True}
