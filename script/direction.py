"""연출 요소 선제안 (T-10, #45): style_preferences.json → job 요소 후보 + 에이전트 1순위(first_choice).

docs/production.md §3: 6대 연출 요소 + 확장 규칙으로 추가된 항목을 모두 같은 루프(1순위 선제안 → 교체 선택 →
수락/교체 이력 RSI)에 넣는다. 목록은 코드에 두지 않고 prompts/knowledge/style_preferences.json items에서 읽는다.
- 생성 중인 요소만 후보를 낸다. 후보 준비·선택 완료는 건드리지 않고, 재생성·스타일 바꾸기(사용자가 전부 반려)는
  같은 후보를 다시 내지 않는다(새 브리프는 T-11).
- 후보 파일: media/<job>/<요소>/candidates/<option id>.json
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from . import store as S

PRESET_RELEVANT = ("subtitle_style", "subtitle_effect", "background_style")  # 채널 프리셋 색·템플릿과 맞물리는 항목


def _reason(item: Dict[str, Any], opt: Dict[str, Any], fallback: bool, preset: Dict[str, Any]) -> str:
    src = (f"style_preferences.json {item.get('id')}.first_choice = {opt['id']}({opt.get('name', opt['id'])})"
           if not fallback else f"style_preferences.json {item.get('id')}: first_choice 없음 → 첫 option {opt['id']}")
    parts = [src, f"RSI 누적 수락 {opt.get('accept', 0)}·교체 {opt.get('replace', 0)}"]
    if item.get("id") in PRESET_RELEVANT and preset:
        colors = preset.get("colors") or {}
        parts.append(f"채널 프리셋 {preset['preset_id']}({preset.get('label', '')}, 템플릿 {preset.get('template')}, "
                     f"보색 {colors.get('accent')})")
    return "; ".join(parts)


def preselect(job_id: str, items: List[Dict[str, Any]], preset: Dict[str, Any],
              index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """요소마다 {element, action: 선제안|건너뜀, pick?, why?} 목록을 돌려준다."""
    report = []
    for item in items:
        name = item["name"]
        options = [o for o in item.get("options") or [] if isinstance(o, dict) and o.get("id")]
        el = S.jobs.get_job(job_id, index)["elements"].get(name)
        state = el["state"] if el else None
        if state not in (None, S.jobs.GENERATING):
            report.append({"element": name, "action": "건너뜀", "why": f"이미 '{state}'"})
            continue
        if not options:
            report.append({"element": name, "action": "건너뜀", "why": "style_preferences에 options 없음"})
            continue
        opt = next((o for o in options if o["id"] == item.get("first_choice")), None)
        fallback = opt is None
        opt = opt or options[0]
        label = opt.get("name") or opt["id"]
        S.write_candidates(job_id, name, {o["id"]: {**o, "job_id": job_id, "element": name, "style_item": item.get("id"),
                                                    "agent_pick": o["id"] == opt["id"]} for o in options}, index)
        reason = _reason(item, opt, fallback, preset)
        S.jobs.candidates_ready(job_id, name, agent_pick={"id": opt["id"], "label": label}, reason=reason, index=index)
        report.append({"element": name, "action": "선제안", "pick": {"id": opt["id"], "label": label}, "why": reason})
    return report


def selected_direction(job: Dict[str, Any], items: List[Dict[str, Any]]) -> Dict[str, str]:
    """timeline.direction: 선택 완료된 연출 요소 이름 → 고른 후보 label."""
    out = {}
    for item in items:
        el = job["elements"].get(item["name"])
        if el and el["state"] == S.jobs.SELECTED and el.get("selected"):
            out[item["name"]] = el["selected"]["label"]
    return out
