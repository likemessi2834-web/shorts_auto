"""
Scriptwriter helpers (`src/scriptwriter.py`).
The script (`01_script.json`) is written by Claude, not generated here (DEC-012). This module only keeps:
- `record_user_rejected_pattern`: dashboard "반려 & 재학습" button -> config/trigger_lexicon.json
- S.T.O.R.Y checklist / title-formula / caption-chunk helpers (`verify_story_checklist`, `select_best_title_candidate`,
  `split_into_short_syntactic_chunks`, `merge_korean_bound_phrases`, `infer_visual_stage_tag`).
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"


def load_lexicon() -> Dict[str, Any]:
    return json.loads((CONFIG_DIR / "trigger_lexicon.json").read_text(encoding="utf-8"))


def load_accounts() -> Dict[str, Any]:
    return json.loads((CONFIG_DIR / "accounts.json").read_text(encoding="utf-8"))


def record_user_rejected_pattern(
    checklist_key: str,
    rejected_quote: str,
    user_reason: str = "사용자 반려 (진부하거나 문맥에 맞지 않는 통과 기준)",
) -> Dict[str, Any]:
    """
    Records a user-rejected S.T.O.R.Y quote or criterion into `config/trigger_lexicon.json`
    under `user_rejected_patterns.rejected_items` so future script generations never pass with that pattern.
    """
    lex_path = CONFIG_DIR / "trigger_lexicon.json"
    lex = json.loads(lex_path.read_text(encoding="utf-8"))
    rej_block = lex.setdefault(
        "user_rejected_patterns",
        {
            "_description": "사용자가 스튜디오의 [S.T.O.R.Y 5대 요소 확인 요청]에서 반려(거부)한 표현 및 통과 기준 기록.",
            "rejected_items": [],
        },
    )
    items: List[Dict[str, str]] = rej_block.setdefault("rejected_items", [])
    clean_q = (rejected_quote or "").strip()
    if clean_q and not any(it.get("rejected_quote") == clean_q for it in items):
        items.append(
            {
                "checklist_key": checklist_key,
                "rejected_quote": clean_q,
                "reason": user_reason,
            }
        )
        lex_path.write_text(json.dumps(lex, ensure_ascii=False, indent=2), encoding="utf-8")
    return lex


def infer_visual_stage_tag(stage_name: str, chunk_text: str, sub_i: int) -> Tuple[str, str]:
    """
    Assigns an atomic `visual_stage_tag` and human-readable Korean label to each `caption_chunk`
    based on the 80-reference narrative cut order:
    - 1단계 (0~20%): hook_impact (첫 1.2초 핵심 작동 클로즈업) / hook_problem (일상 불편 상황, 스틸컷 0% 금지)
    - 2단계 (20~45%): pivot_reveal (제품 외관/반전 변신 클로즈업)
    - 3단계 (45~82%): proof_closeup (초근접 기믹 시연) / proof_still_zoom (가격·스펙·후기 모션 스틸컷 허용 구간)
    - 4단계 (82~100%): landing_use (실생활 공간 만족 사용 클립)
    """
    if "1단계" in stage_name:
        if sub_i == 0:
            return "hook_impact", "⚡ 1단계: 첫 1.2초 핵심 작동 클로즈업 (동영상 필수)"
        return "hook_problem", "💢 1단계: 일상 불편/비교 장면 (동영상 필수)"
    if "2단계" in stage_name:
        return "pivot_reveal", "🔄 2단계: '하지만' 반전 & 제품 외관 등장"
    if "3단계" in stage_name:
        if any(w in chunk_text for w in ["수만 명", "후기", "칭찬", "50개", "만 원", "가격", "특허"]):
            return "proof_still_zoom", "📊 3단계: 후기·가격·스펙 증거 (모션 스틸컷/클로즈업)"
        return "proof_closeup", "🔬 3단계: 핵심 기믹 초근접 시연 (빠른 컷 전환)"
    return "landing_use", "🏠 4단계: 일상 공간 실사용 & 행동 유도"


def verify_story_checklist(
    script_data: Dict[str, Any], category_type: str = "SHOP"
) -> Tuple[bool, Dict[str, Dict[str, Any]], List[str]]:
    """
    Word-level & quote-level verification of the S.T.O.R.Y checklist,
    incorporating `user_rejected_patterns` from `config/trigger_lexicon.json`.
    Returns (all_passed, detailed_checklist_result, failed_items_reasons).
    """
    lex = load_lexicon()
    criteria = lex.get("story_checklist_word_level_criteria", {}).get(category_type, {})
    rejected_items = lex.get("user_rejected_patterns", {}).get("rejected_items", [])

    full_text = script_data.get("clean_tts_text", "") + "\n" + script_data.get("pinned_comment_tmi", "")
    checklist_in = script_data.get("viral_checklist", {})

    required_keys = ["S_Surprise", "T_Trust", "O_Ownership", "R_Relatability", "Y_Yearning"]
    labels = {
        "S_Surprise": "Surprise (반전)",
        "T_Trust": "Trust (신뢰)",
        "O_Ownership": "Ownership (접근성)",
        "R_Relatability": "Relatability (공감)",
        "Y_Yearning": "Yearning (욕구)",
    }

    verified: Dict[str, Dict[str, Any]] = {}
    failed_reasons: List[str] = []

    for k in required_keys:
        item = checklist_in.get(k, {})
        quoted = (item.get("quoted_evidence") or "").strip()
        explanation = (item.get("explanation") or "").strip()
        word_pool = criteria.get(k, {}).get("required_word_pool", [])

        has_quote = len(quoted) >= 4 and len(explanation) >= 10
        matched_words = [w for w in word_pool if w in full_text or w in quoted]

        # Check if quoted evidence or full_text hits a user-rejected criterion for this key
        hit_rejected = [
            r["rejected_quote"]
            for r in rejected_items
            if (r.get("checklist_key") in (k, "ALL"))
            and r.get("rejected_quote")
            and (r["rejected_quote"] in quoted or r["rejected_quote"] in full_text)
        ]

        passed = bool(has_quote and (len(matched_words) > 0 or item.get("passed") is True) and not hit_rejected)
        if not has_quote or hit_rejected:
            passed = False

        verified[k] = {
            "label": labels[k],
            "passed": passed,
            "status_badge": "🟢 통과" if passed else ("🚫 반려 기준 감지 (재생성 필요)" if hit_rejected else "🔴 미달 (재생성 필요)"),
            "quoted_evidence": quoted,
            "matched_trigger_words": matched_words,
            "rejected_hits": hit_rejected,
            "explanation": explanation,
        }
        if not passed:
            if hit_rejected:
                failed_reasons.append(
                    f"{labels[k]} 반려됨: 사용자가 거부한 표현/기준({', '.join(hit_rejected)})이 포함되어 재작성이 필요합니다."
                )
            else:
                failed_reasons.append(
                    f"{labels[k]} 미달: 대본 내 구체적 인용구 또는 필수 트리거 어휘({', '.join(word_pool[:5])} 등)가 부족합니다."
                )

    return len(failed_reasons) == 0, verified, failed_reasons


def select_best_title_candidate(
    candidates: List[Dict[str, str]], account_code: str, category_type: str, raw_topic: str
) -> Tuple[Dict[str, str], str]:
    """
    Applies the Top 60 learned formula priority rules to select the winning banner title.
    """
    pro_keywords = ["업자", "직원", "사장", "원장", "의사", "약사", "연예인", "이효리", "강소라", "이영애", "셰프", "요리사", "호텔"]
    target_keywords = ["자취", "부모", "엄마", "유저", "직장인", "학생", "주부", "운전자", "갤탭"]
    paradox_keywords = ["맛없", "잘 들리는", "지우개", "버림", "실패", "900원", "공짜", "3800억", "해킹"]

    preferred_formula = "④ 이유형 공식"
    reason = "거시적 호기심 및 브랜드/현상 비하인드 스토리 소재에 가장 조회수가 높은 '④ 이유형 공식'을 선택했습니다."

    if account_code == "ch2_pro" or any(kw in raw_topic for kw in pro_keywords):
        preferred_formula = "② 비밀 누설 공식"
        reason = "전문가/내부자/셀럽 시점의 아웃라이어 배수(평균 15~44배)가 가장 높은 '② 비밀 누설 공식'을 최우선 선택했습니다."
    elif any(kw in raw_topic for kw in target_keywords):
        preferred_formula = "③ 감정 타겟팅 공식"
        reason = "명확한 타겟 집단의 일상 고충을 직격하여 초반 이탈률을 낮추는 '③ 감정 타겟팅 공식'을 선택했습니다."
    elif any(kw in raw_topic for kw in paradox_keywords):
        preferred_formula = "① 반전/역설 공식"
        reason = "상식과 반대되는 역설적 특성으로 평균 350만+ 뷰를 기록한 '① 반전/역설 공식'을 선택했습니다."

    for c in candidates:
        if preferred_formula[:4] in c.get("formula", ""):
            return c, reason

    return (candidates[0] if candidates else {"title": raw_topic, "formula": preferred_formula}), reason


def merge_korean_bound_phrases(words: List[str]) -> List[str]:
    """
    Prevents awkward breaks in everyday Korean compound expressions (e.g., '몇 / 만원', '수만 / 명', '딱 / 3초 / 만에')
    by binding determiners, numbers, and bound nouns/counters into indivisible rhythmic units before chunking!
    """
    if not words:
        return []
    determiners = {"몇", "몇천", "몇만", "수만", "수천", "수백", "단", "딱", "약", "총", "각", "매", "전", "한", "두", "세", "네", "이", "그", "저", "이런", "그런", "어떤", "무슨", "더", "안", "못"}
    bound_nouns = {"원", "원대", "원대로", "만원", "만원대", "만원대로", "천원", "천원대", "명", "명의", "개", "개가", "번", "번에", "초", "초만에", "분", "시간", "배", "배나", "위", "황", "황인", "거", "건", "게", "걸", "것", "수", "줄", "리", "점", "중", "등", "분들", "사람들", "이유", "이유가", "정체", "때문", "덕분", "만의", "만에"}

    merged: List[str] = []
    i = 0
    while i < len(words):
        curr = words[i]
        while i + 1 < len(words):
            nxt = words[i + 1]
            nxt_clean = re.sub(r"[^\w가-힣]", "", nxt)
            curr_last = curr.split()[-1]
            if (
                curr_last in determiners
                or nxt_clean in bound_nouns
                or any(ch.isdigit() for ch in curr_last) and len(nxt_clean) <= 3
            ) and len(f"{curr} {nxt}") <= 9:
                curr = f"{curr} {nxt}"
                i += 1
            else:
                break
        merged.append(curr)
        i += 1
    return merged


def split_into_short_syntactic_chunks(phrase: str, max_chars: int = 15) -> List[str]:
    """
    Ensures every dynamic caption chunk is a natural, conversational SINGLE LINE (<= 15 chars)
    that NEVER splits numbers/counters ('몇 만원', '딱 3초 만에', '수만 명의') and breaks at semantic breath boundaries!
    """
    phrase = phrase.strip()
    if len(phrase) <= max_chars:
        return [phrase] if phrase else []
    raw_words = phrase.split()
    bound_units = merge_korean_bound_phrases(raw_words)

    chunks: List[str] = []
    curr = ""
    for unit in bound_units:
        candidate = f"{curr} {unit}".strip() if curr else unit
        if len(candidate) <= max_chars:
            curr = candidate
        else:
            if curr:
                chunks.append(curr)
            curr = unit
    if curr:
        if len(chunks) > 0 and len(curr) <= 4 and len(chunks[-1]) + 1 + len(curr) <= max_chars + 2:
            chunks[-1] = f"{chunks[-1]} {curr}"
        else:
            chunks.append(curr)
    return chunks
