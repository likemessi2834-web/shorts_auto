"""RX-03: music beat vs cut times. Usage: beat_cut.py FFMPEG LABELS.tsv OUT.tsv
LABELS = TSV (id grp cat path) or refs:<T-084 meta root>:<T-084 video root> (needs <cat>/meta.tsv under meta root)."""
import csv, os, subprocess, sys, zlib
import numpy as np
import librosa

FF, LAB, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
W, H, FPS, SR, TOL, THR, DRAWS = 72, 128, 20, 22050, 0.10, 0.35, 200


def cuts_of(mp4):
    raw = subprocess.run([FF, "-v", "error", "-i", mp4, "-vf", f"fps={FPS},scale={W}:{H}", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    n = len(raw) // (W * H * 3)
    fr = np.frombuffer(raw[: n * W * H * 3], dtype=np.uint8).reshape(n, H, W, 3)
    mid = fr[:, int(H * 0.35): int(H * 0.78)]
    hs = [np.histogramdd(m.reshape(-1, 3), bins=(4, 4, 4), range=[(0, 256)] * 3)[0].ravel() / m[..., 0].size for m in mid]
    d = np.array([0.5 * np.abs(a - b).sum() for a, b in zip(hs, hs[1:])])
    t = [(i + 1) / FPS for i in np.where(d > THR)[0]]
    out = []
    for x in t:  # merge jumps within 0.3 s (one transition)
        if not out or x - out[-1] > 0.3:
            out.append(x)
    return out, n / FPS


def beats_of(mp4):
    raw = subprocess.run([FF, "-v", "error", "-i", mp4, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True).stdout
    y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    if len(y) < SR:
        return 0.0, np.array([])
    tempo, bt = librosa.beat.beat_track(y=y, sr=SR, units="time")
    return float(np.atleast_1d(tempo)[0]), np.asarray(bt)


def share(c, b):
    if len(b) == 0:
        return 0.0
    c = np.asarray(c)
    return float((np.abs(c[:, None] - b[None, :]).min(1) <= TOL).mean())


CATS = {"beauty": "뷰티", "biz": "기업·인물 사건", "fashion": "패션", "food": "음식", "kids": "육아",
        "life": "생활·청소", "pet": "반려동물", "tech": "테크"}
if LAB.startswith("refs:"):  # refs:<meta root>:<video root>  -> labels from T-084 meta.tsv
    _, mroot, vroot = LAB.split(":")
    rows = []
    for c, k in CATS.items():
        for r in csv.DictReader(open(f"{mroot}/{c}/meta.tsv", encoding="utf-8"), delimiter="\t"):
            g = (r.get("grp") or r.get("group") or "").strip()
            grp = "상위" if g.startswith("T") or g == "top" else "비교" if g.startswith("C") or g.startswith("comp") else None
            if grp:
                rows.append({"id": r["id"], "grp": grp, "cat": k, "path": f"{vroot}/{c}/vid/{r['id']}.mp4"})
    print("labels", len(rows), sum(r["grp"] == "상위" for r in rows), flush=True)
else:
    rows = list(csv.DictReader(open(LAB, encoding="utf-8"), delimiter="\t"))
tmp = OUT + ".part"
w = open(tmp, "w", encoding="utf-8")
w.write("id\tgrp\tcat\tdur\tn_cuts\tn_beats\ttempo\tobs_share\tchance_share\tbeat_cut_lift\n")
for r in rows:
    if not os.path.isfile(r["path"]):
        print("MISSING", r["id"], flush=True)
        continue
    try:
        cuts, dur = cuts_of(r["path"])
        tempo, bt = beats_of(r["path"])
    except Exception as e:
        print("ERR", r["id"], e, flush=True)
        continue
    rng = np.random.default_rng(zlib.crc32(r["id"].encode()))
    cuts = [c for c in cuts if c < dur - 0.2]
    if len(cuts) < 3 or len(bt) < 4:
        w.write(f"{r['id']}\t{r['grp']}\t{r['cat']}\t{dur:.1f}\t{len(cuts)}\t{len(bt)}\t{tempo:.1f}\t\t\t\n")
        continue
    obs = share(cuts, bt)
    ch = float(np.mean([share(rng.uniform(0, dur, len(cuts)), bt) for _ in range(DRAWS)]))
    w.write(f"{r['id']}\t{r['grp']}\t{r['cat']}\t{dur:.1f}\t{len(cuts)}\t{len(bt)}\t{tempo:.1f}\t{obs:.3f}\t{ch:.3f}\t{obs - ch:.3f}\n")
    w.flush()
    print("ok", r["id"], flush=True)
w.close()
os.replace(tmp, OUT)
print("DONE")
