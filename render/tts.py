"""로컬 보이스 클로닝 TTS 실행 (FR-06, T-12 #47).

  python -m render.tts doctor
  python -m render.tts say --voice ID --text "문장" --out out.wav [--engine gpt_sovits] [--speed 1.05] [--pause 0.2]
  python -m render.tts say --dual lines.json --out dual.wav [--voice-a ID] [--voice-b ID]

배속은 config speed 범위(0.95~1.18x, docs/04 §1.D)로 자른다. --pause는 쉼표마다 그 초만큼 휴지를 넣는다.
--dual 입력: [{"voice": "A", "text": "..."}, {"voice": "B", "text": "...", "speed": 0.98}] 또는
  {"voices": {"A": "id1", "B": "id2"}, "lines": [...]}. A=메인, B=해설(config dual.roles).
  줄마다 선택 키: "speed", "pause_after"(초, 그 줄 뒤 휴지 — 줄 간격 gap_sec에 더해진다), "id"(manifest에 그대로 남는다).
  보이스 지정 순서: --voice-a/--voice-b > JSON voices > 그 역할(role)로 등록된 첫 보이스.
  출력: dual.wav(전체, 줄 사이 dual.gap_sec), dual_lines/line_01_A.wav ..., dual.json(줄별 시각).
"""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

from analyze import ffmpeg_tool, separate, transcribe
from analyze.common import atomic_write_json

from .common import (ToolError, clamp_speed, concat_wavs, list_profiles, load_profile, settings,
                     wav_info)
from .engines import ENGINES, check_all, engine_name, get_engine
from .text_ko import normalize_ko


def split_pauses(text, pause_sec):
    """pause_sec > 0이면 쉼표 뒤에서 나눈다(쉼표는 앞 조각에 남겨 억양을 살린다)."""
    if not pause_sec or pause_sec <= 0:
        return [text.strip()]
    chars = re.escape(settings("pause").get("split_chars", ",，"))
    parts = [p.strip() for p in re.split(f"(?<=[{chars}])", text)]
    return [p for p in parts if p] or [text.strip()]


def synthesize_line(engine, text, profile, out_wav, speed=None, pause=None, log=print, normalize=True):
    """한 줄 합성 → out_wav (config output.sample_rate 모노, 원자적). 실제 적용 배속을 돌려준다.
    normalize=True면 엔진 입력만 한국어 읽기(숫자·단위·기호)로 바꾼다. 자막·manifest 문장은 원문 그대로."""
    if not str(text or "").strip():
        raise ValueError("빈 문장")
    speed, clamped = clamp_speed(speed)
    if clamped:
        log(f"배속을 범위 안으로 조정: {speed}x")
    pause = float(settings("pause").get("default_sec", 0.0) if pause is None else pause)
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_wav.parent, prefix=".tts-") as tmp:
        items = []
        for i, chunk in enumerate(split_pauses(text, pause)):
            if items and pause > 0:
                items.append(round(pause, 3))
            spoken = normalize_ko(chunk) if normalize else chunk
            items.append(str(engine.synthesize(spoken, profile, Path(tmp) / f"chunk_{i:02d}.wav", speed=speed)))
        concat_wavs(items, out_wav, int(settings("output").get("sample_rate", 48000)))
    return speed


def load_lines(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    voices, lines = ({}, data) if isinstance(data, list) else (data.get("voices", {}), data.get("lines", []))
    if not lines:
        raise ValueError(f"줄이 없음: {path}")
    for i, line in enumerate(lines, 1):
        if str(line.get("voice", "")).upper() not in ("A", "B") or not str(line.get("text", "")).strip():
            raise ValueError(f"{i}번째 줄: voice는 A 또는 B, text 필수")
        line["voice"] = line["voice"].upper()
    return voices, lines


def resolve_voices(tags, given, from_json):
    """{"A": profile, "B": profile} — 필요한 태그만 찾는다."""
    roles = settings("dual").get("roles", {"A": "main", "B": "narration"})
    profiles = None
    out = {}
    for tag in sorted(tags):
        vid = given.get(tag) or from_json.get(tag)
        if not vid:
            profiles = list_profiles() if profiles is None else profiles
            match = next((p for p in profiles if p.get("role") == roles.get(tag)), None)
            if match is None:
                raise ValueError(f"Voice {tag}({roles.get(tag)}) 보이스 없음 → --voice-{tag.lower()} 지정 "
                                 f"또는 --role {roles.get(tag)}로 등록")
            vid = match["id"]
        out[tag] = load_profile(vid)
    return out


def ready_engine(name=None):
    eng = get_engine(name)
    ok, why = eng.available()
    if not ok:
        raise ToolError(f"{eng.name} 사용 불가: {why} (python -m render.tts doctor)")
    return eng


def say_dual(lines_path, out_wav, engine=None, voice_a=None, voice_b=None, speed=None, pause=None,
             log=print):
    """줄마다 WAV + 전체 이어 붙인 WAV + 시각 manifest(JSON). manifest dict를 돌려준다."""
    from_json, lines = load_lines(lines_path)
    voices = resolve_voices({ln["voice"] for ln in lines}, {"A": voice_a, "B": voice_b}, from_json)
    eng = ready_engine(engine)
    out_wav = Path(out_wav)
    lines_dir = out_wav.parent / f"{out_wav.stem}_lines"
    gap = float(settings("dual").get("gap_sec", 0.25))
    sr = int(settings("output").get("sample_rate", 48000))
    items, entries, t, owed = [], [], 0.0, 0.0
    for i, line in enumerate(lines, 1):
        tag = line["voice"]
        path = lines_dir / f"line_{i:02d}_{tag}.wav"
        log(f"[{i}/{len(lines)}] Voice {tag} ({voices[tag]['id']}): {line['text']}")
        used = synthesize_line(eng, line["text"], voices[tag], path, line.get("speed", speed),
                               line.get("pause", pause), log=log)
        if items:
            items.append(round(gap + owed, 3))
            t += gap + owed
        dur = wav_info(path)["duration_sec"]
        entry = {"index": i, "voice": tag, "voice_id": voices[tag]["id"], "text": line["text"],
                 "speed": used, "file": path.name, "start": round(t, 3), "end": round(t + dur, 3)}
        owed = max(0.0, float(line.get("pause_after") or 0.0))
        if "id" in line:
            entry["id"] = line["id"]
        if owed:
            entry["pause_after"] = round(owed, 3)
        entries.append(entry)
        items.append(str(path))
        t += dur
    if owed:  # 마지막 줄 뒤 휴지도 트랙 길이에 포함
        items.append(round(owed, 3))
        t += owed
    concat_wavs(items, out_wav, sr)
    manifest = {"engine": eng.name, "sample_rate": sr, "gap_sec": gap, "output": out_wav.name,
                "lines_dir": lines_dir.name, "duration_sec": round(t, 3), "voices": {k: v["id"] for k, v in voices.items()},
                "lines": entries}
    atomic_write_json(out_wav.with_suffix(".json"), manifest)
    return manifest


def doctor(out=None):
    """설치 상태 출력. 기본 엔진이 준비되면 0."""
    out = out or sys.stdout
    default = engine_name()
    rows = [("ffmpeg", *ffmpeg_tool.available()), ("demucs(분리)", *separate.available()),
            ("whisperx(대본)", *transcribe.available())]
    engines = check_all()
    rows += [(f"engine:{n}{' (기본)' if n == default else ''}", ok, why) for n, ok, why in engines]
    for name, ok, why in rows:
        print(f"{'OK ' if ok else 'NO '} {name:<26} {why}", file=out)
    print(f"등록 보이스: {len(list_profiles())}개 · 배속 범위 {settings('speed').get('min')}~"
          f"{settings('speed').get('max')}x", file=out)
    return 0 if dict((n, ok) for n, ok, _ in engines).get(default) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.tts", description="로컬 보이스 클로닝 TTS (FR-06)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="엔진·도구 설치 상태")
    s = sub.add_parser("say", help="합성")
    src = s.add_mutually_exclusive_group(required=True)
    src.add_argument("--text", help="한 문장(또는 여러 문장)")
    src.add_argument("--dual", metavar="LINES.json", help="A/B 태그 줄 목록 → 이중 합성")
    s.add_argument("--voice", help="보이스 id (--text용)")
    s.add_argument("--voice-a")
    s.add_argument("--voice-b")
    s.add_argument("--out", required=True)
    s.add_argument("--engine", choices=list(ENGINES))
    s.add_argument("--speed", type=float, help="배속 (0.95~1.18로 조정)")
    s.add_argument("--pause", type=float, help="쉼표마다 넣을 휴지(초)")
    args = ap.parse_args(argv)
    if args.cmd == "doctor":
        return doctor()
    try:
        if args.dual:
            m = say_dual(args.dual, args.out, args.engine, args.voice_a, args.voice_b, args.speed, args.pause)
            print(f"완료: {args.out} ({len(m['lines'])}줄, 줄별 파일 {m['lines_dir']}/)")
        else:
            if not args.voice:
                raise ValueError("--text에는 --voice가 필요")
            eng = ready_engine(args.engine)
            used = synthesize_line(eng, args.text, load_profile(args.voice), args.out, args.speed, args.pause)
            print(f"완료: {args.out} ({eng.name}, {used}x)")
    except (ToolError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
