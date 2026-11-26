"""RSI v1 실시간 제작 루프(Loop A): scout → director → gate1 → qa-critic → producer.

사용(맥, 프로젝트 폴더):
  .venv/bin/python src/rsi_loop_a.py --seed "다이소 극세사 방충망 청소 장갑" --account ch2_pro [--source shopping] [--out temp/rsi/<이름>]

흐름(patch_log.md v1.0.0):
  1) shorts-scout: 웹 검색으로 각도·1차 증거 → 00_topic_brief.json. DROP이면 유력 클립 1회 시각 검증 → 그래도 DROP이면
     묻지 않고 씨앗 자동 교체(v1.1.5, 최대 5회, 5회 연속 실패면 서킷 브레이커로 중단·사유 보고).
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
import base64
import re
import shutil
import subprocess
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
MAX_SCOUT_ATTEMPTS = 5  # v1.1.5 서킷 브레이커: 소재(씨앗) 시도 최대 횟수. 5회 연속 실패면 중단·보고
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
        if (m and m.group(1) == "AI_IMG" and re.search(r"proof", b.get("beat_name", ""), re.I)
                and not script.get("structure", "").startswith(STORY_STRUCTS)):  # v1.2.0: 04~05는 AI_IMG 증거 허용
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
def scout(seed: str, source: str, account: str, dropped: List[str], work: Path, route: str = "demo",
          target: str = "") -> Dict[str, Any]:
    refs = ["references/01_source_parsers.md", "references/02_proof_and_arousal_gate.md"]
    if target:
        refs.append("references/03_target_persona_matrix.md")
    sys_p = L.skill_text("shorts-scout", *refs)
    ask = (f"{now_context()}\n입력 소스 유형: {source}\n소재 씨앗: {seed}\n올릴 계정: {account}\n"
           + (f"타겟 고객층(사용자 선택, v1.2.1): {target}\n03_target_persona_matrix.md의 이 타겟 분기대로 검색 쿼리·레퍼런스·훅 각도를 정하라. "
              "셀럽 클립은 '동일 제품'으로 확인되지 않으면 '~ 스타일/핏 느낌의 유사템'으로만 적어라.\n" if target else "")
           + (f"이미 폐기된 소재(같은 각도 금지, 다른 소재·각도로): {dropped}\n" if dropped else "")
           + "웹 검색으로 이 소재의 각도와 1차 증거(수치·비포애프터·권위·반전)를 찾아라. "
             "확인한 사실마다 출처 URL과 원문 한 줄을 남겨라. 지어내지 마라. 확인 못 한 것은 '확인 안 됨'으로 적어라. "
             "제작은 100% 자동화(직접 촬영 없음)다: 화면에 쓸 수 있는 실제 소스를 찾아 CLIP(영상 URL+타임스탬프)·PHOTO(이미지 URL)로 적고, "
             "실사 소스가 없는 장면은 AI_IMG로 적어라. 01~03 구조면 핵심 증거(Proof) 비트에 쓸 실제 PHOTO(리뷰 실사 이미지 URL) 또는 "
             "CLIP(영상 URL+타임스탬프)을 최소 1개 확보하라(못 찾으면 DROP). 04~05 구조는 PHOTO(자료·뉴스·캡처)+AI_IMG 조합을 허용하되 "
             "서로 다른 출처 2개 이상으로 교차 검증하라. "
             "끝에 통과/탈락 판단과 구조 하나를 적어라.\n" + ROUTE_RULES.get(route, ROUTE_RULES["demo"]))
    notes = L.call_research(sys_p, ask)
    fmt = ("아래 조사 노트를 00_topic_brief.json 형식으로 옮겨라. 노트에 없는 사실은 넣지 마라. "
           "raw_facts·proof_evidence의 각 항목은 fact_sources에 URL·원문으로 뒷받침돼야 한다. "
           "PASS면 drop_reason은 빈 문자열.\n\n" + notes)
    brief = L.call_json(sys_p, fmt, BRIEF_SCHEMA)
    if target:
        brief["target_audience"] = target
    return finish_scout(brief, notes, work)


def finish_scout(brief: Dict[str, Any], notes: str, work: Path) -> Dict[str, Any]:
    """DROP인데 타임스탬프 있는 유튜브 CLIP 후보가 있으면 1회 시각 검증 후 재판정(v1.1.5), 그 뒤 v1.1.4 코드 검사."""
    # 실사 PHOTO가 없으면 증거가 CLIP뿐이므로, DROP이든 PASS든 화면을 직접 확인한다(조건부 PASS로 새는 것 방지).
    photos = [a for a in brief["available_assets"] if a["type"] == "PHOTO" and (a.get("ref") or "").strip()]
    if (brief["decision"] == "DROP" or not photos) and not brief["recommended_structure"].startswith(STORY_STRUCTS):
        cands = [a for a in brief["available_assets"] if a["type"] == "CLIP" and _yt_ts(a.get("ref") or "")][:2]
        if cands:
            checks = []
            for i, a in enumerate(cands):
                try:
                    checks.append(verify_clip(a, brief["topic"], work / f"verify_{i}"))
                except Exception as e:  # noqa: BLE001
                    checks.append({"match": "UNCERTAIN", "reason": f"검증 실패: {e}"[:200], "seen": "", "ref": a["ref"]})
            brief = rejudge_with_verification(brief, checks, notes)
            brief["clip_verification"] = checks
    why = asset_rule_check(brief)
    if brief["decision"] == "PASS" and why:
        brief["decision"], brief["drop_reason"] = "DROP", why
    return brief


# ---------------------------------------------------------------- v1.2.0: 4대 경로 분기 + 구조별 에셋 규칙
REAL_REQUIRED = ("01_", "02_", "03_")   # 시연·큐레이션·튜토리얼: 실사 CLIP·PHOTO 증거 필수
STORY_STRUCTS = ("04_", "05_")          # 기밀·썰: PHOTO(자료/뉴스/캡처) + AI_IMG 허용, 출처 2개 교차 검증 필수
ROUTES = ["route1", "route2", "demo", "story"]
ROUTE_RULES = {
    "route1": ("[Route 1 · YouTube API 이상치 후보] 씨앗은 유튜브 이상치 영상이다. 그 영상이 왜 터졌는지 각도를 뽑고, "
               "롱폼이면 핵심 30초 구간을 CLIP ref에 'URL&t=<시작초>'로, desc 맨 앞에 '<시작초>-<끝초>'로 적는다. "
               "후보가 쇼츠(SHORT)면 그 영상 화면은 쓰지 않는다(숏폼 출처 워터마크 규칙) — 주제 신호로만 쓰고 원출처 롱폼·실사 자료를 따로 찾는다."),
    "route2": ("[Route 2 · 네이버 데이터랩 키워드] 씨앗은 데이터랩 캡처에서 뽑은 고각성 키워드다. 제품·꿀팁 성격이면 Route 3-A(시연 증거), "
               "이슈·이야기 성격이면 Route 3-B(멀티소스 썰)로 판단해 그 규칙을 따른다."),
    "demo": ("[Route 3-A · 시연형] 유튜브·틱톡·블로그 리뷰에서 실제 CLIP 또는 PHOTO 비포/애프터 증거를 확보해 01~03 구조로 연결한다."),
    "story": ("[Route 3-B · 멀티소스 썰형] 유튜브에 국한하지 말고 X(트위터)·틱톡·국내외 커뮤니티(레딧·에펨코리아·더쿠·블라인드 등)·블로그를 검색해 "
              "반전·기밀·실화 썰을 찾아 04_secret_hack 또는 05_story_twist로 연결한다. 단순 무해한 잡학(저각성)은 DROP. "
              "반전·분노·충격적 대비·실생활 해킹이 있는 썰만 채택. 주작·루머 방지: 서로 다른 출처 최소 2개 교차 검증 또는 언론·공식 확인 사례만 PASS. "
              "화면은 PHOTO(자료·뉴스·캡처 이미지 URL) + AI_IMG 조합 허용."),
}


def _domain(u: str) -> str:
    m = re.match(r"https?://(?:www\.|m\.)?([^/]+)", u or "")
    return m.group(1).lower() if m else ""


def asset_rule_check(brief: Dict[str, Any]) -> str:
    """v1.2.0 구조별 에셋 규칙. 통과면 빈 문자열, 아니면 DROP 사유."""
    st = brief["recommended_structure"]
    real = [a for a in brief["available_assets"] if a["type"] in ("CLIP", "PHOTO") and (a.get("ref") or "").strip()]
    if st.startswith(STORY_STRUCTS):
        doms = {_domain(f["url"]) for f in brief["fact_sources"]} - {""}
        if len(doms) < 2:
            return f"v1.2.0: {st}(썰형)인데 서로 다른 출처 {len(doms)}개 — 최소 2개 교차 검증 필요"
        return ""
    if not real:
        return f"v1.2.0: {st}는 실사 증거 필수인데 ref 있는 CLIP·PHOTO 0개"
    return ""


# ---------------------------------------------------------------- v1.1.5: 유력 클립 시각 검증 + 자동 소재 전환
BIN = ROOT / "bin"
VERIFY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["match", "reason", "seen"],
    "properties": {"match": {"type": "string", "enum": ["MATCH", "MISMATCH", "UNCERTAIN"]},
                   "reason": STR, "seen": STR},
}
SEED_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["seed", "source", "why"],
    "properties": {"seed": STR, "source": {"type": "string", "enum": ["shopping", "longform", "trend"]}, "why": STR},
}


def _yt_ts(ref: str) -> Optional[tuple]:
    """유튜브 URL에서 (url, 시작초)를 뽑는다. 타임스탬프 없으면 None."""
    ref = ref or ""
    if "youtu" not in ref:
        return None
    url = ref.split()[0]
    m = re.search(r"[?&]t=(\d+)", url)
    if m:
        return url, int(m.group(1))
    m = re.search(r"(?<!\d)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?!\d)", ref[len(url):])  # 'URL 01:58~' 꼴
    if m:
        return url, int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return None


def _grab_frames(url: str, start: int, work: Path, n: int = 3) -> List[Path]:
    """해당 구간만 스트림에서 프레임 n장을 뜬다(영상 파일은 저장하지 않음, 임시 폴더는 호출 뒤 삭제)."""
    work.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([str(BIN / "yt-dlp.exe"), "-g", "-f", "bv*[height<=720]/bv*/b", "--no-playlist",
                        "--no-warnings", url], capture_output=True, text=True, encoding="utf-8", errors="ignore",
                       timeout=120)
    stream = (r.stdout.strip().splitlines() or [""])[0]
    if not stream:
        raise RuntimeError(f"스트림 주소 실패: {r.stderr.strip()[-200:]}")
    frames = []
    for k, off in enumerate([1, 4, 8][:n]):
        f = work / f"f{k}.jpg"
        subprocess.run([str(BIN / "ffmpeg.exe"), "-y", "-loglevel", "error", "-ss", str(start + off), "-i", stream,
                        "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "4", str(f)], timeout=120)
        if f.exists() and f.stat().st_size > 1000:
            frames.append(f)
    return frames


def verify_clip(asset: Dict[str, Any], product: str, work: Path) -> Dict[str, Any]:
    """v1.1.5 패치 1: 제품 일치만 불확실한 유력 클립을 2~3컷 캡처해 확인하고, 캡처는 즉시 지운다."""
    url, start = _yt_ts(asset["ref"])
    try:
        frames = _grab_frames(url, start, work)
        if not frames:
            return {"match": "UNCERTAIN", "reason": "프레임 캡처 실패", "seen": "", "ref": asset["ref"], "frames": 0}
        content: List[Dict[str, Any]] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                          "data": base64.b64encode(f.read_bytes()).decode()}} for f in frames]
        content.append({"type": "text", "text": (
            f"위 이미지는 유튜브 {url} 의 {start}초 부근에서 뜬 {len(frames)}컷이다.\n확인할 제품: {product}\n"
            f"클립 설명: {asset['desc']}\n화면에 이 제품(모양·색·포장·이름)이 실제로 보이고 그 제품으로 청소·사용하는 장면이면 MATCH, "
            "다른 제품이면 MISMATCH, 화면만으로 판단 못 하면 UNCERTAIN. 보이는 것(seen)을 구체적으로 적고, 추측하지 마라.")})
        v = L.call_json("너는 영상 캡처 속 제품이 지정 제품과 같은지 판정하는 검수자다. 보이는 것만 근거로 한다.",
                        content, VERIFY_SCHEMA, effort="medium", max_tokens=4000)
        v["ref"], v["frames"] = asset["ref"], len(frames)
        return v
    finally:
        shutil.rmtree(work, ignore_errors=True)  # 캡처 이미지 즉시 삭제


def rejudge_with_verification(brief: Dict[str, Any], checks: List[Dict[str, Any]], notes: str) -> Dict[str, Any]:
    sys_p = L.skill_text("shorts-scout", "references/01_source_parsers.md", "references/02_proof_and_arousal_gate.md")
    ask = ("아래는 00_topic_brief.json과, 유력 클립을 실제로 캡처해 본 시각 검증 결과다. "
           "검증에서 MATCH가 나온 클립은 desc에 '[시각 검증 MATCH]'를 붙여 증거 실사로 인정하고, MISMATCH 클립은 available_assets에서 뺀다. "
           "그 결과 증거 비트용 ref 있는 CLIP·PHOTO가 1개 이상이고 다른 탈락 사유도 해결되면 PASS, 아니면 DROP으로 다시 판정하라. "
           "새 사실을 지어내지 마라.\n\n시각 검증:\n" + json.dumps(checks, ensure_ascii=False, indent=2)
           + "\n\n기존 brief:\n" + json.dumps(brief, ensure_ascii=False, indent=2)
           + ("\n\n원 조사 노트:\n" + notes if notes else ""))
    return L.call_json(sys_p, ask, BRIEF_SCHEMA)


def next_seed(excluded: List[Dict[str, str]], account: str, source: str, target: str = "") -> Dict[str, Any]:
    """v1.1.5 패치 2: 탈락 소재를 피해 실사 증거(CLIP·PHOTO) 확보가 쉬운 고각성 소재로 씨앗을 자동 교체."""
    ask = (f"{now_context()}\n계정: {account}\n이전 입력 소스 유형: {source}\n"
           + (f"타겟 고객층(사용자 선택, 유지할 것): {target}\n" if target else "")
           + "탈락한 소재와 사유(같은 소재·같은 각도 금지):\n" + json.dumps(excluded, ensure_ascii=False, indent=2)
           + "\n\n다음에 조사할 쇼츠 소재 씨앗 1개를 골라라. 조건: 유튜브 시연 영상(타임스탬프로 제품이 화면에 또렷이 나옴)이나 "
             "후기 실사 사진을 쉽게 찾을 수 있는 소재(예: 다이소·쿠팡 리뷰 많은 생활 꿀템, 지금 계절의 결로·세탁·보관 꿀팁), "
             "고각성(손실회피·정보격차·반전), 탈락 사유를 되풀이하지 않을 것. seed는 검색 가능한 구체 상품·주제 한 줄.")
    sys_p = L.skill_text("shorts-scout", "references/02_proof_and_arousal_gate.md")
    return L.call_json(sys_p, ask, SEED_SCHEMA, effort="medium", max_tokens=4000)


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
# ---------------------------------------------------------------- v1.2.1: 타겟 고객층 선선택 게이트(Route 2·3)
TARGET_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["options"],
                 "properties": {"options": {"type": "array", "items": {
                     "type": "object", "additionalProperties": False, "required": ["label", "focus"],
                     "properties": {"label": STR, "focus": STR}}}}}
EXIT_NEED_TARGET = 5


def target_options(keyword: str) -> List[Dict[str, str]]:
    sys_p = L.skill_text("shorts-scout", "references/03_target_persona_matrix.md")
    ask = (f"{now_context()}\n입력 상품/키워드: {keyword}\n이 상품에 맞는 타겟 고객층 후보를 정확히 3개 골라라. "
           "label은 '연령대 성별 (핵심 각도)' 한 줄(예: '20~40대 여성 (셀럽 스타일/핏 중심)'), focus는 그 타겟으로 갈 때 "
           "소싱·훅 방향 한 줄. 매트릭스를 따르되 상품에 안 맞는 타겟은 빼라(예: 키즈 상품이면 시니어는 손주 선물 각도로).")
    opts = L.call_json(sys_p, ask, TARGET_SCHEMA, effort="medium", max_tokens=3000)["options"][:3]
    return opts + [{"label": "직접 입력", "focus": "사용자가 적은 타겟을 그대로 쓴다"}]


def target_gate(keyword: str, out: Path, answer: str) -> Optional[str]:
    """답(번호 또는 직접 입력)이 있으면 target_audience 문자열을 돌려주고, 없으면 질문을 출력·저장하고 None."""
    qf = out / "00_target_question.json"
    if answer:
        if answer.strip().isdigit() and qf.exists():
            opts = json.loads(qf.read_text(encoding="utf-8"))["options"]
            n = int(answer.strip())
            if 1 <= n <= len(opts) and opts[n - 1]["label"] != "직접 입력":
                o = opts[n - 1]
                return f"{o['label']} — {o['focus']}"
            raise SystemExit(f"--target {answer}: 번호가 없거나 '직접 입력'입니다. 타겟을 글로 적어 --target \"...\"로 주세요.")
        return answer.strip()
    out.mkdir(parents=True, exist_ok=True)
    opts = target_options(keyword)
    _write(qf, {"keyword": keyword, "options": opts})
    print(f"\n[타겟 선택 필요] '{keyword}' — 어떤 고객층을 노릴까요?")
    for i, o in enumerate(opts, 1):
        print(f"  {i}) {o['label']}" + ("" if o["label"] == "직접 입력" else f"  — {o['focus']}"))
    print(f"답을 받은 뒤: 같은 명령에 --out {out} --target <번호 또는 직접 적은 타겟>을 붙여 다시 실행")
    return None


DATALAB_DIR = ROOT / "inputs" / "datalab"
KW_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["keywords"],
             "properties": {"keywords": {"type": "array", "items": {
                 "type": "object", "additionalProperties": False, "required": ["keyword", "kind", "why"],
                 "properties": {"keyword": STR, "kind": {"type": "string", "enum": ["demo", "story"]}, "why": STR}}}}}


def datalab_keywords() -> List[Dict[str, Any]]:
    """v1.2.0 Route 2: inputs/datalab/ 캡처 이미지에서 고각성 키워드 3~5개(제품·꿀팁=demo, 이슈·이야기=story)."""
    imgs = sorted([p for p in DATALAB_DIR.glob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")])[:5]
    if not imgs:
        return []
    mt = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    content: List[Dict[str, Any]] = [{"type": "image", "source": {"type": "base64", "media_type": mt[p.suffix.lower()],
                                      "data": base64.b64encode(p.read_bytes()).decode()}} for p in imgs]
    content.append({"type": "text", "text": f"{now_context()}\n네이버 데이터랩 캡처다. 화면에 실제로 보이는 검색어 중 쇼츠로 터질 고각성 "
                    "키워드 3~5개를 골라라(화면에 없는 말 금지). 제품·꿀팁 성격이면 kind=demo, 이슈·이야기 성격이면 kind=story."})
    return L.call_json("너는 검색 트렌드 캡처에서 쇼츠 소재 키워드를 고르는 기획자다.", content, KW_SCHEMA,
                       effort="medium", max_tokens=4000)["keywords"][:5]


def _cand_seed(c: Dict[str, Any]) -> str:
    return (f"{c['title']} ({c['url']}, 채널 {c.get('channel_title', '')}, {c.get('kind', '')} {c.get('duration_sec', '')}초, "
            f"조회 {c.get('view_count', 0):,}, 이상치 {c.get('outlier_score')}배, 시간당 {c.get('views_per_hour')})")


def _exclude_video(video_id: str, reason: str) -> None:
    spec = importlib.util.spec_from_file_location("yt_outlier_scout", ROOT / "scripts" / "yt_outlier_scout.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.add_excluded(video_id, reason)


def run(seed: str, account: str, source: str, out: Path, tone: Optional[str] = None,
        reuse_brief: Optional[Path] = None, route: str = "demo",
        candidates: Optional[List[Dict[str, Any]]] = None, target: str = "") -> int:
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "run_log.jsonl")
    g1 = _gate1()
    dropped: List[str] = []
    excluded_topics: List[Dict[str, str]] = []
    work = out / "_verify"  # 실행마다 따로(병렬 실행 시 서로 지우지 않게)
    queue = list(candidates or [])
    cur_vid: Optional[str] = None
    for t in range(MAX_SCOUT_ATTEMPTS):
        if queue:  # v1.2.0 Route 1: API 후보를 순서대로(DROP이면 다음 후보)
            c = queue.pop(0)
            cur_vid, seed = c["video_id"], _cand_seed(c)
            source = "longform" if c.get("kind") == "LONG" else "trend"
            log("candidate", attempt=t + 1, video_id=cur_vid, outlier=c.get("outlier_score"), title=c["title"])
        elif t > 0:  # v1.1.5: 사용자에게 묻지 않고 씨앗 자동 교체
            cur_vid = None
            ns = next_seed(excluded_topics, account, source, target)
            seed, source = ns["seed"], ns["source"]
            log("auto_pivot", attempt=t + 1, seed=seed, source=source, why=ns["why"])
        if t == 0 and reuse_brief is not None:
            brief = finish_scout(json.loads(reuse_brief.read_text(encoding="utf-8")), "", work)
        else:
            brief = scout(seed, source, account, dropped, work, route if cur_vid or t == 0 else "demo", target)
        _write(out / f"00_topic_brief_try{t + 1}.json", brief)
        _write(out / "00_topic_brief.json", brief)
        log("scout", attempt=t + 1, seed=seed, decision=brief["decision"], topic=brief["topic"],
            structure=brief["recommended_structure"], proof=len(brief["proof_evidence"]),
            verification=[{"ref": c["ref"], "match": c["match"]} for c in brief.get("clip_verification", [])],
            drop_reason=brief["drop_reason"])
        if brief["decision"] == "DROP" or not brief["proof_evidence"]:
            excluded_topics.append({"seed": seed, "topic": brief["topic"],
                                    "reason": brief["drop_reason"] or "1차 증거 없음"})
            dropped.append(brief["topic"])
            if cur_vid:
                _exclude_video(cur_vid, brief["drop_reason"] or "1차 증거 없음")  # excluded_video_ids
            continue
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
        excluded_topics.append({"seed": seed, "topic": brief["topic"], "reason": "qa-critic retry 한도 도달(85점 미달)"})
        if cur_vid:
            _exclude_video(cur_vid, "qa-critic retry 한도 도달(85점 미달)")
        log("topic_rejected", topic=brief["topic"], note="retry 한도 도달 → 다음 소재로 자동 전환")
    _write(out / "circuit_breaker.json", excluded_topics)
    log("stop", reason=f"서킷 브레이커: 소재 {MAX_SCOUT_ATTEMPTS}회 연속 실패", summary=excluded_topics)
    return 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", default="", help="소재 씨앗(상품명·롱폼 링크·이슈). --candidates를 주면 생략 가능")
    ap.add_argument("--route", default="demo", choices=ROUTES,
                    help="v1.2.0 경로: route1(API 이상치) · route2(데이터랩 키워드) · demo(3-A 시연형) · story(3-B 멀티소스 썰형)")
    ap.add_argument("--candidates", help="yt_outlier_scout.py가 만든 00_scout_candidates.json(Route 1·2)")
    ap.add_argument("--account", required=True)
    ap.add_argument("--source", default="shopping", choices=["shopping", "longform", "trend"])
    ap.add_argument("--tone", choices=["haeyo", "eumseum", "banmal"], help="gate1 말투 강제(없으면 대본의 expected_tone)")
    ap.add_argument("--out")
    ap.add_argument("--reuse-brief", help="1차 시도에 기존 00_topic_brief.json을 다시 써서 시각 검증부터(v1.1.5)")
    ap.add_argument("--target", default="", help="v1.2.1 타겟 고객층: 질문에서 고른 번호 또는 직접 적은 타겟(Route 2·3)")
    a = ap.parse_args()
    out = Path(a.out) if a.out else ROOT / "temp" / "rsi" / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    cands = json.loads(Path(a.candidates).read_text(encoding="utf-8"))["candidates"] if a.candidates else None
    route = a.route
    target = ""
    if route == "route2" and not cands:  # 데이터랩 캡처 → 키워드 → demo는 keyword 모드 영상 후보, story는 웹 탐색 씨앗
        kf = out / "00_datalab_keywords.json"  # 타겟 질문 뒤 재실행 때 같은 키워드를 쓰도록 저장
        if kf.exists():
            kws = json.loads(kf.read_text(encoding="utf-8"))
        else:
            kws = datalab_keywords()
            out.mkdir(parents=True, exist_ok=True)
            _write(kf, kws)
        print("[datalab] " + json.dumps(kws, ensure_ascii=False))
        target = target_gate(", ".join(k["keyword"] for k in kws), out, a.target) if kws else ""
        if kws and target is None:
            sys.exit(EXIT_NEED_TARGET)
        demo = [k["keyword"] for k in kws if k["kind"] == "demo"]
        story = [k["keyword"] for k in kws if k["kind"] == "story"]
        if demo:
            out.mkdir(parents=True, exist_ok=True)
            import subprocess as sp
            sp.run([sys.executable, str(ROOT / "scripts" / "yt_outlier_scout.py"), "--mode", "keyword",
                    "--keywords", ",".join(demo), "--out", str(out)], check=False)
            f = out / "00_scout_candidates.json"
            cands = json.loads(f.read_text(encoding="utf-8"))["candidates"] if f.exists() else None
            route = "demo"
        elif story:
            a.seed, route = story[0], "story"
        if not cands and not a.seed:
            ap.error("inputs/datalab/에 캡처가 없거나 키워드를 못 뽑음")
    if not a.seed and not cands:
        ap.error("--seed 또는 --candidates 필요")
    if route in ("demo", "story") and not a.candidates and not target:  # Route 3 수동 소재: 타겟 먼저(Route 1은 무인 유지)
        target = target_gate(a.seed, out, a.target)
        if target is None:
            sys.exit(EXIT_NEED_TARGET)
    sys.exit(run(a.seed, a.account, a.source, out, a.tone, Path(a.reuse_brief) if a.reuse_brief else None,
                 route, cands, target or ""))


if __name__ == "__main__":
    main()
