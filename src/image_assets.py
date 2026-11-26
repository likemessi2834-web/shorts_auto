"""v1.2.0b: put [PHOTO:]/[AI_IMG:] beat images into the video as Ken Burns clips.

The producer writes `scenes[i].source_type` (CLIP/PHOTO/AI_IMG) per beat, and each caption chunk has
`beat_index`. Right before rendering, `apply_image_assets` looks up a local image for every PHOTO/AI_IMG beat.
If it finds one, it renders a Ken Burns clip (slow zoom-in + small pan) covering the whole beat and points
every slot of that beat at it. Consecutive slots share one clip, so the renderer plays them as one continuous
shot. If there is no image yet (dry run), the slot keeps its YouTube clip and the log says [FALLBACK_TO_CLIP].

Where the image is looked up, first hit wins:
  1. `file=<path>` inside the visual tag, e.g. `[PHOTO: file=assets/paper.png | 논문 초록 캡처]` (relative to the output folder)
  2. `<output>/assets/beat<N>.(png|jpg|jpeg|webp)` (N = beat_index, starting at 0)
The bottom source line uses `출처: ...` from the visual tag when present.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
FFMPEG = str(ROOT / "bin" / "ffmpeg.exe")
EXTS = (".png", ".jpg", ".jpeg", ".webp")
FPS = 30
ZOOM_END = 1.08  # 8% zoom over the beat (Ken Burns, micro)


def _log(msg: str) -> None:
    print(msg, flush=True)


def find_image(visual: str, out_dir: Path, beat_index: int) -> Optional[Path]:
    m = re.search(r"file\s*=\s*([^|\]\s]+)", visual or "")
    if m:
        p = Path(m.group(1))
        p = p if p.is_absolute() else out_dir / p
        if p.is_file():
            return p
    for ext in EXTS:
        p = out_dir / "assets" / f"beat{beat_index}{ext}"
        if p.is_file():
            return p
    return None


def source_label(visual: str) -> str:
    m = re.search(r"출처\s*[:：]\s*([^'\]\"]+)", visual or "")
    return m.group(1).strip() if m else ""


def make_kenburns(img: Path, dur: float, out_mp4: Path, box: tuple = (1080, 1080), pan: int = 0) -> Path:
    """Whole image stays visible (fit on a blurred copy of itself) at the video box's exact size, then slow
    zoom-in with a slight pan. Same aspect as the box, so the renderer's cover-fit crops nothing."""
    OUT_W, OUT_H = 2 * (box[0] // 2), 2 * (box[1] // 2)
    n = max(int(round(dur * FPS)), 2)
    step = (ZOOM_END - 1.0) / n
    px = {0: "iw/2-(iw/zoom/2)", 1: "(iw-iw/zoom)*on/{n}", 2: "(iw-iw/zoom)*(1-on/{n})"}[pan % 3].format(n=n)
    fc = (f"[0:v]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},boxblur=30:2[bg];"
          f"[0:v]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2,scale={OUT_W * 2}:{OUT_H * 2},"
          f"zoompan=z='min(1+{step:.6f}*on,{ZOOM_END})':x='{px}':y='ih/2-(ih/zoom/2)':d={n}:s={OUT_W}x{OUT_H}:fps={FPS},"
          f"format=yuv420p[v]")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-i", str(img), "-filter_complex", fc,
                    "-map", "[v]", "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-an", str(out_mp4)], check=True)
    return out_mp4


def apply_image_assets(script: Dict[str, Any], words: Dict[str, Any], timeline: Dict[str, Any],
                       out_dir: Path) -> List[Dict[str, Any]]:
    """Mutates timeline['timeline_scenes'] in place. Returns one report row per PHOTO/AI_IMG beat."""
    beats = script.get("scenes") or []
    chunks = script.get("caption_chunks") or []
    caps = words.get("aligned_captions") or []
    slots = timeline.get("timeline_scenes") or []
    report = []
    from renderer import get_layout_spec
    box = tuple(get_layout_spec(timeline.get("layout_id"))["video"][2:4])
    for b in beats:
        st = b.get("source_type")
        if st not in ("PHOTO", "AI_IMG"):
            continue
        bi = b["beat_index"]
        idxs = [i for i, c in enumerate(chunks) if c.get("beat_index") == bi and i < len(slots)]
        if not idxs:
            continue
        img = find_image(b.get("visual", ""), out_dir, bi)
        if img is None:
            _log(f"[FALLBACK_TO_CLIP] beat {bi} ({st}): 이미지 파일 없음 → 유튜브 클립 유지 (슬롯 {idxs})")
            report.append({"beat_index": bi, "source_type": st, "result": "FALLBACK_TO_CLIP", "slots": idxs})
            continue
        try:
            dur = sum(float(caps[i]["end_sec"]) - float(caps[i]["start_sec"]) for i in idxs) if caps else 8.0
        except (KeyError, IndexError, ValueError):
            dur = 8.0
        dur = round(dur + 0.5, 2)  # a little spare so the last slot never runs out
        clip = make_kenburns(img, dur, out_dir / "assets" / "_kb" / f"beat{bi}.mp4", box=box, pan=bi)
        label = source_label(b.get("visual", ""))
        for i in idxs:
            sc = slots[i]
            sc.update(selected_clip_path=str(clip), selected_scene_id=f"image_beat{bi}", source_type="image_asset",
                      source_platform="local_image", source_url=str(img), source_start_sec=0.0,
                      source_end_sec=dur, keep_audio=False)
            sc["source_channel"] = label  # renderer's bottom 출처 line ("" hides it)
        _log(f"[IMAGE_ASSET] beat {bi} ({st}): {img.name} → Ken Burns {dur}s, 슬롯 {idxs}, 출처 '{label}'")
        report.append({"beat_index": bi, "source_type": st, "result": "IMAGE_ASSET", "image": str(img),
                       "clip": str(clip), "dur": dur, "slots": idxs, "source_label": label})
    return report
