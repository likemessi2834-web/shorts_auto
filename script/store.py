"""전개 엔진의 입출력: 소재 읽기, job·요소 확인, plan.json 쓰기, 위자드 후보 저장 (T-09, #44).

job 상태는 studio/jobs.py API로만 바꾼다(정본 docs/production.md §3·§5).
후보 파일: media/<job id>/<요소>/candidates/<후보 id>.json, 플랜: media/<job id>/plan.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "studio", ROOT / "download"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import jobs  # noqa: E402
from job_store import JobError, media_root, write_json_atomic  # noqa: E402

PLAN_SCHEMA = Path(__file__).resolve().parent / "plan.schema.json"
# plan.json 키 → media/index.json 요소 이름. 훅은 job 스키마 기본 요소, 제목·상단 캡션은 확장 요소(add_element).
ELEMENTS = {"hook": "훅", "title": "제목", "top_caption": "상단 캡션"}
WRITABLE = (jobs.GENERATING, jobs.REGENERATE)


class EngineError(RuntimeError):
    """사용자에게 그대로 보여 줄 실패(입력·상태·규칙 미충족)."""


def split_job_id(job_id: str):
    """[channel]-YYYY-MM-DD → (channel, 날짜 문자열)."""
    if not isinstance(job_id, str) or len(job_id) < 12 or job_id[-11] != "-":
        raise EngineError(f"job id 형식은 [channel]-YYYY-MM-DD: {job_id!r}")
    return job_id[:-11], job_id[-10:]


def ensure_job(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """job을 열거나(없으면 만든다) 채널 설정(config/channels.json)과 함께 돌려준다."""
    channel, day = split_job_id(job_id)
    try:
        job = jobs.create_job(channel, day, index=index)
        ch = jobs.get_channel(channel)
    except (JobError, jobs.ChannelConfigError) as e:
        raise EngineError(str(e)) from e
    return {"job": job, "channel": ch}


def element_states(job: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """plan 키 → {element, state(없으면 None), writable, rejections}."""
    out = {}
    for key, name in ELEMENTS.items():
        el = job["elements"].get(name)
        state = el["state"] if el else None
        out[key] = {"element": name, "state": state, "writable": state is None or state in WRITABLE,
                    "rejections": list(el["rejections"]) if el else []}
    return out


def load_material(text: Optional[str] = None, inbox_id: Optional[str] = None,
                  inbox_path: Optional[Path] = None) -> Dict[str, Any]:
    """자유 입력 한 줄 또는 media/inbox.json 후보(download/inbox.py 형식)를 소재로."""
    if bool(text and text.strip()) == bool(inbox_id):
        raise EngineError("소재는 --material TEXT 또는 --inbox-id ID 중 하나만 준다")
    if inbox_id:
        import inbox  # download/inbox.py
        item = next((it for it in inbox.load(inbox_path)["items"] if it.get("id") == inbox_id), None)
        if item is None:
            raise EngineError(f"인박스에 없는 소재 id: {inbox_id}")
        out = {"kind": "inbox", "id": item["id"], "title": item.get("title") or item["id"],
               "url": item.get("url") or "", "keywords": list(item.get("keywords") or [])}
        if item.get("source"):
            out["source"] = item["source"]
        return out
    from sources.common import extract_keywords  # download/sources/common.py

    t = " ".join(text.split())
    return {"kind": "text", "id": None, "title": t, "url": "", "keywords": extract_keywords(t)}


def material_text(material: Dict[str, Any]) -> str:
    return " ".join([material["title"], *material.get("keywords", [])])


def plan_path(job_id: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id / "plan.json"


_validator: Optional[Draft202012Validator] = None


def validate_plan(plan: Dict[str, Any]) -> None:
    global _validator
    if _validator is None:
        schema = json.loads(PLAN_SCHEMA.read_text(encoding="utf-8"))
        _validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errs = sorted(_validator.iter_errors(plan), key=lambda e: list(e.absolute_path))
    if errs:
        where = "/".join(str(p) for p in errs[0].absolute_path) or "(root)"
        raise EngineError(f"plan 스키마 위반 {len(errs)}건, 첫 오류 {where}: {errs[0].message}")
    for key, block in plan["elements"].items():
        ids = [c["id"] for c in block["candidates"]]
        if len(ids) != len(set(ids)) or block["agent_pick"]["id"] not in ids:
            raise EngineError(f"plan {key}: 후보 id 중복이거나 1순위가 후보에 없음")


def write_plan(plan: Dict[str, Any], index: Optional[Path] = None) -> Path:
    validate_plan(plan)
    path = plan_path(plan["job_id"], index)
    write_json_atomic(path, plan)
    return path


def store_candidates(plan: Dict[str, Any], index: Optional[Path] = None) -> List[str]:
    """stored=True인 요소의 후보 파일을 쓰고 후보 준비(에이전트 1순위 포함)로 넘긴다. 저장한 요소 이름 목록."""
    job_id, done = plan["job_id"], []
    for key, block in plan["elements"].items():
        if not block["stored"]:
            continue
        name = block["element"]
        jobs.add_element(job_id, name, index=index)
        folder = jobs.candidates_dir(job_id, name, index)
        if folder.is_dir():  # 후보 폴더에는 현재 라운드 후보만 둔다(production.md §5)
            for old in folder.iterdir():
                if old.is_file():
                    old.unlink()
        pick = block["agent_pick"]
        for cand in block["candidates"]:
            write_json_atomic(folder / f"{cand['id']}.json",
                              {"job_id": job_id, "element": name, "plan_key": key,
                               "agent_pick": cand["id"] == pick["id"], **cand})
        jobs.candidates_ready(job_id, name, agent_pick={"id": pick["id"], "label": pick["label"]},
                              reason=pick["reason"], index=index)
        done.append(name)
    return done
