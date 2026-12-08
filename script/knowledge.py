"""prompts/knowledge/ 읽기와 전개 구조 후보 고르기 (T-09, #44).

심리·전개 구조·어휘·금지어 목록은 코드에 두지 않고 모두 prompts/knowledge/*.json에서 읽는다.
코드는 데이터에서 '힌트 점수'만 매기고, 최종 구조 선택은 Claude가 한다(engine.py).

포맷 → 기본 구조: narrative_structures 항목에 `formats` 필드가 있으면 그것을 쓰고, 없으면
FORMAT_SEED(docs/01 §2.2의 4포맷)로 대신한다. FORMAT_SEED의 구조 id는 파일에 실제로 있어야 한다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "prompts" / "knowledge"
FILES = ("narrative_structures", "hook_triggers", "vocabulary_pool", "material_psychology_matrix",
         "reference_cases", "avoid_sources")
FORMATS = ("story", "ranking", "expose", "breaking")
# narrative_structures.json에 `formats` 필드가 생기기 전까지 쓰는 docs/01 §2.2 대응표(구조 id만, 내용은 파일).
FORMAT_SEED = {"story": "story_shopping", "ranking": "ranking", "expose": "expose_experiment",
               "breaking": "breaking_issue"}
TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]{2,}")
SECTION_RE = re.compile(r"§\s*\d+\s*#\s*\d+")


class KnowledgeError(ValueError):
    pass


def load(knowledge_dir: Optional[Path] = None) -> Dict[str, List[Dict[str, Any]]]:
    """{파일 id: items}. 없는 파일이나 items 없는 파일은 KnowledgeError."""
    return {name: read_items(name, knowledge_dir) for name in FILES}


def read_items(name: str, knowledge_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """prompts/knowledge/<name>.json의 items. 없거나 items가 없으면 KnowledgeError."""
    path = Path(knowledge_dir or KNOWLEDGE) / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise KnowledgeError(f"지식 파일을 읽지 못함: {path} ({e})") from e
    if not isinstance(data.get("items"), list):
        raise KnowledgeError(f"{path}: items 목록 없음")
    return data["items"]


def style_elements(knowledge_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """연출 요소 선제안 목록(style_preferences.json items). 6대 요소 + 확장 규칙으로 추가된 항목 전부.
    name = job 요소 이름, options = 후보, first_choice = 에이전트 1순위 option id (T-10, #45)."""
    items = read_items("style_preferences", knowledge_dir)
    bad = [it.get("id") for it in items if not isinstance(it, dict) or not it.get("name")]
    if bad:
        raise KnowledgeError(f"style_preferences.json: name 없는 항목 {bad}")
    return items


def structures(kb: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    return {s["id"]: s for s in kb["narrative_structures"]}


def format_map(kb: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    """포맷 → 그 포맷의 기본 구조 id 목록."""
    tagged: Dict[str, List[str]] = {f: [] for f in FORMATS}
    for s in kb["narrative_structures"]:
        for f in s.get("formats") or []:
            tagged.setdefault(f, []).append(s["id"])
    known = structures(kb)
    for f, sid in FORMAT_SEED.items():
        if not tagged.get(f) and sid in known:
            tagged[f] = [sid]
    return tagged


def ranking_ids(kb: Dict[str, List[Dict[str, Any]]]) -> List[str]:
    return format_map(kb).get("ranking", [])


def avoid_words(kb: Dict[str, List[Dict[str, Any]]]) -> List[str]:
    """avoid_sources의 policy=avoid 항목 entries(문자열만). 지금은 비어 있다(neon 확인 후 적립)."""
    words: List[str] = []
    for item in kb["avoid_sources"]:
        if item.get("policy") == "avoid":
            words += [e.strip() for e in item.get("entries") or [] if isinstance(e, str) and e.strip()]
    return words


def avoid_item_entries(kb: Dict[str, List[Dict[str, Any]]], item_id: str) -> List[str]:
    for item in kb["avoid_sources"]:
        if item.get("id") == item_id:
            return [e for e in item.get("entries") or [] if isinstance(e, str) and e.strip()]
    return []


def trigger_setting(kb: Dict[str, List[Dict[str, Any]]], trigger_id: str, key: str, default: Any) -> Any:
    """hook_triggers 항목의 숫자 설정(예: title_formula.min_chars). 필드가 없으면 기본값."""
    for item in kb["hook_triggers"]:
        if item.get("id") == trigger_id and key in item:
            return item[key]
    return default


def _tokens(*texts: Any) -> List[str]:
    out: List[str] = []
    for t in texts:
        if isinstance(t, str):
            out += [tok for tok in TOKEN_RE.findall(t) if tok not in out]
    return out


def _hits(material: str, *texts: Any) -> List[str]:
    return [tok for tok in _tokens(*texts) if tok in material]


def _sections(text: Any) -> List[str]:
    return [re.sub(r"\s+", "", m) for m in SECTION_RE.findall(text or "")]


def match_material(kb: Dict[str, List[Dict[str, Any]]], material: str) -> Dict[str, List[Dict[str, Any]]]:
    """소재 글과 단어가 겹치는 소재-심리 매트릭스 항목과 레퍼런스 사례."""
    matrix = [dict(m, hits=h) for m in kb["material_psychology_matrix"]
              if (h := _hits(material, m.get("material"), m.get("name"), m.get("description")))]
    refs = [dict(r, hits=h) for r in kb["reference_cases"]
            if (h := _hits(material, r.get("name"), r.get("archetype"), r.get("retention_psychology")))]
    return {"matrix": matrix, "references": refs}


def candidate_structures(kb: Dict[str, List[Dict[str, Any]]], material: str, fmt: str) -> List[Dict[str, Any]]:
    """포맷에 맞는 구조 후보를 힌트 점수 순으로(포맷 기본 구조가 맨 앞). 최종 선택은 Claude.

    - ranking: 랭킹 구조만.  - story/expose/breaking: 랭킹을 뺀 전부(기본 구조 우선).  - auto: 전부.
    힌트: 소재와 겹치는 단어(구조 이름·설명), 소재가 닮은 레퍼런스·매트릭스 항목과 같은 출처(§1 #N)인 구조.
    """
    if fmt != "auto" and fmt not in FORMATS:
        raise KnowledgeError(f"알 수 없는 포맷: {fmt} (가능: {', '.join(FORMATS)}, auto)")
    fmap = format_map(kb)
    rank = set(fmap.get("ranking", []))
    if fmt == "ranking":
        if not rank:
            raise KnowledgeError("narrative_structures.json에 랭킹 구조가 없음")
        pool = [s for s in kb["narrative_structures"] if s["id"] in rank]
    elif fmt == "auto":
        pool = list(kb["narrative_structures"])
    else:
        pool = [s for s in kb["narrative_structures"] if s["id"] not in rank]
    base = set(fmap.get(fmt, [])) if fmt != "auto" else set()
    linked: Dict[str, List[str]] = {}
    matched = match_material(kb, material)
    for m in matched["matrix"] + matched["references"]:
        for sec in _sections(m.get("source")):
            linked.setdefault(sec, []).append(m["id"])
    out = []
    for s in pool:
        words = _hits(material, s.get("name"), s.get("description"),
                      *[b.get("name") for b in s.get("beats", [])])
        refs = [rid for sec in _sections(s.get("source")) for rid in linked.get(sec, [])]
        reasons = []
        if s["id"] in base:
            reasons.append(f"{fmt} 포맷 기본 구조")
        if words:
            reasons.append("소재 단어 일치: " + ", ".join(words))
        if refs:
            reasons.append("닮은 레퍼런스·매트릭스: " + ", ".join(refs))
        score = (100 if s["id"] in base else 0) + 10 * len(refs) + len(words)
        out.append({"structure": s, "hint_score": score, "hint_reasons": reasons})
    out.sort(key=lambda c: -c["hint_score"])  # 안정 정렬: 점수가 같으면 파일 순서
    return out


def suggested_triggers(kb: Dict[str, List[Dict[str, Any]]], material: str) -> List[str]:
    """소재와 맞는 매트릭스 항목이 가리키는 훅 트리거 id(데이터에 있는 것만)."""
    known = {t["id"] for t in kb["hook_triggers"]}
    out: List[str] = []
    for m in match_material(kb, material)["matrix"]:
        out += [t for t in m.get("triggers", []) if t in known and t not in out]
    return out


def parse_time_hint(hint: Any) -> Dict[str, float]:
    """구조의 time_hint 해석: '0~2s' → start·end, '3s부터' → start, '1s' → duration. 못 읽으면 {}."""
    if not isinstance(hint, str):
        return {}
    h = hint.strip()
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*~\s*(\d+(?:\.\d+)?)\s*s", h):
        return {"start": float(m.group(1)), "end": float(m.group(2))}
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*s\s*부터", h):
        return {"start": float(m.group(1))}
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*s", h):
        return {"duration": float(m.group(1))}
    return {}
