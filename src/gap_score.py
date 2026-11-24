"""갭 점수표(RSI 4단계, DEC-070 · T-099 5절 명세 · T-100).

렌더한 영상 하나를 레퍼런스와 **같은 정의의 항목**으로 재고, 그 소재군 레퍼런스 상위·비교군 분포 안에 드는지 본다.
기준값은 하드코딩하지 않고 실행할 때마다 `learning/evidence/` 파일에서 읽는다. 판정은 경고일 뿐 강제가 아니다
(벗어난 항목은 고치거나, 일부러 벗어난 이유를 decision_log에 적는다).

맥락: 01_script.json `topic_group`의 소재군 → 그 소재군 상위가 20편 미만이면 전체 상위.
판정: 상위 p10~p90 밖 = 경고, p25~p75 밖 = 주의. 비교군 중앙이 상위 중앙보다 우리 값에 더 가까우면 "비교군 쪽" 표시
(상위·비교군 차이 자체가 우연 수준인 항목이 많다 — T-099: 본페로니 기준을 넘은 항목 0개 — 그래서 참고 표시만).

사용: python src/gap_score.py <output 영상 폴더>   → 표 출력 + <폴더>/gap_score.json
"""
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "learning" / "evidence"
# same binary as the renderer (bin/ffmpeg.exe on the Windows PC); falls back to PATH elsewhere (Mac/cloud)
_BIN = ROOT / "bin" / "ffmpeg.exe"
FFMPEG = str(_BIN) if _BIN.is_file() and _BIN.stat().st_size > 1_000_000 else "ffmpeg"
CAT_DIR = {"패션": "fashion", "육아": "kids", "반려동물": "pet", "뷰티": "beauty", "기업·인물 사건": "biz",
           "음식": "food", "생활·청소": "life", "테크": "tech"}
HANGUL = re.compile(r"[가-힣]")
# relation_check.py 키 중 우리·레퍼런스를 같은 방식으로 재는 것만(rx33_motion_cps는 말 속도 출처가 달라 표에서 뺌)
RX_KEYS = ["rx04_gap_lift", "rx13_tone_sd", "rx26_sat", "rx26_warm", "rx27_cut_jump", "rx33_motion", "rx34_empty", "rx36_band", "rx41_title_first"]


# ---------- 레퍼런스 ----------
def _ref_rows() -> List[Dict[str, Any]]:
    """One row per reference video (상위 / 비교) with every measured value we can compare."""
    rows: Dict[str, Dict[str, Any]] = {}
    for cat, d in CAT_DIR.items():
        meta = EV / "T-084" / d / "meta.tsv"
        if not meta.exists():
            continue
        with meta.open(encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                gr = r.get("grp") or r.get("group") or ""  # 생활·청소 meta.tsv uses group=top/comp, duration
                g = "상위" if gr[:1] in ("T", "t") else "비교" if gr[:1] in ("C", "c") else None
                if not g:
                    continue
                x = {"cat": cat, "grp": g, "dur": _f(r.get("dur") or r.get("duration"))}
                cuts, avg = _f(r.get("cuts")), _f(r.get("avg_cut"))
                if avg:
                    x["cuts_per10"] = round(10 / avg, 2)
                a = EV / "T-089" / d / "audio" / f"{r['id']}.json"
                if a.exists():
                    j = json.loads(a.read_text(encoding="utf-8"))
                    fs_db = (j.get("first_sec") or {}).get("rms_db")
                    x.update(lufs=j.get("lufs"), lra=j.get("lra"),
                             first_sec_rel=(round(fs_db - j["lufs"], 1) if fs_db is not None and j.get("lufs") is not None else None),
                             cps=(j.get("breath") or {}).get("cps_mean"), cps_first3=(j.get("breath") or {}).get("cps_first3s"))
                b = EV / "T-089" / d / "breaks" / f"{r['id']}.json"
                if b.exists():
                    cc = json.loads(b.read_text(encoding="utf-8")).get("caption_changes") or {}
                    if x.get("dur") and cc.get("count") is not None:
                        x["cap_per10"] = round(cc["count"] / x["dur"] * 10, 2)
                    x["cap_interval"] = cc.get("interval_median")
                rows[r["id"]] = x
    sfx = EV / "T-095" / "sfx_rows.tsv"
    if sfx.exists():
        with sfx.open(encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                if r["id"] in rows:
                    rows[r["id"]].update(bgm_on_speech=_f(r["bgm_on_speech"]), bgm_under_db=_f(r["bgm_under_db"]))
    rx = EV / "RX" / "rx_refs.tsv"  # 요소 사이 관계(taxonomy 9-11, src/relation_check.py) — 학습 때 계속 늘어난다
    if rx.exists():
        with rx.open(encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                vals = {k: _f(r.get(k)) for k in RX_KEYS}
                if r["id"] in rows:
                    rows[r["id"]].update(vals)
                elif r.get("grp") in ("상위", "비교"):
                    rows[r["id"]] = {"cat": r.get("cat") or "", "grp": r["grp"], **vals}
    f0 = EV / "T-099" / "f0_brightness.tsv"
    if f0.exists():
        with f0.open(encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                if r["id"] in rows:
                    rows[r["id"]].update(f0_mid=_f(r["f0_mid_brightness"]), f0_dark=_f(r["f0_dark_ratio"]))
    return list(rows.values())


def _f(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------- 우리 ----------
def _audio_mono(mp4: Path, sr: int = 22050) -> np.ndarray:
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _loudness(mp4: Path):
    err = subprocess.run([FFMPEG, "-hide_banner", "-i", str(mp4), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    tail = err[err.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", tail)
    lra = re.search(r"LRA:\s+(-?[\d.]+) LU", tail)
    return (float(i[1]) if i else None), (float(lra[1]) if lra else None)


def measure_ours(out_dir: Path) -> Dict[str, Any]:
    mp4 = out_dir / "final.mp4"
    words = json.loads((out_dir / "02_words.json").read_text(encoding="utf-8"))
    tl = json.loads((out_dir / "03_timeline.json").read_text(encoding="utf-8"))
    caps = words.get("aligned_captions", [])
    dur = max((c["end_sec"] for c in caps), default=0.0)
    x: Dict[str, Any] = {"dur": round(dur, 2)}
    x["lufs"], x["lra"] = _loudness(mp4)
    y = _audio_mono(mp4)
    if len(y) and x.get("lufs") is not None:
        x["first_sec_rel"] = round(float(20 * np.log10(np.sqrt(np.mean(y[:22050] ** 2)) + 1e-9)) - x["lufs"], 1)
    narr = [c for c in caps if not c.get("original_audio")]
    t_speech = sum(c["end_sec"] - c["start_sec"] for c in narr)
    if t_speech:
        x["cps"] = round(sum(len(HANGUL.findall(c["display_text"])) for c in narr) / t_speech, 2)
    f3 = [c for c in narr if c["start_sec"] < 3.0]
    t3 = sum(min(c["end_sec"], 3.0) - c["start_sec"] for c in f3)
    if t3:
        x["cps_first3"] = round(sum(len(HANGUL.findall(c["display_text"])) * (min(c["end_sec"], 3.0) - c["start_sec"]) /
                                    max(c["end_sec"] - c["start_sec"], 1e-6) for c in f3) / t3, 2)
    if dur:
        x["cap_per10"] = round(len(caps) / dur * 10, 2)
        x["cap_interval"] = round(float(np.median([c["end_sec"] - c["start_sec"] for c in caps])), 2)
        sc = tl.get("timeline_scenes", [])
        clips = [(sc[i % len(sc)].get("selected_clip_path") if sc else None) for i in range(len(caps))]
        x["cuts_per10"] = round((1 + sum(1 for a, b in zip(clips, clips[1:]) if a != b)) / dur * 10, 2)
        x["orig_audio_share"] = round(sum(c["end_sec"] - c["start_sec"] for c in caps if c.get("original_audio")) / dur, 3)
    ms = words.get("mix_stats") or {}
    x["bgm_on_speech"], x["bgm_under_db"] = ms.get("bgm_on_speech"), ms.get("bgm_under_db")
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(mp4), "-frames:v", "1", "-vf", "scale=108:192,format=gray",
                          "-f", "rawvideo", "-"], capture_output=True).stdout
    if len(raw) == 108 * 192:
        a = np.frombuffer(raw, dtype=np.uint8).reshape(192, 108)[60:150].astype(float)
        x["f0_mid"], x["f0_dark"] = round(float(a.mean()), 1), round(float((a < 40).mean()), 3)
    try:  # 요소 사이 관계(RX) — 측정 실패해도 나머지 표는 낸다
        import relation_check
        x.update({k: v for k, v in relation_check.measure_ours(out_dir).items() if k in RX_KEYS})
    except Exception as e:
        x["rx_error"] = str(e)[:120]
    return x


# ---------- 판정 ----------
ITEMS = [  # key, 이름, 근거 finding/자료
    ("lufs", "소리 크기 LUFS", "FD-0021"), ("lra", "소리 크기 폭 LRA", "T-089"),
    ("bgm_on_speech", "말 밑 배경음 깔림(비율)", "FD-0021 · 우리 값=섞기 전 성분"),
    ("bgm_under_db", "말 밑 배경음 세기(dB, 말 대비)", "FD-0021 · 우리 값=섞기 전 성분"),
    ("first_sec_rel", "0~1초 소리 − 전체 LUFS(dB)", "T-089 first_sec · FD-0030"),
    ("cps", "말 속도(한글 글자/초)", "T-089 breath · 우리=자막 시각"),
    ("cps_first3", "앞 3초 말 속도", "T-089 breath"),
    ("cap_per10", "자막 바뀜 /10초", "T-089 breaks(OCR) · 우리=자막 청크"),
    ("cap_interval", "자막 바뀜 간격 중앙(초)", "T-089 breaks"),
    ("cuts_per10", "장면 바뀜 /10초", "meta avg_cut(탐지 도구 한계 FD-0025) · 우리=슬롯 클립 바뀜"),
    ("f0_mid", "0초 화면 가운데 밝기", "FD-0022"), ("f0_dark", "0초 어두운 픽셀 비율", "FD-0022"),
    ("dur", "길이(초)", "meta dur"),
    # 요소 사이 관계(T-105, taxonomy 9-11). 상위 vs 비교군 차이 없음(2026-11-24, 315편) → 성과 근거 없는 맥락 안내
    ("rx04_gap_lift", "RX-04 쉼 구간 소리 − 말 구간(dB)", "RX · relation_check"),
    ("rx13_tone_sd", "RX-13 1초별 밝기 변화(표준편차)", "RX"),
    ("rx26_sat", "RX-26 가운데 화면 채도", "RX"),
    ("rx26_warm", "RX-26 가운데 화면 따뜻함(R−B)", "RX"),
    ("rx27_cut_jump", "RX-27 컷 앞뒤 색 차이", "RX"),
    ("rx33_motion", "RX-33 화면 움직임", "RX"),
    ("rx34_empty", "RX-34 빈 공간 비율", "RX"),
    ("rx36_band", "RX-36 흐린 띠·레터박스 비율", "RX"),
    ("rx41_title_first", "RX-41 제목↔첫 문장 겹침", "RX"),
]


def _pct(v: List[float], q: float) -> float:
    return float(np.percentile(v, q))


def score(out_dir: Path) -> Dict[str, Any]:
    script = json.loads((out_dir / "01_script.json").read_text(encoding="utf-8"))
    cat = script.get("topic_group") or ""
    refs = _ref_rows()
    top_cat = [r for r in refs if r["grp"] == "상위" and r["cat"] == cat]
    ctx = f"소재군 {cat}" if len(top_cat) >= 20 else "전체 상위(소재군 미기록 또는 20편 미만)"
    pool = [r for r in refs if (r["cat"] == cat or len(top_cat) < 20)]
    ours = measure_ours(out_dir)
    res = []
    for key, name, src in ITEMS:
        v = ours.get(key)
        top = [r[key] for r in pool if r["grp"] == "상위" and r.get(key) is not None]
        comp = [r[key] for r in pool if r["grp"] == "비교" and r.get(key) is not None]
        row = {"key": key, "항목": name, "근거": src, "우리": v, "n_상위": len(top), "n_비교": len(comp)}
        if v is None or len(top) < 10:
            row["판정"] = "측정 없음" if v is None else "레퍼런스 부족"
        else:
            p10, p25, p50, p75, p90 = (_pct(top, q) for q in (10, 25, 50, 75, 90))
            row.update(상위=[round(p10, 2), round(p25, 2), round(p50, 2), round(p75, 2), round(p90, 2)])
            row["판정"] = "경고" if v < p10 or v > p90 else "주의" if v < p25 or v > p75 else "안"
            if comp:
                c50 = float(np.median(comp))
                row["비교_중앙"] = round(c50, 2)
                if abs(v - c50) < abs(v - p50) and abs(c50 - p50) > 1e-9:
                    row["비교군쪽"] = True
        res.append(row)
    out = {"folder": out_dir.name, "맥락": ctx, "ours": ours, "items": res,
           "note": "경고·주의는 맥락 안내(강제 아님). 상위·비교군 차이 자체는 대부분 우연 수준(T-099)."}
    tmp = out_dir / "gap_score.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_dir / "gap_score.json")
    return out


def table(s: Dict[str, Any]) -> str:
    lines = [f"갭 점수표 — {s['folder']} · 기준: {s['맥락']}",
             "| 항목 | 우리 | 상위 p10·p25·중앙·p75·p90 | 비교군 중앙 | 판정 |", "|---|---|---|---|---|"]
    for r in s["items"]:
        q = " · ".join(str(x) for x in r.get("상위", [])) or "—"
        mark = r["판정"] + (" (비교군 쪽)" if r.get("비교군쪽") else "")
        lines.append(f"| {r['항목']} | {r['우리']} | {q} | {r.get('비교_중앙', '—')} | {mark} |")
    lines.append(f"원음 구간 비율(우리): {s['ours'].get('orig_audio_share')}  — 레퍼런스는 범주 값(structure_tags 화자 '원음'), 표 밖")
    return "\n".join(lines)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        print(table(score(Path(a))))
