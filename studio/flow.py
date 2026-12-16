"""제작 흐름 노드 상태 계산 (#126). 대시보드(GET /dashboard)가 읽는다. 읽기 전용: 새 상태·파일을 만들지 않는다.

노드(순서 고정): 소재 인박스 → 주제 선정 → 대본·훅 → TTS(보이스) → 연출 요소 → 렌더 → 3지선다 승인 → A/B 버전
→ 업로드 → Studio 캡처 → RSI 분석 (→ 점선: RSI가 다음 영상 연출 제안으로 되돌아간다)

상태(STATUSES): 대기 · 진행 · 완료 · 오류 · 준비 중(아직 구현 안 된 단계, 기록이 생기면 바뀐다).
근거는 모두 이미 있는 저장소·파일이다: media/index.json(jobs), media/<job>/ 아래 plan.json·요소 폴더·timeline/·ab/·
렌더/·믹스/·captures/·wizard.json, media/inbox.json, 노드별 첨부·피드백 notes/(#128). 시각은 기록 안의 시각(이력·패치·승인)과 파일 수정 시각에서 뽑는다.
노드 하나를 읽다 실패하면(깨진 JSON 등) 그 노드만 '오류'로 두고 나머지는 계속 계산한다.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captures  # noqa: E402
import feedback  # noqa: E402
import jobs  # noqa: E402
import notes  # noqa: E402
import timeline as T  # noqa: E402
import wizard  # noqa: E402
from job_store import ROOT, JobError, load_index, media_root, read_json  # noqa: E402

WAIT, RUN, DONE, ERR, SOON = "대기", "진행", "완료", "오류", "준비 중"
STATUSES = [WAIT, RUN, DONE, ERR, SOON]
NODES = [("inbox", "소재 인박스"), ("topic", "주제 선정"), ("script", "대본·훅"), ("tts", "TTS(보이스)"),
         ("direction", "연출 요소"), ("render", "렌더"), ("approval", "3지선다 승인"), ("ab", "A/B 버전"),
         ("upload", "업로드"), ("capture", "Studio 캡처"), ("rsi", "RSI 분석")]
EDGES = [{"from": a[0], "to": b[0]} for a, b in zip(NODES, NODES[1:])] + \
        [{"from": "rsi", "to": "direction", "loop": True, "label": "다음 영상 연출 제안"}]
SCRIPT_ELEMENTS = ["훅", "대본", "제목", "상단 캡션"]  # script/store.py ELEMENTS + 대본
VOICE, SOURCE = "음성", "영상 소스"
CHIPS = [("자막", ["자막 스타일", "자막 효과"]), ("SFX", ["효과음"]), ("BGM", ["BGM"]),
         ("배경", ["배경 스타일"]), ("화면효과", ["화면 효과"])]
STYLE_PREFS = ROOT / "prompts" / "knowledge" / "style_preferences.json"


# ---------- 작은 도구 ----------

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _parse(s: Any) -> Optional[datetime]:
    if not isinstance(s, str):
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.astimezone()


def _times(stamps: Iterable[Any], done: bool) -> Dict[str, Any]:
    """기록 시각들 → 시작·마지막 시각, 완료면 걸린 시간(초)."""
    ds = sorted({d for d in (_parse(s) for s in stamps) if d is not None})
    if not ds:
        return {"started_at": None, "updated_at": None, "duration_sec": None}
    return {"started_at": ds[0].isoformat(timespec="seconds"), "updated_at": ds[-1].isoformat(timespec="seconds"),
            "duration_sec": int((ds[-1] - ds[0]).total_seconds()) if done else None}


class Ctx:
    """job 하나를 읽는 동안 쓰는 경로·캐시. 쓰기 메서드는 없다."""

    def __init__(self, job_id: str, index: Optional[Path]):
        self.job_id, self.index = job_id, index
        self.job = jobs.get_job(job_id, index)  # 없으면 JobError(job 없음) → 404
        self.root = media_root(index)
        self.dir = self.root / job_id

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def files(self, folder: Path, pattern: str = "*") -> List[Dict[str, Any]]:
        if not folder.is_dir():
            return []
        out = []
        for p in sorted(folder.glob(pattern)):
            if p.is_file() and not p.name.startswith("."):
                st = p.stat()
                out.append({"path": self.rel(p), "bytes": st.st_size, "mtime": _iso(st.st_mtime)})
        return out

    def file(self, p: Path) -> List[Dict[str, Any]]:
        return self.files(p.parent, p.name) if p.is_file() else []

    def element(self, name: str) -> Optional[Dict[str, Any]]:
        el = self.job["elements"].get(name)
        if el is None:
            return None
        d = jobs.element_dir(self.job_id, name, self.index)
        files = self.files(d, "selected*") + self.files(d / "candidates")
        pre = el.get("preselection") or {}
        stamps = [h.get("at") for h in pre.get("history", [])] + [f["mtime"] for f in files]
        return {"name": name, "state": el["state"], "round": el["round"], "rejections": list(el["rejections"]),
                "selected": el.get("selected"), "agent_pick": pre.get("agent_pick"), "reason": pre.get("reason"),
                "history": list(pre.get("history", [])), "files": files, "stamps": stamps}


def element_status(els: List[Dict[str, Any]]) -> str:
    """요소 묶음의 노드 상태: 스타일 바꾸기 → 오류, 모두 선택 완료 → 완료, 손대지 않음 → 대기, 그 밖 → 진행."""
    if not els:
        return WAIT
    states = [e["state"] for e in els]
    if jobs.RESTYLE in states:
        return ERR
    if all(s == jobs.SELECTED for s in states):
        return DONE
    untouched = all(e["state"] == jobs.GENERATING and not e["rejections"] and not e["history"]
                    and not e["files"] for e in els)
    return WAIT if untouched else RUN


def _elements(ctx: Ctx, names: Iterable[str]) -> List[Dict[str, Any]]:
    return [e for e in (ctx.element(n) for n in names) if e is not None]


def _node(status: str, stamps: Iterable[Any] = (), summary: str = "", **detail: Any) -> Dict[str, Any]:
    return {"status": status, **_times(stamps, status == DONE), "summary": summary, "detail": detail}


def _strip(els: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{k: v for k, v in e.items() if k != "stamps"} for e in els]


def _el_stamps(els: List[Dict[str, Any]]) -> List[Any]:
    return [s for e in els for s in e["stamps"]]


# ---------- 노드별 계산 ----------

def _plan(ctx: Ctx) -> Optional[Dict[str, Any]]:
    return read_json(ctx.dir / "plan.json")


def node_inbox(ctx: Ctx) -> Dict[str, Any]:
    items = (read_json(ctx.root / "inbox.json") or {}).get("items", [])
    plan = _plan(ctx)
    mat = (plan or {}).get("material")
    if mat:
        card = next((i for i in items if mat.get("id") and i.get("id") == mat["id"]), None)
        how = "인박스 카드" if mat.get("kind") == "inbox" else "직접 입력"
        stamps = [card.get("collected_at")] if card else []
        return _node(DONE, stamps, f"{how}: {mat.get('title', '')}", material=mat, card=card,
                     inbox_count=len(items), files=ctx.file(ctx.root / "inbox.json"))
    src = read_json(ctx.dir / "source.json")  # 위자드 소재 단계가 고른 카드(#95), 플랜 전
    if src:
        card = next((i for i in items if i.get("id") == src.get("inbox_id")), None)
        return _node(DONE, [src.get("picked_at")], f"인박스 카드: {src.get('title', '')} (플랜 전)", source=src,
                     card=card, inbox_count=len(items), files=ctx.file(ctx.dir / "source.json"))
    return _node(WAIT, [], f"인박스 카드 {len(items)}개", inbox_count=len(items),
                 files=ctx.file(ctx.root / "inbox.json"))


def node_topic(ctx: Ctx) -> Dict[str, Any]:
    plan = _plan(ctx)
    if not plan:
        return _node(WAIT, [], "plan.json 없음")
    st = plan.get("structure") or {}
    files = ctx.file(ctx.dir / "plan.json")
    return _node(DONE, [plan.get("created_at")] + [f["mtime"] for f in files],
                 f"{plan.get('format', '?')} · {st.get('name', '?')}", format=plan.get("format"),
                 structure={k: st.get(k) for k in ("id", "name", "reason")},
                 topic=(plan.get("persona_bundle") or {}).get("topic"),
                 beats=[{k: b.get(k) for k in ("order", "id", "name", "start_s", "end_s")} for b in plan.get("beats", [])],
                 files=files)


def node_script(ctx: Ctx) -> Dict[str, Any]:
    els = _elements(ctx, SCRIPT_ELEMENTS)
    done = sum(e["state"] == jobs.SELECTED for e in els)
    return _node(element_status(els), _el_stamps(els), f"선택 {done}/{len(els)}", elements=_strip(els))


def node_tts(ctx: Ctx) -> Dict[str, Any]:
    els = _elements(ctx, [VOICE])
    vdir = jobs.element_dir(ctx.job_id, VOICE, ctx.index)
    inputs = ctx.files(jobs.element_dir(ctx.job_id, "대본", ctx.index), "selected.tts.json")
    align = ctx.file(vdir / "alignment.json")
    status = element_status(els)
    summary = {DONE: "보이스 선택 완료" + (" · 정렬 완료" if align else " · 정렬 전")}.get(status, els[0]["state"] if els else "음성 요소 없음")
    return _node(status, _el_stamps(els) + [f["mtime"] for f in align], summary, elements=_strip(els),
                 tts_input=inputs, alignment=align)


def direction_names(job: Dict[str, Any]) -> List[str]:
    """위자드 단계(연출 요소) 중 대본 쪽 확장 요소(제목·상단 캡션)는 뺀다."""
    return [n for n in wizard.steps(job) if n not in SCRIPT_ELEMENTS]


def node_direction(ctx: Ctx) -> Dict[str, Any]:
    names = direction_names(ctx.job)
    els = _elements(ctx, names)
    by = {e["name"]: e for e in els}
    grouped = [n for _, ns in CHIPS for n in ns]
    chips = [{"label": label, "elements": [n for n in ns if n in by],
              "status": element_status([by[n] for n in ns if n in by])}
             for label, ns in CHIPS if any(n in by for n in ns)]
    chips += [{"label": n, "elements": [n], "status": element_status([by[n]])} for n in names if n not in grouped]
    wiz = wizard.get_wizard(ctx.job_id, ctx.index)
    wfile = ctx.file(wizard.wizard_path(ctx.job_id, ctx.index))
    done = sum(e["state"] == jobs.SELECTED for e in els)
    return _node(element_status(els), _el_stamps(els) + [f["mtime"] for f in wfile],
                 f"선택 {done}/{len(els)} · 위자드 {wiz['current'] or '-'}", chips=chips,
                 wizard={"current": wiz["current"], "position": wiz["position"], "total": wiz["total"]},
                 elements=_strip(els), files=wfile)


def node_render(ctx: Ctx) -> Dict[str, Any]:
    rdir, mdir = ctx.dir / "렌더", ctx.dir / "믹스"
    finals = ctx.files(rdir, "*.mp4")
    drafts = ctx.files(rdir / "draft", "*.mp4")
    files = finals + ctx.files(rdir, "*.json") + ctx.files(rdir, "*.png") + drafts + \
        ctx.files(rdir / "draft", "*.json") + ctx.files(mdir)
    src = _elements(ctx, [SOURCE])
    if finals:
        status, summary = DONE, f"렌더 {len(finals)}개 (" + ", ".join(Path(f["path"]).stem for f in finals) + ")"
    elif drafts or ctx.files(mdir):
        status, summary = RUN, "미리보기·믹스만 있음"
    else:
        status, summary = WAIT, "렌더 파일 없음"
    return _node(status, [f["mtime"] for f in files], summary, files=files, source=_strip(src))


def _timeline_summary(tl: Dict[str, Any]) -> Dict[str, Any]:
    counts = {s: 0 for s in (T.PENDING, T.APPROVED, T.REVISED, T.REJECTED)}
    for p in tl["patches"]:
        counts[p["status"]] = counts.get(p["status"], 0) + 1
    return {"revision": tl["revision"], "approved_revision": tl.get("approved_revision"),
            "approved_at": tl.get("approved_at"), "counts": counts, "patches": tl["patches"],
            "rollbacks": tl.get("rollbacks", []), "lineage": T.lineage(tl)}


def _timeline_status(tl: Dict[str, Any]) -> str:
    if tl.get("approved_revision") is not None and tl["approved_revision"] == tl["revision"] \
            and not any(p["status"] == T.PENDING for p in tl["patches"]):
        return DONE
    return RUN


def _timeline_stamps(tl: Dict[str, Any], files: List[Dict[str, Any]]) -> List[Any]:
    return [f["mtime"] for f in files[:1]] + [p.get(k) for p in tl["patches"] for k in ("created_at", "decided_at")] \
        + [r.get("at") for r in tl.get("rollbacks", [])] + [tl.get("approved_at")]


def node_approval(ctx: Ctx, variant: Optional[str] = None) -> Dict[str, Any]:
    tdir = T.timeline_dir(ctx.job_id, ctx.index, variant)
    tl = read_json(tdir / "timeline.json")
    if tl is None:
        return _node(WAIT, [], "타임라인 없음")
    files = ctx.files(tdir / "snapshots", "0.json") + ctx.file(tdir / "timeline.json")
    s = _timeline_summary(tl)
    pend = s["counts"][T.PENDING]
    status = _timeline_status(tl)
    if status == DONE:
        summary = f"최종 승인 r{tl['revision']}"
    elif pend:
        summary = "대기 패치 결정 필요"
    elif s["approved_revision"] is not None:
        summary = f"승인 r{s['approved_revision']} 이후 r{tl['revision']}로 바뀜 · 재승인 필요"
    else:
        summary = f"r{tl['revision']} 검토 중"
    return _node(status, _timeline_stamps(tl, files), summary, timeline=s,
                 files=files + ctx.files(tdir / "snapshots"))


def ab_variants(ctx: Ctx) -> List[str]:
    adir = ctx.dir / "ab"
    if not adir.is_dir():
        return []
    return sorted(p.name for p in adir.iterdir() if p.is_dir() and T._VARIANT.fullmatch(p.name))


def node_ab(ctx: Ctx) -> Dict[str, Any]:
    out, stamps, states = [], [], []
    for v in ab_variants(ctx):
        vdir = ctx.dir / "ab" / v
        rec = read_json(vdir / "ab_test.json")
        tl = read_json(T.timeline_dir(ctx.job_id, ctx.index, v) / "timeline.json")
        files = ctx.files(vdir) + ctx.files(vdir / "timeline")
        st = _timeline_status(tl) if tl else RUN
        states.append(st)
        stamps += [f["mtime"] for f in ctx.files(vdir)] + ([rec.get("created_at")] if rec else []) + \
            (_timeline_stamps(tl, []) if tl else [])
        out.append({"variant": v, "status": st, "record": rec, "timeline": _timeline_summary(tl) if tl else None,
                    "files": files})
    if not out:
        return _node(WAIT, [], "B버전 없음", variants=[])
    status = DONE if all(s == DONE for s in states) else RUN
    return _node(status, stamps, ", ".join(f"{o['variant']}({o['status']})" for o in out), variants=out)


def node_upload(ctx: Ctx) -> Dict[str, Any]:
    if ctx.job["status"] == jobs.DONE:
        return _node(DONE, [], "job 완료(업로드 끝)", note="media/index.json status=완료")
    return _node(SOON, [], "업로드 기록 연결 전", note="youtube-publisher 업로드 기록은 T-23 이후 연결")


def node_capture(ctx: Ctx) -> Dict[str, Any]:
    cdir = captures.captures_dir(ctx.job_id, ctx.index)
    files = [f for f in ctx.files(cdir) if Path(f["path"]).suffix in (".png", ".jpg", ".webp")]
    if files:
        return _node(DONE, [f["mtime"] for f in files], f"캡처 {len(files)}장", files=files)
    return _node(WAIT, [], "캡처 없음", files=[])


def node_rsi(ctx: Ctx) -> Dict[str, Any]:
    actions: Dict[str, int] = {}
    reasons = []
    for name, el in ctx.job["elements"].items():
        for h in (el.get("preselection") or {}).get("history", []):
            actions[h["action"]] = actions.get(h["action"], 0) + 1
        reasons += [{"element": name, "reason": r} for r in el["rejections"]]
    results = []
    for v in ab_variants(ctx):
        rec = read_json(ctx.dir / "ab" / v / "ab_test.json") or {}
        if rec.get("results"):
            results.append({"variant": v, **rec["results"]})
    prefs = {"path": STYLE_PREFS.relative_to(ROOT).as_posix(), "exists": STYLE_PREFS.is_file()}
    learn = f"학습 데이터: 수락 {actions.get(jobs.ACCEPT, 0)} · 교체 {actions.get(jobs.REPLACE, 0)} · " \
            f"반려 {actions.get(jobs.REJECT, 0)}"
    detail = dict(preselection_actions=actions, rejections=reasons, ab_results=results, style_preferences=prefs,
                  note="RSI 분석·style_preferences 반영은 T-23 이후 연결")
    if results:
        return _node(DONE, [r.get("a", {}).get("captured_at") for r in results], f"A/B 결과 {len(results)}건 · {learn}",
                     **detail)
    return _node(SOON, [], learn, **detail)


BUILDERS: Dict[str, Callable[[Ctx], Dict[str, Any]]] = {
    "inbox": node_inbox, "topic": node_topic, "script": node_script, "tts": node_tts, "direction": node_direction,
    "render": node_render, "approval": node_approval, "ab": node_ab, "upload": node_upload,
    "capture": node_capture, "rsi": node_rsi}


def current_node(nodes: List[Dict[str, Any]]) -> Optional[str]:
    """job이 지금 머문 노드: 첫 오류·진행 → 없으면 첫 대기 → 모두 끝났으면 마지막 완료."""
    for want in ((ERR, RUN), (WAIT,)):
        for n in nodes:
            if n["status"] in want:
                return n["id"]
    done = [n for n in nodes if n["status"] == DONE]
    return done[-1]["id"] if done else None


def attach_notes(job_id: str, index: Optional[Path], nodes: List[Dict[str, Any]]) -> None:
    """노드마다 첨부·피드백(#128)과 배지 개수. 메모 파일이 깨져도 흐름 상태는 그대로 둔다."""
    try:
        atts, fbs, err = notes.list_attachments(job_id, None, index), feedback.list_feedback(job_id, index=index), None
    except (JobError, OSError, ValueError) as e:
        atts, fbs, err = [], [], f"메모 읽기 실패: {type(e).__name__}"
    for n in nodes:
        a = [x for x in atts if x.get("stage") == n["id"]]
        f = [x for x in fbs if x.get("stage") == n["id"]]
        u = [x for x in f if x.get("author") != "supervisor"]  # 감독 판정(#129)은 사용자 피드백 배지에 넣지 않는다
        n["notes"] = {"attachments": a, "feedback": f, "error": err, "counts": {
            "attachments": len(a), "feedback": len(u), "feedback_open": sum(x["status"] == feedback.OPEN for x in u)}}


def job_flow(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    ctx = Ctx(job_id, index)
    nodes = []
    for nid, label in NODES:
        try:
            node = BUILDERS[nid](ctx)
        except (JobError, OSError, ValueError, KeyError, TypeError) as e:
            node = _node(ERR, [], f"읽기 실패: {type(e).__name__}", error=str(e))
        nodes.append({"id": nid, "label": label, **node})
    attach_notes(job_id, index, nodes)
    return {"job_id": job_id, "channel": ctx.job["channel"], "date": job_id[-10:], "status": ctx.job["status"],
            "current": current_node(nodes), "nodes": nodes, "edges": EDGES}


def overview(index: Optional[Path] = None, limit: int = 20) -> Dict[str, Any]:
    """최근 job(날짜 내림차순 limit개)이 노드마다 어떤 상태로 몇 개 있는지, 지금 어느 노드에 머무는지."""
    ids = sorted(load_index(index), key=lambda j: (j[-10:], j), reverse=True)[:max(limit, 0)]
    counts = {nid: {s: 0 for s in STATUSES} for nid, _ in NODES}
    fb_open = {nid: 0 for nid, _ in NODES}
    here: Dict[str, List[str]] = {nid: [] for nid, _ in NODES}
    out_jobs = []
    for j in ids:
        f = job_flow(j, index)
        for n in f["nodes"]:
            counts[n["id"]][n["status"]] += 1
            fb_open[n["id"]] += n["notes"]["counts"]["feedback_open"]
        if f["current"]:
            here[f["current"]].append(j)
        cur = next((n for n in f["nodes"] if n["id"] == f["current"]), None)
        out_jobs.append({"id": j, "channel": f["channel"], "date": f["date"], "status": f["status"],
                         "current": f["current"], "current_status": cur["status"] if cur else None,
                         "statuses": {n["id"]: n["status"] for n in f["nodes"]},
                         "feedback_open": sum(n["notes"]["counts"]["feedback_open"] for n in f["nodes"])})
    nodes = [{"id": nid, "label": label, "counts": counts[nid], "here": here[nid], "feedback_open": fb_open[nid]}
             for nid, label in NODES]
    return {"total": len(out_jobs), "jobs": out_jobs, "nodes": nodes, "edges": EDGES,
            "feedback_open": sum(fb_open.values())}
