"""
QA check for a rendered output folder (read-only: never touches the output folder).
    python src/qa_check.py --out output/ch1_story/<folder> [--sheet-dir temp/qa]

Checks `final.mp4` against `config/layouts.json` (via renderer) and `02_words.json`:
1. Deadzones (CLAUDE.md 9, T-060 Shorts+Reels common; top 0..150 since T-047c, see DEADZONES): top 0..150, bottom Y1248..1920, sides X<65 / X>=1015,
   right icons X880..1080/Y850..1650. Every row there outside the video box must be one flat color.
2. Caption ink (stack2 layouts): dark text between divider and video must stay at X < 880.
3. Opening (layouts with `opening_spotlight`): the brightness jump where the dim card is released must be on the
   same frame as the caption change at the end of the first sentence group (and inside min_sec..max_sec).
4. Frame sheet (jpg, written to --sheet-dir, default temp/qa/<folder>/): opening strip + evenly spaced frames.
5. Captions inside the video box (T-076b, layouts with `caption.positions`): every caption is redrawn with the
   renderer at its slot's `caption_pos`; its ink box at the largest pop scale must stay inside the video box,
   above the bottom safe line (Y < 1248), at X 65..879 and Y >= 288 (the video hides it from check 1).
Exit code 0 = all checks passed, 1 = something failed.
"""

import argparse
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from renderer import (BIN_DIR, ROOT_DIR, create_overlay_png_for_caption, get_channel_layout, get_korean_font,
                      get_layout_spec)

FFMPEG = str(BIN_DIR / "ffmpeg.exe")
W, H, FPS = 1080, 1920, 30
EDGE = 4
FLAT_TOL = 45  # summed |RGB| difference from the region's own corner pixel
# T-060 (FB-020): Shorts + Reels common text safe area = Y 288..1248, X 65..1015 (official ad safe zones: Google
# "Universal Video Ad Safe Zones" vertical top 288 / bottom 672 / left 48 / right 192, Meta Reels ads 14% / 35% / 6%),
# plus the right icon column X 880.. in Y 850..1650. The video box may cover these zones (FB-020); text may not.
# T-047c (FB-022): top lowered 288 -> 150 so the (1) channel badge may sit above the ad safe line like the fixed-frame
# references (channel bar ink 120~252: 짤한줌 TR5XMJORBAI, 방구석 8iEhEniPpjE·ILIiqCJAOSI, 선물가게 band 0~240).
# (2) banner / (4) captions stay at Y>=288 by layout design (layouts.json _doc_T047c); the ch1 opening big title may start ~175.
DEADZONES = {"top": (0, 0, 1080, 150), "bottom": (0, 1248, 1080, 1920), "left": (0, 288, 65, 1248),
             "right": (1015, 288, 1080, 850), "right_icons": (880, 850, 1080, 1650)}


def _subtract(zone: Tuple[int, int, int, int], v: Tuple[int, int, int, int]) -> List[Tuple[int, int, int, int]]:
    """zone minus the video rectangle v -> up to 4 rectangles (x0, y0, x1, y1)."""
    zx0, zy0, zx1, zy1 = zone
    vx0, vy0, vx1, vy1 = v
    ix0, iy0, ix1, iy1 = max(zx0, vx0), max(zy0, vy0), min(zx1, vx1), min(zy1, vy1)
    if ix0 >= ix1 or iy0 >= iy1:
        return [zone]
    out = [(zx0, zy0, zx1, iy0), (zx0, iy1, zx1, zy1), (zx0, iy0, ix0, iy1), (ix1, iy0, zx1, iy1)]
    return [r for r in out if r[0] < r[2] and r[1] < r[3]]


def _flat(region: np.ndarray) -> bool:
    """Every row is one flat color (rows may differ: full-width bands such as LayoutA's badge band and its edge line
    cross the zones; any text or picture breaks a row)."""
    return not (np.abs(region - region[:, :1]).sum(axis=2) > FLAT_TOL).any()


def _first_group_end(captions: List[Dict[str, Any]]) -> float:
    """Same rule as renderer.render_final_short: end of the first sentence group (cumulative rounded durations)."""
    if not captions:
        return 0.0
    g0 = captions[0].get("sentence_group_id", "g_0")
    acc = 0.0
    for i, c in enumerate(captions):
        if i > 0 and c.get("sentence_group_id", f"g_{i}") != g0:
            return acc
        acc += max(round(c["end_sec"] - c["start_sec"], 2), 0.5)
    return -1.0  # single group


def scan_video(video: Path, spec: Dict[str, Any], open_secs: float) -> Dict[str, Any]:
    vx, vy, vw, vh = spec["video"]
    # video box widened by EDGE px: yuv420 chroma subsampling bleeds the video edge 1-2px outward
    rects = {k: _subtract(z, (vx - EDGE, vy - EDGE, vx + vw + EDGE, vy + vh + EDGE)) for k, z in DEADZONES.items()}
    sl = spec.get("source_line")
    if sl:  # DEC-051: the source line under the video may sit in the bottom deadzone (refs do)
        band = (0, sl["y"] - 10, 1080, sl["y"] + sl["font"] + 16)
        rects = {k: [r for rr in rs for r in _subtract(rr, band)] for k, rs in rects.items()}
    cap_rows = None
    if spec["caption"]["mode"] == "stack2" and spec.get("divider"):
        cap_rows = (spec["divider"]["y"] + 4, vy)
    open_n = int(open_secs * FPS) + 1
    win = spec.get("opening_spotlight", {}).get("window") if spec.get("opening_spotlight") else None
    # T-058: dark "strip" openings (white strip over the dimmed video box) - the release is the strip disappearing;
    # whole-frame brightness is dominated by clip cuts on a black layout, so measure the strip rows only.
    strip = None
    if (spec.get("opening_spotlight") or {}).get("mode") == "strip":
        # strip rows if the strip is drawn, otherwise the dimmed video box rows (strip disabled)
        strip = spec["opening_spotlight"].get("strip") or (vy, vy + vh)
    hits = {k: [] for k in rects}
    cap_right: List[int] = []
    luma: List[float] = []
    capdiff: List[float] = []
    prev_cap = None
    p = subprocess.Popen([FFMPEG, "-v", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         stdout=subprocess.PIPE)
    n = 0
    while True:
        buf = p.stdout.read(W * H * 3)
        if len(buf) < W * H * 3:
            break
        f = np.frombuffer(buf, np.uint8).reshape(H, W, 3).astype(int)
        for k, rs in rects.items():
            if not all(_flat(f[y0:y1, x0:x1]) for x0, y0, x1, y1 in rs):
                hits[k].append(n)
        if cap_rows:
            ink = f[cap_rows[0]:cap_rows[1]].sum(axis=2) < 200
            if ink.any() and np.nonzero(ink)[1].max() >= 880:
                cap_right.append(n)
        if n < open_n:
            luma.append(float(f[strip[0]:strip[1]:2, ::8].mean()) if strip else float(f[::8, ::8].mean()))
            if win:
                g = f[win[0]:win[1], :, :].mean(axis=2)
                capdiff.append(float(np.abs(g - prev_cap).sum()) if prev_cap is not None else 0.0)
                prev_cap = g
        n += 1
    p.wait()
    return {"frames": n, "deadzone_hits": hits, "caption_ink_right": cap_right, "luma": luma, "capdiff": capdiff}


def check_inside_captions(layout_id: str, spec: Dict[str, Any], captions: List[Dict[str, Any]],
                          scenes: List[Dict[str, Any]]) -> List[str]:
    """T-076b check 5: problems (empty = ok) for captions drawn over the video box."""
    import tempfile
    cp = spec["caption"]
    vx, vy, vw, vh = spec["video"]
    top, bottom = 288, DEADZONES["bottom"][1]  # text safe area Y 288..1248 (T-060)
    bad: List[str] = []
    with tempfile.TemporaryDirectory() as td:
        ov, cap = Path(td) / "ov.png", Path(td) / "cap.png"
        for i, c in enumerate(captions):
            pos = (scenes[i % len(scenes)].get("caption_pos") or "") if scenes else ""
            key = pos or cp["default_pos"]
            if key not in cp["positions"]:
                bad.append(f"청크 {i}: caption_pos {key!r} 없음")
                continue
            if cap.exists():
                cap.unlink()
            *_, cc = create_overlay_png_for_caption(ov, layout_id, "x", "", c.get("display_text", ""),
                                                    c.get("highlight_word", ""), caption_png=cap, caption_pos=pos)
            if cc is None or not cap.is_file():
                continue
            with Image.open(cap) as im:
                w, h = im.size
            # same pop clamp as the renderer; the crop has 4 px padding around the ink
            a = max(min(float(cp.get("pop_scale", 1.0)) if cp.get("anim") == "pop" else 1.0,
                        2 * (880 - cc[0]) / w, 2 * cc[0] / w), 1.0)
            x0, y0 = cc[0] - (w / 2 - 4) * a, cc[1] - (h / 2 - 4) * a
            x1, y1 = cc[0] + (w / 2 - 4) * a, cc[1] + (h / 2 - 4) * a
            if not (vy <= y0 and y1 <= vy + vh and top <= y0 and y1 < bottom and 65 <= x0 and x1 < 880):
                bad.append(f"청크 {i} [{key}] 잉크 X{x0:.0f}~{x1:.0f} Y{y0:.0f}~{y1:.0f}")
    return bad


def make_sheet(video: Path, times: List[float], out: Path) -> None:
    cw = 180
    ch = cw * H // W
    cols = 8
    rows = (len(times) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw, rows * (ch + 20)), (50, 50, 50))
    d = ImageDraw.Draw(sheet)
    font = get_korean_font(14, bold=False)
    for i, t in enumerate(times):
        r = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                            "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
        if not r.stdout:
            continue
        im = Image.open(io.BytesIO(r.stdout)).convert("RGB").resize((cw, ch), Image.LANCZOS)
        x, y = (i % cols) * cw, (i // cols) * (ch + 20)
        sheet.paste(im, (x, y + 20))
        d.text((x + 3, y + 2), f"{t:.2f}s", fill=(255, 255, 0), font=font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=85)


def main() -> int:
    ap = argparse.ArgumentParser(description="렌더 결과 검수 (읽기 전용)")
    ap.add_argument("--out", required=True, help="output 폴더 (final.mp4, 02_words.json, 03_timeline.json 필요)")
    ap.add_argument("--sheet-dir", help="프레임 시트 저장 폴더 (기본: temp/qa/<폴더명>)")
    args = ap.parse_args()
    out_dir = Path(args.out)
    video = out_dir / "final.mp4"
    for need in (video, out_dir / "02_words.json", out_dir / "03_timeline.json"):
        if not need.is_file():
            sys.exit(f"오류: 파일이 없습니다: {need}")
    words = json.loads((out_dir / "02_words.json").read_text(encoding="utf-8"))
    timeline = json.loads((out_dir / "03_timeline.json").read_text(encoding="utf-8"))
    layout_id = timeline.get("layout_id") or get_channel_layout(timeline.get("account_code", ""))["layout_id"]
    spec = get_layout_spec(layout_id)
    sp = spec.get("opening_spotlight")
    if timeline.get("opening_dim", True) is False:
        sp = None  # T-100: dim card switched off for this video (renderer opening_dim) -> no opening sync to check
    captions = words.get("aligned_captions", [])
    open_secs = (sp["max_sec"] + 0.5) if sp else 0.0

    res = scan_video(video, spec, open_secs)
    ok = True
    print(f"[검수] {out_dir.name}  layout={layout_id}  frames={res['frames']}")
    for k, fr in res["deadzone_hits"].items():
        print(f"  데드존 {k}: 침범 프레임 {len(fr)}개" + (f" (첫 {fr[0]}, 끝 {fr[-1]})" if fr else ""))
        ok &= not fr
    if spec["caption"]["mode"] == "stack2":
        fr = res["caption_ink_right"]
        print(f"  자막 글자가 X>=880에 닿은 프레임: {len(fr)}개")
        ok &= not fr
    if spec["caption"].get("positions"):
        scenes = timeline.get("timeline_scenes", [])
        bad = check_inside_captions(layout_id, spec, captions, scenes)
        used = sorted({(s.get("caption_pos") or spec["caption"]["default_pos"]) for s in scenes})
        print(f"  영상 안 자막(위치 {','.join(used)}): 영상 칸·아래 1248·X<880 벗어난 청크 {len(bad)}개"
              + (f" (첫 {bad[0]})" if bad else ""))
        ok &= not bad
    if sp:
        luma, cd = res["luma"], res["capdiff"]
        # strip mode without a strip: only the video box dim is released, which always brightens the box, while later
        # clip cuts can be big drops -> take the largest brightening step only (T-058)
        dim_only = sp.get("mode") == "strip" and not sp.get("strip")
        jumps = np.diff(luma) if dim_only else np.abs(np.diff(luma))
        j = int(np.argmax(jumps))
        release_f = j + 1
        exp = _first_group_end(captions)
        exp_c = exp if exp >= 0 else sp["sec"]
        exp_c = min(max(exp_c, sp.get("min_sec", 0)), sp.get("max_sec", 99))
        lo, hi = max(1, int((exp_c - 0.4) * FPS)), min(len(cd) - 1, int((exp_c + 0.4) * FPS))
        cap_f = lo + int(np.argmax(cd[lo:hi + 1])) if hi > lo else -1
        exp_f = int(round(exp_c * FPS))
        print(f"  오프닝: 딤 해제 프레임 {release_f} ({release_f / FPS:.3f}s, 밝기 {luma[j]:.0f}->{luma[j + 1]:.0f}), "
              f"자막 전환 프레임 {cap_f} ({cap_f / FPS:.3f}s), 대본상 기대 {exp_f} ({exp_c:.3f}s)")
        same = release_f == cap_f
        near = abs(release_f - exp_f) <= 1
        print(f"  오프닝 싱크: 해제=자막전환 {'일치' if same else '불일치'}, 기대 시각 오차 {release_f - exp_f:+d}프레임")
        ok &= same and near

    n = res["frames"]
    times = [round(t, 2) for t in (0.2, 0.6, 1.0, 1.4, 1.8, 2.2, 2.4, 2.8)]
    times += [round(i * (n / FPS) / 16, 2) for i in range(1, 16)]
    sheet = Path(args.sheet_dir) if args.sheet_dir else ROOT_DIR / "temp" / "qa" / out_dir.name
    make_sheet(video, [t for t in times if t < n / FPS], sheet / "qa_sheet.jpg")
    print(f"  프레임 시트: {sheet / 'qa_sheet.jpg'}")
    print("결과:", "통과" if ok else "실패")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
