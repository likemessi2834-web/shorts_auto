"""
Real YouTube comment capture -> name/profile mosaic -> continuous-zoom clip (DEC-023, DEC-007).
    python src/comment_capture.py --out <output_dir> --video-id <VIDEO_ID> --comment-id <COMMENT_ID> --name c1 [--dur 8]

Output (inside `<output_dir>/comment_clips/`):
    {name}_mosaic.png   captured comment card with author name + profile picture mosaicked
    {name}_meta.json    source URL, capture time (local, ISO), mosaic boxes, comment text
    {name}_d{dur}.mp4   1152x996 / 30fps clip: the mosaicked card on white with a slow continuous zoom
The un-mosaicked raw capture is kept only in `temp/comment_capture/` (delete it after confirming the clip).
Only REAL captured comments are used; this tool never draws a comment card. Put the clip path, source URL and capture time
into `03_timeline.json` (slot fields `selected_clip_path`, `source_url`, `captured_at`, `mosaic_applied`).
Several consecutive slots that share one clip path play as ONE continuous shot (renderer).
"""

import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

from PIL import Image

from renderer import BIN_DIR, ROOT_DIR

FFMPEG = str(BIN_DIR / "ffmpeg.exe")
SCALE = 2  # device_scale_factor of the capture
CLIP_W, CLIP_H = 1152, 996  # same size as the existing comment clips
CARD_W = 1000


def capture(video_id: str, comment_id: str, raw_png: Path) -> Dict[str, Any]:
    """Screenshot of the single comment (watch?v=..&lc=..) + boxes of author name / avatar (CSS px, relative to the shot)."""
    from playwright.sync_api import sync_playwright

    url = f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}"
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 1400}, locale="ko-KR", device_scale_factor=SCALE)
        ctx.add_cookies([{"name": "SOCS", "value": "CAI", "domain": ".youtube.com", "path": "/"}])
        pg = ctx.new_page()
        pg.goto(url, wait_until="domcontentloaded")
        pg.wait_for_timeout(6000)
        pg.mouse.wheel(0, 600)
        pg.wait_for_timeout(4000)
        th = pg.query_selector("ytd-comment-thread-renderer")
        cv = th.query_selector("ytd-comment-view-model#comment") if th else None
        if cv is None:
            b.close()
            raise RuntimeError(f"댓글을 찾지 못했습니다: {url}")
        text = cv.inner_text()
        cv.scroll_into_view_if_needed()
        pg.wait_for_timeout(800)
        bb = cv.bounding_box()
        name = cv.query_selector("#author-text").bounding_box()
        av = cv.query_selector("#author-thumbnail").bounding_box()
        clip = {"x": bb["x"] - 8, "y": bb["y"] - 8, "width": min(bb["width"], 1000) + 16, "height": bb["height"] + 16}
        raw_png.parent.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(raw_png), clip=clip)
        b.close()

    def rel(r: Dict[str, float]) -> Dict[str, float]:
        return {"x": r["x"] - clip["x"], "y": r["y"] - clip["y"], "w": r["width"], "h": r["height"]}

    return {
        "url": url,
        "captured_at": datetime.datetime.now().astimezone().isoformat(),
        "scale": SCALE,
        "name": rel(name),
        "avatar": rel(av),
        "clip": clip,
        "text": text,
    }


def mosaic(raw_png: Path, meta: Dict[str, Any], out_png: Path) -> None:
    """Pixelate the author name and the profile picture (blocks >= 14px)."""
    im = Image.open(raw_png).convert("RGB")
    for key, pad_x, pad_top, pad_bot in (("avatar", 4, 4, 4), ("name", 6, 2, 1)):
        r = meta[key]
        x0 = max(0, int((r["x"] - pad_x) * SCALE))
        y0 = max(0, int((r["y"] - pad_top) * SCALE))
        x1 = min(im.width, int((r["x"] + r["w"] + pad_x) * SCALE))
        y1 = min(im.height, int((r["y"] + r["h"] + pad_bot) * SCALE))
        reg = im.crop((x0, y0, x1, y1))
        w, h = reg.size
        bs = max(14, h // 3)
        im.paste(reg.resize((max(1, w // bs), max(1, h // bs)), Image.BOX).resize((w, h), Image.NEAREST), (x0, y0))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_png)


def make_zoom_clip(mosaic_png: Path, out_mp4: Path, dur: float, fx: float, fy: float) -> None:
    """White canvas with the card (width 1000) and a slow continuous zoom (+2%/s) toward focus point (fx, fy)."""
    im = Image.open(mosaic_png).convert("RGB")
    ch = round(im.height * CARD_W / im.width)
    card = im.resize((CARD_W, ch), Image.LANCZOS)
    canvas = Image.new("RGB", (CLIP_W, CLIP_H), (255, 255, 255))
    canvas.paste(card, ((CLIP_W - CARD_W) // 2, (CLIP_H - ch) // 2))
    canvas_png = out_mp4.with_suffix(".canvas.png")
    canvas.save(canvas_png)
    frames = int(round(dur * 30))
    zp = f"zoompan=z='1+0.02*on/30':x='(iw-iw/zoom)*{fx}':y='(ih-ih/zoom)*{fy}':d={frames}:s={CLIP_W}x{CLIP_H}:fps=30"
    r = subprocess.run(
        [FFMPEG, "-y", "-loop", "1", "-i", str(canvas_png), "-vf", f"scale={CLIP_W * 2}:{CLIP_H * 2},{zp},format=yuv420p",
         "-t", str(dur), "-c:v", "libx264", "-preset", "medium", "-crf", "18", str(out_mp4)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    canvas_png.unlink(missing_ok=True)
    if r.returncode != 0 or not out_mp4.is_file():
        raise RuntimeError(f"클립 생성 실패: {r.stderr[-300:]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="실제 댓글 캡처 + 모자이크 + 연속 줌 클립")
    ap.add_argument("--out", required=True, help="output 폴더 (comment_clips/ 가 여기에 만들어짐)")
    ap.add_argument("--video-id", required=True)
    ap.add_argument("--comment-id", required=True)
    ap.add_argument("--name", required=True, help="결과 파일 접두사 (예: c1)")
    ap.add_argument("--dur", type=float, default=8.0, help="클립 길이(초). 이 댓글이 보일 슬롯 길이 합 이상으로")
    ap.add_argument("--focus", default="0.5,0.5", help="줌 중심 x,y (0~1)")
    args = ap.parse_args()
    out_dir = Path(args.out)
    if not out_dir.is_dir():
        sys.exit(f"오류: output 폴더가 없습니다: {out_dir}")
    fx, fy = (float(v) for v in args.focus.split(","))
    clips = out_dir / "comment_clips"
    raw = ROOT_DIR / "temp" / "comment_capture" / f"{args.name}_raw.png"

    meta = capture(args.video_id, args.comment_id, raw)
    mosaic_png = clips / f"{args.name}_mosaic.png"
    mosaic(raw, meta, mosaic_png)
    meta["mosaic_applied"] = True
    clip_mp4 = clips / f"{args.name}_d{args.dur:g}.mp4"
    make_zoom_clip(mosaic_png, clip_mp4, args.dur, fx, fy)
    (clips / f"{args.name}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"댓글: {meta['text'][:80]!r}")
    print(f"모자이크: {mosaic_png}\n클립: {clip_mp4}\n원본(모자이크 전, 확인 후 삭제): {raw}")


if __name__ == "__main__":
    main()
