"""전개 플랜 요청문과 응답 JSON 스키마 (T-09, #44).

지식 목록(구조·트리거·어휘·레퍼런스·금지어)은 여기에 적지 않고 prompts/knowledge/에서 읽어 요청문에 싣는다.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List


SYSTEM = """너는 한국어 유튜브 쇼츠 전개 설계자다. 소재 하나로 전개 플랜(JSON)을 만든다.
규칙(docs/01 §2, docs/05 §3~4):
- 전개 구조는 structure_candidates 중 하나만 고른다(힌트 점수는 참고, 소재에 가장 맞는 것). beats는 고른 구조의
  beat id를 순서대로 빠짐없이 쓰고 다른 beat를 만들지 않는다. start_s·end_s는 초 단위 시간 계획, summary는 그 구간 내용.
- 랭킹 구조: Build 구간 없음. 0~2초 기준·훅 직후 3초부터 카운트다운, 선정 기준 1줄은 순위 전환 중 약 1초.
- 훅(0~2초, 시스템 1): 주제 명확성 + 호기심 공백. 상투적 인사(안녕하세요·여러분 등)로 시작 금지.
  trigger_ids에는 실제로 쓴 hook_triggers id를 적는다.
- 제목: 핵심 키워드 + 후킹 어휘 − TMI. 공백 제외 글자 수 범위(title_rule)를 지키고 홀수 길이를 우선한다.
- 상단 캡션(핵심 카피): 기본 단어 수(caption_rule.default_words)를 지킨다. 바꿀 때만 variation_basis를
  keyword(variation_ref = 캡션에 들어간 핵심 키워드) 또는 reference(variation_ref = reference_cases id)로 하고
  variation_reason에 이유를 쓴다. 기본 단어 수면 basis=none, ref·reason은 빈 문자열.
- persona_bundle: 소재·주제 ↔ 전개 구조 ↔ 보이스 음색 ↔ 말끝 억양을 하나의 세트로 추천한다.
  voice_mode는 single(기본) 또는 dual(Voice A 메인 + Voice B 해설)이며 dual이면 reason에 이유를 쓴다.
- picks: 훅·제목·상단 캡션 각각 1순위 후보의 index(0부터, 네가 낸 목록 기준)와 이유.
- avoid_words에 있는 단어는 쓰지 않는다. 사실이 아닌 내용을 지어내지 않는다.
- previous_rejections는 사용자가 지난 후보를 반려한 사유다. 같은 문제를 반복하지 않는다.
- problems_last_time이 있으면 지난 응답이 코드 규칙에서 걸린 이유다. 모두 고쳐서 다시 낸다."""


def _obj(props: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


S, N = {"type": "string"}, {"type": "number"}


def response_schema(structure_ids: List[str], trigger_ids: List[str]) -> Dict[str, Any]:
    pick = _obj({"index": {"type": "integer"}, "reason": S})
    return _obj({
        "structure_id": {"type": "string", "enum": list(structure_ids)},
        "structure_reason": S,
        "beats": {"type": "array", "items": _obj({"id": S, "name": S, "start_s": N, "end_s": N, "summary": S})},
        "persona_bundle": _obj({"topic": S, "voice_timbre": S, "prosody": S,
                                "voice_mode": {"type": "string", "enum": ["single", "dual"]}, "reason": S}),
        "hooks": {"type": "array", "items": _obj({
            "text": S, "trigger_ids": {"type": "array", "items": {"type": "string", "enum": list(trigger_ids)}},
            "reason": S})},
        "titles": {"type": "array", "items": _obj({"text": S, "keyword": S, "hook_word": S, "reason": S})},
        "top_captions": {"type": "array", "items": _obj({
            "text": S, "variation_basis": {"type": "string", "enum": ["none", "keyword", "reference"]},
            "variation_ref": S, "variation_reason": S})},
        "picks": _obj({"hook": pick, "title": pick, "top_caption": pick}),
    })


def _brief(item: Dict[str, Any], *keys: str) -> Dict[str, Any]:
    return {k: item[k] for k in ("id", "name", "description") + keys if k in item}


def user_message(ctx: Dict[str, Any], problems: List[str]) -> str:
    """ctx: engine.build_context() 결과. problems: 재요청 사유(첫 요청이면 빈 목록)."""
    kb, material = ctx["kb"], ctx["material"]
    body = {
        "channel": ctx["channel"],
        "material": material,
        "format": ctx["format"],
        "count_each": ctx["ask_n"],
        "structure_candidates": [
            {"hint_score": c["hint_score"], "hint_reasons": c["hint_reasons"],
             **{k: c["structure"][k] for k in ("id", "name", "description", "beats", "rules") if k in c["structure"]}}
            for c in ctx["candidates"]],
        "hook_triggers": [_brief(t) for t in kb["hook_triggers"]],
        "suggested_triggers": ctx["suggested_triggers"],
        "vocabulary_pool": [_brief(v, "kind") for v in kb["vocabulary_pool"]],
        "matched_material_psychology": [_brief(m, "material", "triggers") for m in ctx["matched"]["matrix"]],
        "reference_cases": [_brief(r, "archetype", "retention_psychology", "shopping_strategy")
                            for r in kb["reference_cases"]],
        "similar_references": [r["id"] for r in ctx["matched"]["references"]],
        "title_rule": ctx["title_rule"],
        "caption_rule": {"default_words": ctx["caption_words"]},
        "avoid_words": ctx["avoid"],
        "greeting_patterns": ctx["greetings"],
        "previous_rejections": ctx["rejections"],
    }
    if problems:
        body["problems_last_time"] = problems
    return ("아래 JSON 입력으로 전개 플랜을 만들어 응답 스키마대로만 답하라. "
            f"hooks·titles·top_captions는 각각 {ctx['ask_n']}개.\n\n"
            + json.dumps(body, ensure_ascii=False, indent=1))


def trigger_ids(kb) -> List[str]:
    return [t["id"] for t in kb["hook_triggers"]]


def structure_ids(candidates) -> List[str]:
    return [c["structure"]["id"] for c in candidates]


# ---------- 대본 (T-10, #45) ----------
SCRIPT_SYSTEM = """너는 한국어 유튜브 쇼츠 대본 작가다. 전개 플랜(plan)과 고른 훅·제목·상단 캡션(picks)으로 대본 후보를 쓴다.
규칙(docs/01 §2, docs/04 §1 D, docs/05 §4):
- 줄 = TTS가 한 번에 읽는 짧은 한 문장. beat_id는 beats의 id이고 beats 순서를 그대로 따르며 모든 beat에 한 줄 이상.
  within이 있는 beat(예: 랭킹 선정 기준 1줄)는 그 상위 beat의 줄 사이(순위 전환 중)에 넣는다.
- 첫 줄은 picks.hook 문구 그대로 연다(0~2초, 주제+호기심 공백). 상투적 인사(greeting_patterns)로 시작 금지.
- 길이: (공백 제외 글자 수 ÷ chars_per_sec ÷ speed) + pause_after_s + 줄 사이 line_gap_s의 합이 plan_end_s를
  넘지 않고, plan_end_s × min_fill 이상은 채운다. 공백 제외 글자 수는 budget_chars 근처(넘지 않게).
- voice_mode single: 모든 줄 voice "A". dual: Voice A(메인)가 기본, Voice B(해설)는 정리·해설·요약 줄에만
  (첫 줄은 A, B는 절반 이하).
- pause_after_s: 반전·정답 직전 휴지(0.3~0.5초), 없으면 0. speed: 배속(speed_range 안), 기본 1.0.
- persona_bundle의 음색(voice_timbre)·말끝 억양(prosody)에 맞는 말투. 제목·상단 캡션과 같은 주제를 유지한다.
- 사실이 아닌 내용을 지어내지 않는다. avoid_words는 쓰지 않는다.
- previous_rejections는 사용자가 지난 대본을 반려한 사유다. 같은 문제를 반복하지 않는다.
- problems_last_time이 있으면 지난 응답이 코드 규칙에서 걸린 이유다. 모두 고쳐서 다시 낸다.
- pick: 1순위 대본 index(0부터, 네가 낸 목록 기준)와 이유."""


def script_schema(beat_ids: List[str]) -> Dict[str, Any]:
    line = _obj({"beat_id": {"type": "string", "enum": list(beat_ids)}, "voice": {"type": "string", "enum": ["A", "B"]},
                 "text": S, "pause_after_s": N, "speed": N})
    return _obj({"scripts": {"type": "array", "items": _obj({"lines": {"type": "array", "items": line}, "reason": S})},
                 "pick": _obj({"index": {"type": "integer"}, "reason": S})})


def script_message(spec: Dict[str, Any], problems: List[str]) -> str:
    """spec: writer.build_spec() 결과. problems: 재요청 사유(첫 요청이면 빈 목록)."""
    plan = spec["plan"]
    body = {
        "channel": spec["channel"], "material": plan["material"],
        "structure": {k: plan["structure"][k] for k in ("id", "name", "rules")},
        "beats": spec["beats"], "persona_bundle": plan["persona_bundle"], "voice_mode": spec["voice_mode"],
        "picks": {k: v["text"] for k, v in spec["picks"].items()},
        "plan_end_s": spec["end_s"], "chars_per_sec": spec["cps"], "line_gap_s": spec["gap"],
        "budget_chars": spec["budget_chars"], "min_fill": spec["min_fill"], "speed_range": list(spec["speed_range"]),
        "greeting_patterns": spec["greetings"], "avoid_words": spec["avoid"],
        "previous_rejections": spec["rejections"],
    }
    if problems:
        body["problems_last_time"] = problems
    return (f"아래 JSON 입력으로 대본 후보 {spec['ask_n']}개를 써서 응답 스키마대로만 답하라.\n\n"
            + json.dumps(body, ensure_ascii=False, indent=1))

