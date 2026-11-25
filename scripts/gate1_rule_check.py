#!/usr/bin/env python3
"""
Gate 1: Deterministic Rule-Based Script Checker (0.1s, 0 token cost)
shorts-director가 생성한 01_script.json을 LLM 편집장(shorts-qa-critic) 호출 전에 1차 필터링합니다.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

# 1. 기존 실패작 101편에서 추출한 절대 금지 훅 패턴
FORBIDDEN_HOOK_PATTERNS = [
    r"이유\??$",
    r"진짜 이유\??$",
    r"^아니\s.*라고\??",
    r"하는 사람\??$",
    r"본 사람\??$",
    r"알아\??$",
    r"상상이 돼\??$",
]

# 2. 현장감을 죽이는 3인칭 중계체 패턴
THIRD_PERSON_PATTERNS = [
    r"라고\s*함",
    r"다고\s*함",
    r"했대",
    r"한대",
    r"라는데",
    r"였대",
    r"된다고\s*함",
    r"있다고\s*함",
]

# 3. 댓글 0개 유발 기계적 질문 / 김빠지는 개인 감상 결말
WEAK_ENDING_PATTERNS = [
    r"여러분.*있음\??$",
    r"여러분.*어때\??$",
    r"여러분.*언제임\??$",
    r"나도.*봐야겠다\.?$",
    r"나도.*해야겠다\.?$",
    r"나도.*담아야겠다\.?$",
    r"가\s*봐야지\.?$",
    r"세어\s*봐야겠다\.?$",
]


def detect_tone_style(sentences: List[str]) -> Dict[str, int]:
    """문장 끝 어미를 분류해 말투 혼용 여부를 카운트"""
    counts = {"haeyo": 0, "eumseum": 0, "banmal": 0}
    for s in sentences:
        s = s.strip().rstrip(".!?")
        if not s:
            continue
        if re.search(r"(요|니다|세요|데요|거든요|에요|예요)$", s):
            counts["haeyo"] += 1
        elif re.search(r"(음|임|됨|함|거|셈|기|듯)$", s):
            counts["eumseum"] += 1
        elif re.search(r"(어|야|지|네|래|대|잖아|거든|다|봐)$", s):
            counts["banmal"] += 1
    return counts


def run_gate1_check(script_data: Dict[str, Any], expected_tone: str = None) -> Dict[str, Any]:
    """
    01_script.json 검증 함수.
    expected_tone: "haeyo" | "eumseum" | "banmal" (None이면 script_data["expected_tone"] 사용)
    """
    errors: List[str] = []
    tone = expected_tone or script_data.get("expected_tone", "eumseum")
    beats = script_data.get("beats", [])

    if not beats or not isinstance(beats, list):
        return {
            "status": "FAIL",
            "error_count": 1,
            "errors": ["EMPTY_BEATS: AV 스크립트 beats 배열이 비어 있거나 형식이 잘못됨"],
            "stats": {},
        }

    narrations = [str(b.get("narration", "")).strip() for b in beats if b.get("narration")]
    if not narrations:
        return {
            "status": "FAIL",
            "error_count": 1,
            "errors": ["EMPTY_NARRATION: beats 내 narration 텍스트가 없음"],
            "stats": {},
        }

    full_text = " ".join(narrations)

    # [체크 1] AV 스크립트 필수 필드 누락 및 추상적 화면 지시 검사
    vague_visuals = {"관련 이미지", "제품 사진", "자료 화면", "이미지", "영상"}
    for idx, b in enumerate(beats):
        vis = str(b.get("visual", "")).strip()
        sub = str(b.get("subtitle", "")).strip()
        if not vis or not sub:
            errors.append(f"MISSING_AV_FIELD: {idx + 1}번 비트에 visual 또는 subtitle 누락")
        elif vis in vague_visuals or len(vis) < 5:
            errors.append(f"VAGUE_VISUAL: {idx + 1}번 비트의 visual 지시가 너무 추상적임 -> '{vis}'")

    # [체크 2] 첫 문장(훅) 금지 패턴 검사
    first_sentence = re.split(r"[.!?]\s*", narrations[0])[0].strip()
    for pat in FORBIDDEN_HOOK_PATTERNS:
        if re.search(pat, first_sentence):
            errors.append(
                f"FORBIDDEN_HOOK: 첫 문장이 백과사전/질문형 금지 패턴({pat})에 걸림 -> '{first_sentence}'"
            )
            break

    # [체크 3] 3인칭 중계체 과다 사용 검사 (2회 이상 즉시 반려)
    third_person_hits = sum(len(re.findall(pat, full_text)) for pat in THIRD_PERSON_PATTERNS)
    if third_person_hits >= 2:
        errors.append(
            f"THIRD_PERSON_OVERUSE: 3인칭 중계체('~라고 함/~했대' 등) {third_person_hits}회 감지 (최대 1회 허용)"
        )

    # [체크 4] 어미 혼용 검사
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", full_text) if len(s.strip()) > 3]
    tone_counts = detect_tone_style(sentences)
    if tone == "haeyo" and (tone_counts["eumseum"] > 0 or tone_counts["banmal"] > 0):
        errors.append(f"TONE_MIX: 해요체 지정인데 다른 어미 혼용 감지 -> {tone_counts}")
    elif tone == "eumseum" and tone_counts["haeyo"] > 0:
        errors.append(f"TONE_MIX: 음슴체 지정인데 해요체 혼용 감지 -> {tone_counts}")
    elif tone == "eumseum" and tone_counts["banmal"] >= 3:
        errors.append(f"TONE_MIX: 음슴체 지정인데 반말 어미가 과다 혼용됨(1인칭 대사 제외 확인 필요) -> {tone_counts}")
    elif tone == "banmal" and (tone_counts["haeyo"] > 0 or tone_counts["eumseum"] >= 3):
        errors.append(f"TONE_MIX: 반말 지정인데 해요체/음슴체 혼용 감지 -> {tone_counts}")

    # [체크 5] 결말 김빠짐 / 기계적 댓글 유도 검사
    last_sentence = sentences[-1].strip() if sentences else ""
    for pat in WEAK_ENDING_PATTERNS:
        if re.search(pat, last_sentence):
            errors.append(
                f"WEAK_ENDING: 결말이 기계적 질문/개인 감상 패턴({pat})에 걸림 -> '{last_sentence}'"
            )
            break

    # [체크 6] 분량 검사 (약 18~55초 기준: 공백 포함 140~480자)
    char_len = len(full_text)
    if char_len < 140 or char_len > 480:
        errors.append(f"LENGTH_OUT_OF_RANGE: 현재 {char_len}자 (권장 140~480자)")

    return {
        "status": "PASS" if not errors else "FAIL",
        "error_count": len(errors),
        "errors": errors,
        "stats": {
            "char_len": char_len,
            "sentence_count": len(sentences),
            "tone_counts": tone_counts,
            "third_person_hits": third_person_hits,
        },
    }


def main():
    if len(sys.argv) < 2:
        print("Usage: python gate1_rule_check.py <path_to_01_script.json> [expected_tone]", file=sys.stderr)
        sys.exit(2)

    script_path = Path(sys.argv[1])
    expected_tone = sys.argv[2] if len(sys.argv) >= 3 else None

    if not script_path.exists():
        print(json.dumps({"status": "FAIL", "errors": [f"FILE_NOT_FOUND: {script_path}"]}, ensure_ascii=False))
        sys.exit(1)

    with script_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    result = run_gate1_check(data, expected_tone=expected_tone)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
