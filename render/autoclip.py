"""autoclip 롱폼 Peak-End 추출기 (FR-07, T-15 #58). 설계 참고: github.com/zhouxiaoka/autoclip (코드는 가져오지 않음).

  python -m render.autoclip scan VIDEO [--transcript JSON|SRT] [--keywords a,b] [--peak-len 20] [--end-len 15]
      [--no-llm] [--no-whisperx] [--out scan.json]
  python -m render.autoclip extract VIDEO --out DIR [--reframe safe|fill] [scan 옵션]
  python -m render.autoclip job JOB_ID VIDEO [--index media/index.json] [--reframe safe|fill] [scan 옵션]

scan: 음량(PCM 전력)·모션(프레임 차)·장면 컷 밀도(analyze/scenes.py)·자막 감탄/웃음/키워드를 초 단위 점수로 합쳐
  Peak 1(점수 최고 창, 절정이 0초 근처에 오게) + End 1(끝부분 마무리 payoff, Peak와 안 겹침)과 후보를 고른다.
  경계는 장면 컷·문장 경계로 붙인다. 자막: --transcript > 영상 옆 yt-dlp .srt > WhisperX(설치돼 있으면).
  자막이 있으면 Claude(carbon, scripts/llm.py call_json)가 후보 중에서 의미로 다시 고른다(--no-llm으로 끔).
extract: Peak·End를 9:16 1080x1920 H.264/AAC로 렌더(render/autoclip_reframe.py) + DIR/peak.json·end.json·manifest.json.
job: 저장 위치(정본 docs/production.md §5)
  media/<job>/영상 소스/candidates/peak.mp4 · peak.json   Peak 클립(에이전트 1순위)
  media/<job>/영상 소스/candidates/end.mp4 · end.json     End 클립
  media/<job>/영상 소스/autoclip.json                     scan 결과 전체(후보·가중치·설정·메모)
  그리고 studio/jobs.py candidates_ready로 '영상 소스'를 후보 준비로 바꾼다(생성 중·재생성일 때만).
임계값·가중치·길이는 render/autoclip_signals.py DEFAULTS 한곳에 있다.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from analyze import ffmpeg_tool, transcribe
from analyze.common import rel

from . import autoclip_reframe as reframe
from . import autoclip_select as select
from . import autoclip_signals as signals
from .common import ROOT, ToolError, atomic_write_json

for _p in (ROOT / "studio",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import jobs  # noqa: E402  (studio/jobs.py)
from job_store import JobError  # noqa: E402

SOURCE_EL = "영상 소스"
CLIPS = ("peak", "end")
PLACEMENT = {"peak": "쇼츠 0초 선행 배치(Peak, docs/05 롱폼 접착제형)", "end": "마무리 payoff(End)"}


def default_call(**kw):
    """Claude 창구(scripts/llm.py). API 한도 소진 시 llm.py가 Claude Code로 넘긴다."""
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import llm  # noqa: E402

    return llm.call_json(effort="medium", max_tokens=4000, **kw)


def get_transcript(video, transcript=None, use_whisperx=True, workdir=None, log=print):
    """(transcript 또는 None, 출처). 지정 파일 > 영상 옆 .srt > WhisperX(설치돼 있을 때)."""
    if transcript:
        return signals.load_transcript(transcript), rel(transcript)
    side = signals.find_sidecar(video)
    if side is not None:
        return signals.load_transcript(side), rel(side)
    if use_whisperx and transcribe.available()[0]:
        log("WhisperX 전사 중(롱폼이라 몇 분 걸릴 수 있음)…")
        wav = ffmpeg_tool.extract_audio(str(video), Path(workdir) / "audio.wav")
        return transcribe.run(str(video), workdir, audio=str(wav))["transcript"], "whisperx"
    return None, None


def scan(video, transcript=None, overrides=None, keywords=(), call=None, use_llm=True, use_whisperx=True,
         log=print):
    """측정 → 점수 → Peak·End 선택. JSON으로 쓸 수 있는 dict를 돌려준다."""
    video = Path(video)
    if not video.is_file():
        raise FileNotFoundError(f"영상 없음: {video}")
    cfg = signals.config(overrides)
    info = ffmpeg_tool.probe(str(video))
    with tempfile.TemporaryDirectory(prefix="autoclip-") as tmp:
        tr, tr_src = get_transcript(video, transcript, use_whisperx, tmp, log)
        sig = signals.measure(str(video), info, cfg, tr, keywords, tmp)
    res = select.choose(sig, cfg, call=(call or default_call) if use_llm and tr else None)
    return {"video": rel(video), "probe": info, "transcript": tr_src, "scene_backend": sig["scene_backend"],
            "cut_times": [round(t, 2) for t in sig["cut_times"]], **res, "settings": cfg}


def clip_manifest(kind, seg, res, box, out):
    got = ffmpeg_tool.probe(str(out))
    keep = ("start", "end", "duration", "score", "climax", "signals", "reasons", "llm_reason", "snapped", "excerpt")
    return {"id": kind, "kind": kind, "file": out.name, "source": res["video"], "placement": PLACEMENT[kind],
            "candidate": seg["id"], "rank_source": res["rank_source"], **{k: seg[k] for k in keep if k in seg},
            "crop": box, "output": {k: got[k] for k in ("width", "height", "duration_sec", "fps", "has_audio")}}


def extract(video, out_dir, scan_result=None, reframe_mode=None, manifest_name="manifest.json", log=print,
            **scan_kw):
    """Peak·End 9:16 클립 + 클립별 json(+ manifest_name이 있으면 전체 manifest). manifest dict를 돌려준다."""
    res = scan_result or scan(video, log=log, **scan_kw)
    cfg = res["settings"]
    mode = reframe_mode or cfg["reframe"]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = {}
    for kind in CLIPS:
        seg = res[kind]
        box = reframe.plan(str(video), res["probe"], seg["start"], seg["duration"], mode, cfg)
        out = out_dir / f"{kind}.mp4"
        log(f"{kind}: {seg['start']}~{seg['end']}초 ({seg['duration']}초) 크롭 {box['mode']}/{box['subject']} 렌더 중…")
        reframe.render(str(video), res["probe"], seg["start"], seg["duration"], box, out, cfg)
        clips[kind] = clip_manifest(kind, seg, res, box, out)
        atomic_write_json(out.with_suffix(".json"), clips[kind])
    manifest = {k: v for k, v in res.items() if k not in CLIPS}
    manifest["clips"] = clips
    if manifest_name:
        atomic_write_json(out_dir / manifest_name, manifest)
    return manifest


def run_job(job_id, video, index=None, log=print, **kw):
    """job의 '영상 소스' 후보로 peak·end를 만들고 후보 준비(에이전트 1순위 = peak)로 바꾼다."""
    job = jobs.get_job(job_id, index)
    state = job["elements"].get(SOURCE_EL, {}).get("state")
    if state not in (jobs.GENERATING, jobs.REGENERATE):
        raise ToolError(f"{job_id}: {SOURCE_EL}이(가) '{state}' 상태라 새로 추출할 수 없음 "
                        f"(생성 중·재생성일 때만. 바꾸려면 위자드에서 후보를 반려)")
    cand = jobs.candidates_dir(job_id, SOURCE_EL, index)
    man = extract(video, cand, manifest_name=None, log=log, **kw)
    man["job_id"] = job_id
    atomic_write_json(jobs.element_dir(job_id, SOURCE_EL, index) / "autoclip.json", man)
    p, e = man["clips"]["peak"], man["clips"]["end"]
    label = f"Peak {p['start']}~{p['end']}초 ({p['duration']}초, 0초 선행 배치)"
    reason = (f"autoclip({man['rank_source']}) 점수 최고 구간: " + "; ".join(p.get("reasons", []))
              + (f" / Claude: {p['llm_reason']}" if p.get("llm_reason") else "")
              + f" | End 후보 {e['start']}~{e['end']}초")
    jobs.candidates_ready(job_id, SOURCE_EL, agent_pick={"id": "peak", "label": label}, reason=reason, index=index)
    return man


def _overrides(args):
    """--peak-len·--end-len → 설정. 스냅 길이 범위(min/max_len_s)도 그 길이를 담도록 넓힌다."""
    d = signals.DEFAULTS
    lens = {"peak_len_s": args.peak_len, "end_len_s": args.end_len}
    out = {k: float(v) for k, v in lens.items() if v is not None}
    if out:
        both = [out.get(k, d[k]) for k in lens]
        out["min_len_s"] = min(d["min_len_s"], round(0.75 * min(both), 2))
        out["max_len_s"] = max(d["max_len_s"], round(1.25 * max(both), 2))
    return out


def _seg_line(tag, seg):
    why = "; ".join(seg.get("reasons", []))
    return f"{tag} {seg['start']}~{seg['end']}초 ({seg['duration']}초, 점수 {seg['score']}) — {why}"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.autoclip", description="롱폼 Peak-End 9:16 추출 (T-15)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="Peak·End 후보와 점수만 계산(JSON)")
    x = sub.add_parser("extract", help="Peak·End 9:16 클립 + manifest를 DIR에")
    j = sub.add_parser("job", help="job '영상 소스' 후보(peak·end)로 추출·등록")
    s.add_argument("video", type=Path)
    s.add_argument("--out", type=Path, default=None, help="scan JSON 저장 경로(없으면 stdout)")
    x.add_argument("video", type=Path)
    x.add_argument("--out", type=Path, required=True)
    j.add_argument("job_id")
    j.add_argument("video", type=Path)
    j.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    for p in (s, x, j):
        p.add_argument("--transcript", type=Path, default=None, help="transcript JSON(analysis.json도 가능) 또는 .srt")
        p.add_argument("--keywords", default="", help="자막 키워드(쉼표 구분) — 나오면 점수 가산")
        p.add_argument("--peak-len", type=float, default=None, help="Peak 길이(초, 기본 20)")
        p.add_argument("--end-len", type=float, default=None, help="End 길이(초, 기본 15)")
        p.add_argument("--no-llm", action="store_true", help="Claude 의미 재순위 끔")
        p.add_argument("--no-whisperx", action="store_true", help="자막이 없어도 WhisperX를 돌리지 않음")
    for p in (x, j):
        p.add_argument("--reframe", choices=["safe", "fill"], default=None, help="9:16 크롭 방식(기본 safe)")
    args = ap.parse_args(argv)
    kw = {"transcript": args.transcript, "overrides": _overrides(args),
          "keywords": tuple(k.strip() for k in args.keywords.split(",") if k.strip()),
          "use_llm": not args.no_llm, "use_whisperx": not args.no_whisperx}
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731 (stdout은 scan JSON 몫)
    try:
        if args.cmd == "scan":
            res = scan(args.video, log=log, **kw)
            if args.out:
                atomic_write_json(args.out, res)
            else:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            log(_seg_line("Peak", res["peak"]))
            log(_seg_line("End ", res["end"]))
            return 0
        if args.cmd == "extract":
            man = extract(args.video, args.out, reframe_mode=args.reframe, log=log, **kw)
        else:
            man = run_job(args.job_id, args.video, args.index, reframe_mode=args.reframe, log=log, **kw)
        for kind in CLIPS:
            c = man["clips"][kind]
            print(f"{_seg_line(kind, c)} → {c['file']} {c['output']['width']}x{c['output']['height']}")
        if args.cmd == "job":
            print(f"완료: {args.job_id} {SOURCE_EL} 후보 준비(에이전트 1순위 peak)")
    except (ToolError, JobError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
