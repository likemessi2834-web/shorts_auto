"""순차 위자드 데모 (T-20, #95): `python studio/server.py --demo`가 부른다(임시 media만, Claude·TTS·FFmpeg 안 부름).

- seed(index, job_id): demo.seed의 '연출 위자드 중간' job에 미리보기 파일을 더한다
  (효과음 후보 WAV, 배경 스타일 후보 준비 + PNG). 그 밖의 상태는 demo.seed 그대로.
- fake_runners(delay): 위자드 생성 버튼용 가짜 실행기. 진짜와 같은 길(jobs.candidates_ready)로 후보 준비까지 간다.
  진짜에는 없는 생성기(연출 재생성·음성/영상 스타일 바꾸기)도 데모에서는 버튼이 돌도록 채운다.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo  # noqa: E402
import jobs  # noqa: E402
import wizard_flow as WF  # noqa: E402
from job_store import DEFAULT_INDEX, now, write_json_atomic  # noqa: E402

COLORS = [(255, 109, 90), (79, 140, 255), (52, 201, 138), (165, 139, 255)]
OPTIONS = {
    "훅": [("h1", "이거 모르면 또 품절"), ("h2", "재입고 알림, 3초면 끝"), ("h3", "사장님도 몰랐던 재입고 시간")],
    "제목": [("t1", "품절템 재입고 알림 받는 법"), ("t2", "재입고 3초 컷 비법")],
    "상단 캡션": [("c1", "품절템 재입고 꿀팁"), ("c2", "이거 알면 안 놓침")],
    "대본": [("s1", "단정형 3단 구성"), ("s2", "질문형 랭킹 구성")],
    "음성": [("take1", "메인 보이스 1.05배"), ("take2", "메인 보이스 1.0배")],
    "자막 스타일": [("c1", "흰 글자 + 검정 섀도우"), ("c2", "노랑 강조 보색"), ("c3", "파랑 박스")],
    "자막 효과": [("c1", "팝인"), ("c2", "타자기"), ("c3", "스케일 바운스")],
    "효과음": [("c1", "뽁 팝"), ("c2", "휙 스와이프"), ("c3", "띵 알림")],
    "BGM": [("c3", "경쾌한 우쿨렐레 120bpm"), ("c4", "펑키 베이스 110bpm"), ("c1", "잔잔한 피아노")],
    "배경 스타일": [("c1", "블러 확대"), ("c2", "단색 그라데이션"), ("c3", "채널 컬러 카드")],
    "화면 효과": [("c1", "스케일 바운스"), ("c2", "흔들림"), ("c3", "줌 인 펀치")],
    "영상 소스": [("peak", "제품 클로즈업 Peak 3초"), ("end", "포장 개봉 End 2초")],
}
AUDIO = {"음성", "효과음", "BGM"}
IMAGE = {"자막 스타일", "배경 스타일", "화면 효과"}


def _files(step: str, i: int, cid: str, label: str) -> List[Tuple[str, Any]]:
    out: List[Tuple[str, Any]] = [(".json", {"id": cid, "label": label, "element": step, "demo": True})]
    if step == "대본":
        out[0][1]["lines"] = [{"id": "ln_01", "voice": "A", "text": label + " — 첫 줄"},
                              {"id": "ln_02", "voice": "A", "text": "두 번째 줄"}]
    if step in AUDIO:
        out.append((".wav", demo.tiny_wav(440 + 110 * i, 0.6)))
    elif step in IMAGE:
        out.append((".png", demo.tiny_png(COLORS[i % len(COLORS)])))
    elif step == WF.VIDEO:
        out.append((".mp4", demo.MP4))
    return out


def write_candidates(index: Path, job_id: str, step: str, skip: Optional[str] = None) -> Dict[str, str]:
    """후보 파일을 쓰고 후보 준비(1순위 = 첫 후보, skip은 빼고)로. 1순위를 돌려준다."""
    jobs.add_element(job_id, step, index=index)
    folder = jobs.candidates_dir(job_id, step, index)
    folder.mkdir(parents=True, exist_ok=True)
    for p in folder.iterdir():
        if p.is_file():
            p.unlink()
    opts = [o for o in OPTIONS.get(step, [("c1", f"{step} 후보 1"), ("c2", f"{step} 후보 2")]) if o[0] != skip]
    for i, (cid, label) in enumerate(opts):
        for suffix, data in _files(step, i, cid, label):
            p = folder / f"{cid}{suffix}"
            if isinstance(data, bytes):
                p.write_bytes(data)
            else:
                write_json_atomic(p, data)
    pick = {"id": opts[0][0], "label": opts[0][1]}
    jobs.candidates_ready(job_id, step, pick, "(데모) 채널 선호 1순위 + 레퍼런스 상위 패턴", index=index)
    return pick


def seed(index: Path, job_id: str) -> None:
    if Path(index).resolve() == DEFAULT_INDEX.resolve():
        raise ValueError("demo_wizard.seed는 실제 media/에 쓰지 않는다")
    folder = jobs.candidates_dir(job_id, "효과음", index)
    for i, cid in enumerate(("c1", "c2")):
        (folder / f"{cid}.wav").write_bytes(demo.tiny_wav(520 + 180 * i, 0.5))
    write_candidates(index, job_id, "배경 스타일")


def fake_runners(delay: float = 0.8) -> Dict[str, Callable[..., str]]:
    def wait(ctx, msg: str) -> None:
        ctx.progress(msg)
        time.sleep(delay)

    def element(ctx) -> str:
        el = jobs.get_job(ctx.job_id, ctx.index)["elements"].get(ctx.step) or {}
        if el.get("state") == jobs.RESTYLE:
            wait(ctx, f"(데모) {ctx.step} 새 브리프")
            jobs.new_brief(ctx.job_id, ctx.step, index=ctx.index)
        wait(ctx, f"(데모) {ctx.step} 후보 만드는 중")
        skip = ((el.get("preselection") or {}).get("agent_pick") or {}).get("id") if el.get("rejections") else None
        pick = write_candidates(ctx.index, ctx.job_id, ctx.step, skip)
        return f"(데모) {ctx.step} 후보 준비, 1순위 {pick['label']}"

    def plan(ctx) -> str:
        wait(ctx, "(데모) 전개 플랜 만드는 중")
        p = WF.plan_path(ctx.job_id, ctx.index)
        if not p.is_file():
            src = WF.read_source(ctx.job_id, ctx.index) or {}
            write_json_atomic(p, {"version": 1, "job_id": ctx.job_id, "format": "story", "created_at": now(),
                                  "material": {"kind": "inbox", "id": src.get("inbox_id"), "title": src.get("title", "")},
                                  "structure": {"id": "story", "name": "반전 스토리", "reason": "(데모)"}, "beats": []})
        job = jobs.get_job(ctx.job_id, ctx.index)
        for step in ("훅", "제목", "상단 캡션"):
            if (job["elements"].get(step) or {}).get("state", jobs.GENERATING) in (jobs.GENERATING, jobs.REGENERATE):
                write_candidates(ctx.index, ctx.job_id, step)
        return "(데모) 플랜 + 훅·제목·상단 캡션 후보"

    def render(ctx) -> str:
        wait(ctx, "(데모) 믹스")
        wait(ctx, "(데모) 미리보기 렌더")
        out = WF.job_dir(ctx.job_id, ctx.index) / "렌더" / "draft"
        out.mkdir(parents=True, exist_ok=True)
        (out / "preset-1.mp4").write_bytes(demo.MP4)
        return "(데모) 미리보기 렌더 1개(자리표시 파일)"

    names = ["script", "voice", "direction", "direction_regen", "restyle", "voice_restyle", "video_restyle",
             "video_source"]
    return {"plan": plan, "render": render, **{n: element for n in names}}
