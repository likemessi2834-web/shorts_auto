"""검토 화면 데모 (T-21, #137): `python studio/server.py --demo`가 부른다(임시 media만, Claude·TTS·진짜 렌더 안 부름).

- seed(index): demo.seed 뒤에 job 하나(inside-story-shop-<오늘>)를 더한다 — 렌더까지 끝나고, 대기 패치 1개(r1)가 있고,
  미리보기 영상(540x960 3초, 리비전마다 색이 다름)이 r0(수정 전)·r1(수정 후)로 있다. FFmpeg가 없으면 영상 없이 건너뛴다.
- fake_hooks(): 검토 화면 버튼용 가짜 실행기. 지시 문장은 용어·숫자만 읽는 간단한 해석기(Claude 안 부름),
  패치 엔진은 진짜(render.patch, 타임라인 파일만 바꿈), B버전 만들기·B 렌더·미리보기 렌더는 가짜(색 영상).
- fake_render(delay): 위자드 '렌더' 단계 가짜 실행기: 리비전 색 영상을 렌더/draft/preset-1.mp4로 쓴다.
"""
from __future__ import annotations

import copy
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo  # noqa: E402
import jobs  # noqa: E402
import review as R  # noqa: E402
import timeline as T  # noqa: E402
from job_store import DEFAULT_INDEX, ROOT, JobError, write_json_atomic  # noqa: E402

CHANNEL = "inside-story-shop"
COLORS = ["#2b6cb0", "#c05621", "#2f855a", "#805ad5", "#b83280", "#2c7a7b", "#975a16"]
FONT = "C:/Windows/Fonts/malgunbd.ttf"
NEEDS = "needs_clarification"


def find_ffmpeg() -> Optional[str]:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    for base in [ROOT, *ROOT.parents[:5]]:
        for name in ("ffmpeg.exe", "ffmpeg"):
            if (base / "bin" / name).is_file():
                return str(base / "bin" / name)
    return None


def make_video(path: Path, label: str, color: str, sec: float = 3.0) -> bool:
    """540x960 단색 + 큰 글자(label) 영상. FFmpeg가 없거나 실패하면 False(파일 안 만듦)."""
    exe = find_ffmpeg()
    if not exe:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    vf = f"drawtext=fontfile='{FONT.replace(':', chr(92) + ':')}':text='{label}':fontsize=84:fontcolor=white:x=(w-tw)/2:y=(h-th)/2" \
        if Path(FONT).is_file() else "null"
    cmd = [exe, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=540x960:d={sec}:r=24",
           "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
    try:
        subprocess.run(cmd, check=True, timeout=60, capture_output=True)
    except (subprocess.SubprocessError, OSError):
        path.unlink(missing_ok=True)
        return False
    return True


def _color(rev: int, variant: Optional[str] = None) -> str:
    return COLORS[(rev + (3 if variant else 0)) % len(COLORS)]


def _label(rev: int, variant: Optional[str]) -> str:
    return f"{'B' if variant else 'A'} r{rev}"


def seed(index: Path) -> Optional[str]:
    """검토 화면 데모 job id. 실제 media/에는 쓰지 않는다."""
    if Path(index).resolve() == DEFAULT_INDEX.resolve():
        raise ValueError("demo_review.seed는 실제 media/에 쓰지 않는다")
    day = date.today()
    job_id = jobs.job_id_for(CHANNEL, day)
    clock = demo.Clock(datetime.now() - timedelta(hours=3))
    with demo._fake_time(clock):
        jobs.create_job(CHANNEL, day, index=index)
        s = demo.Seeder(index, job_id, clock)
        s.plan("story", "반전 스토리", {"kind": "text", "id": None, "title": "속사정 있는 품절템 이야기"})
        s.script_and_voice()
        s.direction()
        s.render()
        s.timeline([("patch", "2초 지점에 0.3초 쉼")])
    out = demo.media(index) / job_id
    before, after = out / "review" / "before-A.mp4", out / "렌더" / "draft" / "preset-1.mp4"
    if make_video(before, _label(0, None), _color(0)) and make_video(after, _label(1, None), _color(1)):
        write_json_atomic(R.preview_path(job_id, index, None), {
            "revision": 1, "rendered_at": clock.iso(), "before": {"revision": 0, "rendered_at": clock.iso()}})
    return job_id


# ---------- 가짜 실행기 ----------

def fake_render(delay: float = 1.0) -> Callable[..., str]:
    def run(ctx) -> str:
        rev = T.get_timeline(ctx.job_id, ctx.index)["revision"]
        ctx.progress("(데모) 믹스")
        time.sleep(delay)
        ctx.progress(f"(데모) 미리보기 렌더 r{rev}")
        time.sleep(delay)
        out = demo.media(ctx.index) / ctx.job_id / "렌더" / "draft" / "preset-1.mp4"
        if not make_video(out, _label(rev, None), _color(rev)):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(demo.MP4)
        return f"(데모) 미리보기 렌더 r{rev}"
    return run


def _num(text: str, pattern: str) -> Optional[float]:
    m = re.search(pattern, text)
    return float(m.group(1)) if m else None


def demo_instruct(instruction: str, tl: Dict[str, Any]) -> Dict[str, Any]:
    """가짜 해석기: 문장 속 표준 용어 하나 + 숫자(초·%·배속)만 읽는다. 값이 빠지면 패치 엔진이 되묻는다."""
    sys.path.insert(0, str(ROOT))
    from render.patch_ops import TERMS, resolve_term
    text = instruction.replace(" ", "")
    term = next((t for t in sorted(TERMS, key=len, reverse=True) if t.replace(" ", "") in text and TERMS[t] not in
                 ("ab_variant", "patch_decision")), None)
    if term is None:
        return {"status": NEEDS, "questions": ["어떤 편집인지 표준 용어(예: 펀치인, 휴지 삽입, 속도 조절)로 알려 주세요"]}
    op = resolve_term(term)
    item: Dict[str, Any] = {"term": term}
    start = _num(instruction, r"(\d+(?:\.\d+)?)\s*초")
    if start is not None:
        item["start"] = start
    params: Dict[str, Any] = {}
    pct = _num(instruction, r"(\d+(?:\.\d+)?)\s*%")
    if op == "punch_in" and pct is not None:
        params["scale_pct"] = pct
    speed = _num(instruction, r"(\d+(?:\.\d+)?)\s*배속")
    if op == "speed_adjust" and speed is not None:
        params["speed"] = speed
    if params:
        item["params"] = params
    return {"ops": [item]}


def demo_ab_propose(job_id: str, index: Optional[Path]) -> Dict[str, Any]:
    done = {v["variant"] for v in R.ab_list(job_id, index)}
    return {"job_id": job_id, "question": "다른 버전(B)을 생성해 성과 테스트를 해볼까요?",
            "variants": [{"type": k, "available": True, "description": f"(데모) {R.KIND_INFO[k][1]}", "exists": k in done}
                         for k in R.KINDS]}


def demo_ab_create(job_id: str, kind: str, index: Optional[Path], progress: Callable[[str], None]) -> str:
    if kind not in R.KINDS:
        raise JobError(f"알 수 없는 변주: {kind}")
    progress(f"(데모) {kind} B 대본·타임라인 만드는 중")
    time.sleep(1.2)
    tl_a = T.get_timeline(job_id, index)
    tl_b = copy.deepcopy(T.content(tl_a))
    tl_b.update(variant="B", revision=0, patches=[])
    T.init_timeline(job_id, tl_b, index, variant=kind)
    ab = demo.media(index) / job_id / "ab" / kind
    write_json_atomic(ab / "ab_test.json", {"source_job": job_id, "variant": "B", "status": "진행", "created_at": T.now(),
                                            "variation": {"type": kind, "description": f"(데모) {R.KIND_INFO[kind][1]}"},
                                            "timeline": f"media/{job_id}/ab/{kind}/timeline/timeline.json"})
    if not make_video(ab / "렌더" / "draft" / "preset-1.mp4", _label(0, kind), _color(0, kind)):
        (ab / "렌더" / "draft").mkdir(parents=True, exist_ok=True)
        (ab / "렌더" / "draft" / "preset-1.mp4").write_bytes(demo.MP4)
    return f"(데모) B버전 {kind} 만듦"


def demo_render_variant(job_id: str, variant: str, index: Optional[Path], progress: Callable[[str], None]) -> str:
    rev = T.get_timeline(job_id, index, variant)["revision"]
    progress(f"(데모) B 미리보기 렌더 r{rev}")
    time.sleep(1.0)
    out = demo.media(index) / job_id / "ab" / variant / "렌더" / "draft" / "preset-1.mp4"
    if not make_video(out, _label(rev, variant), _color(rev, variant)):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(demo.MP4)
    return f"(데모) B 미리보기 r{rev}"


def fake_hooks() -> Dict[str, Callable[..., Any]]:
    """patcher는 일부러 빠짐 = 진짜 render.patch를 쓴다(타임라인 파일만 바꾸므로 임시 media에서 안전)."""
    return {"instruct": demo_instruct, "ab_propose": demo_ab_propose, "ab_create": demo_ab_create,
            "render_variant": demo_render_variant}
