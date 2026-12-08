"""보이스 등록·관리 (FR-06, T-12 #47): MP4 → 클린 음성 → 참조 구간 5~15초 → media/voices/<id>/.

  python -m render.voices register 영상.mp4 --id narrator1 [--name 표시이름] [--role main|narration]
                                   [--ref-text "참조 구간 대본"] [--engine cosyvoice2] [--max-sec 10]
  python -m render.voices list | show ID | delete ID

등록 순서: FFmpeg 오디오 → Demucs vocals(없으면 원본 오디오, profile에 기록) → 구간 선택(render/segment.py)
→ ref.wav(모노, 기본 엔진 샘플레이트) + ref_hq.wav(44.1k 모노 원본) → WhisperX 대본(없으면 --ref-text 필수)
→ profile.json. 같은 id로 다시 등록하면 폴더째 원자적으로 바꿔 끼운다.
사용자가 등록을 지시한 MP4는 권한 확인을 마친 것으로 본다(FR-06) → 경고 없이 바로 등록.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from analyze import separate, transcribe
from analyze.common import settings as analysis_settings

from . import segment
from .common import (ToolError, atomic_write_json, check_voice_id, engine_settings, list_profiles,
                     load_profile, setting, to_wav, voices_dir)
from .engines import ENGINES, engine_name

ROLES = ("main", "narration")


def _separate(source, scratch, hq_sr, log):
    """(클린 음성 경로, separation 기록). Demucs가 없으면 원본 오디오를 그대로 쓴다."""
    ok, reason = separate.available()
    if ok:
        log("Demucs로 목소리 분리 중...")
        stems = separate.run(source, scratch)
        model = analysis_settings("demucs").get("model")
        return stems["vocals"], {"method": "demucs", "model": model}
    log(f"Demucs 없음 → 원본 오디오 사용 ({reason})")
    return str(to_wav(source, Path(scratch) / "raw.wav", hq_sr)), {"method": "none", "note": reason}


def _transcribe(clean, seg, scratch, language):
    ref16 = to_wav(clean, Path(scratch) / "ref16k.wav", 16000, seg["start"], seg["duration"])
    result = transcribe.run(str(ref16), scratch, audio=str(ref16), language=language, diarize=False)
    text = " ".join(w["text"] for w in result["transcript"]["words"]).strip()
    if not text:
        raise ToolError("참조 구간에서 대본을 얻지 못함 → --ref-text로 직접 입력")
    return text


def _swap_in(stage, target):
    """stage 폴더를 target 자리에 넣는다. 기존 보이스는 옆으로 치웠다가 성공하면 지운다."""
    old = None
    if target.exists():
        old = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".old-{target.name}-"))
        os.rmdir(old)
        os.rename(target, old)
    try:
        os.rename(stage, target)
    except BaseException:
        if old is not None:
            os.rename(old, target)
        raise
    if old is not None:
        shutil.rmtree(old, ignore_errors=True)


def register(source, voice_id, name=None, role="main", ref_text=None, engine=None,
             min_sec=None, max_sec=None, log=print):
    """보이스를 등록하고 profile dict를 돌려준다."""
    check_voice_id(voice_id)
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(f"파일 없음: {source}")
    if role not in ROLES:
        raise ValueError(f"role은 {'|'.join(ROLES)}: {role}")
    ref_text = (ref_text or "").strip() or None
    if ref_text is None:
        ok, reason = transcribe.available()
        if not ok:
            raise ToolError(f"WhisperX 없음({reason}) → 참조 구간 대본을 --ref-text로 입력해야 함")
    engine = engine_name(engine)
    ref_sr = int(engine_settings(engine).get("ref_sample_rate", 16000))
    rule = segment.rules(min_sec=min_sec, max_sec=max_sec)
    if max_sec is not None:
        rule["target_sec"] = min(float(rule["target_sec"]), float(max_sec))
    if min_sec is not None:
        rule["target_sec"] = max(float(rule["target_sec"]), float(min_sec))
    hq_sr = int(rule.get("hq_sample_rate", 44100))
    language = setting(None, "language") or "ko"

    root = voices_dir()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix=f".work-{voice_id}-"))
    stage, scratch = work / "stage", work / "scratch"
    stage.mkdir()
    scratch.mkdir()
    try:
        clean, separation = _separate(source, scratch, hq_sr, log)
        m = segment.measure(clean, rule)
        seg = segment.pick_segment(m["duration"], m["silences"], m["envelope"], m["win"], rule)
        if seg is None:
            raise ToolError(f"{rule['min_sec']:g}~{rule['max_sec']:g}초 연속 발화 구간을 찾지 못함 "
                            f"(음량 {rule['min_level_db']}dB 이상, 무음 비율 {rule['max_silence_ratio']} 이하)")
        log(f"참조 구간: {seg['start']:.2f}~{seg['end']:.2f}초 ({seg['duration']:.2f}초)")
        to_wav(clean, stage / "ref_hq.wav", hq_sr, seg["start"], seg["duration"])
        to_wav(clean, stage / "ref.wav", ref_sr, seg["start"], seg["duration"])
        text_source = "manual"
        if ref_text is None:
            log("WhisperX로 참조 구간 대본 추출 중...")
            ref_text, text_source = _transcribe(clean, seg, scratch, language), "whisperx"
        profile = {
            "id": voice_id,
            "name": name or voice_id,
            "role": role,
            "language": language,
            "source": source.name,
            "source_duration_sec": round(m["duration"], 3),
            "separation": separation,
            "segment": {k: seg[k] for k in ("start", "end", "duration")},
            "quality": {k: seg[k] for k in ("silence_ratio", "mean_db", "std_db", "snr_db", "score", "cut")},
            "ref_wav": "ref.wav",
            "ref_sample_rate": ref_sr,
            "ref_hq_wav": "ref_hq.wav",
            "ref_text": ref_text,
            "ref_text_source": text_source,
            "engine_hints": {"default": engine,
                             "ref_sample_rates": {n: int(engine_settings(n).get("ref_sample_rate", ref_sr))
                                                  for n in ENGINES}},
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        atomic_write_json(stage / "profile.json", profile)
        _swap_in(stage, root / voice_id)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return load_profile(voice_id)


def delete(voice_id):
    target = voices_dir() / check_voice_id(voice_id)
    if not (target / "profile.json").is_file():
        raise FileNotFoundError(f"등록되지 않은 보이스: {voice_id}")
    trash = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".del-{voice_id}-"))
    os.rmdir(trash)
    os.rename(target, trash)  # 먼저 치워서 목록에서 바로 사라지게
    shutil.rmtree(trash, ignore_errors=True)


def _print_list(out=None):
    out = out or sys.stdout
    profiles = list_profiles()
    if not profiles:
        print("등록된 보이스 없음 (python -m render.voices register 영상.mp4 --id ID)", file=out)
        return
    for p in profiles:
        seg = p.get("segment", {})
        text = p.get("ref_text", "")
        print(f"{p['id']:<20} {p.get('role', ''):<10} {seg.get('duration', 0):>5.1f}s  "
              f"{p.get('name', '')}  | {text[:30]}{'…' if len(text) > 30 else ''}", file=out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.voices", description="보이스 등록·관리 (FR-06)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register", help="MP4(또는 오디오)에서 보이스 등록")
    r.add_argument("source")
    r.add_argument("--id", required=True, dest="voice_id")
    r.add_argument("--name")
    r.add_argument("--role", choices=ROLES, default="main")
    r.add_argument("--ref-text", help="참조 구간 대본 (WhisperX 없으면 필수)")
    r.add_argument("--engine", choices=list(ENGINES), help="ref.wav 샘플레이트 기준 엔진 (기본: config)")
    r.add_argument("--min-sec", type=float)
    r.add_argument("--max-sec", type=float, help="참조 구간 최대 길이 (GPT-SoVITS는 10초 이하)")
    sub.add_parser("list", help="등록된 보이스 목록")
    s = sub.add_parser("show", help="profile.json 보기")
    s.add_argument("voice_id")
    d = sub.add_parser("delete", help="보이스 삭제")
    d.add_argument("voice_id")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "register":
            p = register(args.source, args.voice_id, args.name, args.role, args.ref_text, args.engine,
                         args.min_sec, args.max_sec)
            print(f"등록 완료: {p['id']} → {p['dir']}")
        elif args.cmd == "list":
            _print_list()
        elif args.cmd == "show":
            print(json.dumps(load_profile(args.voice_id), ensure_ascii=False, indent=2))
        elif args.cmd == "delete":
            delete(args.voice_id)
            print(f"삭제: {args.voice_id}")
    except (ToolError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
