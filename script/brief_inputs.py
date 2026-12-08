"""스타일 바꾸기 새 브리프의 입력 모으기 (T-11, #46). 정본 규칙: docs/production.md §4.

neon이 방향을 새로 잡을 때 다시 보는 세 가지를 media/에서 읽기만 한다(쓰기 없음).
- 반려: 이 요소의 반려 사유 전체(media/index.json rejections, 모든 라운드) + 반려된 후보 문구
  (preselection.history의 '반려' 1순위 label, 마지막 plan.json 저장분 후보).
- 같은 채널 과거 선택: media/index.json에서 같은 channel의 다른 job 중 이 요소가 선택 완료인 것
  (label + selected.json 문구, 수락/교체 여부). 최근 job 먼저.
- 레퍼런스 분석: media/*/analysis/analysis.json(analyze/ 출력) 중 source.job_id(없으면 폴더 이름)가 이 job → 같은
  채널 job 순서. 지식 reference_cases 중 소재와 닮은 사례(knowledge.match_material)도 함께.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import knowledge as K
from . import rules as R
from . import store as S
from .store import EngineError

MAX_PICKS, MAX_ANALYSES, MAX_CASES, MAX_ITEMS = 8, 3, 5, 5


def _dedupe(items: List[str]) -> List[str]:
    out: List[str] = []
    for t in items:
        t = (t or "").strip()
        if t and t not in out:
            out.append(t)
    return out


def rejected_texts(element: Dict[str, Any], plan: Optional[Dict[str, Any]], plan_key: Optional[str]) -> List[str]:
    """반려된 후보 문구. plan.json 후보는 마지막 실행이 이 요소에 저장한 것(stored)일 때만 = 마지막 반려 라운드."""
    hist = (element.get("preselection") or {}).get("history") or []
    out = [ev["agent_pick"]["label"] for ev in hist if ev.get("action") == S.jobs.REJECT]
    if plan and plan_key and plan["elements"][plan_key].get("stored"):
        out += [c["text"] for c in plan["elements"][plan_key]["candidates"]]
    return _dedupe(out)


def rejected_option_ids(element: Dict[str, Any]) -> List[str]:
    """연출 요소: 라운드마다 반려된 에이전트 1순위 option id(순서 유지, 중복 없음)."""
    hist = (element.get("preselection") or {}).get("history") or []
    return _dedupe([ev["agent_pick"]["id"] for ev in hist if ev.get("action") == S.jobs.REJECT])


def _channel(job_id: str) -> str:
    return S.split_job_id(job_id)[0]


def _selected_text(sel: Optional[Dict[str, Any]]) -> str:
    if not sel:
        return ""
    if (sel.get("text") or "").strip():
        return sel["text"].strip()
    lines = [ln.get("text", "") for ln in sel.get("lines") or [] if isinstance(ln, dict)]
    return " / ".join(lines[:4])


def channel_picks(job_id: str, element: str, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """같은 채널의 다른 job에서 이 요소로 선택된 후보(최근 job 먼저)."""
    channel = _channel(job_id)
    out = []
    for jid, job in sorted(S.jobs.load_index(index).items(), reverse=True):
        el = job["elements"].get(element)
        if jid == job_id or job["channel"] != channel or not el or not el.get("selected"):
            continue
        item = {"job_id": jid, "id": el["selected"]["id"], "label": el["selected"]["label"]}
        text = _selected_text(S.read_selected(jid, element, index))
        if text and text != item["label"]:
            item["text"] = text
        hist = (el.get("preselection") or {}).get("history") or []
        if hist and hist[-1].get("action") in (S.jobs.ACCEPT, S.jobs.REPLACE):
            item["action"] = hist[-1]["action"]
        out.append(item)
    return out[:MAX_PICKS]


def favorite(picks: List[Dict[str, Any]], allowed: List[str]) -> Optional[str]:
    """채널이 가장 많이 고른 id(allowed 안에서). 없으면 None."""
    counts = Counter(p["id"] for p in picks if p["id"] in allowed)
    return counts.most_common(1)[0][0] if counts else None


def _texts(items: Any, key: str) -> List[str]:
    return [str(it[key]) for it in (items or [])[:MAX_ITEMS] if isinstance(it, dict) and it.get(key)]


def _analysis_summary(path: Path, data: Dict[str, Any], scope: str, root: Path) -> Dict[str, Any]:
    src = data.get("source") or {}
    bgm = (data.get("bgm_mood") or {}).get("segments") if isinstance(data.get("bgm_mood"), dict) else None
    out = {
        "path": path.relative_to(root).as_posix(), "scope": scope, "title": src.get("title", ""),
        "subject_area_ratio": (data.get("subject_area_ratio") or {}).get("overall"),
        "bgm": [f"{s.get('genre', '')} {'/'.join(s.get('moods') or [])}".strip() for s in (bgm or [])[:MAX_ITEMS]],
        "caption_style": _texts(data.get("caption_style_hierarchy"), "style"),
        "sfx": _texts(data.get("sfx_timeline"), "label"),
        "variations": _texts(data.get("variations"), "description"),
        "visual_notes": _texts(data.get("visual_notes"), "note"),
    }
    opinion = ((data.get("co_analysis") or {}).get("user_opinion") or {}).get("text")
    if opinion:
        out["user_opinion"] = opinion
    return out


def _owner_scope(owner: str, job_id: str, channel: str) -> Optional[str]:
    if owner == job_id:
        return "job"
    try:
        return "channel" if _channel(owner) == channel else None
    except EngineError:
        return None


def references(job_id: str, plan: Optional[Dict[str, Any]], kb, index: Optional[Path] = None) -> Dict[str, Any]:
    """{analyses: 이 job → 같은 채널 job의 analysis.json 요약, reference_cases: 소재와 닮은 지식 사례}."""
    root = S.media_root(index)
    channel = _channel(job_id)
    found = []
    for path in sorted(root.glob("*/analysis/analysis.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        owner = (data.get("source") or {}).get("job_id") or path.parent.parent.name
        scope = _owner_scope(owner, job_id, channel)
        if scope:
            found.append(_analysis_summary(path, data, scope, root))
    found.sort(key=lambda a: a["scope"] != "job")  # 안정 정렬: 이 job 분석 먼저
    cases = []
    if plan:
        for r in K.match_material(kb, S.material_text(plan["material"]))["references"][:MAX_CASES]:
            cases.append({k: r[k] for k in ("id", "name", "archetype", "retention_psychology") if k in r})
    return {"analyses": found[:MAX_ANALYSES], "reference_cases": cases}


def same_as_rejected(text: str, rejected: List[str]) -> bool:
    norm = R._norm(text)
    return bool(norm) and norm in {R._norm(t) for t in rejected}


def collect(job_id: str, element: str, el: Dict[str, Any], plan: Optional[Dict[str, Any]], kb,
            index: Optional[Path] = None, plan_key: Optional[str] = None) -> Dict[str, Any]:
    """새 브리프 입력 전체: 반려 사유·반려된 후보·같은 채널 과거 선택·레퍼런스."""
    return {"rejections": list(el["rejections"]), "rejected": rejected_texts(el, plan, plan_key),
            "channel_picks": channel_picks(job_id, element, index),
            "references": references(job_id, plan, kb, index)}
