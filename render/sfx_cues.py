"""효과음 배치 (T-14, #57): 타임라인 + 음성 정렬 → 큐(시각·효과음 id·이유) 목록.

원칙(docs/production.md §3 '기본 편집 효과 (점진 추가)'): 적게 시작한다. 선택된 효과음 요소 옵션(style_preferences.json sfx)이
스타일을, 아래 밀도 상한(MIN_GAP_S·PER_SEC)이 개수를 정한다. 모든 큐에 reason(근거)을 남기고, 우선순위가 높은 큐부터 채운다.
단서: 훅 시작 > 반전(1위 공개) > 장면 전환 > 순위 줄 > 편집 효과 시작(모션 카드·팝인 등) > 감각 키워드.

sensory_sfx.json에는 키워드 트리거가 아직 없다. 항목에 선택 필드 "triggers": ["단어", ...]가 생기면 KEYWORD_SFX와 합쳐 쓴다.
"""

import math
import re

# 옵션 id(style_preferences.json sfx) → {단서 종류: 효과음 id}. 없는 종류는 쓰지 않는다.
PROFILES = {
    "whoosh_pop": {"hook": "pop", "scene": "whoosh", "rank": "pop", "edit": "pop", "keyword": True},
    "sound_cut": {"reveal": "sound_cut_music_drop"},
    "explosion_red": {"hook": "pop", "reveal": "explosion_red_caption", "accent": "explosion_red_caption"},
}
DEFAULT_OPTION = "whoosh_pop"
PRIORITY = {"hook": 0, "reveal": 1, "scene": 2, "rank": 3, "edit": 4, "accent": 4, "keyword": 5}
EDIT_OPS = ("motion_card", "pop_in_bounce", "callout", "keyword_popup")  # punch_in은 훅과 겹쳐 뺀다
ACCENT_OPS = ("accent_color", "caption_invert")
KEYWORD_SFX = {"탄산": "carbonation_sound", "칼": "knife_chop", "썰": "knife_chop", "바삭": "crunch"}
KEYWORD_MAX = 2
LEAD_S = {"scene": 0.1}  # 장면 전환 효과음은 화면보다 살짝 먼저
GAIN_DB = {"whoosh": -9.0, "pop": -8.0, "sound_cut_music_drop": -6.0, "explosion_red_caption": -8.0,
           "crunch": -9.0, "knife_chop": -9.0, "carbonation_sound": -12.0}
DEFAULT_GAIN_DB = -9.0
BGM_DROP_S = {"sound_cut_music_drop": 0.5}  # 이 효과음이 나오기 직전 이만큼 BGM을 완전히 끊는다(사운드 컷)
MIN_GAP_S = 1.0
PER_SEC = 1 / 5  # 5초에 1개 이하
RANK_RE = re.compile(r"(\d+)\s*위")


def cue_limit(duration):
    return max(2, math.ceil(duration * PER_SEC))


def _keywords(items):
    table = dict(KEYWORD_SFX)
    for it in items or []:
        for word in it.get("triggers") or []:
            table[word] = it["id"]
    return table


def _candidates(profile, timeline, alignment, duration, kw_table):
    out = []

    def add(kind, at, sfx, reason):
        out.append({"at": round(max(0.0, at - LEAD_S.get(kind, 0.0)), 3), "sfx": sfx, "kind": kind, "reason": reason})

    lines = alignment["lines"]
    first = lines[0] if lines else None
    if first and "hook" in profile:
        add("hook", first["start"], profile["hook"], f"훅 시작({first['id']}) — 첫 소리로 주의 환기")
    reveal_t = None
    if "reveal" in profile:
        rank1 = next((ln for ln in lines[1:] if any(int(n) == 1 for n in RANK_RE.findall(ln["text"]))), None)
        scenes = (timeline or {}).get("scenes", [])
        if rank1:
            reveal_t, why = rank1["start"], f"1위 공개({rank1['id']})"
        elif len(scenes) >= 3:
            reveal_t, why = scenes[-1]["start"], f"마지막 장면({scenes[-1]['id']}) 시작"
        if reveal_t is not None:
            add("reveal", reveal_t, profile["reveal"], f"{why} — 반전 직전 강조")
    for sc in (timeline or {}).get("scenes", [])[1:]:
        if "scene" in profile:
            add("scene", sc["start"], profile["scene"], f"장면 전환({sc['id']})")
    if "rank" in profile:
        for ln in lines[1:]:
            if RANK_RE.search(ln["text"]):
                add("rank", ln["start"], profile["rank"], f"순위 전환({ln['id']}: {RANK_RE.search(ln['text']).group(0)})")
    for e in (timeline or {}).get("edits", []):
        if e["op"] in EDIT_OPS and "edit" in profile:
            add("edit", e["start"], profile["edit"], f"편집 효과 {e['op']}({e['id']}) 시작")
        elif e["op"] in ACCENT_OPS and "accent" in profile:
            add("accent", e["start"], profile["accent"], f"감정 고조 편집 {e['op']}({e['id']})")
    if profile.get("keyword"):
        seen = 0
        for ln in lines:
            for w in ln["words"]:
                hit = next((k for k in kw_table if k in w["text"]), None)
                if hit and seen < KEYWORD_MAX:
                    seen += 1
                    add("keyword", w["start"], kw_table[hit], f"키워드 '{hit}'({ln['id']}) → {kw_table[hit]}")
    return out


def derive_cues(timeline, alignment, option_id=None, duration=None, items=None):
    """(큐 목록(시각순), 메모). 큐: {at, sfx, kind, reason, gain_db, bgm_drop?: [시작, 끝]}.
    items=sensory_sfx.json items. 그 안에 없는 효과음 id는 건너뛴다(items=None이면 검사 안 함)."""
    notes = []
    option = option_id if option_id in PROFILES else DEFAULT_OPTION
    if option != option_id:
        notes.append(f"효과음 옵션 {option_id!r}의 배치 규칙이 없어 {DEFAULT_OPTION}로 배치")
    duration = float(duration or alignment["duration_sec"])
    known = {it["id"] for it in items} if items else None
    cands = [c for c in _candidates(PROFILES[option], timeline, alignment, duration, _keywords(items))
             if c["at"] < duration and (known is None or c["sfx"] in known)]
    cands.sort(key=lambda c: (PRIORITY[c["kind"]], c["at"]))
    kept, limit = [], cue_limit(duration)
    for c in cands:
        if len(kept) >= limit:
            notes.append(f"밀도 상한({limit}개/{duration:.0f}초)으로 제외: {c['reason']}")
        elif any(abs(c["at"] - k["at"]) < MIN_GAP_S for k in kept):
            notes.append(f"간격 {MIN_GAP_S}초 미만이라 제외: {c['reason']}")
        else:
            kept.append(c)
    kept.sort(key=lambda c: c["at"])
    for c in kept:
        c["gain_db"] = GAIN_DB.get(c["sfx"], DEFAULT_GAIN_DB)
        if c["sfx"] in BGM_DROP_S:
            c["bgm_drop"] = [round(max(0.0, c["at"] - BGM_DROP_S[c["sfx"]]), 3), c["at"]]
    return kept, notes
