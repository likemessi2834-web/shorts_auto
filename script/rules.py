"""Claude 응답 뒤에 코드가 강제하는 결정적 규칙 (T-09, #44). 모델을 믿지 않는다.

- 제목: 공백 제외 글자 수 15~30만 남기고 홀수 길이를 앞에(docs/01 §2.3). 금지어(avoid_sources) 포함 제목 제거.
- 상단 캡션: 기본 3단어. 3단어가 아니면 키워드·레퍼런스 근거(variation_reason)가 있어야 남긴다.
- 훅: 상투적 인사로 시작하면 버린다(docs/01 §2.1). 인사 패턴은 avoid_sources의 `generic_greeting`
  항목 entries가 있으면 그것을, 없으면 아래 GREETINGS(검증기용 최소 목록)를 쓴다.
- beat: 구조(narrative_structures.json)에 없는 beat는 버리고(랭킹의 Build 등), 빠진 beat는 위반.
  랭킹 구조는 time_hint로 시간을 고정한다: 범위(0~2s) 그대로, 'Ns부터' beat(카운트다운) 시작 = N초,
  길이 힌트(1s) beat(선정 기준 1줄)는 카운트다운 구간 안(순위 전환 중)에 그 길이로 넣는다.
- 대본(T-10, #45, clean_script): 단일 보이스는 모두 Voice A, 이중은 B를 정리·해설 줄에만. beat 순서 유지,
  첫 줄 = 선택된 훅(인사 금지), 플랜 끝 × MIN_FILL ≤ 추정 길이(KO_CHARS_PER_SEC) ≤ 플랜 끝 시각.
위반은 사유 문자열 목록으로 돌려준다 → engine·writer가 Claude에게 한 번 다시 묻는다.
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


# ---------- 대본 (T-10, #45) ----------
# 한국어 쇼츠 내레이션(TTS 1.0x) 말하기 속도 추정: 공백 제외 글자(≈음절)/초. 보수적으로 잡아 길이 초과를 막는다.
KO_CHARS_PER_SEC = 6.0
LINE_GAP_S, SPEED_RANGE = 0.25, (0.95, 1.18)  # config/tts.json(dual.gap_sec·speed)이 있으면 그것이 우선
PAUSE_MAX_S = 0.5  # 휴지 삽입 0.3~0.5초(docs/04 §1 D)
MAX_B_SHARE = 0.5  # 이중 보이스: 해설(Voice B) 줄은 절반 이하 — B는 정리·해설 줄에만(보이스 변주)
MIN_FILL = 0.6  # 추정 길이가 플랜 끝의 60%도 안 되면 빈 구간(Dead Air)이 길어 다시 묻는다


def line_seconds(text: str, speed: Optional[float] = None, cps: float = KO_CHARS_PER_SEC) -> float:
    return chars(text) / (cps * (speed or 1.0))


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text or "").lower()


def _script_line(i: int, ln: Any, known: Dict[str, int], spec: Dict[str, Any], log: List[str], bad: List[str]):
    if not isinstance(ln, dict):
        bad.append(f"{i}번째 줄: 객체가 아님")
        return None
    text, bid = re.sub(r"\s+", " ", ln.get("text") or "").strip(), ln.get("beat_id")
    if not text:
        bad.append(f"{i}번째 줄: 빈 대사")
    elif bid not in known:
        bad.append(f"{i}번째 줄 '{text}': 플랜에 없는 beat {bid!r}")
    elif w := _has_avoid(text, spec["avoid"]):
        bad.append(f"{i}번째 줄 '{text}': 금지어 '{w}' 포함")
    else:
        out = {"beat_id": bid, "voice": ln.get("voice") if ln.get("voice") in ("A", "B") else "A", "text": text}
        pause = _num(ln.get("pause_after_s"))
        if pause and pause > EPS:
            if pause > PAUSE_MAX_S:
                log.append(f"{i}번째 줄 휴지 {pause}s → {PAUSE_MAX_S}s")
            out["pause_after_s"] = round(min(pause, PAUSE_MAX_S), 2)
        speed = _num(ln.get("speed"))
        if speed and abs(speed - 1.0) > EPS:
            lo, hi = spec["speed_range"]
            fixed = round(min(max(speed, lo), hi), 3)
            if abs(fixed - speed) > EPS:
                log.append(f"{i}번째 줄 배속 {speed}x → {fixed}x (범위 {lo}~{hi})")
            if abs(fixed - 1.0) > EPS:
                out["speed"] = fixed
        return out
    return None


def _voices(lines: List[Dict[str, Any]], mode: str, log: List[str], bad: List[str]) -> None:
    nb = sum(ln["voice"] == "B" for ln in lines)
    if mode != "dual":
        if nb:
            log.append(f"단일 보이스: Voice B 줄 {nb}개를 Voice A로")
        for ln in lines:
            ln["voice"] = "A"
        return
    if lines[0]["voice"] == "B":
        lines[0]["voice"], nb = "A", nb - 1
        log.append("이중 보이스: 첫 줄(훅)은 메인 Voice A로")
    if nb == 0:
        bad.append("이중 보이스인데 해설(Voice B) 줄이 없음 — 정리·해설 줄을 B로")
    elif nb > MAX_B_SHARE * len(lines):
        bad.append(f"해설(Voice B) 줄이 {nb}/{len(lines)}개 — B는 정리·해설 줄에만(절반 이하)")


def _beat_order(lines: List[Dict[str, Any]], beats: List[Dict[str, Any]], bad: List[str]) -> None:
    """상위 beat는 플랜 순서대로만 나온다. within beat(랭킹 선정 기준 줄)는 상위 beat 줄 사이에 들어간다."""
    order = {b["id"]: i for i, b in enumerate(beats)}
    host = {b["id"]: b.get("within") or b["id"] for b in beats}
    last = -1
    for ln in lines:
        idx = order[host[ln["beat_id"]]]
        if idx < last:
            bad.append(f"beat 순서 어긋남: '{ln['text']}'({ln['beat_id']})가 {beats[last]['id']} 뒤에 옴")
            break
        last = idx
    missing = [b["id"] for b in beats if b["id"] not in {ln["beat_id"] for ln in lines}]
    if missing:
        bad.append(f"대사가 없는 beat: {', '.join(missing)} — 모든 beat에 한 줄 이상")


def layout(lines: List[Dict[str, Any]], beats: List[Dict[str, Any]], cps: float, gap: float) -> float:
    """줄마다 추정 start_s·end_s를 채운다. beat 첫 줄은 플랜의 beat 시작보다 앞서지 않는다. 끝 시각을 돌려준다."""
    start_of = {b["id"]: b["start_s"] for b in beats}
    t, prev, end = 0.0, None, 0.0
    for ln in lines:
        if ln["beat_id"] != prev:
            t = max(t, start_of[ln["beat_id"]])
            prev = ln["beat_id"]
        end = t + line_seconds(ln["text"], ln.get("speed"), cps)
        ln["start_s"], ln["end_s"] = round(t, 2), round(end, 2)
        t = end + ln.get("pause_after_s", 0.0) + gap
    return round(end, 2)


def clean_script(raw: Any, spec: Dict[str, Any]):
    """(lines 또는 None, 기록, 위반). spec: beats·voice_mode·hook·greetings·avoid·cps·gap·speed_range·end_s.
    단일 보이스는 모두 A, 이중은 첫 줄 A·B 있음·B 절반 이하. beat 순서, 첫 줄 = 선택 훅(인사 금지), 끝×MIN_FILL ≤ 길이 ≤ 끝."""
    log: List[str] = []
    bad: List[str] = []
    beats = spec["beats"]
    known = {b["id"]: i for i, b in enumerate(beats)}
    raw_lines = raw.get("lines") if isinstance(raw, dict) else None
    lines = [ln for i, r in enumerate(raw_lines or [], 1) if (ln := _script_line(i, r, known, spec, log, bad))]
    if not lines:
        return None, log, bad + ["대사가 한 줄도 없음"]
    _voices(lines, spec["voice_mode"], log, bad)
    _beat_order(lines, beats, bad)
    first = lines[0]["text"]
    if g := is_greeting(first, spec["greetings"]):
        bad.append(f"첫 줄 '{first}': 상투적 인사('{g.strip()}')로 시작 — 0~2초는 훅으로 연다")
    if spec.get("hook") and _norm(spec["hook"]) not in _norm(first):
        bad.append(f"첫 줄 '{first}'에 선택된 훅 '{spec['hook']}'이 없음 — 훅 문구로 연다")
    end = layout(lines, beats, spec["cps"], spec["gap"])
    total = sum(chars(ln["text"]) for ln in lines)
    if end > spec["end_s"] + EPS:
        over = int((end - spec["end_s"]) * spec["cps"]) + 1
        bad.append(f"추정 길이 {end}s가 플랜 끝 {spec['end_s']}s를 넘음(공백 제외 {total}자, "
                   f"{spec['cps']}자/초) — 약 {over}자 줄인다")
    elif end < MIN_FILL * spec["end_s"]:
        bad.append(f"추정 길이 {end}s가 플랜 끝 {spec['end_s']}s의 {int(MIN_FILL * 100)}%보다 짧음"
                   f"(공백 제외 {total}자) — 빈 구간 없이 beat를 채운다")
    for i, ln in enumerate(lines, 1):
        ln["id"] = f"ln_{i:02d}"
    return (None if bad else lines), log, bad
