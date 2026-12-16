"""영상 분석 파이프라인 (T-07, #34): MP4 → analysis.json (schemas/analysis.schema.json).

== 사용자 PC에서 실행하기 ==
  1) FFmpeg 설치(PATH), Python 3.11~3.13 가상환경
  2) GPU(CUDA): torch를 CUDA 빌드로 먼저 설치한 뒤 의존성 설치
       pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124
       pip install -r analyze/requirements.txt
     CPU만: pip install -r analyze/requirements.txt  (느림 — 작은 모델 권장, 아래 옵션)
  3) 화자 분리(선택): Hugging Face 토큰을 HF_TOKEN 환경변수에 두고 pyannote 모델 약관 동의
     TTS/실제 음성 판별(voice): onnxruntime + scikit-learn + CAM++ onnx(환경변수 ANALYZE_SPK_ONNX, 없으면 기본 경로)
  화면 지표(screen): numpy+opencv-python만 필요(루프·상하 분할·줌 리플레이·빨강 글자 후보, 30초 영상 약 4초)
  4) 점검:  python -m analyze.pipeline doctor
  5) 실행:  python -m analyze.pipeline run media/<id>/reference/source.mp4 --id <id>
       → media/<id>/analysis/analysis.json + analysis.report.json (+ audio.wav, keyframes/, stems/)
     CPU 예: --device cpu --whisper-model small --vl-model Qwen/Qwen3-VL-2B-Instruct
     기본값(모델·장치·언어·효과음 임계값)은 config/analysis.json. CLI 옵션 > 환경변수 > 그 파일.
     Gemini 웹 초안 병합: --route gemini_web --draft gemini.json (5대 필드는 초안 우선,
       transcript·scenes·visual_notes·stems는 로컬 측정값 우선)

== 동작 ==
- 도구별 어댑터(ffmpeg_tool·scenes·transcribe·vision·separate·cues·voice·screen)는 available()/run() 공통 형태.
  없는 도구는 건너뛰고 analysis.report.json에 이유를 기록한다(--skip으로 직접 끌 수도 있음).
- route=local의 transcript·scenes를 채울 도구가 없으면 가짜 값을 넣지 않는다:
  analysis.json을 쓰지 않고 report에 status=incomplete로 남긴다.
- 5대 필드를 측정 못 했거나 일부만 측정했으면 빈 값(subject_area_ratio는 null)으로 쓰고 이름을
  analysis.json의 pending에 적는다(빈 값 ≠ 없음). 이유는 report.pending에 적는다.
  초안(--draft)의 pending 필드나 null 값은 초안 값이 아니라 '측정 안 됨'으로 다룬다.
- analysis.json은 스키마 검증 통과 후에만 원자적으로 쓴다.
종료 코드: 0 = 완료, 2 = incomplete(필수 값 부족·검증 실패), 1 = 입력/FFmpeg 오류.
"""

import argparse
import json
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__" and not __package__:  # `python analyze/pipeline.py`로 실행해도 동작
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "analyze"

from . import cues, ffmpeg_tool, scenes, screen, separate, transcribe, vision, voice  # noqa: E402
from .common import ROOT, SCHEMA_PATH, ToolError, atomic_write_json, rel  # noqa: E402

TOOLS = {"ffmpeg": ffmpeg_tool, "scenes": scenes, "transcribe": transcribe,
         "vision": vision, "separate": separate, "cues": cues, "voice": voice, "screen": screen}
SKIPPABLE = ("scenes", "transcribe", "vision", "separate", "cues", "voice", "screen")
FIVE = ("subject_area_ratio", "sfx_timeline", "bgm_mood", "caption_style_hierarchy", "variations")
LOCAL_ONLY = ("transcript", "scenes", "visual_notes", "stems")  # 로컬 측정값이 초안보다 우선
EMPTY = {"subject_area_ratio": None, "sfx_timeline": [], "bgm_mood": {"segments": [], "swell_points": []},
         "caption_style_hierarchy": [], "variations": []}  # 측정 안 됨 자리값 (pending과 함께 쓴다)
PARTIAL_NOTE = {
    "sfx_timeline": "시각·종류만 자동 감지(point_sfx/sound_cut). 소리 라벨·ASMR 판정은 에이전트/Gemini 단계",
    "bgm_mood": "swell_points만 측정. segments(장르·지역색·템포·무드)는 에이전트/Gemini 단계",
    "variations": "desaturate·voice(TTS 구간)·zoom_replay(컷 직후 확대 컷)만 측정. meme_audio·caption 변주는 에이전트/Gemini 단계",
}
SOURCE_OF = {"transcript": "transcribe", "scenes": "scenes", "visual_notes": "vision",
             "subject_area_ratio": "vision", "caption_style_hierarchy": "vision",
             "sfx_timeline": "separate", "bgm_mood": "separate", "variations": "cues", "stems": "separate"}
JOB_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*-[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")


class Runner:
    """도구 호출을 감싸 상태(ran/skipped/missing/failed)와 이유를 기록한다."""

    def __init__(self, skip=()):
        self.skip, self.tools = set(skip), {}

    def ready(self, name):
        if name in self.skip:
            self.tools[name] = {"status": "skipped", "detail": "--skip"}
            return False
        ok, reason = TOOLS[name].available()
        if not ok:
            self.tools[name] = {"status": "missing", "detail": reason}
        return ok

    def call(self, name, *args, **kwargs):
        if not self.ready(name):
            return None
        t0 = time.perf_counter()
        try:
            result = TOOLS[name].run(*args, **kwargs)
        except Exception as e:  # 도구 하나의 실패가 전체를 멈추지 않게 기록만 한다
            self.tools[name] = {"status": "failed", "detail": f"{type(e).__name__}: {e}",
                                "seconds": round(time.perf_counter() - t0, 1)}
            return None
        self.tools[name] = {"status": "ran", "detail": TOOLS[name].available()[1],
                            "seconds": round(time.perf_counter() - t0, 1)}  # #118: 모듈별 소요 시간
        return result


def measure(video, out_dir, runner, opts):
    """로컬 도구로 측정 가능한 값만 모은다. 반환: (probe, measured dict)"""
    base = runner.call("ffmpeg", video, out_dir)
    if base is None:
        raise ToolError(runner.tools["ffmpeg"]["detail"])
    info, measured = base["probe"], {}
    dur = info["duration_sec"]

    sc = runner.call("scenes", video, out_dir, duration=dur, **opts.get("scenes", {}))
    scene_list = sc["scenes"] if sc else None
    if sc:
        measured["scenes"] = scene_list
        runner.tools["scenes"]["detail"] = f"backend={sc['backend']}"

    if base["audio"] is None:
        measured["transcript"] = {"language": "und", "words": []}
        runner.tools["transcribe"] = {"status": "skipped", "detail": "오디오 스트림 없음 → 대사 없음으로 기록"}
    else:
        tr = runner.call("transcribe", video, out_dir, audio=base["audio"], **opts.get("transcribe", {}))
        if tr:
            measured["transcript"] = tr["transcript"]
            runner.tools["transcribe"]["notes"] = tr.get("notes", [])

    if runner.ready("vision"):
        step = opts.get("vision", {}).get("frame_step", 1.0)
        kf_dir = Path(out_dir) / "keyframes"
        shutil.rmtree(kf_dir, ignore_errors=True)  # 재실행 시 이전 라운드 프레임을 남기지 않는다
        frames = ffmpeg_tool.extract_frames(video, vision.sample_times(scene_list, dur, step), kf_dir)
        vo = {k: v for k, v in opts.get("vision", {}).items() if k != "frame_step"}
        vr = runner.call("vision", video, out_dir, frames=frames, **vo)
        if vr:
            measured.update({k: v for k, v in vision.summarize(vr["frames"], scene_list).items()
                             if v is not None})

    stems = runner.call("separate", video, out_dir, **opts.get("separate", {}))
    if stems:
        measured["stems"] = {k: rel(v) for k, v in stems.items()}

    cu = runner.call("cues", video, out_dir, duration=dur,
                     bgm_stem=stems.get("no_vocals") if stems else None,
                     vocals_stem=stems.get("vocals") if stems else None)
    if cu:
        if cu["sfx_timeline"] is not None:
            measured["sfx_timeline"] = cu["sfx_timeline"]
            measured["bgm_mood"] = {"segments": [], "swell_points": cu["swell_points"]}
        measured["variations"] = cu["variations"]

    words = (measured.get("transcript") or {}).get("words")
    if runner.ready("voice"):  # 분리(separate)·전사(transcribe) 뒤에: 보컬 스템과 단어 시각이 필요
        if not words or not stems:
            runner.tools["voice"] = {"status": "skipped", "detail": "전사 단어 또는 보컬 스템 없음"}
        else:
            vr = runner.call("voice", video, out_dir, words=words, vocals_stem=stems.get("vocals"), duration=dur)
            if vr:
                _apply_voice(measured, vr, runner.tools["voice"])

    sr = runner.call("screen", video, out_dir, duration=dur, has_audio=base["audio"] is not None)
    if sr:
        _apply_screen(measured, sr)
    return info, measured


def _apply_screen(measured, sr):
    """screen 결과를 반영한다. visual_notes: vision이 안 돌았으면 screen 결과만, 돌았으면 시작 시각 순 병합.
    variations: 이미 측정된 것(desaturate·voice)과 시작 시각 순 병합."""
    if sr["visual_notes"]:
        measured["visual_notes"] = sorted((measured.get("visual_notes") or []) + sr["visual_notes"],
                                          key=lambda n: n["start"])
    if sr["variations"]:
        measured["variations"] = sorted((measured.get("variations") or []) + sr["variations"],
                                        key=lambda v: v["start"])


def _apply_voice(measured, vr, tool):
    """voice 결과를 transcript(speaker, speakers)·variations에 반영하고 점수·상태를 report 도구 항목에 남긴다."""
    tr = measured["transcript"]
    for w, sp in zip(tr["words"], vr["speakers"]):
        if sp:
            w["speaker"] = sp
    speakers = sorted({w["speaker"] for w in tr["words"] if "speaker" in w})
    if speakers:
        tr["speakers"] = speakers
    if vr["variations"]:
        measured["variations"] = sorted((measured.get("variations") or []) + vr["variations"],
                                        key=lambda v: v["start"])
    rep = dict(vr["report"])
    if rep.pop("status", None) == "degraded":
        tool["status"] = "degraded"
    tool.update(rep)


def _overlaps(a, b):
    a_end, b_end = a.get("end", a["start"]), b.get("end", b["start"])
    return a["start"] <= b_end and b["start"] <= a_end


def _union_variations(draft, local, notes):
    """variations 합집합. 로컬 측정 항목은 모두 남기고, 초안 항목은 같은 element의 로컬 항목과 시간이 겹치지 않을 때만
    더한다(겹치면 로컬 값 사용). 겹쳐서 버린 초안 항목은 notes에 남긴다."""
    kept, dropped = [], {}
    for d in draft:
        if any(l["element"] == d.get("element") and _overlaps(d, l) for l in local):
            dropped.setdefault(d.get("element"), []).append(d)
        else:
            kept.append(d)
    for el, ds in dropped.items():
        spans = ", ".join(f"{d['start']}~{d.get('end', d['start'])}s" for d in ds)
        notes.append(f"variations[{el}]: Gemini 초안 {len(ds)}건({spans})이 로컬 측정 구간과 겹쳐 로컬 값 사용 "
                     "— 초안 설명이 더 맞으면 에이전트가 확인")
    return sorted(kept + list(local), key=lambda v: (v["start"], v["element"]))


def _merge_measured(analysis, origin, measured, notes):
    """측정형 필드는 로컬 우선. 초안 값은 로컬 값이 없을 때만 채우고, 빈 초안 값은 측정값을 덮지 않는다."""
    loc = measured.get("sfx_timeline")
    if loc:  # 시각·종류는 로컬 측정값이 정본
        analysis["sfx_timeline"], origin["sfx_timeline"] = loc, "local"
    swell = (measured.get("bgm_mood") or {}).get("swell_points")
    if swell:
        mood = dict(analysis.get("bgm_mood") or {})
        mood["segments"] = mood.get("segments") or []
        mood["swell_points"] = swell
        analysis["bgm_mood"] = mood
        origin["bgm_mood"] = "draft" if mood["segments"] else "local"
    loc = measured.get("variations")
    if loc and origin.get("variations") == "draft":  # element별 합집합: 초안이 있어도 로컬 측정 변주를 버리지 않는다
        analysis["variations"] = _union_variations(analysis.get("variations") or [], loc, notes)
    loc = measured.get("subject_area_ratio")
    if loc and origin.get("subject_area_ratio") == "draft":
        dps = (analysis["subject_area_ratio"] or {}).get("per_scene") or []
        lps = loc.get("per_scene") or []
        if dps and len(dps) != len(lps):
            notes.append(f"subject_area_ratio.per_scene: Gemini 장면 수 {len(dps)} ≠ 로컬 {len(lps)} "
                         "— 로컬 장면 분할 기준 측정값 사용")
        analysis["subject_area_ratio"], origin["subject_area_ratio"] = loc, "local"


def assemble(source, route, measured, draft=None, notes=None):
    """초안(draft)과 측정값을 합친다. 반환: (analysis, origin{field: draft|local|empty})
    notes(list)를 주면 병합 중 알아둘 점(장면 수 불일치 등)을 덧붙인다.
    analysis["pending"] = 측정 안 됨(empty) 또는 일부만 측정(local + PARTIAL_NOTE)인 5대 필드."""
    draft = dict(draft or {})
    skip = {"source", "route", "pending"} | set(draft.get("pending") or [])
    draft = {k: v for k, v in draft.items() if k not in skip and v is not None}
    analysis, origin = {"source": source, "route": route}, {}
    for key, val in draft.items():
        analysis[key], origin[key] = val, "draft"
    for key, val in measured.items():
        if key == "visual_notes" and origin.get(key) == "draft":  # 초안 화면 메모는 버리지 않고 로컬(screen·vision) 메모와 합친다
            analysis[key] = sorted(analysis[key] + val, key=lambda n: n.get("start", 0))
            origin[key] = "local"
        elif key in LOCAL_ONLY or key not in analysis:
            analysis[key], origin[key] = val, "local"
    _merge_measured(analysis, origin, measured, notes if notes is not None else [])
    for key, empty in EMPTY.items():
        if key not in analysis:
            analysis[key], origin[key] = json.loads(json.dumps(empty)), "empty"
    analysis["pending"] = [k for k in FIVE if origin[k] == "empty"
                           or (origin[k] == "local" and k in PARTIAL_NOTE)]
    return analysis, origin


def required_fields(route):
    """스키마 required + route별 조건부 required (allOf의 route if/then)."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    req = list(schema["required"])
    for rule in schema.get("allOf", []):
        if rule.get("if", {}).get("properties", {}).get("route", {}).get("const") == route:
            req += rule["then"]["required"]
    return req


def missing_required(route, analysis, tools):
    """스키마 필수인데 채우지 못한 필드와 그 원인 도구."""
    out = []
    for key in required_fields(route):
        if key not in analysis:
            tool = SOURCE_OF.get(key, "?")
            t = tools.get(tool, {})
            out.append(f"{key}: {tool} {t.get('status', '미실행')} — {t.get('detail', '')}")
    return out


def validate(analysis):
    """스키마 오류 메시지 목록 (빈 목록 = 통과)."""
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError:
        return ["jsonschema 미설치 → 검증 불가 (pip install jsonschema)"]
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    v = Draft202012Validator(schema, format_checker=FormatChecker())
    return [f"/{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in v.iter_errors(analysis)]


def pending_notes(origin, tools):
    notes = []
    for key in FIVE:
        o = origin.get(key)
        if o == "empty":
            t = tools.get(SOURCE_OF[key], {})
            notes.append(f"{key}: 측정 안 됨({SOURCE_OF[key]} {t.get('status', '미실행')}) — 빈 값(null/[])과 "
                         "pending으로 기록, 에이전트/Gemini 단계에서 채워야 함")
        elif o == "local" and key in PARTIAL_NOTE:
            notes.append(f"{key}: {PARTIAL_NOTE[key]}")
    return notes


def analyze(video, out_dir, route="local", skip=(), draft=None, meta=None, opts=None):
    """분석 실행 → (exit_code, report). 완료 시 out_dir/analysis.json을 쓴다."""
    video, out_dir = Path(video), Path(out_dir)
    if not video.is_file():
        raise ToolError(f"영상 파일 없음: {video}")
    out_dir.mkdir(parents=True, exist_ok=True)
    runner = Runner(skip)
    info, measured = measure(video, out_dir, runner, opts or {})
    source = {k: v for k, v in (meta or {}).items() if v}
    source.update(video_path=rel(video), duration_sec=info["duration_sec"])
    merge_notes = []
    analysis, origin = assemble(source, route, measured, draft, merge_notes)
    missing = missing_required(route, analysis, runner.tools)
    gone = {m.split(":")[0] for m in missing}  # 위 목록과 겹치는 required 오류는 한 번만 보인다
    errors = [e for e in validate(analysis)
              if not (e.endswith("is a required property") and e.split("'")[1] in gone)]
    ok = not missing and not errors
    report = {
        "status": "ok" if ok else "incomplete",
        "route": route, "video": rel(video), "probe": info,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tools": runner.tools, "fields": origin,
        "pending": pending_notes(origin, runner.tools), "notes": merge_notes,
        "missing_required": missing, "schema_errors": errors,
    }
    if ok:
        atomic_write_json(out_dir / "analysis.json", analysis)
    else:
        report["partial"] = analysis  # 검증 전 측정값 보존(가짜 값 없이)
    atomic_write_json(out_dir / "analysis.report.json", report)
    return (0 if ok else 2), report


def doctor(out=sys.stdout):
    """도구별 사용 가능 여부를 출력한다. FFmpeg·jsonschema가 있으면 0."""
    rows = [(name, *mod.available()) for name, mod in TOOLS.items()]
    try:
        import jsonschema  # noqa: F401
        rows.append(("jsonschema", True, "스키마 검증"))
    except ImportError:
        rows.append(("jsonschema", False, "jsonschema 미설치 (pip install jsonschema)"))
    for name, ok, reason in rows:
        print(f"{name:<11} {'OK     ' if ok else 'MISSING'} {reason}", file=out)
    essential = {n: ok for n, ok, _ in rows if n in ("ffmpeg", "jsonschema")}
    return 0 if all(essential.values()) else 1


def build_opts(a):
    drop_none = lambda d: {k: v for k, v in d.items() if v is not None}  # noqa: E731
    return {
        "scenes": drop_none({"backend": a.scene_backend, "threshold": a.scene_threshold}),
        "transcribe": drop_none({"model": a.whisper_model, "device": a.device, "language": a.language,
                                    "asr_prompt": a.asr_prompt or None}),
        "vision": drop_none({"model_id": a.vl_model, "device": a.device, "frame_step": a.frame_step}),
        "separate": drop_none({"model": a.demucs_model, "device": a.device}),
    }


def parse_args(argv):
    p = argparse.ArgumentParser(prog="python -m analyze.pipeline", description="영상 분석 → analysis.json")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="도구 설치 상태 점검")
    r = sub.add_parser("run", help="영상 분석 실행")
    r.add_argument("video")
    where = r.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", help="출력 폴더")
    where.add_argument("--id", help="job 또는 레퍼런스 id → media/<id>/analysis/")
    r.add_argument("--route", choices=("local", "gemini_web"), default="local")
    r.add_argument("--skip", default="", help="건너뛸 도구 (쉼표): " + ",".join(SKIPPABLE))
    r.add_argument("--draft", help="Gemini 웹/에이전트 초안 JSON (스키마 필드명)")
    r.add_argument("--url")
    r.add_argument("--title")
    r.add_argument("--job-id", help="source.job_id (기본: --id가 job id 형식이면 그것)")
    r.add_argument("--device", choices=("cuda", "cpu"))
    r.add_argument("--language", help="WhisperX 언어 고정 (예: ko)")
    r.add_argument("--whisper-model", help="예: small, medium, large-v3 (HF 캐시에 있어야 함)")
    r.add_argument("--asr-prompt", help="ASR 고유명사 힌트(예: 영상 제목). 기본 끔")
    r.add_argument("--title-as-asr-prompt", action="store_true", help="--title을 ASR 힌트로 사용")
    r.add_argument("--vl-model")
    r.add_argument("--frame-step", type=float)
    r.add_argument("--demucs-model")
    r.add_argument("--scene-backend", choices=("auto", "pyscenedetect", "ffmpeg"))
    r.add_argument("--scene-threshold", type=float)
    a = p.parse_args(argv)
    if a.cmd == "run":
        if a.title_as_asr_prompt and not a.asr_prompt:
            a.asr_prompt = a.title
        a.skip = [s.strip() for s in a.skip.split(",") if s.strip()]
        bad = [s for s in a.skip if s not in SKIPPABLE]
        if bad:
            p.error(f"--skip 알 수 없는 도구: {', '.join(bad)}")
    return a


def main(argv=None):
    a = parse_args(sys.argv[1:] if argv is None else argv)
    if a.cmd == "doctor":
        return doctor()
    out_dir = Path(a.out) if a.out else ROOT / "media" / a.id / "analysis"
    job_id = a.job_id or (a.id if a.id and JOB_ID.match(a.id) else None)
    try:
        draft = json.loads(Path(a.draft).read_text(encoding="utf-8")) if a.draft else None
        if draft is not None and not isinstance(draft, dict):
            raise ToolError("--draft는 JSON 객체여야 함")
        code, report = analyze(a.video, out_dir, route=a.route, skip=a.skip, draft=draft,
                               meta={"url": a.url, "title": a.title, "job_id": job_id}, opts=build_opts(a))
    except (ToolError, OSError, json.JSONDecodeError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    for name, t in report["tools"].items():
        print(f"{name:<11} {t['status']:<8} {t['detail']}")
    for line in report["pending"]:
        print(f"pending  {line}")
    if code == 0:
        print(f"완료: {rel(out_dir / 'analysis.json')}")
    else:
        for line in report["missing_required"] + report["schema_errors"]:
            print(f"필수 부족/검증 실패: {line}", file=sys.stderr)
        print(f"미완료: analysis.json을 쓰지 않음 → {rel(out_dir / 'analysis.report.json')}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
