"""
Step 3 - Module D: Layout & Motion Renderer (PIL overlays + FFmpeg compositor, no Remotion)
Renders `final.mp4` and `thumbnail.jpg` deterministically:
   - Layouts defined ONLY in `config/layouts.json` (A white card / B dark+yellow / C celebrity wide); channel->layout map is there too.
   - Safe Zone protection (Shorts+Reels common deadzones, T-060: top 0..288, bottom 1248.., sides, right icons)
   - Audio mixing: TTS Voice + BGM auto-ducking + Hook/Transition SFX (sfx_engine.py)
"""

import json
import math
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont
from sfx_engine import build_contextual_sfx_and_bgm_mix

ROOT_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT_DIR / "bin"
FFMPEG_EXE = BIN_DIR / "ffmpeg.exe"


def get_korean_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = [
        Path("C:/Windows/Fonts/malgunbd.ttf") if bold else Path("C:/Windows/Fonts/malgun.ttf"),
        Path("C:/Windows/Fonts/NanumGothicBold.ttf"),
        Path("C:/Windows/Fonts/gulim.ttc"),
        # non-Windows (cloud/Mac renders, DEC-048): free font in the repo (OFL)
        ROOT_DIR / "assets" / "fonts" / ("Pretendard-Bold.otf" if bold else "Pretendard-Regular.otf"),
    ]
    for fp in candidates:
        if fp.exists():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def draw_highlighted_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    highlight_word: str,
    center_x: int,
    y: int,
    font: ImageFont.FreeTypeFont,
    base_color: Tuple[int, int, int],
    highlight_color: Tuple[int, int, int],
    stroke_width: int = 0,
    stroke_fill: Tuple[int, int, int] = (0, 0, 0),
    shadow_offset: Optional[Tuple[int, int]] = None,
    shadow_color: Tuple[int, int, int, int] = (0, 0, 0, 180),
    highlight_bg: Optional[Tuple[int, int, int]] = None,
) -> None:
    """Draws single-line text with 1-word color highlight, optional stroke, and drop shadow centered at center_x.
    highlight_bg (T-024): optional marker box drawn behind the highlight word."""
    if not text:
        return
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    total_w = bbox[2] - bbox[0]
    start_x = center_x - total_w // 2

    if shadow_offset:
        sx, sy = shadow_offset
        draw.text(
            (start_x + sx, y + sy),
            text,
            font=font,
            fill=shadow_color,
            stroke_width=stroke_width,
            stroke_fill=shadow_color,
        )

    if not highlight_word or highlight_word not in text:
        draw.text(
            (start_x, y),
            text,
            font=font,
            fill=base_color,
            stroke_width=stroke_width,
            stroke_fill=stroke_fill,
        )
        return

    before, match, after = text.partition(highlight_word)
    if highlight_bg:
        hx0 = start_x + font.getlength(before)
        hx1 = hx0 + font.getlength(match)
        gb = font.getbbox("가")
        pad_x, pad_y = int(font.size * 0.16), int(font.size * 0.14)
        draw.rounded_rectangle([hx0 - pad_x, y + gb[1] - pad_y, hx1 + pad_x, y + gb[3] + pad_y],
                               radius=int(font.size * 0.14), fill=tuple(highlight_bg) + (255,))
    cur_x = start_x
    for seg, col in [(before, base_color), (match, highlight_color), (after, base_color)]:
        if not seg:
            continue
        draw.text(
            (cur_x, y),
            seg,
            font=font,
            fill=col,
            stroke_width=stroke_width,
            stroke_fill=stroke_fill,
        )
        # font.getlength(seg) preserves exact trailing spaces and glyph advance width!
        cur_x += int(round(font.getlength(seg)))


def fit_font_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int,
    min_size: int = 32,
    bold: bool = True,
) -> ImageFont.FreeTypeFont:
    """Dynamically scales font size down so the text never overflows `max_width` (with 80px safe margin)."""
    size = start_size
    while size >= min_size:
        font = get_korean_font(size, bold=bold)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
        size -= 2
    return get_korean_font(min_size, bold=bold)


def split_banner_into_two_lines(title: str, max_single_line_chars: int = 15) -> List[str]:
    """
    Wraps non-caption elements (like the Top Hook Banner Title) cleanly into 1 or 2 balanced lines
    at word boundaries, while dynamic captions remain strictly single-line!
    """
    title = title.strip()
    if "\n" in title:
        # T-058: an explicit line break in the banner title wins (max 2 lines)
        parts = [p.strip() for p in title.split("\n") if p.strip()]
        return [parts[0], " ".join(parts[1:])] if len(parts) > 1 else parts
    if len(title) <= max_single_line_chars:
        return [title]
    words = title.split()
    if len(words) <= 1:
        mid = len(title) // 2
        return [title[:mid], title[mid:]]
    best_idx = 1
    half_len = len(title) / 2
    cur_len = 0
    for i, w in enumerate(words):
        cur_len += len(w) + 1
        if cur_len >= half_len:
            best_idx = max(1, i + 1)
            break
    line1 = " ".join(words[:best_idx]).strip()
    line2 = " ".join(words[best_idx:]).strip()
    return [line1, line2] if line2 else [line1]


_LAYOUTS_CACHE: Optional[Dict[str, Any]] = None


def load_layouts() -> Dict[str, Any]:
    """Single source of truth for screen layouts: config/layouts.json (DEC-005)."""
    global _LAYOUTS_CACHE
    if _LAYOUTS_CACHE is None:
        _LAYOUTS_CACHE = json.loads((ROOT_DIR / "config" / "layouts.json").read_text(encoding="utf-8"))
    return _LAYOUTS_CACHE


def get_channel_layout(account_code: str) -> Dict[str, str]:
    """Returns {"layout_id", "channel_badge"} for an account (falls back to default_channel)."""
    cfg = load_layouts()
    chans = cfg["channel_layouts"]
    return chans.get(account_code) or chans[cfg["default_channel"]]


def get_layout_spec(layout_id: str) -> Dict[str, Any]:
    cfg = load_layouts()
    layouts = cfg["layouts"]
    if layout_id in layouts:
        return layouts[layout_id]
    return layouts[get_channel_layout(cfg["default_channel"])["layout_id"]]


def _rgb(v: Optional[List[int]]) -> Optional[Tuple[int, ...]]:
    return tuple(v) if v else None


def _ink_top_offset(font: ImageFont.FreeTypeFont) -> int:
    return font.getbbox("가")[1]


def _ink_height(font: ImageFont.FreeTypeFont) -> int:
    b = font.getbbox("가")
    return b[3] - b[1]


def _draw_banner(draw: ImageDraw.ImageDraw, ban: Dict[str, Any], banner_title: str, banner_hl: str,
                 colors: List[List[int]], stroke: int, shadow: Optional[List[int]]) -> None:
    """② banner: 1~2 lines, ink block vertically centered inside ban["zone"] (ban = a banner spec dict)."""
    lines = split_banner_into_two_lines(banner_title, max_single_line_chars=ban["max_single_line_chars"])[:2]
    size = ban["font"]
    for ln in lines:
        f = fit_font_to_width(draw, ln, max_width=ban["max_width"] - 2 * stroke, start_size=ban["font"], min_size=30)
        size = min(size, f.size)
    font = get_korean_font(size)
    ink_h = _ink_height(font)
    gap = int(size * 0.32)
    total = ink_h * len(lines) + gap * (len(lines) - 1)
    z0, z1 = ban["zone"]
    top = z0 + max(0, (z1 - z0 - total) // 2)
    hl_col = _rgb(ban.get("highlight_color"))
    for i, ln in enumerate(lines):
        col = _rgb(colors[min(i, len(colors) - 1)])
        draw_highlighted_text(
            draw, ln, banner_hl if (hl_col and banner_hl and banner_hl in ln) else "",
            center_x=540, y=top + i * (ink_h + gap) - _ink_top_offset(font), font=font,
            base_color=col, highlight_color=hl_col or col, stroke_width=stroke,
            stroke_fill=(0, 0, 0), shadow_offset=tuple(shadow) if shadow else None,
            shadow_color=(0, 0, 0, 210),
        )


def caption_y(cp: Dict[str, Any], caption_pos: str = "") -> int:
    """Ink top Y of a single-mode caption (T-076b): positions[caption_pos or default_pos], else the fixed `y`."""
    pos = cp.get("positions")
    if not pos:
        return cp["y"]
    key = caption_pos or cp["default_pos"]
    if key not in pos:
        raise ValueError(f"caption_pos {key!r} not in layout caption.positions {sorted(pos)}")
    return pos[key]


def create_overlay_png_for_caption(
    out_png: Path,
    layout_id: str,
    channel_badge: str,
    banner_title: str,
    caption_text: str,
    highlight_word: str,
    banner_highlight_word: str = "",
    prev_stacked_caption: str = "",
    caption_png: Optional[Path] = None,
    prev_stacked_highlight: str = "",
    source_text: str = "",
    caption_pos: str = "",
) -> Tuple[int, int, int, int, Optional[Tuple[int, int]]]:
    """
    Generates a 1080x1920 RGBA overlay from the layout spec in config/layouts.json (single source of truth).
    T-076b: single-mode layouts with `caption.positions` take the caption ink top from positions[caption_pos]
    (slot field `caption_pos` in 03_timeline.json; empty -> `default_pos`). Layouts without `positions` use `y`.
    Text never enters the deadzones (T-060 Shorts+Reels common): top 0..288, bottom Y 1248..1920, sides X<65 / X>=1015,
    right icons X 880..1080 (Y 850..1650). Positions come from layouts.json; qa_check.py verifies them.
    Dynamic caption: one line per row (never wrapped); stack2 layouts stack at most 2 rows.
    T-024: if `caption_png` is given and the caption spec has "anim": "pop", the new caption line is drawn on its own
    cropped transparent PNG (animated later in FFmpeg) instead of the overlay; the 5th return value is then
    its center (cx, cy) on the 1080x1920 canvas, otherwise None. T-026: a stacked previous line stays on the
    overlay (static), so only the newly spoken line pops.
    The opening dim card (T-026) is a separate PNG: see create_opening_card_png.
    """
    spec = get_layout_spec(layout_id)
    img = Image.new("RGBA", (1080, 1920), _rgb(spec["bg"]) + (255,))
    draw = ImageDraw.Draw(img)

    # (6) video hole (cut first: dark layouts draw the caption inside the video area)
    vx, vy, vw, vh = spec["video"]
    vf = spec.get("video_frame")
    if vf:
        draw.rectangle([vx - vf["width"], vy - vf["width"], vx + vw + vf["width"] - 1, vy + vh + vf["width"] - 1],
                       outline=_rgb(vf["color"]) + (255,), width=vf["width"])
    draw.rectangle([vx, vy, vx + vw - 1, vy + vh - 1], fill=(0, 0, 0, 0))
    # (1) channel badge (T-077: mode "none" = no badge, only the ② title above the video)
    bd = spec["badge"]
    if bd["mode"] == "band":
        draw.rectangle([0, 0, 1080, bd["band_h"]], fill=_rgb(bd["fill"]) + (255,))
        draw.line([(0, bd["band_h"]), (1080, bd["band_h"])], fill=(30, 30, 30, 255), width=3)
    if bd["mode"] != "none":
        badge_col = _rgb(bd["text_color"])
        f_badge = fit_font_to_width(draw, channel_badge, max_width=860, start_size=bd["font"], min_size=28)
        hb = draw.textbbox((0, 0), channel_badge, font=f_badge)
    av = bd.get("avatar") if bd["mode"] != "none" else None
    if bd["mode"] == "none":
        pass
    elif av:
        # T-024: circular channel profile left of the badge text; [avatar + gap + text] centered, text ink centered on avatar.
        sz, rw = av["size"], av["ring_w"]
        text_w = hb[2] - hb[0]
        x0 = (1080 - (sz + av["gap"] + text_w)) // 2
        top = av["cy"] - sz // 2
        draw.ellipse([x0 - rw, top - rw, x0 + sz + rw - 1, top + sz + rw - 1], fill=_rgb(av["ring"]) + (255,))
        pim = Image.open(ROOT_DIR / av["path"]).convert("RGBA").resize((sz, sz), Image.LANCZOS)
        img.alpha_composite(pim, (x0, top))
        ink = f_badge.getbbox(channel_badge)
        draw.text((x0 + sz + av["gap"] - hb[0], av["cy"] - (ink[1] + ink[3]) // 2), channel_badge, font=f_badge, fill=badge_col + (255,))
    else:
        draw.text(((1080 - (hb[2] - hb[0])) // 2 - hb[0], bd["text_y"] - hb[1]), channel_badge, font=f_badge, fill=badge_col + (255,))

    # (2) banner
    ban = spec["banner"]
    _draw_banner(draw, ban, banner_title, banner_highlight_word, ban["colors"], ban["stroke"], ban["shadow"])

    # (6b) source line under the video (AG-38/DEC-051, refs 셀러박스·다이어트·안나픽): "출처 <channel>" per scene.
    # Allowed in the bottom deadzone (qa_check exempts this band).
    sl = spec.get("source_line")
    if sl and source_text:
        f_src = get_korean_font(sl["font"], bold=sl.get("bold", True))
        t = f"{sl.get('prefix', '출처')} {source_text}"
        bb = draw.textbbox((0, 0), t, font=f_src)
        draw.text(((1080 - (bb[2] - bb[0])) // 2 - bb[0], sl["y"] - bb[1]), t, font=f_src, fill=_rgb(sl["color"]) + (255,))

    # (3) divider
    dv = spec.get("divider")
    if dv:
        draw.line([(dv["x"][0], dv["y"]), (dv["x"][1], dv["y"])], fill=_rgb(dv["color"]) + (255,), width=dv["width"])

    # (4)(5) dynamic caption
    cp = spec["caption"]
    stroke_fill = _rgb(cp.get("stroke_fill")) or (0, 0, 0)
    shadow = tuple(cp["shadow"]) if cp.get("shadow") else None
    shadow_color = tuple(cp["shadow_color"]) if cp.get("shadow_color") else (0, 0, 0, 180)
    separate_caption = bool(caption_png) and cp.get("anim") == "pop"
    cap_img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)) if separate_caption else img
    cap_draw = ImageDraw.Draw(cap_img)

    def cap_line(text: str, y_ink_top: int, size: int, target: Optional[ImageDraw.ImageDraw] = None,
                 hl_word: Optional[str] = None) -> None:
        if not text:
            return
        tdraw = target or cap_draw
        hw = highlight_word if hl_word is None else hl_word
        hl_bg = _rgb(cp.get("highlight_bg"))
        # marker box pads the line sideways, so leave room for it inside max_width
        room = cp["max_width"] - 2 * cp["stroke"] - (int(size * 0.4) if hl_bg else 0)
        f = fit_font_to_width(tdraw, text, max_width=room, start_size=size, min_size=26)
        hl = _rgb(cp.get("highlight_color"))
        draw_highlighted_text(
            tdraw, text, hw if hl else "", center_x=cp["center_x"], y=y_ink_top - _ink_top_offset(f),
            font=f, base_color=_rgb(cp["color"]), highlight_color=hl or _rgb(cp["color"]),
            stroke_width=cp["stroke"], stroke_fill=stroke_fill, shadow_offset=shadow, shadow_color=shadow_color,
            highlight_bg=hl_bg if hw else None,
        )

    if cp["mode"] == "stack2":
        if prev_stacked_caption:
            # previous line: drawn exactly as it was shown (same font/marker/row) but static on the overlay;
            # only the new line pops (T-026)
            cap_line(prev_stacked_caption, cp["y_stack"][0], cp["font"], target=draw, hl_word=prev_stacked_highlight)
            cap_line(caption_text, cp["y_stack"][1], cp["font"])
        else:
            cap_line(caption_text, cp["y_single"], cp["font"] + cp.get("single_font_bonus", 2))
    else:
        cap_line(caption_text, caption_y(cp, caption_pos), cp["font"])

    img.save(out_png)
    cap_center = None
    if separate_caption:
        box = cap_img.getbbox()
        if box:
            # even-sized crop centered on the ink so FFmpeg can scale it around its center
            x0, y0, x1, y1 = box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4
            x1 += (x1 - x0) % 2
            y1 += (y1 - y0) % 2
            cap_img.crop((x0, y0, x1, y1)).save(caption_png)
            cap_center = ((x0 + x1) // 2, (y0 + y1) // 2)
    return (vx, vy, vw, vh, cap_center)


def create_opening_card_png(out_png: Path, layout_id: str, banner_title: str, banner_highlight_word: str = "",
                            strip_text: str = "") -> bool:
    """T-026 opening dim card (white_card refs 6/6): drawn OVER the normal frame for the first `sec` seconds, then
    removed in one frame (hard step, no fade). Layers: band (opaque, hides badge/avatar) + black rule, opaque dimmed
    zone hiding the normal banner, semi-transparent dim over the rest (video included), an undimmed feathered
    window over the caption rows (the spoken caption stays white-on-white readable), its own divider and the large
    2-line banner. Returns False if the layout has no `opening_spotlight`."""
    spec = get_layout_spec(layout_id)
    sp = spec.get("opening_spotlight")
    if not sp:
        return False
    W, H = 1080, 1920
    a = sp["dim_alpha"]
    if sp.get("mode") == "strip":
        # T-058 (dark layouts, 따봉 REGFPBJsB3A·3jzyfx4sLdo): the normal frame stays; only the video box is dimmed and a
        # white strip with small dark text sits on the top edge of the video box. The strip text is the script's
        # `opening_strip_text` (e.g. the hook question) so the fixed banner is not shown twice; empty = no text.
        vx, vy, vw, vh = spec["video"]
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([vx, vy, vx + vw - 1, vy + vh - 1], fill=(0, 0, 0, a))
        if not sp.get("strip"):
            # strip disabled (T-058 L-VIS-009): only the video box dim, released at the end of the first sentence
            img.save(out_png)
            return True
        s0, s1 = sp["strip"]
        draw.rectangle([0, s0, W - 1, s1 - 1], fill=_rgb(sp["strip_fill"]) + (255,))
        text = " ".join((strip_text or "").split())
        if not text:
            img.save(out_png)
            return True
        f = fit_font_to_width(draw, text, max_width=sp["strip_max_width"], start_size=sp["strip_font"], min_size=20)
        ink = f.getbbox(text)
        draw.text(((W - (ink[2] - ink[0])) // 2 - ink[0], (s0 + s1) // 2 - (ink[1] + ink[3]) // 2), text, font=f,
                  fill=_rgb(sp["strip_text_color"]) + (255,))
        img.save(out_png)
        return True
    band_h = spec["badge"].get("band_h", 0)  # T-077: no badge band -> 0
    alpha = Image.new("L", (W, H), a)
    s0, s1 = sp["window"]
    fd = sp["window_fade"]
    ad = ImageDraw.Draw(alpha)
    for i in range(fd):
        v = int(round(a * (1 - (i + 1) / (fd + 1))))
        ad.line([(0, s0 - fd + i), (W, s0 - fd + i)], fill=v)
        ad.line([(0, s1 + fd - 1 - i), (W, s1 + fd - 1 - i)], fill=v)
    ad.rectangle([0, s0, W, s1 - 1], fill=0)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.putalpha(alpha)
    draw = ImageDraw.Draw(img)
    dimmed_bg = tuple(int(round(c * (255 - a) / 255)) for c in spec["bg"])
    draw.rectangle([0, band_h, W, sp["cover_to"]], fill=dimmed_bg + (255,))
    if band_h > 0:
        draw.rectangle([0, 0, W, band_h - 1], fill=_rgb(sp["band_fill"]) + (255,))
        draw.line([(0, band_h), (W, band_h)], fill=(0, 0, 0, 255), width=3)
    dv = spec.get("divider")
    if dv:
        draw.line([(dv["x"][0], dv["y"]), (dv["x"][1], dv["y"])], fill=_rgb(sp["divider_color"]) + (255,), width=dv["width"])
    ban = {**spec["banner"], **sp["banner"]}
    _draw_banner(draw, ban, banner_title, banner_highlight_word, sp["banner_colors"], sp["stroke"], sp.get("shadow"))
    img.save(out_png)
    return True


def _probe_video_size(path: Path) -> Tuple[int, int]:
    """(width, height) of the first video stream via ffprobe."""
    res = subprocess.run(
        [str(BIN_DIR / "ffprobe.exe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0:s=x", str(path)],
        capture_output=True, text=True,
    )
    try:
        w, h = res.stdout.strip().split("x")
        return int(w), int(h)
    except ValueError:
        raise RuntimeError(f"ffprobe로 클립 해상도를 읽지 못했습니다: {path}\n{res.stderr}")


def render_final_short(
    output_dir: Path,
    script_data: Dict[str, Any],
    words_data: Dict[str, Any],
    timeline_data: Dict[str, Any],
) -> Path:
    """
    Renders `final.mp4` and `thumbnail.jpg` in `output_dir` from `01_script.json`, `02_audio.wav`,
    `02_words.json`, and `03_timeline.json` (Checkpoint D).
    Supports 10-second partial re-rendering when user swaps a scene, title, or layout!
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    chan_default = get_channel_layout(timeline_data.get("account_code", ""))
    layout_id = timeline_data.get("layout_id", chan_default["layout_id"])
    channel_badge = timeline_data.get("channel_badge", chan_default["channel_badge"])
    banner_title = script_data.get("selected_banner_title", "")
    banner_hl_word = script_data.get("banner_highlight_word", "")
    captions = words_data.get("aligned_captions", [])
    scenes = timeline_data.get("timeline_scenes", [])
    audio_wav = output_dir / "02_audio.wav"

    temp_render_dir = output_dir / "_render_segments"
    temp_render_dir.mkdir(parents=True, exist_ok=True)

    segment_files: List[str] = []
    # T-026 opening dim card: covers [0, sec) of the timeline, then disappears in one frame (hard step).
    spot_spec = get_layout_spec(layout_id).get("opening_spotlight") or {}
    opening_png = temp_render_dir / "opening_card.png"
    # T-100 (DEC-071 실험): timeline_data["opening_dim"] = false turns the dim card off for this video
    # (FD-0022: our frame-0 band was darker than the references). Default keeps the layout's card.
    use_dim = timeline_data.get("opening_dim", True) is not False
    opening_sec = float(spot_spec.get("sec", 0)) if use_dim and create_opening_card_png(
        opening_png, layout_id, banner_title, banner_hl_word,
        strip_text=script_data.get("opening_strip_text", "")) else 0.0
    if opening_sec and spot_spec.get("end_at") == "first_sentence_end" and captions:
        # T-030: release the dim exactly when the first sentence group's caption ends (= next group's first caption
        # starts, same frame). Clamped to [min_sec, max_sec]; the nominal `sec` stays as fallback for one-group scripts.
        g0 = captions[0].get("sentence_group_id", "g_0")
        t_end, acc = None, 0.0
        for i, c in enumerate(captions):
            if i > 0 and c.get("sentence_group_id", f"g_{i}") != g0:
                t_end = acc
                break
            acc += max(round(c["end_sec"] - c["start_sec"], 2), 0.5)
        if t_end is not None:
            opening_sec = min(max(t_end, float(spot_spec.get("min_sec", 0))), float(spot_spec.get("max_sec", 99)))
    seg_t0 = 0.0  # running start time of each segment on the final timeline
    # T-030: consecutive slots that share one clip file (comment captures) play as ONE continuous shot:
    # each segment seeks into the clip by the time already shown and the push-in continues instead of resetting.
    def _clip_of(i: int) -> str:
        return (scenes[i % len(scenes)].get("selected_clip_path") or "") if scenes else ""
    cont_off = 0.0
    cont_prev_dur = 0.0

    prev_gid = None
    prev_disp = ""
    prev_hl = ""
    stack_step = 0
    orig_runs: List[Dict[str, Any]] = []  # T-100 R-40b: runs of slots that keep the clip's own sound

    for idx, cap in enumerate(captions):
        dur = max(round(cap["end_sec"] - cap["start_sec"], 2), 0.5)
        overlay_png = temp_render_dir / f"ov_{idx:03d}.png"
        # seconds of this segment still under the opening card (0 = none)
        open_left = round(opening_sec - seg_t0, 3) if seg_t0 < opening_sec else 0.0
        seg_t0 += dur
        same_prev = idx > 0 and bool(_clip_of(idx)) and _clip_of(idx) == _clip_of(idx - 1)
        same_next = idx + 1 < len(captions) and bool(_clip_of(idx)) and _clip_of(idx) == _clip_of(idx + 1)
        cont_off = round(cont_off + cont_prev_dur, 3) if same_prev else 0.0
        cont_prev_dur = dur
        is_cont = same_prev or same_next

        # Cumulative 1->2 Line Stacking rhythm for LayoutA (60% SHOP Top 30 majority rule):
        # Every 2nd chunk inside the same sentence breath stacks underneath the 1st chunk, then resets!
        cur_gid = cap.get("sentence_group_id", f"g_{idx}")
        cur_disp = cap.get("display_text", "")
        if cur_gid == prev_gid and stack_step == 0 and idx > 0:
            stacked_prev = prev_disp
            stacked_prev_hl = prev_hl
            stack_step = 1
        else:
            stacked_prev = ""
            stacked_prev_hl = ""
            stack_step = 0
        prev_gid = cur_gid
        prev_disp = cur_disp
        prev_hl = cap.get("highlight_word", "")

        caption_png = temp_render_dir / f"cap_{idx:03d}.png"
        vx, vy, vw, vh, cap_center = create_overlay_png_for_caption(
            overlay_png,
            layout_id=layout_id,
            channel_badge=channel_badge,
            banner_title=banner_title,
            caption_text=cur_disp,
            highlight_word=cap.get("highlight_word", ""),
            banner_highlight_word=banner_hl_word,
            prev_stacked_caption=stacked_prev,
            caption_png=caption_png,
            prev_stacked_highlight=stacked_prev_hl,
            source_text=(scenes[idx % len(scenes)].get("source_channel") or "") if scenes else "",
            caption_pos=(scenes[idx % len(scenes)].get("caption_pos") or "") if scenes else "",
        )

        # Pick corresponding scene clip
        scene_clip = None
        if scenes:
            sc = scenes[idx % len(scenes)]
            clip_str = sc.get("selected_clip_path") or ""
            p = Path(clip_str) if clip_str else None
            # T-017: Path("") == "." exists() -> True 버그 방지. 클립 없는 슬롯은 조용히 넘기지 않고 에러로 멈춘다.
            if p is None or not p.is_file():
                raise FileNotFoundError(
                    f"슬롯 {sc.get('slot_index')} 클립 파일 없음: selected_clip_path={clip_str!r}"
                )
            scene_clip = p

        seg_mp4 = temp_render_dir / f"seg_{idx:03d}.mp4"
        sc_now = scenes[idx % len(scenes)] if scenes else {}
        if scene_clip and (sc_now.get("keep_audio") or cap.get("original_audio")):
            # T-100 (DEC-071 ②, R-40b): this slot plays the clip's own sound (speaker/현장 소리). The narration track is
            # silent here (tts_sync original_audio_sec); the clip audio uses the same seek as the picture. Consecutive
            # slots on one clip (continuous shot) form ONE run, so the sound is cut and leveled once (no seams).
            if same_prev and orig_runs and orig_runs[-1]["clip"] == str(scene_clip):
                orig_runs[-1]["dur"] = round(orig_runs[-1]["dur"] + dur, 3)
            else:
                orig_runs.append({"start": float(cap["start_sec"]), "clip": str(scene_clip), "off": cont_off, "dur": dur})

        if scene_clip:
            # Mid-video Dynamic Framing Variation (prevents monotonous flat playback!):
            # - Opening Hook (idx == 0): 1.10x Close-Up Impact Framing
            # - Stage 2 Pivot ("하지만" / idx % 3 == 1): 1.14x Punch-In Emphasis Framing (top-center focus)
            # - Normal Beat: 1.03x Clean Framing
            stage_str = cap.get("stage", "")
            disp_str = cap.get("display_text", "")
            # fy = vertical crop anchor (0.5 = centered, <0.5 = look toward the top of the clip)
            is_img = sc_now.get("source_type") == "image_asset"  # v1.2.0b: Ken Burns image clip, already framed
            if is_img:
                zoom_mult, fy = 1.0, 0.5
            elif is_cont:
                # continuous shot: no per-slot framing variation (would jump between slots)
                zoom_mult, fy = 1.03, 0.5
            elif idx == 0:
                zoom_mult, fy = 1.10, 0.5
            elif "하지만" in disp_str or "2단계" in stage_str and idx % 2 == 1:
                zoom_mult, fy = 1.16, 0.35
            elif idx % 3 == 2:
                zoom_mult, fy = 1.12, 0.45
            else:
                zoom_mult, fy = 1.03, 0.5
            crop_expr = f"crop={vw}:{vh}:(iw-{vw})/2:(ih-{vh})*{fy}"

            kb_w = int(vw * zoom_mult)
            kb_h = int(vh * zoom_mult)
            spec = get_layout_spec(layout_id)
            # DEC-078: hide subtitles burned into the source (bottom band of the clip) by cutting that band off
            # before fitting, so only our own caption shows. Fraction of source height, per layout.
            trim = 0.0 if is_img else float(spec.get("source_bottom_trim", 0) or 0)  # images have no burned subtitles
            fit_chain = f"crop=iw:trunc(ih*{1 - trim:.3f}/2)*2:0:0," if trim else ""
            vm = spec.get("video_motion") or {}
            push = vm.get("continuous_push_in_per_sec", vm.get("push_in_per_sec", 0)) if is_cont else vm.get("push_in_per_sec", 0)
            if is_img:
                push = 0  # the image clip carries its own Ken Burns motion
            if push:
                # T-024: slow continuous push-in inside each cut (references never hold a static frame)
                # T-030: in a continuous shot the zoom time starts at cont_off (no reset per slot)
                zf = f"(1+{push}*(min(t,{dur})+{cont_off}))"
                # crop's iw/ih are fixed at filter init while scale(eval=frame) keeps growing, so a plain crop drifts
                # inside a slot (T-030 continuous shots, T-033 every slot). Pre-fit the clip to its exact "cover" size
                # (fw x fh, same as scale=...:force_original_aspect_ratio=increase of the kb box), scale it by the
                # zoom factor, and crop with the same per-frame size so the crop center stays fixed (anchor fy).
                sw, sh = _probe_video_size(scene_clip)
                if trim:
                    sh = 2 * int(sh * (1 - trim) / 2)
                k = max(kb_w / sw, kb_h / sh)
                fw, fh = 2 * math.ceil(sw * k / 2), 2 * math.ceil(sh * k / 2)
                fit_chain += f"scale={fw}:{fh},"
                scale_expr = f"setpts=PTS-STARTPTS,scale=w='trunc({fw}*{zf}/2)*2':h='trunc({fh}*{zf}/2)*2':eval=frame"
                crop_expr = (f"crop={vw}:{vh}:x='(trunc({fw}*{zf}/2)*2-{vw})/2':"
                             f"y='(trunc({fh}*{zf}/2)*2-{vh})*{fy}'")
            else:
                scale_expr = f"scale={kb_w}:{kb_h}:force_original_aspect_ratio=increase"
            use_pop = cap_center is not None and caption_png.is_file()
            extra_inputs: List[str] = []
            vid_tone = ""
            open_chain = ""
            if open_left > 0:
                # T-026 opening: toned-down clip + dim card until open_left, then a 1-frame step back (no fade)
                en = f"enable='lt(t,{open_left})'"
                vid_tone = f",setpts=PTS-STARTPTS,hue=s={spot_spec['video_saturation']}:{en}"
                open_chain = f"[ov0][2:v]overlay=0:0:shortest=1:{en}"
                extra_inputs += ["-loop", "1", "-i", str(opening_png)]
            pop_idx = 3 if open_left > 0 else 2
            filter_complex = (
                f"[0:v]{fit_chain}{scale_expr},{crop_expr},fps=30{vid_tone}[vid];"
                f"color=c=black:s=1080x1920:r=30:d={dur}[bg];"
                f"[bg][vid]overlay={vx}:{vy}:shortest=1[tmp];"
                f"[tmp][1:v]overlay=0:0:shortest=1"
                + (f"[ov0];{open_chain}" if open_chain else "")
                + ("[base];" if use_pop else "[outv]")
            )
            if use_pop:
                # T-024: caption pop-in (scale A -> 1.0 over pop_sec, ease-out), centered on its own ink box.
                cp = spec["caption"]
                cx, cy = cap_center
                with Image.open(caption_png) as _c:
                    cap_w = _c.width
                # never let the enlarged caption reach the right icon deadzone (X >= 880)
                a = min(float(cp.get("pop_scale", 1.15)), 2 * (880 - cx) / cap_w, 2 * cx / cap_w)
                a = max(a, 1.0)
                p = float(cp.get("pop_sec", 0.1))
                s = f"(1+{a - 1:.4f}*pow(max(0,1-t/{p}),2))"
                filter_complex += (
                    f"[{pop_idx}:v]format=rgba,scale=w='trunc(iw*{s}/2)*2':h='trunc(ih*{s}/2)*2':eval=frame[cap];"
                    f"[base][cap]overlay=x='{cx}-w/2':y='{cy}-h/2':shortest=1[outv]"
                )
                extra_inputs += ["-loop", "1", "-i", str(caption_png)]
            cmd = [
                str(FFMPEG_EXE),
                "-y",
                "-stream_loop",
                "-1",
                *(["-ss", str(cont_off)] if cont_off > 0 else []),
                "-i",
                str(scene_clip),
                "-loop",
                "1",
                "-i",
                str(overlay_png),
                *extra_inputs,
                "-t",
                str(dur),
                "-filter_complex",
                filter_complex,
                "-map",
                "[outv]",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(seg_mp4),
            ]
        else:
            cmd = [
                str(FFMPEG_EXE),
                "-y",
                "-loop",
                "1",
                "-i",
                str(overlay_png),
                "-t",
                str(dur),
                "-vf",
                "fps=30,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(seg_mp4),
            ]

        subprocess.run(cmd, capture_output=True)
        if seg_mp4.exists():
            segment_files.append(f"file '{str(seg_mp4.resolve()).replace(chr(92), '/')}'")

    orig_segments: List[Tuple[float, str]] = []
    for k, run in enumerate(orig_runs):
        o_wav = temp_render_dir / f"orig_{k:03d}.wav"
        subprocess.run([str(FFMPEG_EXE), "-y", *(["-ss", str(run["off"])] if run["off"] > 0 else []), "-i", run["clip"],
                        "-t", str(run["dur"]), "-vn", "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", str(o_wav)],
                       capture_output=True)
        if o_wav.is_file():
            orig_segments.append((run["start"], str(o_wav)))
    concat_txt = temp_render_dir / "concat_v.txt"
    concat_txt.write_text("\n".join(segment_files), encoding="utf-8")
    merged_v = temp_render_dir / "merged_v.mp4"

    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c",
            "copy",
            str(merged_v),
        ],
        capture_output=True,
    )

    final_mp4 = output_dir / "final.mp4"
    # Build Contextual SFX (5 narrative contexts) + Ducked Rhythmic BGM (-23dB) mix from 02_audio.wav
    if audio_wav.exists():
        mixed_audio_wav = temp_render_dir / "mixed_sfx_bgm.wav"
        # T-100 (DEC-071): real background music from assets/bgm (CC BY 4.0, credit in the description).
        # Choice: timeline_data["bgm"]["track"] (catalog key) or "none"; default = layout audio.bgm_default.
        bgm_wav = None
        audio_spec = get_layout_spec(layout_id).get("audio") or {}
        bgm_key = ((timeline_data.get("bgm") or {}).get("track") or audio_spec.get("bgm_default") or "").strip()
        if bgm_key and bgm_key != "none":
            cat = json.loads((ROOT_DIR / "assets" / "bgm" / "catalog.json").read_text(encoding="utf-8"))
            tr = cat["tracks"].get(bgm_key)
            if not tr:
                raise ValueError(f"배경음악 '{bgm_key}'가 assets/bgm/catalog.json에 없습니다.")
            bgm_wav = temp_render_dir / "bgm.wav"
            subprocess.run([str(FFMPEG_EXE), "-y", "-i", str(ROOT_DIR / tr["file"]), "-ac", "1", "-ar", "44100",
                            "-c:a", "pcm_s16le", str(bgm_wav)], capture_output=True)
        sfx_events = build_contextual_sfx_and_bgm_mix(
            audio_wav, captions, mixed_audio_wav,
            caption_tick=bool(get_layout_spec(layout_id)["caption"].get("tick_sfx")),
            bgm_wav=bgm_wav,
            bgm_under_db=float(audio_spec.get("bgm_under_db", -18.0)),
            bgm_gap_db=float(audio_spec.get("bgm_gap_db", -10.0)),
            orig_segments=orig_segments,
            # T-124: the intro dip moved after loudnorm (single-pass loudnorm re-raised it: -0.1~-0.9 dB measured).
            intro_gain_db=0.0,
        )
        words_data["bgm"] = {"track": bgm_key or "none", "under_db": audio_spec.get("bgm_under_db", -18.0)}
        words_data["sfx_events"] = sfx_events
        words_data["original_audio_slots"] = [round(t, 2) for t, _ in orig_segments]
        from sfx_engine import LAST_MIX_STATS
        words_data["mix_stats"] = dict(LAST_MIX_STATS)
        (output_dir / "02_words.json").write_text(
            json.dumps(words_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        audio_input_for_mux = mixed_audio_wav if mixed_audio_wav.exists() else audio_wav
        subprocess.run(
            [
                str(FFMPEG_EXE),
                "-y",
                "-i",
                str(merged_v),
                "-i",
                str(audio_input_for_mux),
                "-c:v",
                "copy",
                "-af",
                # T-100 (DEC-071, FD-0021): loudness like the references (median -14 LUFS; ours was -19.8)
                f"loudnorm=I={audio_spec.get('target_lufs', -14)}:TP=-1:LRA=11"
                # DEC-081 / T-124: first-second dip applied AFTER loudnorm so it is not undone. Ramp from
                # intro_gain_db at 0s to 0 dB at 1.2s (linear in dB).
                + (
                    f",volume='if(lt(t,1.2),pow(10,({float(audio_spec.get('intro_gain_db', 0.0))}*(1-t/1.2))/20),1)':eval=frame"
                    if float(audio_spec.get("intro_gain_db", 0.0) or 0.0)
                    else ""
                ),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                "-shortest",
                str(final_mp4),
            ],
            capture_output=True,
        )
    else:
        merged_v.replace(final_mp4)

    # Thumbnail = the video's own frame at 0.8s (same layout/spotlight as playback, so they always match).
    thumb_jpg = output_dir / "thumbnail.jpg"
    subprocess.run(
        [str(FFMPEG_EXE), "-y", "-ss", "0.8", "-i", str(final_mp4), "-frames:v", "1", "-q:v", "2", str(thumb_jpg)],
        capture_output=True,
    )

    # Clean up temporary render segments
    for f in temp_render_dir.glob("*"):
        try:
            f.unlink()
        except Exception:
            pass
    try:
        temp_render_dir.rmdir()
    except Exception:
        pass

    return final_mp4
