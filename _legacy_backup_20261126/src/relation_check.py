"""요소 사이 관계(taxonomy 9-11 RX-) 자동 측정 — 레퍼런스와 우리 영상을 같은 도구로 잰다(T-105).

사용
  python src/relation_check.py ref <mp4·vtt·info.json 폴더> [--grp 상위|비교] [--cat 소재군] [--subs vtt폴더]
      (환경변수 FFMPEG=ffmpeg 경로, RX_OUT=출력 tsv 경로로 바꿀 수 있음)
      → learning/evidence/RX/rx_refs.tsv 에 영상별 행을 덮어쓰기(같은 id는 갱신, 멱등)
  python src/relation_check.py ours <output 영상 폴더>   → 값만 출력(gap_score가 이 함수를 부른다)
  python src/relation_check.py compare   → 상위 vs 비교군 관계별 차이(같은 소재군 안 섞기). p<0.05면 '규칙 후보'로 표시

재는 관계(지금 자동으로 잴 수 있는 것만. 나머지 RX는 판독·도구가 필요해 taxonomy 9-11에 '안 함'으로 남음)
  rx04_gap_lift   RX-04 배경 소리 곡선↔말 밀도: 말 없는 구간 소리 − 말 구간 소리(dB). +면 쉼에서 음악이 올라옴
  rx13_tone_sd    RX-13 장면 밝기 변화: 1초마다 가운데 띠 밝기의 표준편차
  rx26_sat        RX-26 장면 색: 가운데 띠 평균 채도(0~255)
  rx26_warm       RX-26 장면 색: 가운데 띠 평균 (R−B). +면 따뜻한 색
  rx27_cut_jump   RX-27 컷 사이 색 차이: 장면 전환 앞뒤 색 히스토그램 거리 중앙값(0~1)
  rx33_motion     RX-33 화면 움직임: 0.5초 간격 프레임 차이 평균(0~255)
  rx33_motion_cps RX-33 움직임 ÷ 말 속도(글자/초)
  rx34_empty      RX-34 빈 공간: 화면을 12×21칸으로 나눠 디테일 없는 칸 비율(고정 틀 단색 띠 포함)
  rx36_band       RX-36 가운데 띠 안 흐린 띠·레터박스: 디테일 없는 줄 비율
  rx41_title_first RX-41 업로드 제목 ↔ 첫 문장 글자 겹침(0~1)
판정은 gap_score.py가 한다(상위 레퍼런스 p10~p90 밖이면 경고). 이 값들은 아직 성과와의 관계가 확인되지 않은 [가설] 항목이다.
"""
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
import os
OUT_TSV = Path(os.environ.get("RX_OUT") or ROOT / "learning" / "evidence" / "RX" / "rx_refs.tsv")
_BIN = ROOT / "bin" / "ffmpeg.exe"
FFMPEG = os.environ.get("FFMPEG") or (str(_BIN) if _BIN.is_file() and _BIN.stat().st_size > 1_000_000 else "ffmpeg")
W, H, FPS = 72, 128, 2
KEYS = ["rx04_gap_lift", "rx13_tone_sd", "rx26_sat", "rx26_warm", "rx27_cut_jump", "rx33_motion",
        "rx33_motion_cps", "rx34_empty", "rx36_band", "rx41_title_first"]


def _frames(mp4: Path) -> np.ndarray:
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(mp4), "-vf", f"fps={FPS},scale={W}:{H}", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    n = len(raw) // (W * H * 3)
    return np.frombuffer(raw[: n * W * H * 3], dtype=np.uint8).reshape(n, H, W, 3).astype(np.float32)


def _rms_curve(mp4: Path, hop: float = 0.1) -> np.ndarray:
    sr = 16000
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True).stdout
    y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    k = int(sr * hop)
    n = len(y) // k
    if n == 0:
        return np.zeros(0)
    seg = y[: n * k].reshape(n, k)
    return 20 * np.log10(np.sqrt((seg ** 2).mean(1)) + 1e-6)


def _hsv_sat(rgb: np.ndarray) -> np.ndarray:
    mx, mn = rgb.max(-1), rgb.min(-1)
    return np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6) * 255, 0)


def measure(mp4: Path, speech: List[Tuple[float, float]], text: str = "", title: str = "") -> Dict[str, Any]:
    x: Dict[str, Any] = {}
    fr = _frames(mp4)
    if len(fr) >= 2:
        mid = fr[:, int(H * 0.35): int(H * 0.78)]
        gray = fr.mean(-1)
        midg = mid.mean(-1)
        per_sec = midg.mean((1, 2))[:: FPS]
        x["rx13_tone_sd"] = round(float(per_sec.std()), 2)
        x["rx26_sat"] = round(float(_hsv_sat(mid).mean()), 1)
        x["rx26_warm"] = round(float((mid[..., 0] - mid[..., 2]).mean()), 1)
        diff = np.abs(np.diff(midg, axis=0)).mean((1, 2))
        x["rx33_motion"] = round(float(diff.mean()), 2)
        # 빈 공간: 6×6 픽셀 칸의 표준편차가 6 미만이면 디테일 없음
        cells = gray[:, : H // 6 * 6, : W // 6 * 6].reshape(len(gray), H // 6, 6, W // 6, 6).std((2, 4))
        x["rx34_empty"] = round(float((cells < 6).mean()), 3)
        x["rx36_band"] = round(float((midg.std(2) < 4).mean()), 3)
        # 컷: 가운데 띠 히스토그램이 크게 바뀐 지점들의 거리 중앙값
        hists = [np.histogramdd(m.reshape(-1, 3), bins=(4, 4, 4), range=[(0, 256)] * 3)[0].ravel() / m[..., 0].size for m in mid]
        d = np.array([0.5 * np.abs(a - b).sum() for a, b in zip(hists, hists[1:])])
        cuts = d[d > 0.35]
        x["rx27_cut_jump"] = round(float(np.median(cuts)), 3) if len(cuts) else None
    chars = len(re.findall(r"[가-힣]", text))
    t_speech = sum(b - a for a, b in speech)
    if chars and t_speech and x.get("rx33_motion") is not None:
        x["rx33_motion_cps"] = round(x["rx33_motion"] / (chars / t_speech), 2)
    rms = _rms_curve(mp4)
    if len(rms) and speech:
        t = np.arange(len(rms)) * 0.1
        insp = np.zeros(len(rms), bool)
        for a, b in speech:
            insp |= (t >= a) & (t < b)
        loud = rms > -60  # 완전 무음은 빼고
        if (~insp & loud).sum() >= 5 and (insp & loud).sum() >= 5:
            x["rx04_gap_lift"] = round(float(np.median(rms[~insp & loud]) - np.median(rms[insp & loud])), 1)
    if title and text:
        tt = set(re.sub(r"[^가-힣a-zA-Z0-9]", "", title))
        ff = set(re.sub(r"[^가-힣a-zA-Z0-9]", "", text)[: max(len(title), 12)])
        x["rx41_title_first"] = round(len(tt & ff) / max(1, len(tt)), 2)
    return x


# ---------- 입력 읽기 ----------
def _vtt_cues(p: Optional[Path]):
    if not p or not p.exists():
        return [], ""
    out, txt = [], []
    for b in p.read_text(errors="ignore").split("\n\n"):
        m = re.search(r"(\d+):(\d+):(\d+\.\d+) --> (\d+):(\d+):(\d+\.\d+)", b)
        if not m:
            continue
        a = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        e = int(m[4]) * 3600 + int(m[5]) * 60 + float(m[6])
        t = " ".join(re.sub(r"<[^>]+>", "", l).strip() for l in b.split("\n")[1:] if "-->" not in l).strip()
        if e - a > 0.05 and t and "[음악]" not in t:
            out.append((a, e))
            if not txt or not t.startswith(txt[-1]):
                txt.append(t)
    return out, " ".join(txt)


def measure_ref(mp4: Path, subs: Optional[Path] = None) -> Dict[str, Any]:
    vid = mp4.stem
    speech, text = _vtt_cues(next(iter((subs or mp4.parent).glob(f"{vid}*.vtt")), None))
    info = mp4.parent / f"{vid}.info.json"
    title = json.loads(info.read_text()).get("title", "") if info.exists() else ""
    return measure(mp4, speech, text, title)


def measure_ours(out_dir: Path) -> Dict[str, Any]:
    words = json.loads((out_dir / "02_words.json").read_text(encoding="utf-8"))
    caps = [c for c in words.get("aligned_captions", []) if not c.get("original_audio")]
    speech = [(c["start_sec"], c["end_sec"]) for c in caps]
    text = " ".join(c["display_text"] for c in caps)
    title = json.loads((out_dir / "01_script.json").read_text(encoding="utf-8")).get("upload_short_title", "")
    return measure(out_dir / "final.mp4", speech, text, title)


def update_tsv(rows: Dict[str, Dict[str, Any]]):
    OUT_TSV.parent.mkdir(parents=True, exist_ok=True)
    old: Dict[str, Dict[str, Any]] = {}
    if OUT_TSV.exists():
        with OUT_TSV.open(encoding="utf-8") as f:
            old = {r["id"]: r for r in csv.DictReader(f, delimiter="\t")}
    old.update(rows)
    cols = ["id", "grp", "cat", "measured"] + KEYS
    tmp = OUT_TSV.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write("\t".join(cols) + "\n")
        for k in sorted(old):
            f.write("\t".join("" if old[k].get(c) is None else str(old[k].get(c)) for c in cols) + "\n")
    tmp.replace(OUT_TSV)


def compare(seed: int = 7, n: int = 2000):
    """상위 vs 비교군을 같은 소재군 안에서만 섞어(무작위 섞기) 관계별 차이를 본다. p<0.05면 규칙 후보."""
    import random
    random.seed(seed)
    with OUT_TSV.open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t") if r.get("grp") in ("상위", "비교")]
    print(f"레퍼런스 {len(rows)}편 (상위 {sum(r['grp'] == '상위' for r in rows)} · 비교 {sum(r['grp'] == '비교' for r in rows)})")
    cands = []
    for k in KEYS:
        bycat: Dict[str, list] = {}
        for r in rows:
            if r.get(k) not in (None, ""):
                bycat.setdefault(r.get("cat") or "-", []).append((r["grp"], float(r[k])))
        T = [v for l in bycat.values() for g, v in l if g == "상위"]
        C = [v for l in bycat.values() for g, v in l if g == "비교"]
        if len(T) < 20 or len(C) < 10:
            print(f"{k:17s} 표본 부족 (상위 {len(T)} · 비교 {len(C)})")
            continue
        obs = float(np.median(T) - np.median(C))
        hit = 0
        for _ in range(n):
            t, c = [], []
            for l in bycat.values():
                labs = [g for g, _ in l]
                random.shuffle(labs)
                for g, (_, v) in zip(labs, l):
                    (t if g == "상위" else c).append(v)
            if abs(np.median(t) - np.median(c)) >= abs(obs):
                hit += 1
        p = hit / n
        flag = "  ← 규칙 후보(DEC 제안)" if p < 0.05 else ""
        print(f"{k:17s} 상위 {np.median(T):7.2f}(n{len(T)}) 비교 {np.median(C):7.2f}(n{len(C)}) p={p:.3f}{flag}")
        if p < 0.05:
            cands.append(k)
    return cands


def main(argv):
    if argv[0] == "compare":
        compare()
        return
    if argv[0] == "ours":
        print(json.dumps(measure_ours(Path(argv[1])), ensure_ascii=False, indent=1))
        return
    src = Path(argv[1])
    grp = argv[argv.index("--grp") + 1] if "--grp" in argv else "상위"
    cat = argv[argv.index("--cat") + 1] if "--cat" in argv else ""
    subs = Path(argv[argv.index("--subs") + 1]) if "--subs" in argv else None
    import datetime
    rows = {}
    for mp4 in sorted(src.glob("*.mp4")):
        if re.search(r"\.f\d+$", mp4.stem):
            continue
        try:
            r = measure_ref(mp4, subs)
        except Exception as e:  # 한 편이 깨져도 나머지는 잰다
            print("fail", mp4.stem, e)
            continue
        r.update(id=mp4.stem, grp=grp, cat=cat, measured=str(datetime.date.today()))
        rows[mp4.stem] = r
        print("ok", mp4.stem)
    update_tsv(rows)
    print(f"{len(rows)} rows → {OUT_TSV}")


if __name__ == "__main__":
    main(sys.argv[1:])
