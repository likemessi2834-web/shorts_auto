"""연출 요소 선제안 (T-10, #45): style_preferences.json → job 요소 후보 + 에이전트 1순위(first_choice).

docs/production.md §3: 6대 연출 요소 + 확장 규칙으로 추가된 항목을 모두 같은 루프(1순위 선제안 → 교체 선택 →
수락/교체 이력 RSI)에 넣는다. 목록은 코드에 두지 않고 prompts/knowledge/style_preferences.json items에서 읽는다.
- 생성 중인 요소만 후보를 낸다. 후보 준비·선택 완료는 건드리지 않고, 재생성·스타일 바꾸기(사용자가 전부 반려)는
  같은 후보를 다시 내지 않는다(새 브리프는 T-11).
- 후보 파일: media/<job>/<요소>/candidates/<option id>.json
- regenerate(): 재생성 상태(사용자가 전부 반려, #134) 요소에 반려된 1순위·이전 재생성 후보·같은 계열을 빼고
  반려 사유 키워드로 순위를 정해 새 후보 세트 + 1순위를 낸다. 규칙 기반이라 오프라인·결정적이다(Claude 호출 없음).
  기록: media/<job>/<요소>/regen_log.json (candidates/ 밖이라 반려 때 지워지지 않는다).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import brief_inputs as BI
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


# ---------- 재생성 (#134) ----------

MAX_REGEN_CANDIDATES = 3
REGEN_LOG = "regen_log.json"


class DirectionExhausted(S.JobError):
    """새로 낼 후보가 없음(남은 option이 모두 반려·소진·같은 계열). 위자드가 message를 그대로 보여 준다."""


# option id → 계열. 같은 계열은 반려 뒤 다시 내지 않는다(없는 id는 자기 자신이 계열). option의 family 필드가 우선.
FAMILY: Dict[str, str] = {
    "pop_in_scale_bounce": "bounce", "keyword_popup": "bounce", "punch_in": "zoom", "double_zoom_replay": "zoom",
    "complement_highlight": "color", "red_emotion_caption": "color", "explosion_red": "color",
    "speaker_color_split": "color", "subtitle_invert": "contrast", "desaturate": "contrast",
    "pattern_interrupt": "contrast", "transparent_dropshadow": "plain", "top_fixed_caption": "plain",
    "paren_light_note": "plain", "whoosh_pop": "light_sfx", "sound_cut": "light_sfx",
    "mood_urgent": "energetic", "mood_swell": "energetic", "mood_flutter": "light", "mood_comic": "light",
    "mood_premium": "refined", "mood_regional": "refined", "product_focus_90": "clean_bg",
    "fullscreen_100": "clean_bg", "still_chart_kenburns": "still_bg", "meme_mix_70_30": "meme_bg",
}

# option id → 성격 태그. 반려 사유 키워드 규칙이 이 태그를 당기거나 민다.
TAGS: Dict[str, set] = {
    "transparent_dropshadow": {"calm", "readable", "clean"}, "top_fixed_caption": {"calm", "readable", "clean"},
    "speaker_color_split": {"color", "readable"}, "paren_light_note": {"calm", "light"},
    "pop_in_scale_bounce": {"loud", "motion"}, "complement_highlight": {"color", "readable"},
    "subtitle_invert": {"loud", "contrast"}, "keyword_popup": {"loud", "motion"},
    "red_emotion_caption": {"loud", "color", "emotion"},
    "whoosh_pop": {"light", "calm"}, "sound_cut": {"calm", "clean"}, "explosion_red": {"loud", "emotion"},
    "mood_flutter": {"calm", "bright", "light"}, "mood_premium": {"calm", "premium"},
    "mood_urgent": {"loud", "tense"}, "mood_comic": {"bright", "light"}, "mood_regional": {"calm", "local"},
    "mood_swell": {"loud", "epic"},
    "product_focus_90": {"clean", "calm"}, "meme_mix_70_30": {"loud", "light"},
    "still_chart_kenburns": {"calm", "clean"}, "fullscreen_100": {"clean"},
    "punch_in": {"loud", "motion"}, "double_zoom_replay": {"loud", "motion"},
    "desaturate": {"calm", "contrast", "emotion"}, "callout": {"readable", "clean"},
    "pattern_interrupt": {"loud", "contrast"},
}

# (이름, 사유 정규식, 당길 태그, 밀 태그, 설명) — 반려 사유 한 건이 여러 규칙에 걸릴 수 있다.
STEER_RULES = [
    ("과함", r"시끄|거슬|정신\s*없|산만|과하|과해|자극|번잡|부담", {"calm", "clean"}, {"loud"}, "덜 튀는 쪽(차분·깔끔)"),
    ("밋밋함", r"밋밋|심심|약하|단조|지루|임팩트|평범|존재감", {"loud", "motion"}, {"calm"}, "더 강한 쪽(임팩트·움직임)"),
    ("가독성", r"안\s*(읽|보|들)|가독|읽기\s*힘|잘\s*안|작아|작다|흐리|묻힌|묻혀", {"readable", "clean"}, {"light"},
     "읽기 쉬운 쪽(가독)"),
    ("촌스러움", r"촌스|유치|싸구려|저렴|올드|구리", {"premium", "clean", "calm"}, {"bright", "light"},
     "세련된 쪽(고급·깔끔)"),
    ("무거움", r"무겁|칙칙|어둡|딱딱|진지|우울", {"bright", "light"}, {"tense", "epic"}, "밝고 가벼운 쪽"),
    ("색", r"색|컬러|빨강|빨간|보색|눈\s*아프", {"clean", "contrast"}, {"color"}, "색 대신 대비·깔끔한 쪽"),
    ("감정", r"감정|몰입|분위기|긴장|극적|드라마", {"emotion", "tense", "epic"}, set(), "감정을 살리는 쪽"),
]


def _family(opt: Dict[str, Any]) -> str:
    return opt.get("family") or FAMILY.get(opt["id"], opt["id"])


def _steer(rejections: List[str], rules=None) -> Dict[str, Any]:
    """반려 사유들 → 당김·밀침 태그 가중치와 설명. 마지막 사유는 가중치 2, 이전은 1."""
    want: Dict[str, int] = {}
    avoid: Dict[str, int] = {}
    notes: List[str] = []
    for i, text in enumerate(rejections):
        weight = 2 if i == len(rejections) - 1 else 1
        for _name, pattern, w, a, label in (rules or STEER_RULES):
            if re.search(pattern, text):
                for t in w:
                    want[t] = want.get(t, 0) + weight
                for t in a:
                    avoid[t] = avoid.get(t, 0) + weight
                if label not in notes:
                    notes.append(label)
    return {"want": want, "avoid": avoid, "notes": notes}


def _score(opt: Dict[str, Any], steer: Dict[str, Any], first_choice: Optional[str]) -> float:
    tags = TAGS.get(opt["id"], set())
    score = sum(steer["want"].get(t, 0) for t in tags) - sum(steer["avoid"].get(t, 0) for t in tags)
    score += (opt.get("accept", 0) or 0) - (opt.get("replace", 0) or 0)  # RSI 누적
    return score + (0.5 if opt["id"] == first_choice else 0)


def _log_path(job_id: str, element: str, index: Optional[Path]) -> Path:
    return S.jobs.element_dir(job_id, element, index) / REGEN_LOG


def read_regen_log(job_id: str, element: str, index: Optional[Path] = None) -> Dict[str, Any]:
    path = _log_path(job_id, element, index)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"rounds": []}


def regenerate(job_id: str, element: str, items: Optional[List[Dict[str, Any]]] = None,
               preset: Optional[Dict[str, Any]] = None, index: Optional[Path] = None,
               n: int = MAX_REGEN_CANDIDATES, rules=None) -> Dict[str, Any]:
    """재생성 상태 연출 요소 하나에 새 후보 세트 + 에이전트 1순위를 낸다 → 후보 준비.

    제외: 반려된 1순위(preselection.history 반려)와 이전 재생성 라운드에 보여 준 후보(전부 반려됨), 반려된 1순위와 같은 계열.
    순위: 반려 사유(el.rejections) 키워드 규칙(STEER_RULES, rules로 교체 가능) + RSI 누적 + first_choice.
    새 계열이 2개 미만이면 같은 계열로 보충하되 1순위는 항상 새 계열. 낼 후보가 없으면 DirectionExhausted
    (JobError 하위, 한국어 message — 위자드가 그대로 표시). items 기본값은 knowledge.style_elements(). preset은 쓰지 않음."""
    if items is None:
        from . import knowledge
        items = knowledge.style_elements()
    item = next((i for i in items if i.get("name") == element), None)
    if item is None:
        raise S.JobError(f"{element}: style_preferences에 없는 연출 요소 — 재생성 불가")
    el = S.jobs.get_job(job_id, index)["elements"].get(element)
    if el is None or el["state"] != S.jobs.REGENERATE:
        raise S.JobError(f"{element}: '{el['state'] if el else '요소 없음'}' 상태라 재생성 불가 — 모든 후보를 반려해 "
                         f"'{S.jobs.REGENERATE}'가 된 요소만")
    options = [o for o in item.get("options") or [] if isinstance(o, dict) and o.get("id")]
    by_id = {o["id"]: o for o in options}
    log = read_regen_log(job_id, element, index)
    picks = BI.rejected_option_ids(el)
    shown = [i for r in log["rounds"] for i in r["shown"]]
    rejected = list(dict.fromkeys(picks + shown))
    bad_families = {_family(by_id[i]) for i in picks if i in by_id}  # 계열은 반려된 1순위 기준(보여 준 나머지는 id만 제외)
    left = [o for o in options if o["id"] not in rejected]
    fresh = [o for o in left if _family(o) not in bad_families]
    if not fresh:
        raise DirectionExhausted(
            f"{element}: 새로 낼 후보가 없음 — 남은 option {len(left)}개는 이미 반려한 것과 같은 계열이거나 "
            f"소진됨(제외 {len(rejected)}개: {', '.join(rejected) or '없음'}). 스타일 바꾸기로 넘겨 새 option을 제안받으세요")
    steer = _steer(el["rejections"], rules)
    order = {o["id"]: k for k, o in enumerate(options)}

    def key(o):
        return (-_score(o, steer, item.get("first_choice")), order[o["id"]])

    chosen = sorted(fresh, key=key)[:n]
    filler = sorted([o for o in left if o not in fresh], key=key)[:max(0, min(n, 2) - len(chosen))]
    cands = chosen + filler
    top = chosen[0]
    label = top.get("name") or top["id"]
    parts = [f"재생성 {el['round']}회차: 반려된 {', '.join(rejected)} 제외"]
    if bad_families:
        parts.append("같은 계열(" + ", ".join(sorted(bad_families)) + ") 제외")
    last = el["rejections"][-1] if el["rejections"] else ""
    parts.append(f"반려 사유 '{last}' → " + " · ".join(steer["notes"]) + " 쪽으로" if steer["notes"]
                 else f"반려 사유 '{last}'에 규칙 키워드 없음 → RSI·카탈로그 순")
    parts.append(f"RSI 누적 수락 {top.get('accept', 0)}·교체 {top.get('replace', 0)}")
    if filler:
        parts.append(f"후보가 모자라 같은 계열 {', '.join(o['id'] for o in filler)} 보충(1순위 아님)")
    reason = "; ".join(parts)
    files = {o["id"]: {**o, "job_id": job_id, "element": element, "style_item": item.get("id"),
                       "regen_round": el["round"], "agent_pick": o["id"] == top["id"],
                       "same_family_filler": o in filler} for o in cands}
    S.write_candidates(job_id, element, files, index)
    log["rounds"].append({"round": el["round"], "shown": [o["id"] for o in cands], "pick": top["id"],
                          "rejection": last, "steer": steer["notes"], "excluded": rejected})
    S.write_json_atomic(_log_path(job_id, element, index), log)
    S.jobs.candidates_ready(job_id, element, agent_pick={"id": top["id"], "label": label}, reason=reason, index=index)
    return {"element": element, "action": "재생성", "pick": {"id": top["id"], "label": label}, "why": reason,
            "candidates": [o["id"] for o in cands], "excluded": rejected}
