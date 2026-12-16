"""순차 위자드 진행 위치 저장소 (T-18, #93). 위자드 화면·로직은 T-20이 만든다.

- 단계 = job의 연출 요소(jobs.is_direction) 순서. 기본은 6대 연출 요소
  (자막 스타일 → 자막 효과 → 효과음 → BGM → 배경 스타일 → 화면 효과), 새로 발굴된 연출 요소는 뒤에 붙는다.
- 위치만 저장한다: media/<job id>/wizard.json = {"step": <요소 이름>, "updated_at": <ISO>}.
  요소 상태(후보 준비·선택 완료 등)는 media/index.json(jobs.py)이 정본이라 여기에 복사하지 않는다.
  index.json 스키마(schemas/, 잠금)를 바꾸지 않으려고 따로 둔다.
- 저장한 위치가 없거나 더 이상 단계가 아니면, 아직 선택 완료가 아닌 첫 단계(모두 끝났으면 마지막)를 현재로 본다.
- 뒤로 가기 = 이전 단계로 set_step. 앞으로는 앞 단계가 모두 선택 완료인 첫 단계까지만(건너뛰기 409, T-20 #95).
- 전체 순차 위자드(소재 → 기획 → 훅·대본 → 음성 → 연출 → 렌더)는 wizard_flow.py. 같은 wizard.json에
  "step" 외에 "stale"(다시 확인할 단계)·"reopened"(다시 고르는 단계의 이전 선택)를 더 둔다 — 여기서 지우지 않는다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
from job_store import JobError, media_root, now, read_json, write_json_atomic  # noqa: E402


def wizard_path(job_id: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id / "wizard.json"


def steps(job: Dict[str, Any]) -> List[str]:
    return [name for name in job["elements"] if jobs.is_direction(name)]


def get_wizard(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """{"steps": [{"element", "state", "selected"?}], "current": 이름|None, "position": 0부터, "total"}"""
    job = jobs.get_job(job_id, index)
    names = steps(job)
    saved = (read_json(wizard_path(job_id, index)) or {}).get("step")
    if saved in names:
        current = saved
    else:
        pending = [n for n in names if job["elements"][n]["state"] != jobs.SELECTED]
        current = pending[0] if pending else (names[-1] if names else None)
    out_steps = []
    for n in names:
        el = job["elements"][n]
        s = {"element": n, "state": el["state"]}
        if "selected" in el:
            s["selected"] = el["selected"]
        out_steps.append(s)
    return {"steps": out_steps, "current": current,
            "position": names.index(current) if current is not None else None, "total": len(names)}


def set_step(job_id: str, step: str, index: Optional[Path] = None) -> Dict[str, Any]:
    job = jobs.get_job(job_id, index)
    if job["status"] == jobs.DONE:
        raise JobError(f"{job_id}: 완료된 job은 바꿀 수 없음")
    names = steps(job)
    if step not in names:
        raise JobError(f"위자드 단계가 아님: {step!r} (가능: {', '.join(names)})")
    pending = [n for n in names if job["elements"][n]["state"] != jobs.SELECTED]
    if pending and names.index(step) > names.index(pending[0]):
        raise JobError(f"건너뛰기 불가: {step} 앞에 선택 완료가 아닌 단계가 있음({pending[0]})")
    update_state(job_id, index, step=step)
    return get_wizard(job_id, index)


def read_state(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    return read_json(wizard_path(job_id, index)) or {}


def update_state(job_id: str, index: Optional[Path] = None, **fields: Any) -> Dict[str, Any]:
    """wizard.json의 다른 키(stale·reopened 등)는 두고 주어진 키만 바꾼다. 값이 None이면 키를 지운다."""
    state = read_state(job_id, index)
    for k, v in fields.items():
        if v is None:
            state.pop(k, None)
        else:
            state[k] = v
    state["updated_at"] = now()
    write_json_atomic(wizard_path(job_id, index), state)
    return state
