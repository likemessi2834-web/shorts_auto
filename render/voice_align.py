"""음성 정렬 순수 함수 (FR-06·FR-09, T-13 #56): WhisperX 강제 정렬, alignment.json 만들기, 타임라인 재시각, 싱크 검사.

파일·job 상태는 건드리지 않는다(저장은 voice_track.py가 studio/ API로 한다).
- 강제 정렬: 알고 있는 대본 줄을 manifest 시각 창에 넣고 whisperx.align만 쓴다(받아쓰기 없음). 지연 import.
- 대체: WhisperX를 못 쓰면 합성 manifest 시각(source "manifest"), 단어는 글자 수 비례 추정(words_estimated).
- 싱크 오차 = 자막(caption) 시작 − 정렬된 그 줄(첫 단어) 시작의 절대값 최댓값. 합격선 0.15초(docs/03 T-13).
"""

import copy

from analyze import transcribe
from analyze.common import resolve_device, round_s

SYNC_TOLERANCE_S = 0.15
LANGUAGE = "ko"


def whisperx_words(wav, entries, language=LANGUAGE, device=None):
    """줄마다 [{"text","start","end"}] (정렬 실패한 줄은 []). entries는 manifest 줄(text,start,end)."""
    import whisperx  # 지연 import (torch 포함, 무거움)

    device = resolve_device(device)
    audio = whisperx.load_audio(str(wav))
    segs = [{"text": e["text"], "start": e["start"], "end": e["end"]} for e in entries]
    model, meta = whisperx.load_align_model(language_code=language, device=device)
    result = whisperx.align(segs, model, meta, audio, device, return_char_alignments=False)
    out = result.get("segments", [])
    if len(out) != len(entries):
        raise RuntimeError(f"정렬 결과 줄 수 불일치: {len(out)} != {len(entries)}")
    # 시각이 빠진 단어는 transcribe.normalize가 이웃 단어로 보간한다(분석 파이프라인과 같은 규칙).
    return [transcribe.normalize({"segments": [s]}, language)["words"] for s in out]


def estimate_words(text, start, end):
    """글자 수 비례로 단어 시각을 추정(WhisperX 없을 때 대체)."""
    words = text.split() or [text]
    total = sum(len(w) for w in words) or 1
    t, out = start, []
    for w in words:
        nxt = t + (end - start) * len(w) / total
        out.append({"text": w, "start": round_s(t), "end": round_s(nxt)})
        t = nxt
    return out


def build_alignment(job_id, entries, words_per_line, audio_name, duration, source, notes=None,
                    language=LANGUAGE):
    """alignment.json 내용. words_per_line=None이면 manifest 시각만(source "manifest")."""
    lines = []
    for i, e in enumerate(entries):
        words = (words_per_line or [[]] * len(entries))[i]
        aligned = bool(words)
        if aligned:
            start, end = words[0]["start"], max(w["end"] for w in words)
            words = [{k: w[k] for k in ("text", "start", "end")} for w in words]
        else:
            start, end = e["start"], e["end"]
            words = estimate_words(e["text"], start, end)
        row = {"id": e["id"], "voice": e["voice"], "text": e["text"], "start": round_s(start),
               "end": round_s(end), "source": "whisperx" if aligned else "manifest", "words": words}
        if not aligned:
            row["words_estimated"] = True
        lines.append(row)
    notes = list(notes or [])
    if words_per_line is not None:  # 강제 정렬인데 단어를 못 찾은 줄: 대본과 음성이 크게 다르다는 신호
        failed = [r["id"] for r in lines if r["source"] == "manifest"]
        if failed:
            notes.append(f"정렬 실패 {len(failed)}줄 → manifest 시각 사용(대본과 음성 불일치 확인): {', '.join(failed)}")
    return {"job_id": job_id, "source": source, "language": language, "audio": audio_name,
            "duration_sec": round_s(duration), "tolerance_sec": SYNC_TOLERANCE_S, "notes": notes,
            "lines": lines}


def retime(timeline, alignment):
    """정렬 시각으로 lines·captions·scenes·줄에 붙은 edits와 duration_sec을 다시 맞춘 사본.
    ln_xx / caption.line 아이디로 짝짓는다. 정렬에 없는 줄은 그대로 둔다."""
    tl = copy.deepcopy(timeline)
    by_id = {r["id"]: r for r in alignment["lines"]}
    old_duration = tl["duration_sec"]
    new_duration = round_s(max([alignment["duration_sec"]] + [r["end"] for r in alignment["lines"]]))
    for ln in tl["lines"]:
        r = by_id.get(ln["id"])
        if r:
            ln["start"], ln["end"] = r["start"], r["end"]
    for cap in tl.get("captions", []):
        r = by_id.get(cap.get("line"))
        if r:
            cap["start"], cap["end"] = r["start"], r["end"]
    # scene: 그 scene의 첫 줄 시작에서 시작, 다음 scene 시작(마지막은 전체 길이)에서 끝난다.
    firsts = {}
    for ln in tl["lines"]:
        if ln.get("scene") and ln["id"] in by_id:
            firsts.setdefault(ln["scene"], ln["start"])
    starts, prev = [], 0.0
    for i, sc in enumerate(tl["scenes"]):
        prev = 0.0 if i == 0 else max(prev, firsts.get(sc["id"], sc["start"]))
        starts.append(prev)
    for i, sc in enumerate(tl["scenes"]):
        sc["start"] = round_s(starts[i])
        sc["end"] = round_s(starts[i + 1] if i + 1 < len(starts) else new_duration)
    for e in tl["edits"]:
        r = by_id.get(e.get("target"))
        if r and e["op"] == "speed_adjust":
            e["start"], e["end"] = r["start"], r["end"]
        elif r and e["op"] == "pause_insert":
            e["start"] = r["end"]
        elif e.get("end") == old_duration:  # 전체 구간에 걸린 편집(상단 캡션 등)
            e["end"] = new_duration
    tl["duration_sec"] = new_duration
    return tl


def sync_error(timeline, alignment, tolerance=SYNC_TOLERANCE_S):
    """자막 시작 vs 정렬된 줄 시작의 최대 오차. {max_error_sec, ok, tolerance_sec, checked, worst, skipped}."""
    by_id = {r["id"]: r for r in alignment["lines"]}
    errs, skipped = [], []
    for cap in timeline.get("captions", []):
        r = by_id.get(cap.get("line"))
        if r is None:
            skipped.append(cap["id"])
            continue
        errs.append((abs(cap["start"] - r["start"]), cap["id"], r["id"]))
    worst = max(errs) if errs else None
    max_err = round(worst[0], 3) if worst else None
    return {"max_error_sec": max_err, "tolerance_sec": tolerance, "checked": len(errs),
            "ok": bool(errs) and max_err <= tolerance + 1e-9,
            "worst": {"caption": worst[1], "line": worst[2], "error_sec": max_err} if worst else None,
            "skipped": skipped}
