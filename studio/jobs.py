"""제작 job 상태 머신: media/index.json (T-05, #32). 규칙의 정본은 docs/production.md.

요소 상태:
    생성 중 → 후보 준비 → 선택 완료
                 ↓ 모든 후보 반려(사유 필수)
               재생성 (round+1, 최대 2) → 후보 준비 → ...
                 ↓ round 2에서 또 반려
               스타일 바꾸기 (neon에게 넘김) → new_brief() → 생성 중 (round 0)
    선택 완료 → reopen() → 생성 중 (위자드 뒤로 가기로 다시 고르기, round 유지, T-20 #95)

후보 파일: media/<job id>/<요소>/candidates/<후보 id>.<확장자> (현재 라운드만)
선택 파일: media/<job id>/<요소>/selected.<확장자>

사용:
    import jobs
    jobs.create_job("discovery-shop", "2026-12-08")
    jobs.candidates_ready(job_id, "BGM", agent_pick={"id": "c1", "label": "..."})
    jobs.select(job_id, "BGM", {"id": "c2", "label": "..."})   # 교체 이력이 preselection.history에 남는다
"""
from __future__ import annotations

import shutil
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

sys.path.insert(0, str(Path(__file__).resolve().parent))
from job_store import (ROOT, JobError, check_choice, check_name, load_index, media_root,  # noqa: E402
                       now, save_index, validate, validator)

sys.path.insert(0, str(ROOT / "config"))
from channels_loader import ChannelConfigError, get_channel  # noqa: E402

GENERATING, READY, SELECTED, REGENERATE, RESTYLE = "생성 중", "후보 준비", "선택 완료", "재생성", "스타일 바꾸기"
IN_PROGRESS, DONE = "진행", "완료"
MAX_ROUND = 2
ACCEPT, REPLACE, REJECT = "수락", "교체", "반려"

# 요소 시작 목록은 schemas/job.schema.json에서 읽는다(정본 1개).
_DEFS = validator("job").schema["$defs"]
CORE_DIRECTION: List[str] = list(_DEFS["core_direction_elements"]["enum"])
BASE_ELEMENTS: List[str] = [n for n in _DEFS["job"]["properties"]["elements"]["properties"]
                            if n not in CORE_DIRECTION]
DEFAULT_ELEMENTS: List[str] = BASE_ELEMENTS + CORE_DIRECTION

Day = Union[date, str]


def is_direction(element: str) -> bool:
    """6대 연출 요소 + 새로 발굴된 요소 = 기본 요소(훅·대본·음성·영상 소스)가 아닌 모든 요소."""
    return element not in BASE_ELEMENTS


def _day(day: Day) -> date:
    if isinstance(day, date):
        return day
    try:
        return date.fromisoformat(day)
    except (TypeError, ValueError) as e:
        raise JobError(f"날짜는 YYYY-MM-DD 형식이어야 함: {day!r}") from e


def job_date(job_id: str) -> date:
    return _day(job_id[-10:])


def _check_ids(data: Dict[str, Any]) -> None:
    """job id = [channel]-YYYY-MM-DD 이고 channel 필드가 접두와 같아야 한다."""
    for job_id, job in data.items():
        if job_id != f"{job.get('channel')}-{job_id[-10:]}":
            raise JobError(f"job id {job_id}의 접두가 channel {job.get('channel')!r}와 다름")


def _commit(data: Dict[str, Any], index: Optional[Path], files=None) -> None:
    """검증 → 파일 정리 → index 원자적 쓰기. 검증에 실패하면 파일도 건드리지 않는다."""
    _check_ids(data)
    validate("job", data)
    if files:
        files()
    save_index(data, index)


def _job(data: Dict[str, Any], job_id: str, writable: bool = True) -> Dict[str, Any]:
    if job_id not in data:
        raise JobError(f"job 없음: {job_id}")
    if writable and data[job_id]["status"] == DONE:
        raise JobError(f"{job_id}: 완료된 job은 바꿀 수 없음")
    return data[job_id]


def _element(job: Dict[str, Any], job_id: str, element: str) -> Dict[str, Any]:
    if element not in job["elements"]:
        raise JobError(f"{job_id}: 요소 없음: {element}")
    return job["elements"][element]


def _require(el: Dict[str, Any], element: str, action: str, *allowed: str) -> None:
    if el["state"] not in allowed:
        raise JobError(f"잘못된 전이: {element}이(가) '{el['state']}' 상태라 {action} 불가 "
                       f"(가능한 상태: {', '.join(allowed)})")


def _new_element() -> Dict[str, Any]:
    return {"state": GENERATING, "round": 0, "rejections": []}


# ---------- 경로와 후보 파일 ----------

def element_dir(job_id: str, element: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id / check_name("요소", element)


def candidates_dir(job_id: str, element: str, index: Optional[Path] = None) -> Path:
    """생성 단계는 후보를 여기에 <후보 id>.<확장자>로 쓴다. 라운드·날짜는 이름에 넣지 않는다."""
    return element_dir(job_id, element, index) / "candidates"


def _split(name: str):
    stem, _, ext = name.partition(".")
    return stem, ext


def _clear(folder: Path) -> None:
    if not folder.is_dir():
        return
    for p in folder.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()


def _promote(el_dir: Path, choice_id: str) -> None:
    """candidates/<id>.* → selected.*, 이전 selected.*는 지우고 후보 폴더는 비운다."""
    for old in el_dir.glob("selected.*"):
        old.unlink()
    cand = el_dir / "candidates"
    if cand.is_dir():
        for p in cand.iterdir():
            stem, ext = _split(p.name)
            if p.is_file() and stem == choice_id:
                p.replace(el_dir / (f"selected.{ext}" if ext else "selected"))
    _clear(cand)


# ---------- job ----------

def get_job(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    return _job(load_index(index), job_id, writable=False)


def job_id_for(channel: str, day: Day) -> str:
    return f"{channel}-{_day(day).isoformat()}"


def create_job(channel: str, day: Day, elements: Optional[List[str]] = None,
               index: Optional[Path] = None) -> Dict[str, Any]:
    """[channel]-YYYY-MM-DD job 생성. 이미 있으면 그대로 돌려준다(중복 생성 없음)."""
    try:
        get_channel(channel)
    except ChannelConfigError as e:
        raise JobError(f"config/channels.json에 없는 채널: {channel!r}") from e
    job_id = job_id_for(channel, day)
    data = load_index(index)
    if job_id in data:
        return data[job_id]
    names = DEFAULT_ELEMENTS if elements is None else list(elements)
    data[job_id] = {"channel": channel, "status": IN_PROGRESS,
                    "elements": {check_name("요소", n): _new_element() for n in names}}
    _commit(data, index)
    return data[job_id]


def add_element(job_id: str, element: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """새로 발굴된 연출 요소 추가(production.md §3 확장 규칙). 이미 있으면 그대로."""
    data = load_index(index)
    job = _job(data, job_id)
    if element not in job["elements"]:
        job["elements"][check_name("요소", element)] = _new_element()
        _commit(data, index)
    return job["elements"][element]


def complete(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """업로드까지 끝난 job을 완료로. 이미 완료면 그대로."""
    data = load_index(index)
    job = _job(data, job_id, writable=False)
    if job["status"] != DONE:
        job["status"] = DONE
        _commit(data, index)
    return job


def unfinished_jobs(today: Day, index: Optional[Path] = None) -> List[str]:
    """오늘 이전 날짜의 미완료 job id (FR-03 우선 보고용), 날짜·id 순."""
    t = _day(today)
    data = load_index(index)
    ids = [j for j, job in data.items() if job["status"] != DONE and job_date(j) < t]
    return sorted(ids, key=lambda j: (job_date(j), j))


# ---------- 요소 전이 ----------

def candidates_ready(job_id: str, element: str, agent_pick: Optional[Dict[str, str]] = None,
                     reason: Optional[str] = None, index: Optional[Path] = None) -> Dict[str, Any]:
    """생성 중/재생성 → 후보 준비. 연출 요소는 에이전트 1순위(agent_pick)가 필수."""
    pick = check_choice(agent_pick, "agent_pick") if agent_pick is not None else None
    data = load_index(index)
    el = _element(_job(data, job_id), job_id, element)
    pre = el.get("preselection", {})
    if el["state"] == READY and pre.get("agent_pick") == pick and pre.get("reason") == reason:
        return el
    _require(el, element, "후보 준비", GENERATING, REGENERATE)
    if pick is None and is_direction(element):
        raise JobError(f"{element}은(는) 연출 요소라 에이전트 1순위(agent_pick)가 필요함")
    el["state"] = READY
    if pick is not None:
        pre = el.setdefault("preselection", {"agent_pick": pick})
        pre["agent_pick"] = pick
        if reason:
            pre["reason"] = reason
        else:
            pre.pop("reason", None)
    _commit(data, index)
    return el


def select(job_id: str, element: str, choice: Dict[str, str],
           index: Optional[Path] = None) -> Dict[str, Any]:
    """후보 준비 → 선택 완료. 선제안이 있으면 수락/교체 이력(RSI)을 남기고 selected.*만 남긴다."""
    choice = check_choice(choice)
    data = load_index(index)
    el = _element(_job(data, job_id), job_id, element)
    if el["state"] == SELECTED and el.get("selected") == choice:
        return el
    _require(el, element, "선택", READY)
    pre = el.get("preselection")
    if pre:
        pick = pre["agent_pick"]
        event = {"round": el["round"], "agent_pick": pick,
                 "action": ACCEPT if choice["id"] == pick["id"] else REPLACE}
        if event["action"] == REPLACE:
            event["chosen"] = choice
        event["at"] = now()
        pre.setdefault("history", []).append(event)
    el["state"], el["selected"] = SELECTED, choice
    el_dir = element_dir(job_id, element, index)
    _commit(data, index, files=lambda: _promote(el_dir, choice["id"]))
    return el


def reject_all(job_id: str, element: str, reason: str,
               index: Optional[Path] = None) -> Dict[str, Any]:
    """후보 준비에서 모든 후보 반려 → 재생성(round+1). round 2에서 또 반려하면 스타일 바꾸기.
    에이전트 1순위가 있는 연출 요소는 1순위도 함께 반려된 것이라 '반려' 이력(RSI)을 남긴다."""
    if not isinstance(reason, str) or not reason.strip():
        raise JobError("반려 사유가 필요함")
    reason = reason.strip()
    data = load_index(index)
    el = _element(_job(data, job_id), job_id, element)
    if el["state"] in (REGENERATE, RESTYLE) and el["rejections"][-1:] == [reason]:
        return el  # 같은 반려를 다시 보낸 경우: 중복 기록하지 않는다
    _require(el, element, "반려", READY)
    pre = el.get("preselection")
    if pre:
        pre.setdefault("history", []).append(
            {"round": el["round"], "agent_pick": pre["agent_pick"], "action": REJECT, "at": now()})
    el["rejections"].append(reason)
    if el["round"] < MAX_ROUND:
        el["round"] += 1
        el["state"] = REGENERATE
    else:
        el["state"] = RESTYLE
    cand = candidates_dir(job_id, element, index)
    _commit(data, index, files=lambda: _clear(cand))
    return el


def new_brief(job_id: str, element: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """neon이 스타일 바꾸기 요소에 새 브리프를 쓰면 round 0, 생성 중으로 다시 시작.
    반려 사유와 선제안 이력은 학습 데이터라 지우지 않는다."""
    data = load_index(index)
    el = _element(_job(data, job_id), job_id, element)
    _require(el, element, "새 브리프", RESTYLE)
    el["state"], el["round"] = GENERATING, 0
    _commit(data, index)
    return el


def reopen(job_id: str, element: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """위자드 뒤로 가기로 고른 요소를 바꿀 때(T-20, #95): 선택 완료 → 생성 중(라운드 유지).
    selected 기록은 빼고 이전 선택은 돌려준다(위자드가 바뀌었는지 비교해 뒤 단계 재확인 표시에 쓴다).
    selected.* 파일은 새 선택이 promote될 때 바뀐다. 선제안 이력·반려 사유는 그대로 둔다."""
    data = load_index(index)
    el = _element(_job(data, job_id), job_id, element)
    if el["state"] == GENERATING and "selected" not in el:
        return el
    _require(el, element, "다시 고르기", SELECTED)
    el["state"] = GENERATING
    el.pop("selected", None)
    _commit(data, index)
    return el


def restyle_queue(index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """neon이 볼 스타일 바꾸기 대기 목록: job id, 요소, 반려 사유 전체."""
    out = []
    for job_id, job in sorted(load_index(index).items()):
        for name, el in job["elements"].items():
            if job["status"] != DONE and el["state"] == RESTYLE:
                out.append({"job_id": job_id, "element": name, "rejections": list(el["rejections"])})
    return out
