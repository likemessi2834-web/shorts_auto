"""선택된 대본 + plan.json → 첫 timeline.json(revision 0) 내용 (T-10, #45). 계약: schemas/timeline.schema.json.

순수 함수만 둔다(파일·job 상태는 writer.py가 studio/timeline.py init_timeline으로 저장).
- scene = 플랜의 상위 beat 하나(within beat는 상위 beat scene에 들어간다). scene 경계 = 그 beat 첫 줄의 추정 시작.
- line = 대본 줄(ln_xx, 보이스 태그 A/B). caption = 줄마다 1개(정렬 전 초기값, T-13이 WhisperX로 다시 맞춘다).
- 초기 편집(edits): 플랜·지식이 분명히 요구하는 것만(INITIAL_OPS_DOC 참고). BGM·SFX·덕킹은 연출 요소 선택과
  믹싱 단계(T-14)가 정하므로 넣지 않는다.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

AUTO_PROFILE = "auto:{role}"  # 채널에 보이스 id가 없을 때: 합성 단계가 역할(main/narration)로 찾는다(render/tts resolve_voices)
PUNCH_IN = {"at_s": 1.0, "len_s": 0.6, "scale_pct": 20}  # docs/04 §1 B(15~25%) · §2 레시피 '1초에 20% 펀치인'
# beat id → (op, params): 구조의 beat 자체가 표준 편집 용어인 경우만.
BEAT_OPS = {
    "countdown": ("motion_card", {"kind": "rank_countdown", "from": 5, "to": 1}),  # docs/01 §2.2 5위→1위
    "soft_bridge": ("soft_bridge", {}),  # docs/04 §1 E 소프트 브릿지
}
INITIAL_OPS_DOC = ("top_caption(선택된 상단 캡션, 전체 구간) · punch_in(훅 줄 1초 20%) · BEAT_OPS(랭킹 카운트다운 "
                   "motion_card, 스토리 소프트 브릿지) · pause_insert/speed_adjust(대본 줄의 휴지·배속)")


def voice_block(mode: str, channel: Dict[str, Any]) -> Dict[str, Any]:
    cfg = channel.get("voice") or {}
    voices = {"A": {"role": "main", "profile": cfg.get("main") or AUTO_PROFILE.format(role="main")}}
    if mode == "dual":
        voices["B"] = {"role": "narration", "profile": cfg.get("narration") or AUTO_PROFILE.format(role="narration")}
    return {"mode": mode, "voices": voices}


def _scenes(lines: List[Dict[str, Any]], beats: List[Dict[str, Any]], duration: float):
    """(scenes, beat id → scene id). 상위 beat마다 scene 1개, 빈틈 없이 0~duration."""
    tops = [b for b in beats if not b.get("within")]
    first = {}
    for ln in lines:
        first.setdefault(ln["beat_id"], ln["start_s"])
    starts = []
    for i, b in enumerate(tops):
        s = 0.0 if i == 0 else first.get(b["id"], b["start_s"])
        starts.append(max(s, starts[-1] if starts else 0.0))
    scenes, sid = [], {}
    for i, b in enumerate(tops):
        end = starts[i + 1] if i + 1 < len(tops) else duration
        scenes.append({"id": f"sc_{i + 1:02d}", "start": round(starts[i], 2), "end": round(end, 2)})
        sid[b["id"]] = scenes[-1]["id"]
    for b in beats:
        if b.get("within"):
            sid[b["id"]] = sid.get(b["within"], scenes[0]["id"])
    return scenes, sid


def _edits(lines, scenes, sid, beats, duration, top_caption) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = [{"op": "top_caption", "start": 0, "end": duration, "params": {"text": top_caption}}]
    hook = lines[0]
    at = min(PUNCH_IN["at_s"], max(hook["start_s"], hook["end_s"] - PUNCH_IN["len_s"]))
    out.append({"op": "punch_in", "start": round(at, 2), "end": round(at + PUNCH_IN["len_s"], 2),
                "target": scenes[0]["id"], "params": {"scale_pct": PUNCH_IN["scale_pct"]}})
    by_id = {s["id"]: s for s in scenes}
    for b in beats:
        if b["id"] in BEAT_OPS and not b.get("within"):
            op, params = BEAT_OPS[b["id"]]
            sc = by_id[sid[b["id"]]]
            out.append({"op": op, "start": sc["start"], "end": sc["end"], "target": sc["id"], "params": dict(params)})
    for ln in lines:
        if ln.get("speed"):
            out.append({"op": "speed_adjust", "start": ln["start_s"], "end": ln["end_s"], "target": ln["id"],
                        "params": {"speed": ln["speed"]}})
        if ln.get("pause_after_s"):
            out.append({"op": "pause_insert", "start": ln["end_s"], "target": ln["id"],
                        "params": {"duration_sec": ln["pause_after_s"]}})
    out.sort(key=lambda e: e["start"])  # 안정 정렬: 같은 시각이면 위 순서
    return [{"id": f"ed_{i:02d}", **e} for i, e in enumerate(out, 1)]


def build(job_id: str, plan: Dict[str, Any], script: Dict[str, Any], top_caption: str, channel: Dict[str, Any],
          direction: Optional[Dict[str, str]] = None, preset_id: Optional[str] = None) -> Dict[str, Any]:
    """timeline.json revision 0(patches []). script = 대본 selected.json, top_caption = 고른 상단 캡션 문구."""
    lines = script["lines"]
    beats = plan["beats"]
    duration = round(max([b["end_s"] for b in beats] + [ln["end_s"] for ln in lines]), 2)
    scenes, sid = _scenes(lines, beats, duration)
    tl: Dict[str, Any] = {
        "job_id": job_id, "variant": "A", "revision": 0, "aspect_ratio": "9:16", "duration_sec": duration,
        "preset": preset_id or channel["default_preset"],
    }
    if direction:
        tl["direction"] = dict(direction)
    tl.update({
        "voice": voice_block(script["voice_mode"], channel),
        "scenes": scenes,
        "lines": [{"id": ln["id"], "scene": sid[ln["beat_id"]], "start": ln["start_s"], "end": ln["end_s"],
                   "text": ln["text"], "voice": ln["voice"]} for ln in lines],
        "captions": [{"id": f"cap_{i:02d}", "start": ln["start_s"], "end": ln["end_s"], "text": ln["text"],
                      "line": ln["id"]} for i, ln in enumerate(lines, 1)],
        "edits": _edits(lines, scenes, sid, beats, duration, top_caption),
        "patches": [],
    })
    return tl
