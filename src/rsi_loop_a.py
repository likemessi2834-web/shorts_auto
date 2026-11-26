"""RSI v1 실시간 제작 루프(Loop A): scout → director → gate1 → qa-critic → producer.

사용(맥, 프로젝트 폴더):
  .venv/bin/python src/rsi_loop_a.py --seed "다이소 극세사 방충망 청소 장갑" --account ch2_pro [--source shopping] [--out temp/rsi/<이름>]

흐름(patch_log.md v1.0.0):
  1) shorts-scout: 웹 검색으로 각도·1차 증거 → 00_topic_brief.json. DROP이면 멈춘다.
  2) shorts-director: recommended_structure의 구조 파일 1개만 읽고 4열 AV 스크립트 → 01_script.json.
  3) scripts/gate1_rule_check.py: FAIL이면 LLM 채점 없이 director로 반려(retry_count +1).
  4) shorts-qa-critic: director와 분리된 새 대화에서 채점 → 02_qa_report.json.
     85점 미만·과락·Kill-Switch면 actionable_fixes와 함께 director로 반려.
     retry_count >= 2인데 FAIL이면 소재 폐기 → scout로 돌아가 다른 각도(최대 2개 소재).
  5) shorts-producer: PASS한 대본만 기존 렌더러 규격(caption_chunks 등)으로 바꾼다.
  업로드는 하지 않는다(업로드 직전에서 멈춤). 이어서: python src/pipeline.py --script <폴더>/01_script.json ...
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rsi_llm as L  # noqa: E402
import rsi_producer  # noqa: E402

ROOT = L.ROOT
# 구조 목록은 파일에서 읽는다: 01~05 + 인큐베이터에서 승격된 06_ 이후(v1.1.0). 00_incubator는 선택 대상 아님.
STRUCTURES = sorted(p.stem for p in (L.SKILLS / "shorts-director" / "structures").glob("[0-9][0-9]_*.md")
                    if not p.stem.startswith("00_"))
TONES = ["RISE_SUSPENSE", "FLAT_FAST", "DROP_PUNCH", "WARM_INVITE"]
MAX_RETRY = 2      # qa-critic: retry_count >= 2 에서 FAIL이면 소재 폐기
MAX_TOPICS = 2     # 폐기 뒤 scout가 새 소재를 내는 최대 횟수(무한 반복 방지)
PASS_LINE = 85
SUB_MAX = {"hook_impact_30": 30, "narrative_flow_25": 25, "proof_and_value_25": 25, "av_sync_and_ending_20": 20}


def _gate1():
    p = ROOT / "scripts" / "gate1_rule_check.py"
    spec = importlib.util.spec_from_file_location("gate1_rule_check", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _write(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Log:
    def __init__(self, path: Path):
        self.path = path

    def __call__(self, step: str, **kw):
        row = {"t": dt.datetime.now().isoformat(timespec="seconds"), "step": step, **kw}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"[{step}] " + json.dumps(kw, ensure_ascii=False)[:400])


# ---------------------------------------------------------------- schemas
STR = {"type": "string"}
STRS = {"type": "array", "items": STR}

BRIEF_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["decision", "drop_reason", "topic", "recommended_structure", "target_emotion",
                 "proof_evidence", "raw_facts", "source_url", "fact_sources", "available_assets"],
    "properties": {
        "decision": {"type": "string", "enum": ["PASS", "DROP"]},
        "drop_reason": STR,
        "topic": STR,
        "recommended_structure": {"type": "string", "enum": STRUCTURES},
        "target_emotion": {"type": "string", "enum": ["손실회피", "정보격차", "분노", "쾌감", "권위신뢰"]},
        "proof_evidence": STRS,
        "raw_facts": STRS,
        "source_url": STR,
        "fact_sources": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["claim", "url", "quote"],
            "properties": {"claim": STR, "url": STR, "quote": STR}}},
        "available_assets": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["type", "desc", "ref"],
            "properties": {"type": {"type": "string", "enum": ["CLIP", "PHOTO", "AI_IMG"]}, "desc": STR,
                           "ref": {"type": ["string", "null"]}}}},
    },
}

# ---------------------------------------------------------------- v1.1.3: 시점·자동화 점검
KST = dt.timezone(dt.timedelta(hours=9))
SEASON = {12: "겨울", 1: "겨울", 2: "겨울", 3: "봄", 4: "봄", 5: "봄", 6: "여름", 7: "여름", 8: "여름",
          9: "가을", 10: "가을", 11: "가을(늦가을~초겨울)"}
SEASON_WORDS = {"봄": r"봄(맞이|철|날|나들이|대청소|\b|에|엔|이|부터)|벚꽃|꽃샘|황사",
                "여름": r"여름(맞이|철|날|휴가|\b|에|엔|이|부터)|장마|폭염|열대야|무더위",
                "가을": r"가을(맞이|철|날|\b|에|엔|이)|단풍",
                "겨울": r"겨울(맞이|철|날|\b|에|엔|이)|한파|폭설|크리스마스"}
ALLOWED = {"겨울": {"겨울"}, "봄": {"봄"}, "여름": {"여름"}, "가을": {"가을", "겨울"}}  # 11월은 초겨울 표현 허용
SHOOT_WORDS = ["직접 촬영", "직접 찍", "실제로 찍", "실촬영", "촬영해", "촬영한", "합성 금지", "연출 금지", "찍어요", "찍어 두"]
DEICTIC = ["보세요", "이렇게", "여기 보시면", "여기 보면", "보시면", "요거", "이거 보"]


def now_context() -> str:
    d = dt.datetime.now(KST)
    return f"오늘 날짜(KST): {d:%Y-%m-%d}, 계절: {SEASON[d.month]}"


def automation_check(script: Dict[str, Any]) -> List[str]:
    """v1.1.3 규칙을 LLM 없이 먼저 본다(걸리면 critic 호출 없이 director로 반려)."""
    errs = []
    season = SEASON[dt.datetime.now(KST).month].split("(")[0]
    for i, b in enumerate(script.get("beats", []), 1):
        v = b.get("visual", "").strip()
        m = re.match(r"^\[(CLIP|PHOTO|AI_IMG)\s*:", v)
        if not m:
            errs.append(f"VISUAL_TAG: {i}번 비트 visual이 [CLIP:]/[PHOTO:]/[AI_IMG:]로 시작하지 않음 -> '{v[:30]}'")
        hit = [w for w in SHOOT_WORDS if w in v]
        if hit:
            errs.append(f"SHOOTING_DIRECTIVE(KS-06): {i}번 비트 visual에 촬영 지시어 {hit}")
        n_tag = len(re.findall(r"\[(CLIP|PHOTO|AI_IMG)\s*:", v))
        if n_tag >= 2:
            errs.append(f"MULTI_TAG(v1.1.4): {i}번 비트 visual에 소스 태그 {n_tag}개 — 1 비트 = 1 태그, 비트를 나눠라")
        if m and m.group(1) == "AI_IMG" and re.search(r"proof", b.get("beat_name", ""), re.I):
            errs.append(f"PROOF_NOT_REAL(v1.1.4): {i}번 비트 '{b.get('beat_name')}'는 증거 비트인데 [AI_IMG] — available_assets의 CLIP·PHOTO를 써라")
        if m and m.group(1) == "AI_IMG":
            dh = [w for w in DEICTIC if w in b.get("narration", "")]
            if dh:
                errs.append(f"FAKE_DEICTIC(KS-06): {i}번 비트는 [AI_IMG]인데 직접 지시어 {dh}")
    pk = script.get("packaging", {})
    blob = " ".join([script.get("title", ""), script.get("banner_title", ""), pk.get("reels_caption", ""),
                     pk.get("reels_cover_text", ""), pk.get("shorts_pinned_comment", ""),
                     " ".join(script.get("legacy_meta", {}).get("hashtags", []))]
                    + [b.get("narration", "") + " " + b.get("subtitle", "") for b in script.get("beats", [])])
    for name, pat in SEASON_WORDS.items():
        if name not in ALLOWED[season]:
            found = sorted({m.group(0) for m in re.finditer(pat, blob)})
            if found:
                errs.append(f"SEASON_MISMATCH(KS-07): 지금은 {season}인데 {name} 표현 {found}")
    return errs

SCRIPT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["packaging", "title", "banner_title", "structure", "expected_tone", "retry_count", "beats", "legacy_meta"],
    "properties": {
        "packaging": {
            "type": "object", "additionalProperties": False,
            "required": ["shorts_pinned_comment", "reels_caption", "reels_cover_text", "reels_dm_keyword"],
            "properties": {"shorts_pinned_comment": STR, "reels_caption": STR, "reels_cover_text": STR,
                           "reels_dm_keyword": {"type": ["string", "null"]}}},
        "title": STR, "banner_title": STR,
        "structure": {"type": "string", "enum": STRUCTURES},
        "expected_tone": {"type": "string", "enum": ["haeyo", "eumseum", "banmal"]},
        "retry_count": {"type": "integer"},
        "beats": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["beat_name", "sec", "narration", "visual", "subtitle", "ending_tone", "transition_pause_ms"],
            "properties": {"beat_name": STR, "sec": STR, "narration": STR, "visual": STR, "subtitle": STR,
                           "ending_tone": {"type": "string", "enum": TONES},
                           "transition_pause_ms": {"type": "integer", "enum": [50, 100, 220]}}}},
        "legacy_meta": {
            "type": "object", "additionalProperties": False,
            "required": ["category_type", "product_name", "banner_highlight_word", "search_keywords", "hashtags"],
            "properties": {
                "category_type": {"type": "string", "enum": ["SHOP", "GENERAL"]},
                "product_name": STR, "banner_highlight_word": STR,
                "search_keywords": {"type": "object", "additionalProperties": False, "required": ["ko", "en", "zh"],
                                    "properties": {"ko": STRS, "en": STRS, "zh": STRS}},
                "hashtags": STRS,
            },
        },
    },
}

QA_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["decision", "next_action", "kill_switches_triggered", "unapplied_previous_fixes", "scores", "actionable_fixes"],
    "properties": {
        "decision": {"type": "string", "enum": ["PASS", "FAIL"]},
        "next_action": {"type": "string", "enum": ["PROCEED_TO_PRODUCER", "RETRY_DIRECTOR", "REJECT_TOPIC_TO_SCOUT"]},
        "kill_switches_triggered": STRS,
        "unapplied_previous_fixes": STRS,
        "scores": {"type": "object", "additionalProperties": False,
                   "required": list(SUB_MAX) + ["total_100"],
                   "properties": {k: {"type": "integer"} for k in list(SUB_MAX) + ["total_100"]}},
        "actionable_fixes": STRS,
    },
}


# ---------------------------------------------------------------- stages
def scout(seed: str, source: str, account: str, dropped: List[str]) -> Dict[str, Any]:
    sys_p = L.skill_text("shorts-scout", "references/01_source_parsers.md", "references/02_proof_and_arousal_gate.md")
    ask = (f"{now_context()}\n입력 소스 유형: {source}\n소재 씨앗: {seed}\n올릴 계정: {account}\n"
           + (f"이미 폐기된 소재(같은 각도 금지, 다른 소재·각도로): {dropped}\n" if dropped else "")
           + "웹 검색으로 이 소재의 각도와 1차 증거(수치·비포애프터·권위·반전)를 찾아라. "
             "확인한 사실마다 출처 URL과 원문 한 줄을 남겨라. 지어내지 마라. 확인 못 한 것은 '확인 안 됨'으로 적어라. "
             "제작은 100% 자동화(직접 촬영 없음)다: 화면에 쓸 수 있는 실제 소스를 찾아 CLIP(영상 URL+타임스탬프)·PHOTO(이미지 URL)로 적고, "
             "실사 소스가 없는 장면은 AI_IMG로 적어라. 핵심 증거(Proof) 비트에 쓸 실제 PHOTO(리뷰 실사 이미지 URL) 또는 CLIP(영상 URL+타임스탬프)을 구조와 상관없이 최소 1개 확보하라. 1개도 못 찾으면 DROP이다. "
             "끝에 통과/탈락 판단과 구조 하나를 적어라.")
    notes = L.call_research(sys_p, ask)
    fmt = ("아래 조사 노트를 00_topic_brief.json 형식으로 옮겨라. 노트에 없는 사실은 넣지 마라. "
           "raw_facts·proof_evidence의 각 항목은 fact_sources에 URL·원문으로 뒷받침돼야 한다. "
           "PASS면 drop_reason은 빈 문자열.\n\n" + notes)
    brief = L.call_json(sys_p, fmt, BRIEF_SCHEMA)
    real = [a for a in brief["available_assets"] if a["type"] in ("CLIP", "PHOTO") and (a.get("ref") or "").strip()]
    if brief["decision"] == "PASS" and not real:
        brief["decision"], brief["drop_reason"] = "DROP", "v1.1.4: 증거 비트에 쓸 ref 있는 CLIP·PHOTO 에셋 0개"
    return brief


def director(brief: Dict[str, Any], account: str, prev: Optional[Dict[str, Any]], fixes: List[str], retry: int) -> Dict[str, Any]:
    st = brief["recommended_structure"]
    # 선택적 로딩: 공통 2개 + 해당 구조 파일 1개만(다른 구조 파일은 넣지 않는다)
    sys_p = L.skill_text("shorts-director", "common/01_readability_audio.md", "common/02_hook_bank_50.md",
                         f"structures/{st}.md")
    sys_p += ("\n\n===== 출력 추가 규칙(로컬 렌더러 연동) =====\n"
              "- legacy_meta: 렌더러가 읽는 메타. product_name(정식 이름), category_type, banner_highlight_word(banner_title 안 한 어절), "
              "(고정 댓글은 packaging.shorts_pinned_comment에 쓴다 — brief의 확인된 사실만, GENERAL이면 구매 유도 금지) "
              "search_keywords(ko 필수·en·zh: B-roll 검색어), hashtags.\n"
              "- 대본의 모든 사실은 00_topic_brief의 raw_facts·proof_evidence 안에서만 쓴다. 가격·수치를 지어내지 않는다.\n"
              f"- retry_count는 {retry}로 적는다.")
    user = f"{now_context()}\n계정: {account}\n00_topic_brief.json:\n{json.dumps(brief, ensure_ascii=False, indent=2)}"
    if prev is not None:
        user += ("\n\n반려된 이전 01_script.json:\n" + json.dumps(prev, ensure_ascii=False, indent=2)
                 + "\n\n수정 지시(actionable_fixes) — 이 지시만 정확히 반영해 다시 써라:\n- " + "\n- ".join(fixes))
    out = L.call_json(sys_p, user, SCRIPT_SCHEMA)
    out["retry_count"] = retry
    return {"packaging": out.pop("packaging"), **out}  # packaging을 최상단에(v1.1.0)


def critic(brief: Dict[str, Any], script: Dict[str, Any], prev_fixes: Optional[List[str]] = None) -> Dict[str, Any]:
    """새 대화(독립 컨텍스트): director의 지시문·대화는 넘기지 않고 brief와 대본만 준다."""
    sys_p = L.skill_text("shorts-qa-critic", "references/01_hard_kill_switches.md", "references/02_scoring_rubric.md")
    user = ("채점할 01_script.json(1차 파이썬 검수 gate1 통과본):\n" + json.dumps(script, ensure_ascii=False, indent=2)
            + "\n\n참고용 00_topic_brief.json(증거 확인용):\n" + json.dumps(brief, ensure_ascii=False, indent=2)
            + f"\n\n{now_context()}\n현재 retry_count = {script.get('retry_count', 0)}"
            + ("\n\n이전 재시도에서 네가 지적한 actionable_fixes(이번 초안에 반영됐는지 하나씩 확인, 안 된 것은 unapplied_previous_fixes에):\n- "
               + "\n- ".join(prev_fixes) if prev_fixes else "\n\n이전 지적 없음(첫 채점) — unapplied_previous_fixes는 빈 배열."))
    qa = L.call_json(sys_p, user, QA_SCHEMA)
    # 판정 규칙을 코드로 한 번 더 고정(채점 숫자와 판정이 어긋나지 않게)
    s = qa["scores"]
    s["total_100"] = sum(s[k] for k in SUB_MAX)
    flunk = [k for k, m in SUB_MAX.items() if s[k] < 0.7 * m]
    ok = (not qa["kill_switches_triggered"] and s["total_100"] >= PASS_LINE and not flunk
          and not qa["unapplied_previous_fixes"])
    qa["decision"] = "PASS" if ok else "FAIL"
    if ok:
        qa["next_action"] = "PROCEED_TO_PRODUCER"
    else:
        qa["next_action"] = "REJECT_TOPIC_TO_SCOUT" if script.get("retry_count", 0) >= MAX_RETRY else "RETRY_DIRECTOR"
    qa["subscores_below_70pct"] = flunk
    return qa


# ---------------------------------------------------------------- loop
def run(seed: str, account: str, source: str, out: Path, tone: Optional[str] = None) -> int:
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "run_log.jsonl")
    g1 = _gate1()
    dropped: List[str] = []
    for t in range(MAX_TOPICS):
        brief = scout(seed, source, account, dropped)
        _write(out / "00_topic_brief.json", brief)
        log("scout", decision=brief["decision"], topic=brief["topic"], structure=brief["recommended_structure"],
            proof=len(brief["proof_evidence"]), drop_reason=brief["drop_reason"])
        if brief["decision"] == "DROP" or not brief["proof_evidence"]:
            log("stop", reason="scout DROP 또는 1차 증거 없음 — 대본 단계로 넘기지 않음")
            return 2
        prev, fixes, critic_fixes = None, [], []
        for retry in range(MAX_RETRY + 1):
            script = director(brief, account, prev, fixes, retry)
            _write(out / "01_script.json", script)
            g = g1.run_gate1_check(script, expected_tone=tone)
            log("gate1", retry=retry, status=g["status"], errors=g["errors"], stats=g["stats"])
            if g["status"] != "PASS":
                prev, fixes = script, ["[gate1] " + e for e in g["errors"]]
                continue  # LLM 채점 없이 즉시 반려
            auto = automation_check(script)
            log("automation_check", retry=retry, status="PASS" if not auto else "FAIL", errors=auto)
            if auto:
                prev, fixes = script, ["[자동화·시점 점검] " + e for e in auto] + critic_fixes
                continue  # LLM 채점 없이 반려
            qa = critic(brief, script, critic_fixes)
            _write(out / "02_qa_report.json", qa)
            log("qa-critic", retry=retry, decision=qa["decision"], scores=qa["scores"],
                kill=qa["kill_switches_triggered"], next=qa["next_action"])
            if qa["decision"] == "PASS":
                d = rsi_producer.run(out)
                log("producer", chunks=len(d["caption_chunks"]),
                    max_chunk=max((len(c["display_text"]) for c in d["caption_chunks"]), default=0))
                return 0
            prev, fixes = script, qa["actionable_fixes"]
            critic_fixes = qa["actionable_fixes"]
        dropped.append(brief["topic"])
        log("topic_rejected", topic=brief["topic"], note="retry 한도 도달 → scout로 복귀")
    log("stop", reason=f"소재 {MAX_TOPICS}개 모두 폐기")
    return 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True, help="소재 씨앗(상품명·롱폼 링크·이슈)")
    ap.add_argument("--account", required=True)
    ap.add_argument("--source", default="shopping", choices=["shopping", "longform", "trend"])
    ap.add_argument("--tone", choices=["haeyo", "eumseum", "banmal"], help="gate1 말투 강제(없으면 대본의 expected_tone)")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = Path(a.out) if a.out else ROOT / "temp" / "rsi" / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    sys.exit(run(a.seed, a.account, a.source, out, a.tone))


if __name__ == "__main__":
    main()
