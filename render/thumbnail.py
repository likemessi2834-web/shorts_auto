"""썸네일 PNG (T-16 #59): 훅·Peak 프레임 + 제목을 프리셋 스타일로 → 1080x1920 · 1280x720.

프레임 시각 = 첫 punch_in(훅 강조) → 첫 motion_card → 1초(영상 길이를 넘으면 되감는다). 영상 소스가 없으면 채널 프로필.
제목 = 제목 selected.json → plan.json 제목 1순위 → 상단 캡션 → 채널 표시 이름(compose_plan.title_text).
"""

import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from . import compose_plan as P
from .common import atomic_output, run_cmd
from .templates import (H, THUMB, W, bar_rect, channel_image, fit_video, get_template, load_font, rgb, title_bottom,
                        video_box, wrap_words)


def hook_time(tl):
    for op in ("punch_in", "motion_card"):
        e = next((e for e in tl.get("edits", []) if e["op"] == op), None)
        if e:
            return float(e["start"]) + (0.2 if op == "punch_in" else 0.3)
    return min(1.0, float(tl["duration_sec"]) / 2)


def grab_frame(source, at, tmp):
    """영상 소스의 at초 프레임(PIL RGB). 영상이 더 짧으면 at을 길이로 되감는다."""
    info = P.probe(source)
    if info["duration"] > 0:
        at = at % info["duration"]
    out = Path(tmp) / "frame.png"
    run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", source, "-frames:v", "1", out])
    return Image.open(out).convert("RGB"), round(at, 3)


def cover(img, w, h):
    """img를 w x h에 꽉 차게 가운데 크롭."""
    s = max(w / img.width, h / img.height)
    r = img.resize((max(w, round(img.width * s)), max(h, round(img.height * s))), Image.LANCZOS)
    x, y = (r.width - w) // 2, (r.height - h) // 2
    return r.crop((x, y, x + w, y + h))


def draw_title(draw, text, preset, size, max_w, anchor_xy, align="center", bottom=True, max_lines=3):
    """제목을 줄바꿈해 그린다(첫 줄 title 색, 둘째 줄부터 title_second). 반환: 그린 영역 (top, bottom)."""
    c = preset["colors"]
    words = text.split() or [text]
    while True:
        font = load_font(preset["fonts"]["title"], size)
        rows = [" ".join(words[i] for i in row) for row in wrap_words(words, font, max_w)]
        if len(rows) <= max_lines or size < 40:
            break
        size = int(size * 0.9)
    lh = int(size * 1.22)
    x, y = anchor_xy
    top = y - lh * len(rows) if bottom else y
    for i, row in enumerate(rows):
        color = rgb(c["title"] if i == 0 else c.get("title_second") or c["title"])
        rx = x - font.getlength(row) / 2 if align == "center" else x
        draw.text((rx, top + i * lh), row, font=font, fill=color)
    return top, top + lh * len(rows)


def portrait(frame, preset, tpl, title):
    c = preset["colors"]
    img = Image.new("RGB", (W, H), rgb(c["background"]))
    draw = ImageDraw.Draw(img)
    fit = fit_video(frame.width, frame.height, tpl["video"])
    box = video_box(tpl, fit["h"])
    crop = frame.crop((fit["crop_x"], fit["crop_y"], fit["crop_x"] + fit["crop_w"], fit["crop_y"] + fit["crop_h"]))
    fr = tpl["video"].get("frame")
    if fr:
        draw.rectangle((box["x"] - fr["px"], box["y"] - fr["px"], box["x"] + box["w"] + fr["px"] - 1,
                        box["y"] + box["h"] + fr["px"] - 1), fill=rgb(fr["color"]))
    img.paste(crop.resize((box["w"], box["h"]), Image.LANCZOS), (box["x"], box["y"]))
    t = tpl["title"]
    _, bottom = draw_title(draw, title, preset, THUMB["title_size"], t["max_w"], (W // 2, title_bottom(tpl, box)))
    bar = bar_rect(tpl, box) or {"x": 60, "y": bottom + 14, "w": 960, "h": 12}
    draw.rectangle((bar["x"], bar["y"], bar["x"] + bar["w"], bar["y"] + bar["h"]), fill=rgb(c["accent"]))
    return img


def landscape(frame, preset, title):
    c = preset["colors"]
    w, h = THUMB["wide"]
    pw = int(w * THUMB["wide_panel"])
    img = Image.new("RGB", (w, h), rgb(c["background"]))
    img.paste(cover(frame, w - pw, h), (pw, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 14, h), fill=rgb(c["accent"]))
    draw_title(draw, title, preset, THUMB["wide_title_size"], pw - 90, (50, h // 2 - THUMB["wide_title_size"] * 1.5),
               align="left", bottom=False, max_lines=4)
    return img


def save_png(img, path):
    with atomic_output(path, suffix=".png") as tmp:
        img.save(tmp, format="PNG")
    return Path(path)


def make(job_id, preset, out_dir, index=None, log=print):
    """프리셋 1개 썸네일 → {portrait, landscape, title, title_source, frame_at, frame_source}."""
    tpl = get_template(preset["template"])
    tl = P.read_timeline(job_id, index)
    channel = P.channel_for(job_id)
    title, title_src = P.title_text(job_id, tl, channel, index)
    source = P.find_source(job_id, index)
    at = None
    with tempfile.TemporaryDirectory(prefix="thumb-") as tmp:
        if source is not None:
            frame, at = grab_frame(source, hook_time(tl), tmp)
        else:
            prof = channel_image(channel["account_code"])
            frame = Image.open(prof).convert("RGB") if prof else Image.new("RGB", (W, H), rgb(preset["colors"]["accent"]))
    out_dir = Path(out_dir)
    pid = preset["preset_id"]
    tall = save_png(portrait(frame, preset, tpl, title), out_dir / f"{pid}_thumb.png")
    wide = save_png(landscape(frame, preset, title), out_dir / f"{pid}_thumb_wide.png")
    log(f"{pid} 썸네일: {tall} (1080x1920), {wide} (1280x720) — 제목 출처 {title_src}")
    return {"portrait": str(tall), "landscape": str(wide), "title": title, "title_source": title_src,
            "frame_at": at, "frame_source": "video" if source is not None else "channel_image"}
