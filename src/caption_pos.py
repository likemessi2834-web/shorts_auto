"""T-076b helper: pick `caption_pos` (bottom_in / mid_in / above) for every slot of a ch2/ch3 output folder.

usage:
  python caption_pos.py <output_dir> [<output_dir> ...]          # judge + print + contact sheet (no write)
  python caption_pos.py --write <output_dir> ...                 # also write caption_pos(+note) into 03_timeline.json
  python caption_pos.py --write --set 22=above,23=above <dir>    # manual decision for slots (kept on later runs)
Options: --sheet-dir DIR (default temp/T-076/cpos/<folder>), --thr 0.035

How it judges (03_timeline.json timeline_scenes[i] <-> caption i, same as renderer.render_final_short):
  For each slot it takes 3 frames (start / middle / end of the slot), maps the clip onto the screen exactly like the
  renderer (cover fit, per-slot zoom/anchor, push-in), and measures a "text score" in each caption band
  (X 190..890, the caption ink rows +-12): share of pixels whose 5x5 local luma range is > 150 (outlined/embedded
  text, captured comments, logos). Max over the 3 frames.
  Rule (learning/inbox/2026-11-15_자막위치.md 5-2): bottom_in if its score <= thr, else mid_in if <= thr,
  else above if <= thr, else the lowest score. Reading screens (comment captures, L-VIS-004) take the row with the
  lowest score. Consecutive slots on one clip (continuous shot) share one decision (worst case).
  The text score cannot see faces/products: review the sheet and fix with --set (manual decisions are never
  overwritten by auto runs).
Writes are atomic (tmp + replace) and idempotent (same input -> same output).
"""
import io
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(r"C:\Users\korea\Desktop\shorts_auto")
sys.path.insert(0, str(ROOT / "src"))
from renderer import get_channel_layout, get_korean_font, get_layout_spec, _ink_height  # noqa: E402

FF = str(ROOT / "bin" / "ffmpeg.exe")
FP = str(ROOT / "bin" / "ffprobe.exe")
ORDER = ("bottom_in", "mid_in", "above")


def probe(p):
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                        "-of", "json", str(p)], capture_output=True, text=True)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    return s["width"], s["height"], float(j["format"]["duration"])


def frame(p, t):
    r = subprocess.run([FF, "-v", "error", "-ss", f"{t:.3f}", "-i", str(p), "-frames:v", "1", "-f", "image2pipe",
                        "-vcodec", "png", "-"], capture_output=True)
    if not r.stdout:
        r = subprocess.run([FF, "-v", "error", "-i", str(p), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True)
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def framing(idx, cap, is_cont):
    """same branch as renderer.render_final_short"""
    disp, stage = cap.get("display_text", ""), cap.get("stage", "")
    if is_cont:
        return 1.03, 0.5
    if idx == 0:
        return 1.10, 0.5
    if "하지만" in disp or "2단계" in stage and idx % 2 == 1:
        return 1.16, 0.35
    if idx % 3 == 2:
        return 1.12, 0.45
    return 1.03, 0.5


def screen_video(img, vw, vh, zoom, fy, z):
    sw, sh = img.size
    kb_w, kb_h = int(vw * zoom), int(vh * zoom)
    k = max(kb_w / sw, kb_h / sh)
    fw, fh = 2 * math.ceil(sw * k / 2), 2 * math.ceil(sh * k / 2)
    W2, H2 = int(fw * z / 2) * 2, int(fh * z / 2) * 2
    big = img.resize((W2, H2), Image.BILINEAR)
    x0, y0 = (W2 - vw) // 2, int((H2 - vh) * fy)
    return big.crop((x0, y0, x0 + vw, y0 + vh))


def text_score(lum):
    """share of pixels whose 5x5 luma range > 150"""
    h, w = lum.shape
    pad = np.pad(lum, 2, mode="edge")
    mx = np.full_like(lum, -1)
    mn = np.full_like(lum, 999)
    for dy in range(5):
        for dx in range(5):
            s = pad[dy:dy + h, dx:dx + w]
            mx = np.maximum(mx, s)
            mn = np.minimum(mn, s)
    return float(((mx - mn) > 150).mean())


def judge(out_dir, thr, sheet_dir):
    tl_p = out_dir / "03_timeline.json"
    tl = json.loads(tl_p.read_text(encoding="utf-8"))
    words = json.loads((out_dir / "02_words.json").read_text(encoding="utf-8"))
    caps = words["aligned_captions"]
    lid = tl.get("layout_id") or get_channel_layout(tl.get("account_code", ""))["layout_id"]
    spec = get_layout_spec(lid)
    cp = spec["caption"]
    if not cp.get("positions"):
        raise SystemExit(f"{out_dir.name}: layout {lid} has no caption.positions")
    vx, vy, vw, vh = spec["video"]
    ink = _ink_height(get_korean_font(cp["font"]))
    bands = {k: (y - 12, y + ink + 14) for k, y in cp["positions"].items()}
    vm = spec.get("video_motion") or {}
    scenes = tl["timeline_scenes"]
    clip_of = lambda i: scenes[i % len(scenes)].get("selected_clip_path") or ""
    res = {}
    cont_off, prev_dur, thumbs = 0.0, 0.0, []
    for idx, cap in enumerate(caps):
        dur = max(round(cap["end_sec"] - cap["start_sec"], 2), 0.5)
        same_prev = idx > 0 and clip_of(idx) and clip_of(idx) == clip_of(idx - 1)
        same_next = idx + 1 < len(caps) and clip_of(idx) and clip_of(idx) == clip_of(idx + 1)
        cont_off = round(cont_off + prev_dur, 3) if same_prev else 0.0
        prev_dur = dur
        is_cont = bool(same_prev or same_next)
        zoom, fy = framing(idx, cap, is_cont)
        push = vm.get("continuous_push_in_per_sec", vm.get("push_in_per_sec", 0)) if is_cont else vm.get("push_in_per_sec", 0)
        si = idx % len(scenes)
        clip = Path(clip_of(idx))
        _, _, cdur = probe(clip)
        scores = {k: 0.0 for k in bands}
        shots = []
        for frac in (0.05, 0.5, 0.95):
            t = min(dur * frac, dur - 0.02)
            tc = (cont_off + t) % cdur if cdur > 0 else 0
            sv = screen_video(frame(clip, tc), vw, vh, zoom, fy, 1 + push * (t + cont_off))
            lum = np.asarray(sv.convert("L")).astype(int)
            for k, (b0, b1) in bands.items():
                scores[k] = max(scores[k], text_score(lum[b0 - vy:b1 - vy, 190:890]))
            shots.append(sv)
        pick = next((k for k in ORDER if scores[k] <= thr), min(ORDER, key=lambda k: scores[k]))
        res.setdefault(si, []).append({"cap": idx, "scores": scores, "pick": pick, "text": cap.get("display_text", "")})
        # contact thumb: middle frame with bands outlined
        th = shots[1].copy()
        d = ImageDraw.Draw(th)
        for k, (b0, b1) in bands.items():
            d.rectangle([190, b0 - vy, 890, b1 - vy], outline=(0, 255, 0) if k == pick else (255, 0, 0), width=6)
        thumbs.append((idx, pick, scores, th.resize((216, int(216 * vh / vw)))))
    # one decision per run of consecutive scenes sharing one clip (a continuous shot keeps one caption row;
    # worst case over its captions). Reading screens (comment captures) take the emptiest row.
    decisions = {}
    runs, cur = [], []
    for si in sorted(res):
        if cur and (scenes[si].get("selected_clip_path") or "") != (scenes[cur[-1]].get("selected_clip_path") or ""):
            runs.append(cur)
            cur = []
        cur.append(si)
    if cur:
        runs.append(cur)
    for run in runs:
        lst = [x for si in run for x in res[si]]
        sc = {k: max(x["scores"][k] for x in lst) for k in bands}
        s0 = scenes[run[0]]
        reading = s0.get("source_type") == "comment_capture" or "comment_clips" in (s0.get("selected_clip_path") or "")
        if reading:
            pick = min(ORDER, key=lambda k: (round(sc[k], 3), ORDER.index(k)))
        else:
            pick = next((k for k in ORDER if sc[k] <= thr), min(ORDER, key=lambda k: sc[k]))
        for si in run:
            decisions[si] = (pick, sc, reading)
    # sheet
    if thumbs:
        cw, chh = thumbs[0][3].size
        cols = 8
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cw, rows * (chh + 34)), (40, 40, 40))
        sd = ImageDraw.Draw(sheet)
        f = get_korean_font(13, bold=False)
        for n, (idx, pick, sc, th) in enumerate(thumbs):
            x, y = (n % cols) * cw, (n // cols) * (chh + 34)
            sheet.paste(th, (x, y + 34))
            sd.text((x + 2, y + 1), f"#{idx} {pick}", fill=(255, 255, 0), font=f)
            sd.text((x + 2, y + 17), " ".join(f"{sc[k]:.3f}" for k in ORDER), fill=(200, 200, 200), font=f)
        sheet_dir.mkdir(parents=True, exist_ok=True)
        sheet.save(sheet_dir / "cpos_sheet.jpg", quality=85)
    return tl_p, tl, decisions


def main():
    args = sys.argv[1:]
    write = "--write" in args
    thr, sets, sheet_root = 0.035, {}, ROOT / "temp" / "T-076" / "cpos"
    dirs = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--thr":
            thr = float(args[i + 1]); i += 1
        elif a == "--set":
            sets = {int(k): v for k, v in (x.split("=") for x in args[i + 1].split(","))}; i += 1
        elif a == "--sheet-dir":
            sheet_root = Path(args[i + 1]); i += 1
        elif a != "--write":
            dirs.append(Path(a))
        i += 1
    for d in dirs:
        tl_p, tl, dec = judge(d, thr, sheet_root / d.name)
        changed = 0
        for si, sc in enumerate(tl["timeline_scenes"]):
            if si not in dec:
                continue
            pick, s, reading = dec[si]
            note_s = " ".join(f"{k[:3]}{s[k]:.3f}" for k in ORDER) + (", reading screen: emptiest row" if reading else "")
            if si in sets:
                pick, note = sets[si], f"manual T-076b (auto {dec[si][0]}; text score {note_s})"
            elif str(sc.get("caption_pos_note", "")).startswith("manual"):
                pick, note = sc["caption_pos"], sc["caption_pos_note"]
            else:
                note = f"auto T-076b thr {thr} (text score {note_s})"
            print(f"  {d.name[:28]} slot {si:2d} -> {pick:9s} {note}")
            if sc.get("caption_pos") != pick or sc.get("caption_pos_note") != note:
                sc["caption_pos"], sc["caption_pos_note"] = pick, note
                changed += 1
        if write and changed:
            tmp = tl_p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(tl, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(tl_p)
        print(f"[{d.name}] {'written' if write and changed else 'not written'} ({changed} slots changed), "
              f"sheet {sheet_root / d.name / 'cpos_sheet.jpg'}")


if __name__ == "__main__":
    main()
