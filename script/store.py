"""script/ 입출력: 소재 읽기, job·요소 확인, plan.json 쓰기, 위자드 후보 저장 (T-09 #44),
plan·selected 읽기, 대본 후보·TTS 입력 형식 (T-10 #45).

job 상태는 studio/jobs.py, 타임라인은 studio/timeline.py API로만 바꾼다(정본 docs/production.md §3·§5).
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
import timeline as studio_timeline  # noqa: E402  (studio/timeline.py: init_timeline·get_timeline)
from job_store import CHOICE_ID_RE, JobError, media_root, write_json_atomic  # noqa: E402,F401

PLAN_SCHEMA = Path(__file__).resolve().parent / "plan.schema.json"
SCRIPT_SCHEMA = Path(__file__).resolve().parent / "script.schema.json"  # 대본 후보·selected.json (T-10)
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


_validators: Dict[Path, Draft202012Validator] = {}


def check_schema(path: Path, data: Any, label: str) -> None:
    """script/ 내부 스키마(plan·대본 후보) 검증. 어기면 첫 오류 경로와 함께 EngineError."""
    if path not in _validators:
        schema = json.loads(path.read_text(encoding="utf-8"))
        _validators[path] = Draft202012Validator(schema, format_checker=FormatChecker())
    errs = sorted(_validators[path].iter_errors(data), key=lambda e: list(e.absolute_path))
    if errs:
        where = "/".join(str(p) for p in errs[0].absolute_path) or "(root)"
        raise EngineError(f"{label} 스키마 위반 {len(errs)}건, 첫 오류 {where}: {errs[0].message}")


def validate_plan(plan: Dict[str, Any]) -> None:
    check_schema(PLAN_SCHEMA, plan, "plan")
    for key, block in plan["elements"].items():
        ids = [c["id"] for c in block["candidates"]]
        if len(ids) != len(set(ids)) or block["agent_pick"]["id"] not in ids:
            raise EngineError(f"plan {key}: 후보 id 중복이거나 1순위가 후보에 없음")


def write_plan(plan: Dict[str, Any], index: Optional[Path] = None) -> Path:
    validate_plan(plan)
    path = plan_path(plan["job_id"], index)
    write_json_atomic(path, plan)
    return path


def store_candidates(plan: Dict[str, Any], index: Optional[Path] = None,
                     keys: Optional[List[str]] = None) -> List[str]:
    """stored=True인 요소(keys가 있으면 그 plan 키만)의 후보 파일을 쓰고 후보 준비(에이전트 1순위 포함)로 넘긴다.
    저장한 요소 이름 목록."""
    job_id, done = plan["job_id"], []
    for key, block in plan["elements"].items():
        if not block["stored"] or (keys is not None and key not in keys):
            continue
        name = block["element"]
        pick = block["agent_pick"]
        write_candidates(job_id, name, {c["id"]: {"job_id": job_id, "element": name, "plan_key": key,
                                                  "agent_pick": c["id"] == pick["id"], **c}
                                        for c in block["candidates"]}, index)
        jobs.candidates_ready(job_id, name, agent_pick={"id": pick["id"], "label": pick["label"]},
                              reason=pick["reason"], index=index)
        done.append(name)
    return done


def write_candidates(job_id: str, element: str, files: Dict[str, Any], index: Optional[Path] = None) -> Path:
    """요소를 (없으면) 추가하고 후보 폴더를 비운 뒤 {파일 이름(확장자 없으면 .json): 내용}을 쓴다.
    후보 폴더에는 현재 라운드 후보만 둔다(production.md §5). 한 후보의 여러 파일은 확장자만 다르게(s1.tts.json)."""
    jobs.add_element(job_id, element, index=index)
    folder = jobs.candidates_dir(job_id, element, index)
    if folder.is_dir():
        for old in folder.iterdir():
            if old.is_file():
                old.unlink()
    for name, data in files.items():
        write_json_atomic(folder / (name if "." in name else f"{name}.json"), data)
    return folder


# ---------- 대본·타임라인 입력 (T-10, #45) ----------

def read_plan(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    path = plan_path(job_id, index)
    if not path.is_file():
        raise EngineError(f"{job_id}: {path} 없음 — 먼저 python -m script.engine plan {job_id} ...")
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_plan(data)
    return data


def read_selected(job_id: str, element: str, index: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """media/<job>/<요소>/selected.json (위자드에서 고른 후보). 없으면 None."""
    path = jobs.element_dir(job_id, element, index) / "selected.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def resolve_picks(plan: Dict[str, Any], index: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """훅·제목·상단 캡션: 사용자가 고른 selected.json이 있으면 그것(source=selected), 없으면 plan의 agent_pick."""
    out = {}
    for key, name in ELEMENTS.items():
        sel = read_selected(plan["job_id"], name, index)
        if sel and (sel.get("text") or "").strip():
            out[key] = {"id": sel.get("id") or "selected", "text": sel["text"].strip(), "source": "selected"}
            continue
        block = plan["elements"][key]
        pid = block["agent_pick"]["id"]
        cand = next((c for c in block["candidates"] if c["id"] == pid), None)
        out[key] = {"id": pid, "text": cand["text"] if cand else block["agent_pick"]["label"], "source": "agent_pick"}
    return out


def tts_settings() -> Dict[str, Any]:
    """config/tts.json의 줄 간격·배속 범위(읽기 전용). 없으면 rules 기본값."""
    from . import rules as R

    try:
        cfg = json.loads((ROOT / "config" / "tts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    sp = cfg.get("speed") or {}
    return {"gap": float((cfg.get("dual") or {}).get("gap_sec", R.LINE_GAP_S)),
            "speed_range": (float(sp.get("min", R.SPEED_RANGE[0])), float(sp.get("max", R.SPEED_RANGE[1])))}


def tts_lines(lines: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """render/tts.py --dual 입력 형식: [{"voice": "A", "text": ..., "speed"?: ...}]."""
    return [{"voice": ln["voice"], "text": ln["text"], **({"speed": ln["speed"]} if "speed" in ln else {})}
            for ln in lines]
