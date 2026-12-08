"""공동 분석(T-08, #35) 입력 모음: docs/05 규칙 발췌, 지식 DB 요약, 레퍼런스 DB 성과, Claude 출력 스키마·시스템 프롬프트.

읽기 전용 모듈이다. prompts/·docs/·download/data/에는 쓰지 않는다.
"""

import json
import sqlite3
from pathlib import Path

from .common import ROOT

PLAYBOOK = ROOT / "docs" / "05_reference_co_analysis_playbook.md"
KNOWLEDGE = ROOT / "prompts" / "knowledge"
DB_PATH = ROOT / "download" / "data" / "shorts_db.sqlite"

NO_INVENT = ("입력에 없는 사실(수치·시각·장면·대사·성과)은 지어내지 않는다. 근거가 없으면 '입력에 없음'이라고 쓰고 "
             "확신도를 낮춘다. 시각(초)과 필드 이름은 analysis.json에 있는 것만 인용한다. 모든 글은 한국어로 쓴다.")

SYSTEM_ANALYZE = (
    "너는 한국어 유튜브 쇼츠 레퍼런스 공동 분석의 에이전트(1차 분석 담당)다. 개발 단계 전용 작업이며, "
    "analysis.json(측정값), docs/05 아키타입 매트릭스·규칙, 지식 DB 목록, 성과 데이터(있을 때)를 보고 "
    "이 영상이 왜 작동했는지(또는 왜 약한지) 심리·편집 원리로 설명한다. 각 발견은 analysis.json의 시각·필드를 근거로 들고, "
    "어떤 이론(심리 트리거·편집 원리)인지 밝힌다. 성과 데이터가 없으면 성과에 대해 추측하지 않는다. "
    "사용자가 의견을 낼 수 있도록 판단이 갈리는 지점을 질문으로 남긴다. " + NO_INVENT)

SYSTEM_REVIEW = (
    "너는 한국어 유튜브 쇼츠 레퍼런스 공동 분석의 에이전트(검토/반박 담당)다. 사용자의 1차 의견을 요점별로 나눠 "
    "각각 동의(agree)·부분 동의(partial)·반박(rebut) 중 하나로 판단한다. 사용자에게 맞추려고 동의하지 않는다: "
    "이론이나 성과 데이터와 어긋나면 분명히 반박한다(docs/05 공동 분석 절차). 각 판단의 이유는 이론(theory)이나 "
    "성과 데이터(performance) 중 무엇에 근거했는지 basis에 밝히고, 성과 근거는 입력의 수치만 인용한다. "
    "지식 DB나 규칙으로 남길 만하면 proposed_rule에 한 줄 규칙으로 적고, 없으면 null. " + NO_INVENT)

SYSTEM_DECIDE = (
    "너는 공동 분석 결과를 지식 DB(prompts/knowledge/*.json) 패치 제안으로 옮기는 실행 담당이다. "
    "사용자의 최종 결정이 기준이다: 결정에 없는 내용은 넣지 않고, 결정과 어긋나는 이전 단계 의견은 버린다. "
    "file은 주어진 지식 파일 이름(.json 포함) 중 하나만 쓴다. op=add는 그 파일에 없는 새 id, op=update는 그 파일에 "
    "이미 있는 id여야 하며 update는 기존 항목 전체를 바꾼 최종본을 쓴다(유지할 키도 빠짐없이). item_json은 항목 하나를 "
    "JSON 객체 문자열로 쓴다: id(영문 소문자·숫자·_), name, description은 필수이고 같은 파일의 다른 항목과 같은 모양의 "
    "추가 키를 따른다. status와 source는 프로그램이 채우므로 신경 쓰지 않는다. 적립할 것이 없으면 빈 목록. " + NO_INVENT)

_FINDING = {
    "type": "object", "additionalProperties": False,
    "required": ["point", "evidence", "theory", "confidence"],
    "properties": {
        "point": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"},
                     "description": "analysis.json의 시각(초)·필드 경로 인용"},
        "theory": {"type": "string", "description": "심리·편집 원리"},
        "confidence": {"enum": ["high", "medium", "low"]},
    },
}
_SUMMARY = {
    "type": "object", "additionalProperties": False,
    "required": ["archetype", "audio_tts_strategy", "retention_devices", "shopping_strategy"],
    "properties": {
        "archetype": {"type": "string"},
        "audio_tts_strategy": {"type": "string"},
        "retention_devices": {"type": "array", "items": {"type": "string"}},
        "shopping_strategy": {"type": "string"},
    },
}
ANALYZE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["findings", "summary", "questions_for_user"],
    "properties": {
        "findings": {"type": "array", "items": _FINDING},
        "summary": _SUMMARY,
        "questions_for_user": {"type": "array", "items": {"type": "string"}},
    },
}
REVIEW_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["points", "overall"],
    "properties": {
        "points": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["user_point", "stance", "basis", "reason", "proposed_rule"],
            "properties": {
                "user_point": {"type": "string", "description": "사용자 의견의 요점 하나"},
                "stance": {"enum": ["agree", "partial", "rebut"]},
                "basis": {"enum": ["theory", "performance", "both"]},
                "reason": {"type": "string"},
                "proposed_rule": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            },
        }},
        "overall": {"type": "string", "description": "검토 전체 요약 한두 문장"},
    },
}
PATCH_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["entries"],
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["file", "op", "item_json", "reason"],
        "properties": {
            "file": {"type": "string"},
            "op": {"enum": ["add", "update"]},
            "item_json": {"type": "string", "description": "항목 하나의 JSON 객체 문자열"},
            "reason": {"type": "string"},
        },
    }}},
}


def playbook_rules(path=PLAYBOOK):
    """docs/05의 §1 매트릭스 ~ §4 규칙 (메타데이터·changelog 제외)."""
    text = Path(path).read_text(encoding="utf-8")
    start = text.find("## 1.")
    end = text.find("## changelog")
    return text[start if start >= 0 else 0:end if end >= 0 else len(text)].strip()


def knowledge_files(base=KNOWLEDGE):
    return {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(base).glob("*.json"))}


def knowledge_compact(base=KNOWLEDGE):
    """파일별 [id, name] 목록 (전문 대신 요약)."""
    return {name: [[i.get("id"), i.get("name")] for i in data.get("items", [])]
            for name, data in knowledge_files(base).items()}


def performance(ref_id, db_path=DB_PATH):
    """레퍼런스 DB에 있는 YouTube 영상이면 성과 맥락, 없으면 None. DB는 읽기 전용으로 연다."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return None
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT r.video_id, r.title, r.view_count, r.like_count, r.comment_count, r.duration_sec, "
            "r.published_at, r.outlier_ratio, r.category_type, c.title AS channel_title, "
            "c.subscriber_count, c.avg_views FROM reference_shorts r "
            "LEFT JOIN channels c ON c.channel_id = r.channel_id WHERE r.video_id = ?", (ref_id,)).fetchone()
        if row is None:
            return None
        perf = dict(row)
        views, avg = perf.get("view_count") or 0, perf.get("avg_views") or 0
        perf["views_vs_channel_avg"] = round(views / avg, 2) if avg else None
        perf["like_rate"] = round((perf.get("like_count") or 0) / views, 4) if views else None
        perf["comment_rate"] = round((perf.get("comment_count") or 0) / views, 5) if views else None
        try:
            rows = conn.execute("SELECT date_kst, views, likes, comments FROM daily_stats WHERE video_id = ? "
                                "ORDER BY date_kst DESC LIMIT 7", (ref_id,)).fetchall()
            perf["daily_stats_recent"] = [dict(r) for r in rows]
        except sqlite3.OperationalError:  # 오래된 DB에는 daily_stats가 없다
            perf["daily_stats_recent"] = []
        return perf
    finally:
        conn.close()


def block(title, value):
    body = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
    return f"### {title}\n{body}"


def base_blocks(analysis, perf, knowledge_full=None, knowledge_base=KNOWLEDGE):
    """모든 단계가 공유하는 입력 블록. analysis의 co_analysis는 단계별로 따로 넣으므로 뺀다."""
    measured = {k: v for k, v in analysis.items() if k != "co_analysis"}
    blocks = [block("analysis.json (측정값)", measured),
              block("docs/05 아키타입 매트릭스·분석 항목·실행 규칙", playbook_rules())]
    if knowledge_full:
        blocks.append(block("지식 DB 전문 (prompts/knowledge/*.json)", knowledge_full))
    else:
        blocks.append(block("지식 DB 목록 (파일별 [id, name])", knowledge_compact(knowledge_base)))
    blocks.append(block("성과 데이터 (download/data/shorts_db.sqlite)",
                         perf if perf else "없음 — 레퍼런스 DB에 이 id가 없다. 성과를 추측하지 말 것."))
    return blocks


STANCE = {"agree": "동의", "partial": "부분 동의", "rebut": "반박"}
BASIS = {"theory": "이론", "performance": "성과", "both": "이론+성과"}
CONF = {"high": "높음", "medium": "중간", "low": "낮음"}


def render_analysis(out):
    lines = ["[에이전트 1차 분석]"]
    for n, f in enumerate(out.get("findings", []), 1):
        lines.append(f"{n}. {f['point']} (확신도: {CONF.get(f['confidence'], f['confidence'])})")
        if f.get("evidence"):
            lines.append("   - 근거: " + "; ".join(f["evidence"]))
        lines.append(f"   - 이론: {f['theory']}")
    s = out.get("summary") or {}
    if s:
        lines.append(f"요약: 아키타입={s.get('archetype', '')} / 오디오·TTS={s.get('audio_tts_strategy', '')} / "
                     f"쇼핑={s.get('shopping_strategy', '')}")
        if s.get("retention_devices"):
            lines.append("리텐션 장치: " + ", ".join(s["retention_devices"]))
    if out.get("questions_for_user"):
        lines.append("사용자에게 묻는 질문:")
        lines += [f"- {q}" for q in out["questions_for_user"]]
    return "\n".join(lines)


def render_review(out):
    lines = ["[에이전트 검토/반박]"]
    for n, p in enumerate(out.get("points", []), 1):
        lines.append(f"{n}. [{STANCE.get(p['stance'], p['stance'])}] {p['user_point']}")
        lines.append(f"   - 이유({BASIS.get(p['basis'], p['basis'])} 근거): {p['reason']}")
        if p.get("proposed_rule"):
            lines.append(f"   - 제안 규칙: {p['proposed_rule']}")
    if out.get("overall"):
        lines.append(f"종합: {out['overall']}")
    return "\n".join(lines)
