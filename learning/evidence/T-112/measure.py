"""T-112 measurement: same function for reference shorts, same-channel comparison shorts and our published shorts.
All inputs are the YouTube-served files (yt-dlp, <=1280 height), so encoding is the same for every group.

usage: python measure.py <video_dir> <out_jsonl>       (one json line per <id>.mp4, idempotent: skips ids already in out)

Items (names = report section 2):
  carried over (same definition as src/gap_score.py): dur, lufs, lra, first_sec_rel, f0_mid, f0_dark
  new: dyn_area, motion_mean, motion_first1_rel, cuts_per10_dyn, sat_mean, sat_f0, colorful, contrast, edge, edge_f0,
       luma_var_t, warm, loop_sim, motion_center, spec_centroid, stereo_side_db, voice_band, end_rel, onset_per10,
       av_corr, cut_onset_hit (+ chance), pitch_st_std, speech_share, silence_max
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import librosa

ROOT = Path(__file__).resolve().parents[3]
FF = str(ROOT / "bin" / "ffmpeg.exe")
W, H, FPS, SR = 90, 160, 10, 22050


def frames(mp4: Path) -> np.ndarray:
    raw = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-vf", f"fps={FPS},scale={W}:{H}", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    n = len(raw) // (W * H * 3)
    return np.frombuffer(raw[: n * W * H * 3], dtype=np.uint8).reshape(n, H, W, 3).astype(np.float32)


def audio(mp4: Path, ch: int = 1) -> np.ndarray:
    raw = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-ac", str(ch), "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return a.reshape(-1, ch) if ch > 1 else a


def loudness(mp4: Path):
    err = subprocess.run([FF, "-hide_banner", "-i", str(mp4), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="ignore").stderr
    tail = err[err.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", tail)
    lra = re.search(r"LRA:\s+(-?[\d.]+) LU", tail)
    return (float(i[1]) if i else None), (float(lra[1]) if lra else None)


def db(x):
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9)) if len(x) else None


def measure(mp4: Path) -> dict:
    x = {"id": mp4.stem}
    F = frames(mp4)
    n = len(F)
    x["dur"] = round(n / FPS, 2)
    gray = F @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    # f0 (gap_score definition: 108x192 gray rows 60:150 -> here 90x160 rows 50:125 = same Y 600~1500)
    g0 = gray[0]
    mid = g0[50:125]
    x["f0_mid"], x["f0_dark"] = round(float(mid.mean()), 1), round(float((mid < 40).mean()), 3)
    # dynamic area: pixels whose value changes over time (template/static overlay excluded).
    # measured from 3 s on so an opening dim card (ch1) does not mark the whole frame as moving
    body = gray[3 * FPS:] if n > 6 * FPS else gray
    tstd = body.std(axis=0)
    dyn = tstd > 12
    x["dyn_area"] = round(float(dyn.mean()), 3)
    x["dyn_rows"] = round(float((tstd.mean(axis=1) > 12).mean()), 3)  # share of screen height that moves (video box height)
    diff = np.abs(np.diff(gray, axis=0))  # (n-1,H,W)
    mot = diff.mean(axis=(1, 2))
    x["motion_mean"] = round(float(mot.mean()), 2)
    x["motion_first1_rel"] = round(float(mot[:FPS].mean() / (mot.mean() + 1e-6)), 2)
    cy, cx = slice(int(H * .3), int(H * .7)), slice(int(W * .25), int(W * .75))
    x["motion_center"] = round(float(diff[:, cy, cx].sum() / (diff.sum() + 1e-6)), 3)
    # cuts inside dynamic region: histogram distance of the dynamic pixels between consecutive frames
    if dyn.sum() > 50:
        dpx = gray[:, dyn]
        hs = np.stack([np.histogram(f, bins=16, range=(0, 255))[0] / dpx.shape[1] for f in dpx])
        hd = 0.5 * np.abs(np.diff(hs, axis=0)).sum(axis=1)
        md = np.abs(np.diff(dpx, axis=0)).mean(axis=1)
        cut = (hd > 0.35) | (md > 45)
        idx = np.where(cut)[0]
        keep = []
        for i in idx:  # min 0.3s apart
            if not keep or i - keep[-1] >= 3:
                keep.append(i)
        cut_t = [(i + 1) / FPS for i in keep]
    else:
        cut_t = []
    x["cuts_per10_dyn"] = round(len(cut_t) / max(x["dur"], 1) * 10, 2)
    # colour
    mx, mn = F.max(axis=3), F.min(axis=3)
    sat = np.where(mx > 0, (mx - mn) / (mx + 1e-6), 0)
    x["sat_mean"] = round(float(sat.mean()), 3)
    x["sat_f0"] = round(float(sat[0].mean()), 3)
    R, G, B = F[..., 0], F[..., 1], F[..., 2]
    rg, yb = R - G, 0.5 * (R + G) - B
    cf = np.sqrt(rg.std(axis=(1, 2)) ** 2 + yb.std(axis=(1, 2)) ** 2) + 0.3 * np.sqrt(rg.mean(axis=(1, 2)) ** 2 + yb.mean(axis=(1, 2)) ** 2)
    x["colorful"] = round(float(np.median(cf)), 1)
    x["warm"] = round(float((R - B).mean()), 1)
    x["contrast"] = round(float(np.median(gray.std(axis=(1, 2)))), 1)
    gy, gx = np.abs(np.diff(gray, axis=1))[:, :, :-1], np.abs(np.diff(gray, axis=2))[:, :-1, :]
    ed = (gy + gx).mean(axis=(1, 2))
    x["edge"], x["edge_f0"] = round(float(np.median(ed)), 2), round(float(ed[0]), 2)
    x["luma_var_t"] = round(float(gray.mean(axis=(1, 2)).std()), 1)
    a0, a1 = gray[0].ravel(), gray[-1].ravel()
    x["loop_sim"] = round(float(np.corrcoef(a0, a1)[0, 1]), 3) if a0.std() > 1 and a1.std() > 1 else None
    # ---- audio
    x["lufs"], x["lra"] = loudness(mp4)
    y = audio(mp4)
    if len(y) < SR:
        return x
    if x["lufs"] is not None:
        x["first_sec_rel"] = round(db(y[:SR]) - x["lufs"], 1)
        x["end_rel"] = round(db(y[-SR // 2:]) - x["lufs"], 1)
    st = audio(mp4, 2)
    if st.ndim == 2 and st.shape[1] == 2:
        m, s = (st[:, 0] + st[:, 1]) / 2, (st[:, 0] - st[:, 1]) / 2
        x["stereo_side_db"] = round(db(s) - db(m), 1)
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=512)) ** 2
    fr = librosa.fft_frequencies(sr=SR, n_fft=2048)
    x["spec_centroid"] = round(float(np.median(librosa.feature.spectral_centroid(S=np.sqrt(S), sr=SR))), 0)
    x["voice_band"] = round(float(S[(fr >= 300) & (fr <= 3400)].sum() / (S.sum() + 1e-9)), 3)
    hop = SR // FPS
    rms = librosa.feature.rms(y=y, frame_length=hop * 2, hop_length=hop)[0]
    rdb = 20 * np.log10(rms + 1e-9)
    ref = np.percentile(rdb, 95)
    x["speech_share"] = round(float((rdb > ref - 20).mean()), 3)
    # longest quiet run (< ref-30 dB)
    q, best, cur = rdb < ref - 30, 0, 0
    for v in q:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    x["silence_max"] = round(best / FPS, 2)
    on = librosa.onset.onset_detect(y=y, sr=SR, units="time", backtrack=False)
    x["onset_per10"] = round(len(on) / max(x["dur"], 1) * 10, 2)
    k = min(len(rms) - 1, len(mot))
    if k > 20 and np.std(mot[:k]) > 0 and np.std(rms[1:k + 1]) > 0:
        x["av_corr"] = round(float(np.corrcoef(mot[:k], rms[1:k + 1])[0, 1]), 3)
    if cut_t and len(on):
        hit = np.mean([np.min(np.abs(on - t)) <= 0.1 for t in cut_t])
        x["cut_onset_hit"] = round(float(hit), 3)
        x["cut_onset_chance"] = round(min(1.0, len(on) * 0.2 / max(x["dur"], 1)), 3)
    # pitch variability of the loud (speech-like) frames, semitones
    try:
        f0 = librosa.yin(y, fmin=70, fmax=400, sr=SR, frame_length=2048, hop_length=512)
        e = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0][: len(f0)]
        ok = (20 * np.log10(e + 1e-9) > ref - 15) & (f0 > 75) & (f0 < 390)
        if ok.sum() > 30:
            stn = 12 * np.log2(f0[ok] / np.median(f0[ok]))
            x["pitch_st_std"] = round(float(np.std(stn[np.abs(stn) < 12])), 2)
    except Exception:
        pass
    return x


if __name__ == "__main__":
    d, out = Path(sys.argv[1]), Path(sys.argv[2])
    done = set()
    if out.exists():
        done = {json.loads(l)["id"] for l in out.read_text(encoding="utf-8").splitlines() if l.strip()}
    for mp4 in sorted(d.glob("*.mp4")):
        if mp4.stem in done or "." in mp4.stem:  # skip yt-dlp partial streams (<id>.f398.mp4)
            continue
        r = measure(mp4)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(mp4.stem, "ok", flush=True)
