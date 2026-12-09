"""패치 op 표(데이터): 표준 편집 용어(docs/04 §1) → timeline op + params 규격, 그리고 op 1건 검사 (T-17, #92).

- TERMS: 표준 용어·별칭 → op id. 정본 용어는 schemas/timeline.schema.json op title과 같다(테스트로 맞춘다).
- OPS: op id → {"params": {이름: 규격}, "span": 기본 길이(초), "start": 기본 시작}. params 규격 문서는 render/PATCH_OPS.md.
  규격: type(number·int·str·enum·ref), min/max, choices, default, required. ref = 타임라인의 scene/line/caption id.
- DECISIONS: 패치 결정 용어(승인/수정/거부, Revoke·Rollback) → 엔진 명령. 편집 op가 아니다.
- NOT_EDITS: 타임라인 edit로 만들지 않는 op(B버전 생성은 script/abtest.py, 패치 결정은 DECISIONS).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from .common import settings

_SPEED = settings("speed")


def _num(lo=None, hi=None, default=None, required=False, kind="number"):
    spec: Dict[str, Any] = {"type": kind}
    for k, v in (("min", lo), ("max", hi), ("default", default)):
        if v is not None:
            spec[k] = v
    if required:
        spec["required"] = True
    return spec


def _str(required=False, default=None):
    spec: Dict[str, Any] = {"type": "str"}
    if required:
        spec["required"] = True
    if default is not None:
        spec["default"] = default
    return spec


def _enum(*choices, default=None):
    return {"type": "enum", "choices": list(choices), **({"default": default} if default is not None else {})}


# op id → 규격. 범위·기본값은 docs/04 §1 표의 숫자(예: 펀치인 15~25%, 휴지 0.3~0.5초, 배속 0.95~1.18x)를 따르고,
# params 이름은 비전문가 지시 40선 검수표(media/gemini/t17_patch_cases.md, 2026-12-09)를 초안으로 삼았다.
# 이미 다른 모듈이 읽는 이름은 그대로 둔다: speed_adjust.speed(render/voice_track), motion_card.kind(render/compose_plan).
# start/span: 기본 시작·길이("all" = 영상 끝까지). span_param: 그 params 값을 길이로 쓴다. need_one: 그중 하나는 필수.
OPS: Dict[str, Dict[str, Any]] = {
    # A. 컷 & 리듬
    "jump_cut": {"start": 0.0, "span": "all", "params": {"min_silence_sec": _num(0.1, 2.0, 0.25)}},
    "fast_cut": {"params": {"cut_interval_sec": _num(0.5, 1.5, 0.8), "cut_count": _num(1, 10, kind="int")}},
    "pattern_interrupt": {"params": {"interval_sec": _num(1, 30, 5), "count": _num(1, 10, kind="int"),
                                     "mode": _enum("zoom", "sfx", "transition", "zoom_sfx", default="zoom")}},
    "match_cut": {"params": {"to_target": {"type": "ref", "required": True}, "from_target": {"type": "ref"}}},
    "before_after_split": {"params": {"layout": _enum("top_bottom", "left_right", default="top_bottom"),
                                      "before": _str(), "after": _str()}},
    # B. 카메라 & 모션
    "punch_in": {"span": 0.6, "params": {"scale_pct": _num(15, 25, 20)}},
    "zoom_out": {"span": 0.4, "params": {"easing": _enum("smooth", "linear", default="smooth")}},
    "b_roll": {"need_one": ("source", "clip_topic"), "params": {"source": _str(), "clip_topic": _str()}},
    "callout": {"span": 1.5, "params": {"shape": _enum("circle", "arrow", "box", "circle_arrow", default="circle"),
                                        "target_text": _str(), "color": _str()}},
    "motion_card": {"params": {"kind": _enum("rank_countdown", "comparison_table", "chart", "counter", "text",
                                             default="text"),
                               "text": _str(), "from": _num(kind="int"), "to": _num(kind="int")}},
    "pop_in_bounce": {"start": 0.0, "span": "all",
                      "params": {"trigger": _enum("caption_change", "once", default="caption_change"),
                                 "amp_pct": _num(1, 10, 4)}},
    # C. 자막 & 타이포
    "top_caption": {"start": 0.0, "span": "all", "params": {"text": _str(required=True),
                                                           "word_count": _num(1, 10, kind="int")}},
    "accent_color": {"params": {"text": _str(required=True), "preset": _str()}},
    "caption_invert": {"params": {}},
    "keyword_popup": {"span": 1.0, "params": {"text": _str(required=True),
                                              "position": _enum("center", "top", "bottom", default="center")}},
    # D. 음향 & 보이스
    "voice_switch": {"params": {"voice": _enum("A", "B", default="B")}},
    "pause_insert": {"params": {"duration_sec": _num(0.3, 0.5, 0.4)}},
    "speed_adjust": {"params": {"speed": _num(_SPEED.get("min", 0.95), _SPEED.get("max", 1.18), required=True)}},
    "ducking": {"start": 0.0, "span": "all", "params": {"gain_db": _num(-30, -3, -14)}},
    "whoosh_pop": {"params": {"sound": _enum("whoosh", "pop", default="pop"),
                              "transition_sfx": _enum("whoosh", "pop", "none"),
                              "number_sfx": _enum("whoosh", "pop", "none")}},
    "sound_cut": {"span_param": "duration_sec", "params": {"duration_sec": _num(0.2, 1.0, 0.5)}},
    # E. 스토리·쇼핑 전환
    "hook_swap": {"start": 0.0, "span": 2.0, "params": {"candidate_index": _num(1, 10, kind="int", required=True),
                                                       "hook_type": _str()}},
    "soft_bridge": {"params": {"text": _str(), "bridge_style": _str()}},
    "social_proof_badge": {"span_param": "duration_sec",
                           "params": {"badge_type": _enum("review_rating", "sales_count", "other",
                                                          default="review_rating"),
                                      "text": _str(), "duration_sec": _num(1, 5, 2.0),
                                      "position": _enum("top_right", "top_left", "bottom", default="top_right")}},
}

NOT_EDITS = {"ab_variant": "B버전 생성은 타임라인 패치가 아님 — python -m script.abtest (ab_test.schema.json)",
             "patch_decision": "승인/수정/거부는 편집이 아님 — python -m render.patch approve|revise|reject"}

# 표준 용어(정본 = 스키마 title) + 자주 쓰는 별칭 → op id. 띄어쓰기·대소문자는 normalize_term이 무시한다.
TERMS: Dict[str, str] = {
    "점프 컷": "jump_cut", "패스트 컷": "fast_cut", "패턴 인터럽트": "pattern_interrupt", "매치 컷": "match_cut",
    "비포/애프터 분할": "before_after_split", "비포애프터": "before_after_split",
    "펀치인 (줌인)": "punch_in", "펀치인": "punch_in", "줌인": "punch_in", "줌아웃": "zoom_out",
    "B-roll 삽입": "b_roll", "B-roll": "b_roll", "비롤": "b_roll", "콜아웃 강조": "callout", "콜아웃": "callout",
    "모션 카드": "motion_card", "팝인 / 스케일 바운스": "pop_in_bounce", "팝인": "pop_in_bounce",
    "스케일 바운스": "pop_in_bounce",
    "상단 고정 캡션": "top_caption", "상단 캡션": "top_caption", "보색 강조": "accent_color",
    "자막 반전": "caption_invert", "키워드 팝업": "keyword_popup",
    "보이스 변주": "voice_switch", "휴지 삽입": "pause_insert", "휴지": "pause_insert", "속도 조절": "speed_adjust",
    "배속": "speed_adjust", "덕킹 (Ducking)": "ducking", "덕킹": "ducking", "Ducking": "ducking",
    "후쉬 / 팝": "whoosh_pop", "후쉬": "whoosh_pop", "사운드 컷": "sound_cut",
    "초두 훅 교체": "hook_swap", "훅 교체": "hook_swap", "소프트 브릿지": "soft_bridge",
    "사회적 증거 배지": "social_proof_badge", "리뷰 배지": "social_proof_badge",
    "A/B 버전(B) 생성": "ab_variant", "B버전": "ab_variant", "승인 / 수정 / 거부": "patch_decision",
}

DECISIONS: Dict[str, str] = {"승인": "approve", "수정": "revise", "거부": "reject", "Revoke": "reject",
                             "Rollback": "reject", "롤백": "reject", "복원": "reject"}


class PatchError(ValueError):
    """패치 지시·op·상태가 규칙에 맞지 않음."""


def normalize_term(term: str) -> str:
    return "".join(str(term).split()).lower()


_LOOKUP = {normalize_term(k): v for k, v in TERMS.items()}


def resolve_term(term: str) -> str:
    """표준 용어·별칭·op id → op id. 편집이 아닌 op(B버전·패치 결정)와 모르는 용어는 PatchError."""
    op = term if term in OPS or term in NOT_EDITS else _LOOKUP.get(normalize_term(term))
    if op is None:
        raise PatchError(f"모르는 표준 용어: {term!r} (python -m render.patch terms 로 목록 확인)")
    if op in NOT_EDITS:
        raise PatchError(f"{term}: {NOT_EDITS[op]}")
    return op


def _check_value(op: str, name: str, spec: Dict[str, Any], v: Any, refs: set) -> Any:
    kind = spec["type"]
    where = f"{op}.params.{name}"
    if kind in ("number", "int"):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (kind == "int" and int(v) != v):
            raise PatchError(f"{where}: {'정수' if kind == 'int' else '숫자'}여야 함 ({v!r})")
        v = int(v) if kind == "int" else v
        if ("min" in spec and v < spec["min"]) or ("max" in spec and v > spec["max"]):
            raise PatchError(f"{where}: {v}는 범위 {spec.get('min')}~{spec.get('max')} 밖")
    elif kind == "enum":
        if v not in spec["choices"]:
            raise PatchError(f"{where}: {v!r}는 {spec['choices']} 중 하나여야 함")
    elif kind == "ref":
        if v not in refs:
            raise PatchError(f"{where}: 타임라인에 없는 id {v!r}")
    elif not isinstance(v, str) or not v.strip():
        raise PatchError(f"{where}: 빈 문자열은 안 됨")
    return v


def check_params(op: str, params: Optional[Dict[str, Any]], refs: set, partial: bool = False) -> Dict[str, Any]:
    """op params 검사. 모르는 이름·범위 밖·필수 누락은 PatchError. 새 edit면 기본값을 채우고,
    partial(기존 edit 수정)이면 준 값만 검사한다."""
    specs = OPS[op]["params"]
    params = dict(params or {})
    unknown = sorted(set(params) - set(specs))
    if unknown:
        raise PatchError(f"{op}: 모르는 params {unknown} (가능: {sorted(specs) or '없음'})")
    out = {}
    for name, spec in specs.items():
        if name in params:
            out[name] = _check_value(op, name, spec, params[name], refs)
        elif partial:
            continue
        elif spec.get("required"):
            raise PatchError(f"{op}: params.{name} 필요")
        elif "default" in spec:
            out[name] = spec["default"]
    if not partial and missing(op, out):
        raise PatchError(f"{op}: params {' 또는 '.join(missing(op, out))} 중 하나 필요")
    return out


def missing(op: str, params: Optional[Dict[str, Any]]) -> list:
    """새 edit에 빠진 필수 params 이름(need_one이면 후보 이름들)."""
    params = params or {}
    spec = OPS[op]
    out = [n for n, s in spec["params"].items() if s.get("required") and n not in params]
    if spec.get("need_one") and not any(n in params for n in spec["need_one"]):
        out += list(spec["need_one"])
    return out


# ---- 되묻기(needs clarification): 모호한 지시는 추측하지 않는다 ----

SLOWER_WORDS = ("늦춰", "늦게", "느리게", "천천히")
FASTER_WORDS = ("빠르게", "빨리", "높여")


def _current_speed(tl: Dict[str, Any], target: Optional[str]) -> float:
    hit = [e for e in tl.get("edits", []) if e["op"] == "speed_adjust" and target and e.get("target") == target]
    return float((hit[-1].get("params") or {}).get("speed", 1.0)) if hit else 1.0


def questions(item: Dict[str, Any], tl: Dict[str, Any], instruction: str = "") -> list:
    """패치 op 1건에서 사용자에게 되물어야 할 것(없으면 []). 후보 op가 여럿, 시작 시각·필수 값 누락,
    지시 방향과 값이 어긋남(예: '늦춰'인데 배속 > 지금 배속). 잘못된 값(범위 밖)은 되묻지 않고 거부한다."""
    names = item.get("op", item.get("term"))
    if isinstance(names, (list, tuple)):
        if len(names) != 1:
            return [f"어느 편집으로 할지 골라 주세요: {', '.join(map(str, names))}"]
        names = names[0]
    if names is None or item.get("action", "add") != "add":
        return []
    op = resolve_term(names)
    spec, qs = OPS[op], []
    if "start" not in item and "start" not in spec:
        qs.append(f"{op}: 몇 초부터 적용할까요? (start)")
    qs += [f"{op}: params.{n} 값을 알려 주세요" for n in missing(op, item.get("params"))]
    speed = (item.get("params") or {}).get("speed")
    if op == "speed_adjust" and isinstance(speed, (int, float)):
        now = _current_speed(tl, item.get("target"))
        if any(w in instruction for w in SLOWER_WORDS) and speed > now:
            qs.append(f"'늦춰'라고 했지만 {speed}배속은 지금({now}배속)보다 빠름 — 늦출지({now}배속 미만) 빠르게 할지 확인")
        elif any(w in instruction for w in FASTER_WORDS) and speed < now:
            qs.append(f"'빠르게'라고 했지만 {speed}배속은 지금({now}배속)보다 느림 — 어느 쪽인지 확인")
    return qs
