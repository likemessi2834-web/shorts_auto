"""T-112 second pass: colour / motion measured ONLY inside the moving area (dyn mask, t>=3s), to separate
'our template is blank' from 'our footage itself is dull/still'. fps 2, 90x160. usage: measure_dyn.py <dir> <out.jsonl>"""
import json, subprocess, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[3]
FF = str(ROOT / "bin" / "ffmpeg.exe")
W, H = 90, 160
d, out = Path(sys.argv[1]), Path(sys.argv[2])
with out.open("a", encoding="utf-8") as f:
    for mp4 in sorted(d.glob("*.mp4")):
        if "." in mp4.stem:
            continue
        raw = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-vf", f"fps=2,scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        n = len(raw) // (W * H * 3)
        F = np.frombuffer(raw[: n * W * H * 3], np.uint8).reshape(n, H, W, 3).astype(np.float32)
        g = F @ np.array([0.299, 0.587, 0.114], np.float32)
        body = g[6:] if n > 12 else g
        dyn = body.std(axis=0) > 12
        x = {"id": mp4.stem}
        if dyn.sum() > 50:
            Fd = F[:, dyn, :]  # (n, k, 3)
            mx, mn = Fd.max(axis=2), Fd.min(axis=2)
            x["sat_in_video"] = round(float(np.where(mx > 0, (mx - mn) / (mx + 1e-6), 0).mean()), 3)
            R, G, B = Fd[..., 0], Fd[..., 1], Fd[..., 2]
            rg, yb = R - G, 0.5 * (R + G) - B
            cf = np.sqrt(rg.std(axis=1) ** 2 + yb.std(axis=1) ** 2) + 0.3 * np.sqrt(rg.mean(axis=1) ** 2 + yb.mean(axis=1) ** 2)
            x["colorful_in_video"] = round(float(np.median(cf)), 1)
            x["bright_in_video"] = round(float(g[:, dyn].mean()), 1)
            gd = g[:, dyn]
            x["motion_in_video"] = round(float(np.abs(np.diff(gd, axis=0)).mean()), 2)
            # share of 0.5 s steps where the picture inside the video box barely changes (still frame)
            st = np.abs(np.diff(gd, axis=0)).mean(axis=1)
            x["still_share"] = round(float((st < 3).mean()), 3)
        f.write(json.dumps(x) + "\n")
        print(mp4.stem, flush=True)
