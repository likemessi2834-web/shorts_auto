"""전체 순차 위자드 단계·이동 규칙·재확인 표시 (T-20, #95). HTTP는 api_wizard.py, 생성 실행은 wizard_run.py.

단계(순서 고정, 연출 요소는 job에 있는 것 전부, 제목·상단 캡션은 기획이 만든 뒤에):
    소재 → 기획 → 훅 → 제목 → 상단 캡션 → 대본 → 음성 → 자막 스타일 … 화면 효과(+새로 발굴된 연출 요소)
    → 영상 소스(건너뛸 수 있음: 없으면 렌더가 채널 이미지로 대신) → 렌더
- 요소 단계의 상태는 media/index.json(jobs.py)이 정본. 소재·기획·렌더는 요소가 아니라 파일로 본다:
  소재 = media/<job>/source.json(인박스 카드 연결, studio 소유) 또는 plan.json material, 기획 = plan.json,
  렌더 = 렌더/*.mp4 또는 렌더/draft/*.mp4.
- 이동: 뒤로는 언제나 된다. 앞으로는 앞 단계가 모두 끝난(선택 완료·파일 있음) 첫 단계까지만(건너뛰기 409).
- 앞 단계 선택을 바꾸면(다시 고르기 뒤 다른 후보, 다른 소재, 기획 다시 만들기) 뒤 단계 중 이미 진행된 것만
  wizard.json "stale"에 '다시 확인'으로 기록한다. 자동으로 다시 생성하지 않는다. 그 단계를 다시 고르거나
  다시 생성하거나 '확인함'(recheck)을 누르면 지운다.
- 수락/교체/반려 이력은 jobs.select·reject_all이 preselection.history에 남긴다(RSI 입력, T-23).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
import wizard  # noqa: E402
from job_store import JobError, media_root, now, read_json, write_json_atomic  # noqa: E402

SOURCE, PLAN, RENDER = "소재", "기획", "렌더"
TEXT_STEPS = ["훅", "제목", "상단 캡션", "대본"]
VOICE, VIDEO = "음성", "영상 소스"
OPTIONAL = {VIDEO}
SUBTITLE = ["자막 스타일", "자막 효과"]
GROUPS = {SOURCE: "소재", PLAN: "기획/포맷", "훅": "훅·대본", "제목": "훅·대본", "상단 캡션": "훅·대본",
          "대본": "훅·대본", VOICE: "음성", VIDEO: "영상 소스", RENDER: "렌더"}
# 바뀐 단계 → 다시 확인할 뒤 단계(최소). 연출 요소·영상 소스는 렌더만.
UPSTREAM_ALL = [PLAN, *TEXT_STEPS, VOICE, RENDER]
DEPENDS: Dict[str, List[str]] = {
    SOURCE: UPSTREAM_ALL, PLAN: [*TEXT_STEPS, VOICE, RENDER], "훅": ["대본", VOICE, RENDER], "제목": [],
    "상단 캡션": [RENDER], "대본": [VOICE, *SUBTITLE, RENDER], VOICE: [RENDER], RENDER: [],
}
KINDS = {"audio": (".wav", ".mp3", ".m4a", ".ogg"), "video": (".mp4", ".webm", ".mov"),
         "image": (".png", ".jpg", ".jpeg", ".webp"), "text": (".json", ".txt", ".md", ".ass", ".srt")}
PREVIEW_BYTES = 6000


# ---------- 경로 ----------

def job_dir(job_id: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id


def source_path(job_id: str, index: Optional[Path] = None) -> Path:
    return job_dir(job_id, index) / "source.json"


def read_source(job_id: str, index: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    return read_json(source_path(job_id, index))


def write_source(job_id: str, card: Dict[str, Any], index: Optional[Path] = None) -> Dict[str, Any]:
    """인박스 카드 → media/<job>/source.json {inbox_id, title, url, picked_at}. job 스키마(잠금)는 그대로."""
    rec = {"inbox_id": card["id"], "title": card.get("title") or card["id"], "url": card.get("url") or "",
           "picked_at": now()}
    write_json_atomic(source_path(job_id, index), rec)
    return rec


def plan_path(job_id: str, index: Optional[Path] = None) -> Path:
    return job_dir(job_id, index) / "plan.json"


def render_files(job_id: str, index: Optional[Path] = None) -> List[Path]:
    d = job_dir(job_id, index) / "렌더"
    return sorted([*d.glob("*.mp4"), *(d / "draft").glob("*.mp4")]) if d.is_dir() else []


# ---------- 단계 ----------

def step_names(job: Dict[str, Any]) -> List[str]:
    """제목·상단 캡션은 기획(script.engine.plan)이 요소를 만든 뒤에만 단계가 된다(훅·대본은 기본 요소라 늘 있다)."""
    direction = [n for n in wizard.steps(job) if n not in TEXT_STEPS]
    text = [n for n in TEXT_STEPS if n in job["elements"]]
    return [SOURCE, PLAN, *text, VOICE, *direction, VIDEO, RENDER]


def dependents(step: str) -> List[str]:
    return DEPENDS.get(step, [RENDER])


def _virtual_done(job_id: str, step: str, index: Optional[Path]) -> bool:
    if step == SOURCE:
        return bool(read_source(job_id, index) or (read_json(plan_path(job_id, index)) or {}).get("material"))
    if step == PLAN:
        return plan_path(job_id, index).is_file()
    return bool(render_files(job_id, index))


def step_state(job_id: str, job: Dict[str, Any], step: str, index: Optional[Path]) -> Dict[str, Any]:
    """{kind, state, done}. 요소가 아직 없으면(제목·상단 캡션은 기획 뒤에 생긴다) state None."""
    if step in (SOURCE, PLAN, RENDER):
        done = _virtual_done(job_id, step, index)
        return {"kind": "virtual", "state": "완료" if done else "대기", "done": done}
    el = job["elements"].get(step)
    state = el["state"] if el else None
    return {"kind": "element", "state": state, "done": state == jobs.SELECTED}


def overview(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """단계 목록(상태·잠금·재확인) + 현재 단계. 현재 = 저장한 단계(잠기지 않았으면) 또는 아직 안 끝난 첫 단계."""
    job = jobs.get_job(job_id, index)
    names = step_names(job)
    saved = wizard.read_state(job_id, index)
    stale, reopened = saved.get("stale") or {}, saved.get("reopened") or {}
    out, reach = [], None
    for i, n in enumerate(names):
        s = step_state(job_id, job, n, index)
        passable = s["done"] or n in OPTIONAL
        el = job["elements"].get(n) or {}
        pre = el.get("preselection") or {}
        out.append({"step": n, "group": GROUPS.get(n, "연출"), **s, "optional": n in OPTIONAL,
                    "locked": reach is not None, "stale": stale.get(n), "reopened_from": reopened.get(n),
                    "round": el.get("round", 0), "selected": el.get("selected"), "agent_pick": pre.get("agent_pick")})
        if reach is None and not passable:
            reach = i
    reach = len(names) - 1 if reach is None else reach
    cur = saved.get("step")
    if cur not in names or names.index(cur) > reach:
        cur = names[reach]
    return {"job_id": job_id, "channel": job["channel"], "status": job["status"], "steps": out, "current": cur,
            "position": names.index(cur), "total": len(names), "reach": names[reach]}


def _check_step(ov: Dict[str, Any], step: str) -> Dict[str, Any]:
    s = next((x for x in ov["steps"] if x["step"] == step), None)
    if s is None:
        raise JobError(f"위자드 단계가 아님: {step!r} (가능: {', '.join(x['step'] for x in ov['steps'])})")
    return s


def go(job_id: str, step: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """뒤로는 언제나, 앞으로는 reach까지만. 완료된 job은 409."""
    ov = overview(job_id, index)
    if ov["status"] == jobs.DONE:
        raise JobError(f"{job_id}: 완료된 job은 바꿀 수 없음")
    if _check_step(ov, step)["locked"]:
        raise JobError(f"건너뛰기 불가: {step} 앞 단계({ov['reach']})를 먼저 끝내야 함")
    wizard.update_state(job_id, index, step=step)
    return overview(job_id, index)


def _next_step(job_id: str, step: str, index: Optional[Path]) -> None:
    """고르고 나면 다음 단계로. 그 단계가 잠겨 있으면 overview가 갈 수 있는 곳(reach)으로 당긴다."""
    names = step_names(jobs.get_job(job_id, index))
    wizard.update_state(job_id, index, step=names[min(names.index(step) + 1, len(names) - 1)])


# ---------- 재확인 표시 ----------

def mark_stale(job_id: str, changed: str, index: Optional[Path] = None) -> List[str]:
    """changed가 바뀌었다 → 뒤 단계 중 이미 진행된 것(끝났거나 후보가 있음)을 다시 확인으로. 표시한 단계 목록."""
    job = jobs.get_job(job_id, index)
    names = step_names(job)
    state = wizard.read_state(job_id, index)
    stale = dict(state.get("stale") or {})
    marked = []
    for d in dependents(changed):
        if d not in names:
            continue
        s = step_state(job_id, job, d, index)
        if s["done"] or s["state"] in (jobs.READY, jobs.REGENERATE, jobs.RESTYLE):
            stale[d] = {"because": changed, "at": now()}
            marked.append(d)
    if marked:
        wizard.update_state(job_id, index, stale=stale)
    return marked


def clear_stale(job_id: str, step: str, index: Optional[Path] = None) -> None:
    state = wizard.read_state(job_id, index)
    stale = dict(state.get("stale") or {})
    if stale.pop(step, None) is not None:
        wizard.update_state(job_id, index, stale=stale or None)


# ---------- 고르기·반려·다시 고르기 ----------

def _element_step(ov: Dict[str, Any], step: str) -> Dict[str, Any]:
    s = _check_step(ov, step)
    if s["kind"] != "element":
        raise JobError(f"{step}은(는) 후보를 고르는 단계가 아님")
    if s["locked"]:
        raise JobError(f"건너뛰기 불가: {step} 앞 단계({ov['reach']})를 먼저 끝내야 함")
    if s["state"] is None:
        raise JobError(f"요소 없음: {step} (아직 생성 전)")
    return s


def choose(job_id: str, step: str, cid: Optional[str] = None, index: Optional[Path] = None) -> Dict[str, Any]:
    """cid 없음 = 에이전트 1순위 수락, cid = 그 후보로 교체. 이력은 jobs.select가 남긴다."""
    ov = overview(job_id, index)
    s = _element_step(ov, step)
    pick = s["agent_pick"]
    if cid is None:
        if s["state"] != jobs.READY or not pick:
            raise JobError(f"{step}: 수락할 에이전트 1순위가 없음 — 후보 중에서 골라 주세요")
        cid = pick["id"]
    cands = {c["id"]: c for c in candidates(job_id, step, index)}
    if s["state"] == jobs.READY and cid not in cands:
        raise JobError(f"{step}: 후보에 없는 id {cid!r} (가능: {', '.join(cands)})")
    label = pick["label"] if pick and pick["id"] == cid else (cands[cid]["label"] if cid in cands else cid)
    el = jobs.select(job_id, step, {"id": cid, "label": label}, index)
    prev = (wizard.read_state(job_id, index).get("reopened") or {}).get(step)
    marked = mark_stale(job_id, step, index) if prev and prev.get("id") != cid else []
    _forget(job_id, step, index)
    _next_step(job_id, step, index)
    return {"element": el, "stale_marked": marked}


def _forget(job_id: str, step: str, index: Optional[Path]) -> None:
    state = wizard.read_state(job_id, index)
    reopened = dict(state.get("reopened") or {})
    reopened.pop(step, None)
    stale = dict(state.get("stale") or {})
    stale.pop(step, None)
    wizard.update_state(job_id, index, reopened=reopened or None, stale=stale or None)


def reject(job_id: str, step: str, reason: str, index: Optional[Path] = None) -> Dict[str, Any]:
    _element_step(overview(job_id, index), step)
    el = jobs.reject_all(job_id, step, reason, index)
    return {"element": el, "restyle": el["state"] == jobs.RESTYLE}


def reopen(job_id: str, step: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """선택 완료 요소를 다시 고르기: 이전 선택을 wizard.json reopened에 적고 생성 중으로. 현재 단계도 거기로."""
    ov = overview(job_id, index)
    s = _element_step(ov, step)
    if s["state"] != jobs.SELECTED:
        raise JobError(f"잘못된 전이: {step}이(가) '{s['state']}' 상태라 다시 고르기 불가 (선택 완료만)")
    state = wizard.read_state(job_id, index)
    reopened = dict(state.get("reopened") or {})
    reopened[step] = s["selected"]
    el = jobs.reopen(job_id, step, index)
    wizard.update_state(job_id, index, reopened=reopened, step=step)
    return {"element": el, "previous": s["selected"]}


# ---------- 후보·상세 ----------

def file_kind(name: str) -> str:
    low = name.lower()
    return next((k for k, exts in KINDS.items() if low.endswith(exts)), "file")


def file_url(job_id: str, rel: str) -> str:
    return f"/jobs/{quote(job_id)}/wizard/file?path={quote(rel)}"


def _files(job_id: str, paths: List[Path], index: Optional[Path]) -> List[Dict[str, Any]]:
    base = job_dir(job_id, index)
    out = []
    for p in paths:
        rel = p.relative_to(base).as_posix()
        out.append({"name": p.name, "path": rel, "kind": file_kind(p.name), "bytes": p.stat().st_size,
                    "url": file_url(job_id, rel)})
    return out


def _preview(p: Path) -> Any:
    try:
        raw = p.read_bytes()[:PREVIEW_BYTES + 1]
        if p.suffix == ".json" and len(raw) <= PREVIEW_BYTES:
            import json
            return json.loads(raw.decode("utf-8"))
        text = raw.decode("utf-8", errors="replace")
        return text[:PREVIEW_BYTES] + ("…" if len(raw) > PREVIEW_BYTES else "")
    except (OSError, ValueError):
        return None


def label_of(data: Any, cid: str) -> str:
    if isinstance(data, dict):
        for k in ("label", "text", "name", "title"):
            if isinstance(data.get(k), str) and data[k].strip():
                return data[k].strip()[:80]
        lines = data.get("lines")
        if isinstance(lines, list) and lines and isinstance(lines[0], dict) and lines[0].get("text"):
            return str(lines[0]["text"])[:40] + f" ({len(lines)}줄)"
    return cid


def candidates(job_id: str, step: str, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    """candidates/<id>.<확장자>를 id별로 묶는다. 1순위가 맨 앞."""
    folder = jobs.candidates_dir(job_id, step, index)
    if not folder.is_dir():
        return []
    groups: Dict[str, List[Path]] = {}
    for p in sorted(folder.iterdir()):
        if p.is_file() and not p.name.startswith("."):
            groups.setdefault(p.name.split(".", 1)[0], []).append(p)
    el = jobs.get_job(job_id, index)["elements"].get(step) or {}
    pick = (el.get("preselection") or {}).get("agent_pick") or {}
    out = []
    for cid, paths in groups.items():
        main = next((p for p in paths if p.name == f"{cid}.json"), None)
        data = _preview(main) if main else None
        label = pick["label"] if pick.get("id") == cid else label_of(data, cid)
        out.append({"id": cid, "label": label, "agent_pick": pick.get("id") == cid, "data": data,
                    "files": _files(job_id, paths, index)})
    out.sort(key=lambda c: (not c["agent_pick"], c["id"]))
    return out


def detail(job_id: str, step: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """한 단계 화면에 필요한 것: 상태 + 1순위·이유 + 후보(파일 미리보기) + 선택 파일 + 이력."""
    ov = overview(job_id, index)
    s = dict(_check_step(ov, step))
    job = jobs.get_job(job_id, index)
    if s["kind"] == "element":
        el = job["elements"].get(step) or {}
        pre = el.get("preselection") or {}
        d = jobs.element_dir(job_id, step, index)
        s.update(reason=pre.get("reason"), history=list(pre.get("history", [])),
                 rejections=list(el.get("rejections", [])), candidates=candidates(job_id, step, index),
                 selected_files=_files(job_id, sorted(d.glob("selected*")) if d.is_dir() else [], index),
                 max_round=jobs.MAX_ROUND)
    elif step == SOURCE:
        plan = read_json(plan_path(job_id, index)) or {}
        items = (read_json(media_root(index) / "inbox.json") or {}).get("items", [])
        items = sorted(items, key=lambda i: i.get("collected_at") or "", reverse=True)[:30]
        s.update(source=read_source(job_id, index), material=plan.get("material"),
                 inbox=[{k: i.get(k) for k in ("id", "source", "title", "url", "keywords", "collected_at")} for i in items])
    elif step == PLAN:
        plan = read_json(plan_path(job_id, index))
        s.update(plan=None if plan is None else {k: plan.get(k) for k in
                                                 ("format", "structure", "beats", "material", "created_at", "persona_bundle")})
    else:
        s.update(files=_files(job_id, render_files(job_id, index), index))
    return {"overview": ov, "step": s}
