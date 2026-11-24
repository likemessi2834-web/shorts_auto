"""T-121 screen-layout + caption measurement (same code for reference Shorts and our final.mp4).

Usage: python -I measure_layout.py <out.jsonl> <sheet_dir> <label>=<mp4> [<label>=<mp4> ...]
All Y values are reported in 1920-high screen coordinates (frame scaled to 180x320, x6).
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
FF = str(ROOT / "bin" / "ffmpeg.exe")
W, H, FPS = 270, 480, 4
S = 1920 / H  # scale to screen px


def frames(mp4):
    # pad/scale to 9:16 so a non-9:16 upload keeps its geometry
    vf = f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2"
    raw = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True).stdout
    n = len(raw) // (W * H * 3)
    return np.frombuffer(raw[: n * W * H * 3], dtype=np.uint8).reshape(n, H, W, 3)


def dilate(m, r):
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(m, dy, axis=-2), dx, axis=-1)
    return out


def bands(prof, thr, min_len=2):
    on = prof > thr
    res, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j < len(on) and on[j]:
                j += 1
            if j - i >= min_len:
                res.append((i, j))
            i = j
        else:
            i += 1
    return res


def measure(label, mp4):
    F = frames(mp4)
    n = len(F)
    x = {"id": label, "dur": round(n / FPS, 2)}
    Fi = F.astype(np.int16)
    gray = (F @ np.array([0.299, 0.587, 0.114])).astype(np.float32)
    # ---- moving area (skip first 3 s: opening dim card) ----
    body = gray[3 * FPS:] if n > 6 * FPS else gray
    tstd = body.std(axis=0)
    dyn = tstd > 12
    x["dyn_area"] = round(float(dyn.mean()), 3)
    rowmov = (dyn.mean(axis=1) > 0.5)
    bb = bands(rowmov.astype(float), 0.5, 3)
    if bb:
        t, b = max(bb, key=lambda p: p[1] - p[0])
        x["video_top"], x["video_bot"] = round(t * S), round(b * S)
    else:
        x["video_top"], x["video_bot"] = None, None
    # sharpness per row (median over x and time) -> blurred fill vs sharp video
    g5 = body[::5]
    gy = np.abs(np.diff(g5, axis=1))[:, :, :-1]
    gx = np.abs(np.diff(g5, axis=2))[:, :-1, :]
    grad = gy + gx  # (t, H-1, W-1)
    row_sharp = np.median(np.median(grad, axis=2), axis=0)
    x["row_sharp"] = [round(float(v), 1) for v in row_sharp[::12]]  # every 48 screen px
    # ---- text pixels: bright/yellow glyph pixel next to a dark (outline/background) pixel ----
    R, G, B = Fi[..., 0], Fi[..., 1], Fi[..., 2]
    yellow = (R > 200) & (G > 165) & (B < 110)
    color_txt = (gray > 175) | yellow
    dark = gray < 70
    near_dark = dilate(dark, 1)
    txt = color_txt & near_dark
    # also dark text on light boxes (black text on white/yellow band): dark pixel next to bright
    dtxt = dark & dilate(color_txt, 1)
    rowcnt = txt.sum(axis=2) / W  # (n,H)
    rowcnt_d = dtxt.sum(axis=2) / W
    pres = (rowcnt > 0.06).mean(axis=0)  # share of frames a row carries light text
    pres_d = (rowcnt_d > 0.06).mean(axis=0)
    # stability: how often the text mask of a row changes between samples 1 s apart
    chg = (np.abs(np.diff(txt[::FPS].astype(np.int8), axis=0)).sum(axis=2) / (txt[::FPS].sum(axis=2)[1:] + 1)).mean(axis=0) if n > 2 * FPS else np.zeros(H)
    x["static_text_rows"] = [round(i * S) for i in range(H) if pres[i] > 0.8 and chg[i] < 0.5]
    # caption region: rows with light text in 25..95 % of frames that changes
    static = (pres > 0.8) & (chg < 0.5)
    cap_rows = np.where((pres > 0.15) & ~static)[0]
    cap_rows_d = np.where((pres_d > 0.2))[0]
    x["dark_text_rows_n"] = int(len(cap_rows_d))
    if len(cap_rows) and bands(np.isin(np.arange(H), cap_rows).astype(float), 0.5, 2):
        # largest cluster of caption rows
        cl = bands(np.isin(np.arange(H), cap_rows).astype(float), 0.5, 2)
        # merge clusters within 10 rows
        merged = []
        for a, b in cl:
            if merged and a - merged[-1][1] <= 9:
                merged[-1] = (merged[-1][0], b)
            else:
                merged.append((a, b))
        a, b = max(merged, key=lambda p: pres[p[0]:p[1]].sum())
        a, b = max(0, a - 5), min(H, b + 5)
        x["cap_zone"] = [round(a * S), round(b * S)]
        # per frame line bands inside zone -> ink height, line count, width
        hs, nl, wid, ych, ycov = [], [], [], [], []
        yel = []
        sig = []
        for f in range(n):
            pr = rowcnt[f, a:b]
            if pr.max() < 0.05:
                sig.append(None)
                continue
            lb = bands(pr, max(0.015, 0.2 * pr.max()), 3)
            if not lb:
                sig.append(None)
                continue
            nl.append(len(lb))
            for la, lb_ in lb:
                hs.append((lb_ - la) * S)
                cols = txt[f, a + la:a + lb_].any(axis=0)
                xs = np.where(cols)[0]
                wid.append((xs[-1] - xs[0] + 1) / W * 1080 if len(xs) else 0)
            ych.append((a + lb[0][0]) * S)
            m = txt[f, a:b]
            yel.append(float((yellow[f, a:b] & m).sum() / (m.sum() + 1)))
            sig.append(m)
        x["cap_present"] = round(len(nl) / n, 2)
        x["cap_ink_h"] = round(float(np.median(hs)), 0) if hs else None
        x["cap_lines"] = round(float(np.median(nl)), 1) if nl else None
        x["cap_lines_p2"] = round(float(np.mean(np.array(nl) >= 2)), 2) if nl else None
        x["cap_width"] = round(float(np.median(wid)), 0) if wid else None
        x["cap_top"] = round(float(np.median(ych)), 0) if ych else None
        x["cap_yellow_share"] = round(float(np.mean(yel)), 3) if yel else None
        # chars per line estimate: line width / (0.95 * ink height)  (Korean glyph ~ square; calibrated on ours)
        x["cap_chars_est"] = round(float(np.median(wid)) / (0.95 * float(np.median(hs))), 1) if hs and wid else None
        # caption change count: mask in zone changes a lot vs previous present frame
        changes, prev = 0, None
        for m in sig:
            if m is None:
                continue
            if prev is not None:
                inter = (m & prev).sum()
                uni = (m | prev).sum()
                if uni and inter / uni < 0.45:
                    changes += 1
            prev = m
        x["cap_changes_per10"] = round(changes / max(x["dur"], 1) * 10, 2)
    # ---- cuts inside moving pixels (T-112 definition, 5 fps, min 0.4 s apart) ----
    cut_t = []
    if dyn.sum() > 50:
        dpx = gray[:, dyn]
        hsts = np.stack([np.histogram(f, bins=16, range=(0, 255))[0] / dpx.shape[1] for f in dpx])
        hd = 0.5 * np.abs(np.diff(hsts, axis=0)).sum(axis=1)
        md = np.abs(np.diff(dpx, axis=0)).mean(axis=1)
        idx = np.where((hd > 0.35) | (md > 45))[0]
        keep = []
        for i in idx:
            if not keep or i - keep[-1] >= 2:
                keep.append(i)
        cut_t = [(i + 1) / FPS for i in keep]
    x["cuts_per10"] = round(len(cut_t) / max(x["dur"], 1) * 10, 2)
    x["first_cut"] = cut_t[0] if cut_t else None
    # motion inside moving area
    if dyn.sum() > 50:
        dd = np.abs(np.diff(gray[:, dyn], axis=0)).mean(axis=1)
        x["motion_in_video"] = round(float(np.median(dd)), 2)
        x["motion_first1_rel"] = round(float(dd[:FPS].mean() / (dd.mean() + 1e-6)), 2)
    # frame 0
    x["f0_text_share"] = round(float((txt[0] | dtxt[0]).mean()), 4)
    x["f0_text_bands"] = [[round(a_ * S), round(b_ * S)] for a_, b_ in bands(rowcnt[0] + rowcnt_d[0], 0.06, 2)]
    x["f0_mean_luma"] = round(float(gray[0].mean()), 1)
    # loop similarity first vs last frame (moving area)
    if dyn.sum() > 50:
        a0, a1 = gray[0][dyn], gray[-1][dyn]
        x["loop_sim"] = round(float(np.corrcoef(a0, a1)[0, 1]), 3)
    return x, F


def sheet(F, x, path):
    n = len(F)
    picks = [0, int(n * .2), int(n * .45), int(n * .7), n - 1]
    tiles = []
    for p in picks:
        im = F[p].copy()
        for key, col in (("video_top", (255, 0, 0)), ("video_bot", (255, 0, 0))):
            v = x.get(key)
            if v is not None:
                r = min(H - 1, int(v / S))
                im[r] = col
        if x.get("cap_zone"):
            for v in x["cap_zone"]:
                r = min(H - 1, int(v / S))
                im[r, ::2] = (0, 255, 0)
        for gy in range(0, H, 48):  # tick every 192 screen px on the left edge
            im[gy, :6] = (255, 0, 255)
        tiles.append(im)
        tiles.append(np.full((H, 4, 3), 128, np.uint8))
    img = np.concatenate(tiles, axis=1)
    subprocess.run([FF, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{img.shape[1]}x{img.shape[0]}",
                    "-i", "-", str(path)], input=img.tobytes())


def main():
    out, sd = Path(sys.argv[1]), Path(sys.argv[2])
    sd.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as fo:
        for arg in sys.argv[3:]:
            label, mp4 = arg.split("=", 1)
            try:
                x, F = measure(label, mp4)
                sheet(F, x, sd / f"{label}.png")
                fo.write(json.dumps(x, ensure_ascii=False) + "\n")
                fo.flush()
                print("ok", label, x.get("dyn_area"), x.get("video_top"), x.get("video_bot"), x.get("cap_zone"), x.get("cap_ink_h"))
            except Exception as e:  # keep going
                print("fail", label, e)


if __name__ == "__main__":
    main()
