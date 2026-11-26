"""shorts-producer 어댑터: QA PASS한 4열 AV 스크립트(beats)를 기존 렌더러 규격으로 바꾼다.

규칙(.claude/skills/shorts-producer/references/01·02):
- beats와 대사는 그대로 보존한다(의미·어미 수정 없음). 기존 키(caption_chunks 등)와 하위 호환 키
  (full_narration, scenes)를 함께 만든다 → src/pipeline.py load_and_validate_script 그대로 통과.
- 5초 넘는 비트는 화면 지시를 2~3초 서브 컷으로 나눈다(scenes[].sub_cuts).
- 자막: 렌더러 동적 자막은 한 청크 14자 이내 1줄(CLAUDE.md ④). subtitle(화면 중앙 강조)은 10자×2줄로 줄바꿈.
- B버전(_B) 복제본은 만들지 않는다.
- 02_qa_report.json이 PASS가 아니면 아무것도 쓰지 않고 멈춘다.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

MAX_CHUNK = 14
TTS_SPEED = {"04_secret_hack": 1.12, "02_curation_listicle": 1.12, "03_tutorial_howto": 1.05}


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s.strip()]


def _chunks(sentence: str, limit: int = MAX_CHUNK) -> List[str]:
    """어절 경계로 14자 이내 청크로 나눈다. 한 어절이 14자를 넘으면 그 어절 하나로 둔다."""
    out, cur = [], ""
    for w in sentence.split():
        cand = f"{cur} {w}".strip()
        if cur and len(cand) > limit:
            out.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        out.append(cur)
    return out


def _wrap_subtitle(sub: str, per_line: int = 10) -> str:
    lines = _chunks(sub, per_line)
    return "\n".join(lines[:2])


def _sec_range(sec: str) -> Tuple[float, float]:
    m = re.findall(r"[\d.]+", sec or "")
    if len(m) >= 2:
        return float(m[0]), float(m[1])
    return 0.0, 0.0


def _stage_of(i: int, n: int, beat_name: str) -> Tuple[str, List[str]]:
    """렌더 코드가 읽는 '1단계~4단계' 접두(caption_pos·renderer·sfx_engine)에 비트를 맞춘다."""
    if i == 0:
        return f"1단계: 앞 - {beat_name}", ["hook_impact", "hook_problem"]
    if i == n - 1:
        return f"4단계: 끝 - {beat_name}", ["landing_use"]
    if i == 1:
        return f"2단계: 꺾기 - {beat_name}", ["pivot_reveal"]
    return f"3단계: 본문 - {beat_name}", ["proof_closeup"]


def build_legacy(av: Dict[str, Any]) -> Dict[str, Any]:
    beats = av["beats"]
    meta = av.get("legacy_meta", {})
    n = len(beats)
    chunks, stages, scenes = [], [], []
    for i, b in enumerate(beats):
        stage, tags = _stage_of(i, n, b.get("beat_name", f"Beat {i + 1}"))
        sub_words = [w for w in re.split(r"\s+", b.get("subtitle", "")) if len(w) >= 2]
        sents = _sentences(b["narration"])
        stages.append({"stage": stage, "text": " / ".join(c for s in sents for c in _chunks(s))})
        k = 0
        for j, s in enumerate(sents):
            gid = f"{stage.split(':')[0]}_{i}_{j}"
            for c in _chunks(s):
                tag = tags[0] if k == 0 else tags[-1]
                ch = {"stage": stage, "sentence_group_id": gid, "full_sentence_tts": s,
                      "display_text": c, "tts_text": c, "visual_stage_tag": tag,
                      "visual_query": b.get("visual", ""), "beat_index": i}
                hw = next((w for w in sub_words if w in c), None) or max(c.split(), key=len)
                ch["highlight_word"] = hw
                chunks.append(ch)
                k += 1
        a, z = _sec_range(b.get("sec", ""))
        dur = z - a
        cuts = max(1, math.ceil(dur / 2.5))  # v1.1.0: 최대 2.5초 단위 서브 컷
        mt = re.match(r"^\[(CLIP|PHOTO|AI_IMG)\s*:\s*(.*?)\]?\s*$", (b.get("visual") or "").strip(), re.S)
        src_type = mt.group(1) if mt else "UNKNOWN"
        for ch in chunks:
            if ch["beat_index"] == i:
                ch["source_type"] = src_type
        scenes.append({"beat_index": i, "beat_name": b.get("beat_name"), "sec": b.get("sec"), "source_type": src_type,
                       "narration": b["narration"], "visual": b.get("visual"),
                       "subtitle": _wrap_subtitle(b.get("subtitle", "")),
                       "sub_cuts": [f"{b.get('visual')} (컷 {c + 1}/{cuts})" for c in range(cuts)]})
    if not chunks:
        raise ValueError("beats에 대사가 없어 자막 청크를 만들 수 없음")
    narration = " ".join(b["narration"].strip() for b in beats)
    kw = meta.get("search_keywords") or {}
    out = dict(av)  # beats 등 AV 원본 보존
    out.update({
        "category_type": meta.get("category_type", "GENERAL"),
        "product_name": meta.get("product_name") or av.get("title", ""),
        "upload_short_title": av["title"],
        "selected_banner_title": av["banner_title"],
        "banner_highlight_word": meta.get("banner_highlight_word", ""),
        "selected_formula": av.get("structure", ""),
        "pinned_comment_tmi": (av.get("packaging") or {}).get("shorts_pinned_comment") or meta.get("pinned_comment_tmi")
                              or "💡 영상에 못 담은 비하인드는 댓글로 이어갈게요.",
        "platform_captions": {"instagram_reels": (av.get("packaging") or {}).get("reels_caption", "")},
        "search_keywords": {"ko": kw.get("ko") or [av["title"]], "en": kw.get("en") or [], "zh": kw.get("zh") or []},
        "hashtags": meta.get("hashtags", []),
        "story_stages": stages,
        "caption_chunks": chunks,
        "clean_tts_text": narration,
        "full_narration": narration,
        "scenes": scenes,
        "tts_speed_hint": TTS_SPEED.get(av.get("structure", ""), 1.0),
        "has_affiliate": False,
        "render_hints": RENDER_HINTS,
        "producer_version": "rsi-v1.1",
    })
    return out


RENDER_HINTS = {  # 어댑터 규칙 5~8. 자막 좌표는 렌더러 정본과 같은 값(v1.1.2). tts_beat_plan은 tts_sync.py가 읽음
    "max_subcut_sec": 2.5,
    "loop_tail_silence_ms_max": 200,
    "caption_safezone": {"y_px": [516, 594], "y_pct": [27, 31], "avoid_bottom_pct": 25, "avoid_right_pct": 15,
                         "source": "config/layouts.json (렌더러 확정 좌표, v1.1.2)"},
    "external_clip_max_single_cut_sec": 3,
    "external_clip_required_processing": ["crop", "subtitle", "banner"],
}


def apply_prosody(out: Dict[str, Any]) -> None:
    """ending_tone별 tts_text 문장부호(02_tts_direction 5) + 비트 단위 TTS 계획(6). 자막(display_text)은 그대로."""
    chunks = out["caption_chunks"]
    plan = []
    for i, b in enumerate(out["beats"]):
        tone = b.get("ending_tone", "FLAT_FAST")
        mine = [c for c in chunks if c.get("beat_index") == i]
        if mine:
            last = mine[-1]
            t = last["tts_text"].rstrip()
            if tone == "RISE_SUSPENSE" and t.endswith("."):
                t = t[:-1] + ","
            elif tone == "DROP_PUNCH" and not t.endswith((".", "!", "?")):
                t = t + "."
            last["tts_text"] = t
        pause = int(b.get("transition_pause_ms", 50))
        if tone == "DROP_PUNCH":
            pause = min(250, max(200, pause))
        plan.append({"beat_index": i, "tts_text": " ".join(c["tts_text"] for c in mine), "ending_tone": tone,
                     "pause_after_ms": pause, "tail_trim_ms": 50 if tone == "FLAT_FAST" else None,
                     "speed": min(out.get("tts_speed_hint", 1.0), 1.05) if tone == "WARM_INVITE" else out.get("tts_speed_hint", 1.0)})
    if plan:
        plan[-1]["pause_after_ms"] = 0
        plan[-1]["tail_silence_ms_max"] = 200  # 무한 루프: 끝 무음 0.2초 이하
    groups: Dict[str, List[str]] = {}
    for c in chunks:
        groups.setdefault(c["sentence_group_id"], []).append(c["tts_text"])
    for c in chunks:
        c["full_sentence_tts"] = " ".join(groups[c["sentence_group_id"]])
    out["tts_beat_plan"] = plan


TTS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["tts_texts"],
              "properties": {"tts_texts": {"type": "array", "items": {"type": "string"}}}}


def tts_direct(out: Dict[str, Any]) -> int:
    """API(shorts-producer 02_tts_direction): 숫자·영어를 TTS가 읽을 한글 발음으로 바꾼 tts_text만 만든다.
    자막(display_text)과 대사 의미·어미는 그대로. 개수가 어긋나면 원문을 둔다. 바뀐 청크 수를 돌려준다."""
    import rsi_llm as L

    chunks = out["caption_chunks"]
    sys_p = L.skill_text("shorts-producer", "references/02_tts_direction.md")
    user = ("아래 자막 청크 목록과 같은 개수·같은 순서로 tts_texts를 돌려줘. 각 항목은 그 청크를 TTS가 자연스럽게 읽도록 "
            "숫자·단위·영어·기호만 한글 발음으로 바꾼 것(예: 30초→삼십 초, 500원→오백 원, 1분 컷→일 분 컷). "
            "그 밖의 낱말·어미·순서는 절대 바꾸지 마라.\n" + json.dumps([c["display_text"] for c in chunks], ensure_ascii=False))
    got = L.call_json(sys_p, user, TTS_SCHEMA, effort="low").get("tts_texts", [])
    if len(got) != len(chunks):
        return 0
    changed = 0
    for c, t in zip(chunks, got):
        t = t.strip()
        if t and t != c["tts_text"]:
            c["tts_text"] = t
            changed += 1
    # 문장 단위 TTS(full_sentence_tts)도 같은 그룹 청크를 이어 맞춘다
    groups: Dict[str, List[str]] = {}
    for c in chunks:
        groups.setdefault(c["sentence_group_id"], []).append(c["tts_text"])
    for c in chunks:
        c["full_sentence_tts"] = " ".join(groups[c["sentence_group_id"]])
    return changed


def run(folder: Path, use_api: bool = True) -> Dict[str, Any]:
    qa = json.loads((folder / "02_qa_report.json").read_text(encoding="utf-8"))
    if qa.get("decision") != "PASS":
        raise SystemExit(f"02_qa_report.json이 PASS가 아님({qa.get('decision')}) — 렌더 규격 변환 안 함")
    av = json.loads((folder / "01_script.json").read_text(encoding="utf-8"))
    out = build_legacy(av)
    if use_api:
        out["tts_direction_changed"] = tts_direct(out)
    apply_prosody(out)  # 숫자 발음 보정 뒤에 끝맺음 부호를 맞춘다
    tmp = folder / "01_script.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "01_script.json")
    return out


if __name__ == "__main__":
    d = run(Path(sys.argv[1]))
    print(f"OK producer: chunks {len(d['caption_chunks'])}, max {max(len(c['display_text']) for c in d['caption_chunks'])}자")
