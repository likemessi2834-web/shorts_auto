"""Qwen3-VL 어댑터: 키프레임 → 화면 메모(visual_notes), 피사체 점유율, 화면 자막 관찰.

설정: model_id(ANALYZE_VL_MODEL, 기본 Qwen/Qwen3-VL-8B-Instruct; 저사양·CPU는 Qwen/Qwen3-VL-2B-Instruct),
      device(ANALYZE_DEVICE). transformers>=4.57 필요.
run()은 모델 호출만, summarize()는 결과를 schema 필드로 모으는 순수 함수(테스트 대상).
"""

import json
import os
import re
from collections import Counter

from .common import INSTALL_HINT, missing_modules, resolve_device, round_s

DEFAULT_MODEL = "Qwen/Qwen3-VL-8B-Instruct"
ROLES = ("top_fixed", "subtitle", "speaker_color", "emotion_peak", "twist_box",
         "bracket_note", "motion_sync_popup")
SIZE_RANK = {"large": 1, "medium": 2, "small": 3}
CLOSEUP_MIN = 0.7
PROMPT = (
    "이 세로형 쇼츠 영상의 한 프레임이다. JSON 객체 하나만 출력하라(설명·코드펜스 금지).\n"
    '{"note": "화면에서 일어나는 일을 관찰한 사실 한국어 한 문장",\n'
    ' "tags": ["영문 snake_case 태그"],\n'
    ' "subject_area_ratio": 주 피사체가 화면 면적에서 차지하는 비율(0~1 숫자),\n'
    ' "captions": [{"text": "화면 자막 원문", "role": "' + "|".join(ROLES) + '",\n'
    '   "style": "글자색·박스·위치·효과 설명", "size": "large|medium|small"}]}\n'
    "자막이 없으면 captions는 []. 보이지 않는 것은 추측하지 않는다."
)


def available():
    missing = missing_modules("transformers", "torch", "PIL")
    if missing:
        return False, f"{', '.join(missing)} 미설치 ({INSTALL_HINT})"
    return True, "Qwen3-VL(transformers) model=" + os.environ.get("ANALYZE_VL_MODEL", DEFAULT_MODEL)


def sample_times(scenes, duration, step=1.0):
    """장면마다 step초 간격(최소 1장)으로 키프레임 시각과 대표 구간을 정한다."""
    spans = [(s["id"], s["start"], s["end"]) for s in scenes] if scenes else [(None, 0.0, duration)]
    items = []
    for sid, a, b in spans:
        n = max(1, int((b - a) / step))
        width = (b - a) / n
        for k in range(n):
            s, e = a + k * width, a + (k + 1) * width
            item = {"at": round_s((s + e) / 2, 3), "start": round_s(s), "end": round_s(e)}
            if sid:
                item["scene"] = sid
            items.append(item)
    return items


def parse_reply(text):
    """모델 답에서 JSON 객체를 꺼낸다. 실패하면 {"note": 원문}."""
    text = re.sub(r"```(?:json)?", "", text or "").strip()
    a, b = text.find("{"), text.rfind("}")
    if a != -1 and b > a:
        try:
            data = json.loads(text[a:b + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {"note": text[:300]} if text else {}


def run(video, workdir, frames=(), model_id=None, device=None, max_new_tokens=384, **_):
    """frames: [{"at","start","end","scene"?,"path"}] → {"frames": [frame + 모델 답]}"""
    import torch  # 지연 import
    from transformers import AutoModelForImageTextToText, AutoProcessor

    model_id = model_id or os.environ.get("ANALYZE_VL_MODEL", DEFAULT_MODEL)
    device = resolve_device(device)
    model = AutoModelForImageTextToText.from_pretrained(
        model_id, dtype="auto", device_map="auto" if device == "cuda" else device)
    processor = AutoProcessor.from_pretrained(model_id)
    out = []
    for fr in frames:
        messages = [{"role": "user", "content": [{"type": "image", "image": fr["path"]},
                                                 {"type": "text", "text": PROMPT}]}]
        inputs = processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                               return_dict=True, return_tensors="pt").to(model.device)
        with torch.inference_mode():
            gen = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        reply = processor.batch_decode(gen[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
        out.append(dict(fr, **parse_reply(reply)))
    return {"frames": out, "model": model_id}


def _ratio(v):
    try:
        return min(1.0, max(0.0, float(v)))
    except (TypeError, ValueError):
        return None


def _role(cap):
    text = str(cap.get("text", "")).strip()
    if text[:1] in ("(", "（"):
        return "bracket_note"
    role = str(cap.get("role", "")).strip().lower()
    return role if re.fullmatch(r"[a-z][a-z0-9_]*", role) else "subtitle"


def _subject_ratio(frames, scenes):
    per, weighted, total = {}, 0.0, 0.0
    for fr in frames:
        r = _ratio(fr.get("subject_area_ratio"))
        if r is None:
            continue
        w = max(1e-6, fr["end"] - fr["start"])
        weighted, total = weighted + r * w, total + w
        if fr.get("scene"):
            per.setdefault(fr["scene"], []).append((r, w))
    if total == 0:
        return None  # 측정값 없음 → 임의 값을 넣지 않는다
    overall = round(weighted / total, 3)
    result = {"overall": overall, "closeup": overall >= CLOSEUP_MIN}
    order = [s["id"] for s in scenes or []]
    if per:
        result["per_scene"] = [
            {"scene": sid, "ratio": round(sum(r * w for r, w in v) / sum(w for _, w in v), 3)}
            for sid, v in sorted(per.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 0)]
    return result


def _caption_hierarchy(frames):
    groups = {}
    for fr in frames:
        for cap in fr.get("captions") or []:
            if not isinstance(cap, dict) or not str(cap.get("text", "")).strip():
                continue
            g = groups.setdefault(_role(cap), {"first": fr["at"], "rank": 9, "styles": Counter(), "ex": []})
            g["rank"] = min(g["rank"], SIZE_RANK.get(str(cap.get("size", "")).lower(), 2))
            if cap.get("style"):
                g["styles"][str(cap["style"]).strip()] += 1
            text = str(cap["text"]).strip()
            if len(g["ex"]) < 3 and all(e["text"] != text for e in g["ex"]):
                g["ex"].append({"at": round_s(fr["at"]), "text": text})
    ordered = sorted(groups.items(), key=lambda kv: (kv[1]["rank"], kv[1]["first"]))
    return [{"tier": i + 1, "role": role,
             "style": g["styles"].most_common(1)[0][0] if g["styles"] else "스타일 미기술(Qwen3-VL)",
             "examples": g["ex"]} for i, (role, g) in enumerate(ordered)]


def summarize(frames, scenes):
    """{"visual_notes", "subject_area_ratio"(없으면 None), "caption_style_hierarchy"}"""
    notes = []
    for fr in frames:
        note = str(fr.get("note") or "").strip()
        if not note:
            continue
        item = {"start": fr["start"], "end": fr["end"], "note": note}
        if fr.get("scene"):
            item["scene"] = fr["scene"]
        tags = [str(t) for t in fr.get("tags") or [] if str(t).strip()]
        if tags:
            item["tags"] = tags
        notes.append(item)
    return {"visual_notes": notes, "subject_area_ratio": _subject_ratio(frames, scenes),
            "caption_style_hierarchy": _caption_hierarchy(frames)}
