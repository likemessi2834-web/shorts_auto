"""렌더 입력 정리(T-16 #59): job 파일 찾기 · 연출 요소 선택 · 타임라인 op → 렌더 계획(적용/건너뜀).

파일·FFmpeg 실행은 하지 않는다(ffprobe 조회만). compose.py와 thumbnail.py가 함께 쓴다.
입력 위치(정본 docs/production.md §5):
  media/<job>/timeline/timeline.json      studio/timeline.get_timeline
  media/<job>/믹스/mix.wav                 render/mixer.py (있으면 음성보다 우선)
  media/<job>/음성/selected.wav · alignment.json   render/voice_track.py (단어 시각 → 단어 보색 강조)
  media/<job>/영상 소스/selected.mp4 · candidates/  render/autoclip.py (없으면 채널 프로필 이미지)
  media/<job>/제목/selected.json · plan.json   script/ (썸네일 제목)
"""

import json
import sys

from . import voice_track
from .common import ROOT, ToolError, run_cmd
from .mixer import first_choice, selected_option
from .templates import PUNCH_DEFAULT_PCT

for _p in (ROOT / "studio", ROOT / "config"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import jobs  # noqa: E402  (studio/jobs.py)
import timeline as studio_timeline  # noqa: E402  (studio/timeline.py)
from channels_loader import ChannelConfigError, get_channel  # noqa: E402
from job_store import JobError, media_root, now  # noqa: E402,F401 (compose.py가 재사용)

SOURCE_EL, VOICE_EL, MIX_DIR, RENDER_DIR, TITLE_EL = "영상 소스", "음성", "믹스", "렌더", "제목"
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm")

# 연출 요소 → style_preferences.json item id, 렌더가 지금 반영하는 옵션(나머지는 템플릿 기본 + 메모)
DIRECTION_ITEMS = {"자막 스타일": "subtitle_style", "자막 효과": "subtitle_effect",
                   "배경 스타일": "background_style", "화면 효과": "screen_effect"}
SUPPORTED = {
    "자막 스타일": {"transparent_dropshadow": "투명 배경 + 외곽선·드롭 섀도우 자막",
                "top_fixed_caption": "상단 고정 캡션(top_caption op)으로 처리"},
    "자막 효과": {"pop_in_scale_bounce": "자막 등장 팝인(ASS 스케일 바운스)",
               "complement_highlight": "말하는 단어 보색 강조(단어 시각 있을 때)"},
    "배경 스타일": {"product_focus_90": "템플릿 영상 칸에 영상 소스",
                "still_chart_kenburns": "첫 2초 100→108% Ken Burns"},
    "화면 효과": {"pop_in_scale_bounce": "자막이 바뀔 때 영상 스케일 바운스",
               "punch_in": "타임라인 punch_in op로 처리"},
}
# 앞 단계에서 이미 소리에 들어간 op: 화면에서는 건드리지 않는다
BAKED = {
    "speed_adjust": "음성 합성(T-13)에 배속이 이미 들어 있음 — 화면 변화 없음",
    "pause_insert": "음성 합성(T-13)에 휴지가 이미 들어 있음 — 화면 변화 없음",
    "soft_bridge": "브릿지 문장은 대사·자막에 이미 있음(대본 단계 op) — 화면 변화 없음",
    "ducking": "믹스(T-14) mix.wav에 덕킹이 이미 들어 있음",
}
SKIP_REASON = "렌더 미구현 op — 기본 편집 효과 점진 추가 규칙(docs/production.md §3)에 따라 건너뜀"


# ---- job 파일 ----

def channel_for(job_id):
    try:
        return get_channel(job_id[:-11])
    except ChannelConfigError as e:
        raise ToolError(f"{job_id}: {e}") from e


def presets_for(channel, preset_id=None, timeline=None, all_presets=False):
    """렌더할 프리셋 목록: --all-presets → 전부, --preset → 그것, 아니면 타임라인 preset → 채널 기본."""
    by_id = {p["preset_id"]: p for p in channel["presets"]}
    if all_presets:
        return list(channel["presets"])
    pid = preset_id or (timeline or {}).get("preset") or channel["default_preset"]
    if pid not in by_id:
        raise ToolError(f"{channel['channel_name']}: 프리셋 {pid!r} 없음 (가능: {', '.join(by_id)})")
    return [by_id[pid]]


def read_timeline(job_id, index=None):
    try:
        return studio_timeline.get_timeline(job_id, index)
    except JobError as e:
        raise ToolError(f"{e} — python -m script.writer timeline {job_id} 먼저") from e


def read_job(job_id, index=None):
    try:
        return jobs.get_job(job_id, index)
    except JobError:
        return {"elements": {}}


def find_source(job_id, index=None):
    """영상 소스: selected.* → 에이전트 1순위 후보 → 후보가 1개면 그것. 없으면 None(채널 이미지로 대체)."""
    root = jobs.element_dir(job_id, SOURCE_EL, index)
    for ext in VIDEO_EXT:
        if (root / f"selected{ext}").is_file():
            return root / f"selected{ext}"
    cand = jobs.candidates_dir(job_id, SOURCE_EL, index)
    vids = sorted(p for p in cand.glob("*") if p.suffix.lower() in VIDEO_EXT) if cand.is_dir() else []
    pick = (read_job(job_id, index)["elements"].get(SOURCE_EL, {}).get("preselection") or {}).get("agent_pick")
    for p in vids:
        if pick and p.stem == pick["id"]:
            return p
    return vids[0] if len(vids) == 1 else None


def find_audio(job_id, index=None):
    """(경로, 'mix'|'voice') — 믹스가 있으면 믹스, 아니면 음성 트랙, 둘 다 없으면 (None, None)."""
    mix = media_root(index) / job_id / MIX_DIR / "mix.wav"
    if mix.is_file():
        return mix, "mix"
    try:
        return voice_track.find_track(job_id, index)[0], "voice"
    except (ToolError, JobError):
        return None, None


def read_alignment(job_id, index=None):
    path = voice_track.voice_dir(job_id, index) / "alignment.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def probe(path):
    out = run_cmd(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                   "stream=width,height:format=duration", "-of", "json", path])
    data = json.loads(out.decode())
    st = (data.get("streams") or [{}])[0]
    if not st.get("width"):
        raise ToolError(f"영상 스트림 없음: {path}")
    return {"w": int(st["width"]), "h": int(st["height"]),
            "duration": float((data.get("format") or {}).get("duration") or 0.0)}


def top_caption_text(timeline):
    for e in timeline.get("edits", []):
        if e["op"] == "top_caption" and (e.get("params") or {}).get("text"):
            return e["params"]["text"]
    return None


def title_text(job_id, timeline, channel, index=None):
    """(썸네일 제목, 출처): 제목 selected.json → plan.json 제목 1순위 → 상단 캡션 → 채널 표시 이름."""
    sel = jobs.element_dir(job_id, TITLE_EL, index) / "selected.json"
    if sel.is_file():
        text = (json.loads(sel.read_text(encoding="utf-8")).get("text") or "").strip()
        if text:
            return text, "제목 selected.json"
    plan = media_root(index) / job_id / "plan.json"
    if plan.is_file():
        block = (json.loads(plan.read_text(encoding="utf-8")).get("elements") or {}).get("title") or {}
        pid = (block.get("agent_pick") or {}).get("id")
        cand = next((c for c in block.get("candidates", []) if c.get("id") == pid), None)
        if cand and cand.get("text"):
            return cand["text"], "plan.json 제목 에이전트 1순위"
    top = top_caption_text(timeline)
    if top:
        return top, "상단 캡션"
    return channel["display_name"], "채널 표시 이름"


# ---- 연출 요소 ----

def direction(job_id, index=None):
    """연출 요소별 {option, source, applied, note}와 렌더 플래그."""
    job = read_job(job_id, index)
    out = {}
    for name, item in DIRECTION_ITEMS.items():
        opt, why = selected_option(job, name, first_choice(item))
        how = SUPPORTED[name].get(opt)
        out[name] = {"option": opt, "source": why, "applied": bool(how),
                     "note": how or "렌더 미지원 옵션 → 템플릿 기본 연출(점진 추가)"}
    flags = {"caption_pop": out["자막 효과"]["option"] == "pop_in_scale_bounce",
             "screen_bounce": out["화면 효과"]["option"] == "pop_in_scale_bounce",
             "kenburns": out["배경 스타일"]["option"] == "still_chart_kenburns"}
    return out, flags


# ---- 타임라인 op → 렌더 계획 ----

def _scene(tl, sid):
    return next((s for s in tl.get("scenes", []) if s["id"] == sid), None)


def card_events(edit, tl):
    """모션 카드 → [{start, end, text}]. rank_countdown은 '<n>위' 대사 시작에 맞추고, 못 찾으면 같은 간격."""
    p = edit.get("params") or {}
    sc = _scene(tl, edit.get("target"))
    start = float(edit["start"])
    end = float(edit.get("end") or (sc["end"] if sc else tl["duration_sec"]))
    if end <= start:
        return []
    if p.get("kind") == "rank_countdown" and "from" in p and "to" in p:
        a, b = int(p["from"]), int(p["to"])
        ranks = list(range(a, b - 1, -1)) if a >= b else list(range(a, b + 1))
        lines = sorted((ln for ln in tl.get("lines", []) if start - 0.05 <= ln["start"] < end), key=lambda x: x["start"])
        starts, t = [], start
        for r in ranks:
            hit = next((ln["start"] for ln in lines if f"{r}위" in ln["text"] and ln["start"] >= t), None)
            if hit is None:
                break
            starts.append(hit)
            t = hit
        if len(starts) != len(ranks):
            step = (end - start) / len(ranks)
            starts = [start + i * step for i in range(len(ranks))]
        starts[0] = start
        return [{"start": round(s, 3), "end": round(starts[i + 1] if i + 1 < len(starts) else end, 3), "text": f"{r}위"}
                for i, (s, r) in enumerate(zip(starts, ranks))]
    if p.get("text"):
        return [{"start": start, "end": end, "text": str(p["text"])}]
    return []


def plan_ops(tl, has_mix):
    """{top_caption, punches, cards, applied, skipped} — applied/skipped는 manifest에 그대로 쓴다."""
    out = {"top_caption": None, "punches": [], "cards": [], "applied": [], "skipped": []}
    dur = float(tl["duration_sec"])

    def note(kind, e, why):
        out[kind].append({"id": e["id"], "op": e["op"], "start": e["start"], **({"end": e["end"]} if "end" in e else {}),
                          ("how" if kind == "applied" else "reason"): why})

    for e in sorted(tl.get("edits", []), key=lambda x: x["start"]):
        op, p = e["op"], e.get("params") or {}
        if op == "top_caption":
            if not p.get("text"):
                note("skipped", e, "params.text 없음")
                continue
            out["top_caption"] = {"text": p["text"], "start": float(e["start"]), "end": float(e.get("end") or dur)}
            note("applied", e, "상단 고정 캡션(프리셋 title 색·글꼴, 둘째 줄부터 title_second)")
        elif op == "punch_in":
            pct = float(p.get("scale_pct", PUNCH_DEFAULT_PCT))
            end = float(e.get("end") or e["start"] + 0.6)
            out["punches"].append({"start": float(e["start"]), "end": end, "pct": pct})
            note("applied", e, f"영상 칸 {pct:g}% 펀치인(zoompan)")
        elif op == "motion_card":
            cards = card_events(e, tl)
            if cards:
                out["cards"] += cards
                note("applied", e, "모션 카드 " + "→".join(c["text"] for c in cards) + " (보색 박스, 팝인)")
            else:
                note("skipped", e, f"모션 카드 종류 {p.get('kind')!r}는 아직 렌더 미지원(params.text도 없음)")
        elif op == "ducking" and not has_mix:
            note("skipped", e, "mix.wav 없음 → 덕킹 미반영(음성 트랙만 사용)")
        elif op in BAKED:
            note("applied", e, BAKED[op])
        else:
            note("skipped", e, SKIP_REASON)
    return out


def bounce_times(tl, limit):
    """화면 바운스 시각 = 자막이 바뀌는 시각(0초 제외), 최대 limit개."""
    ts = sorted({round(float(c["start"]), 3) for c in tl.get("captions", []) if c["start"] > 0.05})
    return ts[:limit]
