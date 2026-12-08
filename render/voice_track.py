"""job 음성 트랙: 합성 → 음성 후보 등록 → WhisperX 정렬 → 타임라인 재시각 → 싱크 검사 (FR-06, T-13 #56).

  python -m render.voice_track synth JOB_ID [--engine cosyvoice2|gpt_sovits] [--take take1] [--index media/index.json]
  python -m render.voice_track align JOB_ID [--no-whisperx] [--check] [--no-apply]
  python -m render.voice_track check JOB_ID [--tolerance 0.15]

저장 위치(정본 docs/production.md §5):
  media/<job>/음성/candidates/<take>.wav            합성 트랙(후보). <take>.json = 줄별 manifest(id·start·end), <take>_lines/ 줄별 WAV
  media/<job>/음성/selected.wav · selected.json     사용자가 고른 뒤(후보 폴더는 jobs.select가 비운다)
  media/<job>/음성/alignment.json                   정렬 결과(줄·단어 시각, source whisperx|manifest)
입력: 대본 selected.json(줄 id·voice·text·speed·pause_after_s) + 타임라인 voice(auto:main/auto:narration은 역할로 찾는다)
  + 타임라인 pause_insert·speed_adjust 편집(있으면 대본 값보다 우선). 합성은 render/tts.py say_dual을 그대로 쓴다.
정렬 적용은 studio/timeline.py 패치(propose_patch → approve)라 스냅샷·롤백이 남는다.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from analyze import transcribe

from . import tts, voice_align
from .common import ROOT, ToolError, atomic_write_json, wav_info

for _p in (ROOT / "studio",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import jobs  # noqa: E402  (studio/jobs.py)
import timeline as studio_timeline  # noqa: E402  (studio/timeline.py)
from job_store import JobError, check_choice  # noqa: E402

SCRIPT, VOICE = "대본", "음성"
AUTO_PREFIX = "auto:"
DEFAULT_TAKE = "take1"


def voice_dir(job_id, index=None):
    return jobs.element_dir(job_id, VOICE, index)


def read_script(job_id, index=None):
    path = jobs.element_dir(job_id, SCRIPT, index) / "selected.json"
    if not path.is_file():
        raise ToolError(f"{job_id}: 대본 selected.json 없음 — 위자드에서 대본을 고른 뒤 실행")
    return json.loads(path.read_text(encoding="utf-8"))


def read_timeline(job_id, index=None, required=False):
    try:
        return studio_timeline.get_timeline(job_id, index)
    except JobError as e:
        if required:
            raise ToolError(f"{e} — python -m script.writer timeline {job_id} 먼저") from e
        return None


def build_lines(script, timeline=None):
    """tts --dual 줄 목록. 타임라인 speed_adjust·pause_insert 편집이 대본 speed·pause_after_s보다 우선."""
    edits = (timeline or {}).get("edits", [])
    speed = {e["target"]: e["params"]["speed"] for e in edits
             if e["op"] == "speed_adjust" and e.get("target") and "speed" in (e.get("params") or {})}
    pause = {e["target"]: e["params"]["duration_sec"] for e in edits
             if e["op"] == "pause_insert" and e.get("target") and "duration_sec" in (e.get("params") or {})}
    single = (timeline or {}).get("voice", {}).get("mode", script.get("voice_mode")) == "single"
    out = []
    for ln in script["lines"]:
        row = {"id": ln["id"], "voice": "A" if single else ln["voice"], "text": ln["text"]}
        if speed.get(ln["id"], ln.get("speed")):
            row["speed"] = speed.get(ln["id"], ln.get("speed"))
        if pause.get(ln["id"], ln.get("pause_after_s")):
            row["pause_after"] = pause.get(ln["id"], ln.get("pause_after_s"))
        out.append(row)
    return out


def profile_ids(timeline):
    """{"A": id|None, "B": id|None}. 'auto:<role>'·없음은 None → tts.resolve_voices가 역할로 첫 보이스를 찾는다."""
    out = {"A": None, "B": None}
    for tag, v in ((timeline or {}).get("voice", {}).get("voices") or {}).items():
        pid = v.get("profile", "")
        out[tag] = None if pid.startswith(AUTO_PREFIX) else pid
    return out


def synth(job_id, engine=None, take=DEFAULT_TAKE, index=None, log=print):
    """대본 → 음성 후보 take(WAV + manifest) → 음성 요소 '후보 준비'(에이전트 1순위 = 이 take). manifest를 돌려준다."""
    check_choice({"id": take, "label": take}, "take")
    job = jobs.get_job(job_id, index)
    state = job["elements"].get(VOICE, {}).get("state")
    if state not in (jobs.GENERATING, jobs.REGENERATE):
        raise ToolError(f"{job_id}: 음성이 '{state}' 상태라 새로 합성할 수 없음 "
                        f"(생성 중·재생성일 때만. 바꾸려면 위자드에서 후보를 반려)")
    script, timeline = read_script(job_id, index), read_timeline(job_id, index)
    lines = build_lines(script, timeline)
    ids = profile_ids(timeline)
    out_wav = jobs.candidates_dir(job_id, VOICE, index) / f"{take}.wav"
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="voice-track-") as tmp:
        lines_json = Path(tmp) / "lines.json"
        atomic_write_json(lines_json, lines)
        manifest = tts.say_dual(lines_json, out_wav, engine, ids["A"], ids["B"], log=log)
    mode = (timeline or {}).get("voice", {}).get("mode") or script.get("voice_mode", "single")
    manifest.update({"job_id": job_id, "take": take, "voice_mode": mode})
    atomic_write_json(out_wav.with_suffix(".json"), manifest)
    label = f"{manifest['engine']} {manifest['voice_mode']} {wav_info(out_wav)['duration_sec']}초 {len(lines)}줄"
    jobs.candidates_ready(job_id, VOICE, agent_pick={"id": take, "label": label},
                          reason="대본 selected.json 그대로 합성한 결과", index=index)
    return manifest


def find_track(job_id, index=None):
    """(wav, manifest 경로): 선택된 음성 selected.* 우선, 없으면 에이전트 1순위 후보, 없으면 후보 1개."""
    root = voice_dir(job_id, index)
    if (root / "selected.wav").is_file():
        return root / "selected.wav", root / "selected.json"
    pick = (jobs.get_job(job_id, index)["elements"].get(VOICE, {}).get("preselection") or {}).get("agent_pick")
    cand = jobs.candidates_dir(job_id, VOICE, index)
    wavs = sorted(cand.glob("*.wav")) if cand.is_dir() else []
    wav = cand / f"{pick['id']}.wav" if pick and (cand / f"{pick['id']}.wav").is_file() else (
        wavs[0] if len(wavs) == 1 else None)
    if wav is None:
        raise ToolError(f"{job_id}: 정렬할 음성 WAV 없음 — python -m render.voice_track synth {job_id}")
    return wav, wav.with_suffix(".json")


def make_alignment(job_id, wav, manifest, use_whisperx=True, index=None, log=print):
    entries = manifest["lines"]
    notes, words, source = [], None, "manifest"
    ok, why = transcribe.available() if use_whisperx else (False, "--no-whisperx")
    if ok:
        try:
            words = voice_align.whisperx_words(wav, entries)
            source = "whisperx"
        except Exception as e:  # noqa: BLE001  (모델 다운로드·GPU 오류 등 → 대체 경로, 사유를 남긴다)
            notes.append(f"WhisperX 실패 → manifest 시각 사용: {type(e).__name__}: {e}")
    else:
        notes.append(f"WhisperX 사용 불가 → manifest 시각 사용: {why}")
    for n in notes:
        log(f"주의: {n}")
    return voice_align.build_alignment(job_id, entries, words, wav.name, wav_info(wav)["duration_sec"],
                                       source, notes)


def apply_alignment(job_id, alignment, index=None):
    """정렬 시각으로 타임라인 재시각 → 자동 타이밍 패치(propose_patch → approve). 바뀐 게 없으면 None."""
    tl = read_timeline(job_id, index, required=True)
    new = voice_align.retime(tl, alignment)
    if {k: v for k, v in new.items() if k not in studio_timeline.HISTORY} == studio_timeline._content(tl):
        return None
    src = "WhisperX 강제 정렬" if alignment["source"] == "whisperx" else "합성 manifest 시각"
    patch = studio_timeline.propose_patch(
        job_id, f"음성 트랙 시각 반영(자동 타이밍 패치, {src}): 대사·자막 시각, 길이 {new['duration_sec']}초",
        new, ops=None, index=index)
    return studio_timeline.approve(job_id, patch["id"], index)


def align(job_id, use_whisperx=True, apply=True, index=None, log=print):
    wav, mpath = find_track(job_id, index)
    if not mpath.is_file():
        raise ToolError(f"manifest 없음: {mpath}")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    alignment = make_alignment(job_id, wav, manifest, use_whisperx, index, log)
    atomic_write_json(voice_dir(job_id, index) / "alignment.json", alignment)
    result = {"alignment": alignment, "patch": None, "before": None, "after": None}
    tl = read_timeline(job_id, index)
    if tl is None:
        log("타임라인 없음 → alignment.json만 저장 (script.writer timeline 뒤에 다시 실행하면 반영)")
        return result
    result["before"] = voice_align.sync_error(tl, alignment)
    if apply:
        result["patch"] = apply_alignment(job_id, alignment, index)
        result["after"] = voice_align.sync_error(read_timeline(job_id, index), alignment)
    return result


def check(job_id, tolerance=voice_align.SYNC_TOLERANCE_S, index=None):
    path = voice_dir(job_id, index) / "alignment.json"
    if not path.is_file():
        raise ToolError(f"alignment.json 없음 — python -m render.voice_track align {job_id}")
    return voice_align.sync_error(read_timeline(job_id, index, required=True),
                                  json.loads(path.read_text(encoding="utf-8")), tolerance)


def _report(tag, r):
    if r["max_error_sec"] is None:
        return f"{tag}: 비교할 자막 없음"
    return (f"{tag}: 최대 싱크 오차 {r['max_error_sec']}초 (자막 {r['checked']}개, 기준 {r['tolerance_sec']}초) "
            f"→ {'합격' if r['ok'] else '불합격'}" + ("" if r["ok"] or not r["worst"] else
                                                   f", 최악 {r['worst']['caption']}↔{r['worst']['line']}"))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.voice_track", description="job 음성 합성·정렬 (T-13)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("synth", help="대본 → 음성 후보 합성·등록")
    a = sub.add_parser("align", help="WhisperX 강제 정렬 → alignment.json → 타임라인 재시각")
    c = sub.add_parser("check", help="타임라인 자막 ↔ alignment.json 싱크 오차")
    for p in (s, a, c):
        p.add_argument("job_id")
        p.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    s.add_argument("--engine", choices=list(tts.ENGINES))
    s.add_argument("--take", default=DEFAULT_TAKE, help=f"후보 id (기본 {DEFAULT_TAKE})")
    a.add_argument("--no-whisperx", action="store_true", help="WhisperX 없이 manifest 시각 사용")
    a.add_argument("--no-apply", action="store_true", help="alignment.json만 쓰고 타임라인은 건드리지 않음")
    a.add_argument("--check", action="store_true", help="적용 뒤 싱크 오차 합격(≤0.15초)이 아니면 종료 코드 1")
    for p in (a, c):
        p.add_argument("--tolerance", type=float, default=voice_align.SYNC_TOLERANCE_S)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "synth":
            m = synth(args.job_id, args.engine, args.take, args.index)
            print(f"완료: 음성 후보 {m['take']} ({m['engine']}, {len(m['lines'])}줄, {m['duration_sec']}초) → 후보 준비")
            return 0
        if args.cmd == "check":
            r = check(args.job_id, args.tolerance, args.index)
            print(_report("싱크", r))
            return 0 if r["ok"] else 1
        out = align(args.job_id, not args.no_whisperx, not args.no_apply, args.index)
        al = out["alignment"]
        print(f"정렬 완료: source={al['source']}, {len(al['lines'])}줄, {al['duration_sec']}초 → alignment.json")
        if out["before"]:
            print(_report("반영 전", out["before"]))
        if out["after"]:
            print(("타임라인 패치 승인: " + out["patch"]["id"]) if out["patch"] else "타임라인 이미 일치(패치 없음)")
            print(_report("반영 후", out["after"]))
            if args.check and not voice_align.sync_error(read_timeline(args.job_id, args.index),
                                                         al, args.tolerance)["ok"]:
                return 1
    except (ToolError, JobError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
