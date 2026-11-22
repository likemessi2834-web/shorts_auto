# T-089 끊김 측정 (taxonomy X-57 자막 끊김, X-58 소리 끊김). 멱등.
# 사용: .venv/bin/python upload/T-084/breaks_measure.py life beauty food tech biz
# 결과: <소재군>/breaks/<id>.json
#  - audio_breaks: 10ms 단위 소리 크기가 30ms 안에 12dB 이상 뚝 떨어지거나(drop) 솟는(jump) 자리. near_cut = 영상 컷 0.15초 안
#  - caption_changes: 맥 Vision OCR로 화면 글자를 4장/초로 읽어, 내내 같은 글자(제목 띠·워터마크)를 빼고 바뀌는 글자(자막)의
#    바뀐 시각·글자·줄 위치(y=위에서부터 비율)를 적는다. OCR 오인식이 섞일 수 있다(0.25초 단위).
import json, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import soundfile as sf

D = Path(__file__).resolve().parent
FF = str(D.parents[1] / ".venv/lib/python3.11/site-packages/imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v9.0")
W, H, FPS, BANDS = 90, 160, 10, 8


def cuts(p):
    try:
        return [float(x) for x in p.read_text().split()]
    except Exception:
        return []


def audio_breaks(mp4, cut_t):
    """소리 크기가 0.2초 이상 비슷하게 이어지다가 30ms 안에 15dB 이상 바뀌고, 바뀐 뒤 0.15초도 비슷하게 이어지는 자리.
    (음절 사이 오르내림은 앞뒤가 고르지 않아 빠진다.)"""
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a.wav"
        subprocess.run([FF, "-loglevel", "error", "-y", "-i", str(mp4), "-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True)
        y, sr = sf.read(wav)
    hop = 160  # 10ms
    n = len(y) // hop
    rms = np.sqrt(np.mean(y[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-10)
    db = 20 * np.log10(rms + 1e-9)
    out = []
    i = 20
    while i < n - 18:
        b, a = db[i - 20:i], db[i + 3:i + 18]
        dlt = float(np.median(a) - np.median(b))
        if abs(dlt) >= 15 and np.std(b) < 5 and np.std(a) < 5:
            t = round(i * hop / sr, 2)
            out.append({"t": t, "kind": "drop" if dlt < 0 else "jump", "delta_db": round(dlt, 1),
                        "to_silence": bool(dlt < 0 and np.median(a) < -45),
                        "near_cut": any(abs(t - c) <= 0.15 for c in cut_t)})
            i += 30
        else:
            i += 1
    return out


def ocr(path):
    import Vision
    from Foundation import NSURL
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLanguages_(["ko-KR", "en-US"])
    req.setRecognitionLevel_(0)
    h = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(str(path)), None)
    h.performRequests_error_([req], None)
    res = []
    for o in req.results() or []:
        c = o.topCandidates_(1)[0]
        if c.confidence() < 0.4:
            continue
        bb = o.boundingBox()
        res.append((round(1 - bb.origin.y - bb.size.height, 3), c.string().strip()))  # y = 위에서부터 비율
    return sorted(res)


def caption_changes(mp4, fps=4):
    """화면 글자를 4장/초로 읽고(맥 Vision OCR), 거의 내내 같은 글자(위 제목 띠·채널명·워터마크)는 빼고
    바뀌는 글자(자막)만 남겨 바뀐 시각·글자·줄 위치를 적는다."""
    with tempfile.TemporaryDirectory() as td:
        subprocess.run([FF, "-loglevel", "error", "-i", str(mp4), "-vf", f"fps={fps},scale=-2:960", f"{td}/f%04d.jpg"])
        frames = sorted(Path(td).glob("f*.jpg"))
        lines = [ocr(f) for f in frames]
    k = len(lines)
    from collections import Counter
    cnt = Counter(s for L in lines for _, s in set(L))
    static = {s for s, c in cnt.items() if c >= 0.6 * k}
    import difflib, re as _re
    def hang(s):
        return len(_re.findall(r"[가-힣]", s))
    events, cur = [], None
    for j, L in enumerate(lines):
        dyn = [(y, s) for y, s in L if s not in static and hang(s) >= 3]  # 화면 속 짧은 글자(상표 등)는 뺀다
        txt = " / ".join(s for _, s in dyn)
        if cur is not None and (difflib.SequenceMatcher(None, txt, cur["key"]).ratio() >= 0.6 or (not txt and not cur["key"])):
            continue  # OCR 한두 글자 오인식은 같은 자막으로 본다
        cur = {"t": round(j / fps, 2), "lines": [s for _, s in dyn], "y": [y for y, _ in dyn],
               "chars": sum(len(s.replace(" ", "")) for _, s in dyn), "key": txt}
        events.append(cur)
    for e in events:
        e.pop("key", None)
    iv = [round(b["t"] - a["t"], 2) for a, b in zip(events, events[1:])]
    shown = [e for e in events if e["lines"]]
    return {"fps": fps, "static_text": sorted(static), "events": events, "count": len(events),
            "intervals": iv, "interval_median": (float(np.median(iv)) if iv else None),
            "chars_median": (float(np.median([e["chars"] for e in shown])) if shown else None),
            "lines_median": (float(np.median([len(e["lines"]) for e in shown])) if shown else None),
            "empty_sec": round(sum(b["t"] - a["t"] for a, b in zip(events, events[1:]) if not a["lines"]), 2)}


for arg in sys.argv[1:]:
    cat, _, only = arg.partition(":")  # "life:ID1,ID2" 처럼 일부만 시험할 수 있음
    cd = D / cat
    out = cd / "breaks"
    out.mkdir(exist_ok=True)
    for v in (only.split(",") if only else (cd / "ids.txt").read_text().split()):
        f = out / f"{v}.json"
        mp4 = cd / "vid" / f"{v}.mp4"
        if f.exists() or not mp4.exists():
            continue
        try:
            ct = cuts(cd / "cuts" / f"{v}.txt")
            res = {"audio_breaks": audio_breaks(mp4, ct), "caption_changes": caption_changes(mp4), "video_cuts": ct}
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(res, ensure_ascii=False))
            tmp.replace(f)
            print(cat, v, "ok", len(res["audio_breaks"]), res["caption_changes"]["count"], res["caption_changes"]["interval_median"], flush=True)
        except Exception as e:
            print(cat, v, "FAIL", str(e)[:120], flush=True)
print("DONE")
