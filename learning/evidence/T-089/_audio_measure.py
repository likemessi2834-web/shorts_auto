# T-084 소리 측정(L3 청각, L-ORC-021). 모델은 소리를 못 들으므로 숫자로 잰다. 멱등(이미 잰 영상은 건너뜀).
# 사용: .venv/bin/python upload/T-084/audio_measure.py life beauty food tech biz
# 결과: upload/T-084/<소재군>/audio/<id>.json
#  - lufs / lra: 전체 소리 크기(EBU R128 통합 LUFS)와 크기 폭
#  - rms_db_05s: 0.5초마다 소리 크기(dB) 곡선
#  - silences: 무음 구간(-40dB 이하 0.3초 이상) 목록
#  - speech_spans: 자막 시각(말하는 구간, 자동 자막 기준)과 덮는 비율
#  - gap_*: 말 없는 구간의 소리 크기·화성 비율(배경음악 추정 근거), speech_* 같은 값(말 구간 바닥 소리)
#  - tempo_bpm: 전체 박자 추정(배경음악이 있을 때만 의미)
#  - onsets_strong: 센 소리 시작 시각(효과음·컷 소리 후보, 상위 강도)
#  - first_sec: 0~1초 소리 크기·첫 센 소리 시각·첫 자막 시각
import json, re, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import librosa
import soundfile as sf

D = Path(__file__).resolve().parent
FF = str(D.parents[1] / ".venv/lib/python3.11/site-packages/imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v9.0")
SR = 22050


def vtt_spans(p):
    if not p.exists():
        return None
    spans = []
    for m in re.finditer(r"(\d+):(\d+):(\d+\.\d+) --> (\d+):(\d+):(\d+\.\d+)", p.read_text()):
        a = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        b = int(m[4]) * 3600 + int(m[5]) * 60 + float(m[6])
        if b - a > 0.05:
            spans.append([round(a, 2), round(b, 2)])
    # 자동 자막은 겹쳐 나오므로 합친다
    spans.sort()
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def vtt_cues(p):
    """자동 자막의 새로 나온 글자만 덩어리별로: (시작, 끝, 한국어 글자 수)."""
    if not p.exists():
        return []
    out, seen = [], set()
    for blk in p.read_text().split("\n\n"):
        m = re.search(r"(\d+):(\d+):(\d+\.\d+) --> (\d+):(\d+):(\d+\.\d+)", blk)
        if not m:
            continue
        a = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        b = int(m[4]) * 3600 + int(m[5]) * 60 + float(m[6])
        lines = [re.sub(r"<[^>]+>", "", l).strip() for l in blk.split("\n")[1:] if "-->" not in l]
        new = [l for l in lines if l and l not in seen]  # 자동 자막은 앞 줄을 되풀이하므로 새 줄만
        seen.update(new)
        if not new or b - a < 0.05:
            continue
        out.append((round(a, 2), round(b, 2), len(re.findall(r"[가-힣]", "".join(new)))))
    return out


def loudness(mp4):
    r = subprocess.run([FF, "-hide_banner", "-i", str(mp4), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    lra = re.findall(r"LRA:\s+([\d.]+) LU", r.stderr)
    return (float(i[-1]) if i else None), (float(lra[-1]) if lra else None)


def silences(mp4):
    r = subprocess.run([FF, "-hide_banner", "-i", str(mp4), "-af", "silencedetect=noise=-40dB:d=0.3", "-f", "null", "-"],
                       capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [[round(a, 2), round(b, 2)] for a, b in zip(st, en)]


def measure(mp4, vtt):
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a.wav"
        subprocess.run([FF, "-loglevel", "error", "-y", "-i", str(mp4), "-vn", "-ac", "1", "-ar", str(SR), str(wav)], check=True)
        y, sr = sf.read(wav)
    y = y.astype(np.float32)
    dur = len(y) / sr
    hop = 512
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    t = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop)
    db = librosa.amplitude_to_db(rms + 1e-9, ref=1.0)
    step = int(0.5 * sr / hop)
    curve = [round(float(np.mean(db[i:i + step])), 1) for i in range(0, len(db), step)]
    spans = vtt_spans(vtt)
    sp_mask = np.zeros(len(rms), bool)
    for a, b in (spans or []):
        sp_mask |= (t >= a) & (t < b)
    harm, perc = librosa.effects.hpss(y)
    hr = librosa.feature.rms(y=harm, hop_length=hop)[0]
    pr = librosa.feature.rms(y=perc, hop_length=hop)[0]
    harm_ratio = hr / (hr + pr + 1e-9)

    def part(mask):
        if mask.sum() < 5:
            return None
        return {"rms_db_mean": round(float(np.mean(db[mask])), 1),
                "rms_db_p10": round(float(np.percentile(db[mask], 10)), 1),
                "harm_ratio": round(float(np.mean(harm_ratio[mask])), 3),
                "sec": round(float(mask.sum() * hop / sr), 2)}

    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    on = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=hop, units="frames")
    strong = []
    if len(on):
        thr = np.percentile(onset_env[on], 85)
        strong = [round(float(librosa.frames_to_time(f, sr=sr, hop_length=hop)), 2) for f in on if onset_env[f] >= thr]
    tempo = float(np.atleast_1d(librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop)[0])[0])
    lufs, lra = loudness(mp4)
    first = t < 1.0
    # ---- 성우의 호흡(말 속도·쉼). 자막 줄 = 자동 자막 한 덩어리(시각은 근사).
    cues = vtt_cues(vtt)
    rate = [{"t": a, "dur": round(b - a, 2), "chars": n, "cps": round(n / (b - a), 1)} for a, b, n in cues if b - a > 0.3]
    # 말 구간 안의 짧은 쉼: 말 구간 소리 중앙값보다 8dB 이상 낮은 곳이 0.1초 이상 이어지는 곳
    pauses = []
    if sp_mask.sum() > 20:
        lowthr = float(np.median(db[sp_mask])) - 8
        low = (db < lowthr)
        i = 0
        while i < len(low):
            if low[i]:
                j = i
                while j < len(low) and low[j]:
                    j += 1
                d = (j - i) * hop / sr
                if d >= 0.1:
                    pauses.append([round(float(t[i]), 2), round(d, 2)])
                i = j
            else:
                i += 1
    cps = [r["cps"] for r in rate]
    breath = {
        "cps_mean": (round(float(np.mean(cps)), 1) if cps else None),
        "cps_first3s": (round(float(np.mean([r["cps"] for r in rate if r["t"] < 3])), 1) if [r for r in rate if r["t"] < 3] else None),
        "cps_last20pct": (round(float(np.mean([r["cps"] for r in rate if r["t"] >= dur * 0.8])), 1) if [r for r in rate if r["t"] >= dur * 0.8] else None),
        "cue_rate": rate,
        "pauses": pauses,
        "pause_count": len(pauses), "pause_per10s": round(len(pauses) / dur * 10, 2),
        "pause_long": [p for p in pauses if p[1] >= 0.35],
        "note": "cps = 자막 덩어리의 한국어 글자/초(자동 자막 시각이라 근사). pauses = 말 구간 안 소리가 말 구간 중앙값보다 8dB 이상 떨어진 0.1초 이상 구간(숨·끊어 읽기 후보, 배경음악이 크면 덜 잡힘).",
    }
    return {
        "dur": round(dur, 2), "lufs": lufs, "lra": lra, "rms_db_05s": curve,
        "silences": silences(mp4),
        "speech_spans": spans, "speech_cover": (round(float(sp_mask.mean()), 3) if spans is not None else None),
        "speech_part": part(sp_mask) if spans is not None else None,
        "gap_part": part(~sp_mask) if spans is not None else None,
        "tempo_bpm": round(tempo, 1), "onsets_strong": strong,
        "first_sec": {"rms_db": round(float(np.mean(db[first])), 1), "first_strong_onset": (strong[0] if strong else None),
                      "first_speech": (spans[0][0] if spans else None)},
        "breath": breath,
        "note": "자막 구간 = 자동 자막 시각(말 구간 근사). gap_part.harm_ratio가 높고 소리가 크면 배경음악 가능성, 낮고 작으면 조용함. 효과음·노래 이름·목소리 톤은 판정 못 함.",
    }


for cat in sys.argv[1:]:
    cd = D / cat
    out = cd / "audio"
    out.mkdir(exist_ok=True)
    for i, v in enumerate((cd / "ids.txt").read_text().split(), 1):
        f = out / f"{v}.json"
        mp4 = cd / "vid" / f"{v}.mp4"
        if not mp4.exists() or (f.exists() and "breath" in json.loads(f.read_text())):
            continue
        try:
            res = measure(mp4, cd / "subs" / f"{v}.ko.vtt")
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(res, ensure_ascii=False))
            tmp.replace(f)
            print(cat, i, v, "ok", res["lufs"], res["tempo_bpm"], flush=True)
        except Exception as e:
            print(cat, i, v, "FAIL", str(e)[:120], flush=True)
print("DONE")
