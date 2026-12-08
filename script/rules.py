"""Claude 응답 뒤에 코드가 강제하는 결정적 규칙 (T-09, #44). 모델을 믿지 않는다.

- 제목: 공백 제외 글자 수 15~30만 남기고 홀수 길이를 앞에(docs/01 §2.3). 금지어(avoid_sources) 포함 제목 제거.
- 상단 캡션: 기본 3단어. 3단어가 아니면 키워드·레퍼런스 근거(variation_reason)가 있어야 남긴다.
- 훅: 상투적 인사로 시작하면 버린다(docs/01 §2.1). 인사 패턴은 avoid_sources의 `generic_greeting`
  항목 entries가 있으면 그것을, 없으면 아래 GREETINGS(검증기용 최소 목록)를 쓴다.
- beat: 구조(narrative_structures.json)에 없는 beat는 버리고(랭킹의 Build 등), 빠진 beat는 위반.
  랭킹 구조는 time_hint로 시간을 고정한다: 범위(0~2s) 그대로, 'Ns부터' beat(카운트다운) 시작 = N초,
  길이 힌트(1s) beat(선정 기준 1줄)는 카운트다운 구간 안(순위 전환 중)에 그 길이로 넣는다.
위반은 사유 문자열 목록으로 돌려준다 → engine이 Claude에게 한 번 다시 묻는다.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import knowledge as K

TITLE_MIN, TITLE_MAX, CAPTION_WORDS = 15, 30, 3  # hook_triggers에 숫자 필드가 생기면 그것이 우선
GREETINGS = ("안녕", "반갑", "여러분", "오늘은", "오늘도", "구독", "좋아요", "hello", "hi ", "hey ")
BASIS_NONE, BASIS_KEYWORD, BASIS_REFERENCE = "none", "keyword", "reference"
EPS = 1e-6


def chars(text: str) -> int:
    """공백(모든 whitespace) 제외 글자 수."""
    return len(re.sub(r"\s+", "", text or ""))


def words(text: str) -> int:
    return len((text or "").split())


def _has_avoid(text: str, avoid: List[str]) -> Optional[str]:
    low = (text or "").lower()
    return next((w for w in avoid if w.lower() in low), None)


def greeting_patterns(kb) -> Tuple[List[str], str]:
    """(패턴, 출처). avoid_sources.generic_greeting이 있으면 그 entries가 정본."""
    data = K.avoid_item_entries(kb, "generic_greeting")
    return (data, "prompts/knowledge/avoid_sources.json#generic_greeting") if data \
        else (list(GREETINGS), "script/rules.py GREETINGS(검증기 기본값)")


def is_greeting(text: str, patterns: List[str]) -> Optional[str]:
    t = re.sub(r"^[\s\"'“”‘’(\[~!?.,…-]+", "", text or "").lower() + " "
    return next((p for p in patterns if t.startswith(p.lower())), None)


def _src(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [dict(it, src=i) for i, it in enumerate(items or []) if isinstance(it, dict)]


def clean_hooks(hooks, patterns: List[str], avoid: List[str]):
    kept, dropped = [], []
    for h in _src(hooks):
        text = (h.get("text") or "").strip()
        if not text:
            dropped.append("훅: 빈 문구")
        elif g := is_greeting(text, patterns):
            dropped.append(f"훅 '{text}': 상투적 인사('{g.strip()}')로 시작 — 0~2초는 주제+호기심 공백으로 연다")
        elif w := _has_avoid(text, avoid):
            dropped.append(f"훅 '{text}': 금지어 '{w}' 포함")
        else:
            kept.append(dict(h, text=text))
    return kept, dropped


def clean_titles(titles, avoid: List[str], lo: int = TITLE_MIN, hi: int = TITLE_MAX, odd_first: bool = True):
    kept, dropped = [], []
    for t in _src(titles):
        text = re.sub(r"\s+", " ", (t.get("text") or "")).strip()
        n = chars(text)
        if not lo <= n <= hi:
            dropped.append(f"제목 '{text}': 공백 제외 {n}자 — {lo}~{hi}자만 허용")
        elif w := _has_avoid(text, avoid):
            dropped.append(f"제목 '{text}': 금지어 '{w}' 포함")
        else:
            kept.append(dict(t, text=text, chars=n))
    if odd_first:
        kept.sort(key=lambda t: t["chars"] % 2 == 0)  # 안정 정렬: 홀수 먼저, 그 안에서는 모델 순서
    return kept, dropped


def clean_captions(captions, ref_ids: List[str], avoid: List[str], default_words: int = CAPTION_WORDS):
    """기본 단어 수면 variation_reason=None. 변주는 근거(키워드가 캡션에 있음 / 있는 레퍼런스 id)가 있어야 남는다."""
    kept, dropped = [], []
    for c in _src(captions):
        text = re.sub(r"\s+", " ", (c.get("text") or "")).strip()
        n, basis = words(text), c.get("variation_basis") or BASIS_NONE
        ref, reason = (c.get("variation_ref") or "").strip(), (c.get("variation_reason") or "").strip()
        base = {"src": c["src"], "text": text, "words": n}
        if not text:
            dropped.append("상단 캡션: 빈 문구")
        elif w := _has_avoid(text, avoid):
            dropped.append(f"상단 캡션 '{text}': 금지어 '{w}' 포함")
        elif n == default_words:
            kept.append(dict(base, variation_basis=BASIS_NONE, variation_ref=None, variation_reason=None))
        elif not reason or basis == BASIS_NONE:
            dropped.append(f"상단 캡션 '{text}': {n}단어인데 변주 근거(키워드·레퍼런스)가 없음 — 기본은 {default_words}단어")
        elif basis == BASIS_KEYWORD and (not ref or ref not in text):
            dropped.append(f"상단 캡션 '{text}': 키워드 근거 '{ref}'가 캡션에 없음")
        elif basis == BASIS_REFERENCE and ref not in ref_ids:
            dropped.append(f"상단 캡션 '{text}': 레퍼런스 근거 '{ref}'가 reference_cases.json에 없음")
        elif basis not in (BASIS_KEYWORD, BASIS_REFERENCE):
            dropped.append(f"상단 캡션 '{text}': 알 수 없는 변주 근거 종류 {basis!r}")
        else:
            kept.append(dict(base, variation_basis=basis, variation_ref=ref, variation_reason=reason))
    return kept, dropped


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def fix_beats(raw_beats, structure: Dict[str, Any], ranking: bool):
    """(beats, 기록, 위반). beat 이름·순서·time_hint는 지식 파일이 정본, 요약·시간은 모델 값."""
    spec = sorted(structure.get("beats", []), key=lambda b: b.get("order", 0))
    known = {b["id"]: b for b in spec}
    log: List[str] = []
    violations: List[str] = []
    got: Dict[str, Dict[str, Any]] = {}
    for b in raw_beats or []:
        bid = (b or {}).get("id")
        if bid not in known:
            log.append(f"구조 '{structure['id']}'에 없는 beat 제거: {bid} ({(b or {}).get('name', '')})")
        elif bid in got:
            log.append(f"중복 beat 제거: {bid}")
        else:
            got[bid] = b
    beats = []
    for s in spec:
        b = got.get(s["id"])
        if b is None:
            violations.append(f"beat 누락: {s['id']}({s.get('name', '')}) — 구조의 beat를 모두 순서대로 채운다")
            continue
        out = {"order": s.get("order"), "id": s["id"], "name": s.get("name", s["id"]),
               "start_s": _num(b.get("start_s")), "end_s": _num(b.get("end_s")),
               "summary": (b.get("summary") or "").strip()}
        if s.get("time_hint"):
            out["time_hint"] = s["time_hint"]
        beats.append(out)
    if violations:
        return beats, log, violations
    if ranking:
        log += [f"구조 규칙: {r}" for r in structure.get("rules", [])]
        violations += _ranking_times(beats, log)
    for b in beats:
        if b["start_s"] is None or b["end_s"] is None or b["start_s"] < 0 or b["end_s"] <= b["start_s"] + EPS:
            violations.append(f"beat {b['id']}: 시간 오류(start_s={b['start_s']}, end_s={b['end_s']})")
    return beats, log, violations


def _set(b: Dict[str, Any], key: str, value: float, log: List[str]) -> None:
    value = round(value, 3)
    if b[key] is None or abs(b[key] - value) > EPS:
        log.append(f"beat {b['id']}.{key}: {b[key]} → {value} (time_hint {b.get('time_hint')})")
    b[key] = value


def _ranking_times(beats: List[Dict[str, Any]], log: List[str]) -> List[str]:
    hints = {b["id"]: K.parse_time_hint(b.get("time_hint")) for b in beats}
    for b in beats:
        h = hints[b["id"]]
        if "end" in h:
            _set(b, "start_s", h["start"], log)
            _set(b, "end_s", h["end"], log)
        elif "start" in h:
            _set(b, "start_s", h["start"], log)
            if b["end_s"] is None or b["end_s"] <= b["start_s"] + EPS:
                return [f"beat {b['id']}: 끝 시간(end_s)이 시작 {b['start_s']}s보다 뒤여야 함"]
    hosts = [b for b in beats if "start" in hints[b["id"]] and "end" not in hints[b["id"]]]
    for b in beats:
        dur = hints[b["id"]].get("duration")
        if dur is None:
            continue
        if not hosts:
            return [f"beat {b['id']}: 들어갈 카운트다운(시작 힌트) beat가 구조에 없음"]
        host = hosts[0]
        if host["end_s"] - host["start_s"] < dur - EPS:
            return [f"beat {host['id']}: 구간이 {dur}s 한 줄({b['id']})을 담기에 짧음"]
        start = b["start_s"] if b["start_s"] is not None else host["start_s"]
        start = min(max(start, host["start_s"]), host["end_s"] - dur)
        _set(b, "start_s", start, log)
        _set(b, "end_s", start + dur, log)
        b["within"] = host["id"]
    return []


def pick(kept: List[Dict[str, Any]], raw_pick: Optional[Dict[str, Any]], label: str, n: int):
    """모델 1순위(원래 목록 index)를 남은 후보에서 찾는다. 빠졌으면 남은 첫 후보로. n개로 자르되 1순위는 남긴다."""
    idx = (raw_pick or {}).get("index")
    reason = ((raw_pick or {}).get("reason") or "").strip()
    chosen = next((c for c in kept if c["src"] == idx), None)
    if chosen is None:
        chosen = kept[0]
        reason = f"(모델 1순위 #{idx}가 규칙에서 빠져 남은 첫 {label} 후보로 대체) {reason}".strip()
    top = kept[:n]
    if chosen not in top:
        top = top[:n - 1] + [chosen]
    return top, chosen, reason or f"남은 첫 {label} 후보"
