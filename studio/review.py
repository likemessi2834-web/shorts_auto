"""9:16 프리뷰·3지선다 검토 화면의 로직 (T-21, #137, PRD UI 3번 최종 단계). HTTP는 api_review.py, 화면은 static/review/.

패치·승인·거부·Rollback 규칙의 정본은 timeline.py(T-05)다. 여기서는 그 위에 검토 화면이 더 필요한 것만 둔다.
- 상태(state): 최신 렌더 영상, 타임라인 요약, 대기 패치의 변경 요약(diff), 되돌릴 지점, Revoke 가능 여부, B버전 목록.
- 승인(approve): 대기 패치가 있으면 그 패치를 승인, 없으면 최종 승인. 직전·직후 판을 Revoke 기록에 남긴다.
- Revoke(승인 취소): 마지막 승인을 한 글자도 다르지 않게 되돌린다. 그 사이 다른 결정이 있었으면 불가.
    패치 승인 취소 → 패치 상태가 '대기'로(내용·리비전·최종 승인 필드 그대로 승인 직전 판)
    최종 승인 취소 → approved_revision·approved_at이 승인 직전 값(없었으면 없음)으로
  기록: media/<job>/review/undo-<A|변주>.json (승인 직전 판 before + 직후 판 after, 최대 UNDO_MAX개).
  현재 timeline.json == 기록의 after일 때만 쓴다(timeline.restore_exact). B버전(A/B) 만들기는 Revoke 대상이 아니다.
- 거부(reject): 대기 패치는 Revoke(base 판 복원) 또는 고른 지점으로 Rollback, 패치가 없으면 고른 지점으로 Rollback.
- 미리보기 기록: media/<job>/review/preview-<A|변주>.json {revision, rendered_at, file}. 렌더가 끝날 때마다 직전 렌더를
  review/before-<A|변주>.mp4로 옮겨 두어 수정 전/후를 나란히 볼 수 있다. 영상이 타임라인보다 옛 판이면 stale.
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback_loop as FL  # noqa: E402
import timeline as T  # noqa: E402
from job_store import SCHEMAS, JobError, media_root, now, read_json, write_json_atomic  # noqa: E402

UNDO_MAX = 20
KINDS = ("ranking_order", "narrative_structure", "hook_swap")
KIND_INFO = {"ranking_order": ("랭킹 순서 바꾸기", "카운트다운 순서를 뒤집어 1위를 먼저 보여 줘 봅니다."),
             "narrative_structure": ("전개 구조 바꾸기", "결론(또는 선정 기준)을 훅 바로 뒤로 당겨 구성을 다르게 합니다."),
             "hook_swap": ("훅 바꾸기", "첫 2초 훅만 다음 순위 후보로 바꿉니다.")}
_TITLES: Dict[str, str] = {}


def op_title(op: str) -> str:
    if not _TITLES:
        s = json.loads((SCHEMAS / "timeline.schema.json").read_text(encoding="utf-8"))
        _TITLES.update({o["const"]: o.get("title", o["const"]) for o in s["$defs"]["op"]["oneOf"]})
    return _TITLES.get(op, op)


def tag(variant: Optional[str]) -> str:
    return "A" if T.check_variant(variant) is None else variant


def base_dir(job_id: str, index: Optional[Path], variant: Optional[str]) -> Path:
    d = media_root(index) / job_id
    return d if T.check_variant(variant) is None else d / "ab" / variant


def review_dir(job_id: str, index: Optional[Path] = None) -> Path:
    return media_root(index) / job_id / "review"


def pending(tl: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return next((p for p in tl["patches"] if p["status"] == T.PENDING), None)


# ---------- 최신 렌더·미리보기 기록 ----------

def latest_render(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Optional[Path]:
    d = base_dir(job_id, index, variant) / "렌더"
    files = [p for p in [*d.glob("*.mp4"), *(d / "draft").glob("*.mp4")] if p.is_file() and not p.name.startswith(".")]
    return max(files, key=lambda p: (p.stat().st_mtime_ns, p.name)) if files else None


def before_path(job_id: str, index: Optional[Path], variant: Optional[str]) -> Path:
    return review_dir(job_id, index) / f"before-{tag(variant)}.mp4"


def preview_path(job_id: str, index: Optional[Path], variant: Optional[str]) -> Path:
    return review_dir(job_id, index) / f"preview-{tag(variant)}.json"


def with_preview_record(job_id: str, index: Optional[Path], variant: Optional[str], run: Callable[[], Any]) -> Any:
    """렌더 실행(run) 앞뒤로: 직전 렌더를 before로 옮겨 두고, 끝나면 '이 영상은 리비전 N 기준'을 기록한다."""
    try:
        rev = T.get_timeline(job_id, index, variant)["revision"]
    except JobError:
        return run()  # 타임라인이 없으면 검토 대상이 아님: 기록 없이 렌더만
    prev, prev_rec = latest_render(job_id, index, variant), read_json(preview_path(job_id, index, variant)) or {}
    if prev:
        before_path(job_id, index, variant).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prev, before_path(job_id, index, variant))
    out = run()
    rec: Dict[str, Any] = {"revision": rev, "rendered_at": now()}
    if prev:
        rec["before"] = {"revision": prev_rec.get("revision"), "rendered_at": prev_rec.get("rendered_at")}
    write_json_atomic(preview_path(job_id, index, variant), rec)
    return out


def video_info(job_id: str, tl: Dict[str, Any], index: Optional[Path], variant: Optional[str]) -> Dict[str, Any]:
    f = latest_render(job_id, index, variant)
    rec = read_json(preview_path(job_id, index, variant)) or {}
    q = "" if variant is None else f"&variant={variant}"
    url = f"/jobs/{job_id}/review/video?which=%s{q}"
    out: Dict[str, Any] = {"exists": f is not None, "name": f.name if f else None, "revision": rec.get("revision"),
                           "rendered_at": rec.get("rendered_at"), "before": None}
    if f:
        out["url"] = url % "latest" + f"&t={f.stat().st_mtime_ns}"
        out["stale"] = None if rec.get("revision") is None else rec["revision"] != tl["revision"]
    bf = before_path(job_id, index, variant)
    if f and bf.is_file() and rec.get("before"):
        out["before"] = {"url": url % "before" + f"&t={bf.stat().st_mtime_ns}", **rec["before"]}
    return out


def video_file(job_id: str, which: str, index: Optional[Path], variant: Optional[str]) -> Optional[Path]:
    return before_path(job_id, index, variant) if which == "before" else latest_render(job_id, index, variant)


# ---------- 변경 요약 ----------

def _edit_text(e: Dict[str, Any]) -> str:
    span = f"{e.get('start')}" + (f"~{e['end']}" if e.get("end") is not None else "") + "초"
    params = ", ".join(f"{k}={v}" for k, v in (e.get("params") or {}).items())
    return " · ".join(x for x in [op_title(e["op"]), span, e.get("target"), params] if x)


def diff_summary(base: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """base → new 변경: 더해진·빠진·바뀐 편집과 편집 밖에서 바뀐 필드 이름."""
    b = {e["id"]: e for e in base.get("edits", [])}
    n = {e["id"]: e for e in new.get("edits", [])}
    item = lambda e, **x: {"id": e["id"], "op": e["op"], "label": op_title(e["op"]), "text": _edit_text(e), **x}  # noqa: E731
    changed = []
    for i in b.keys() & n.keys():
        if b[i] != n[i]:
            changed.append(item(n[i], before=_edit_text(b[i])))
    cb, cn = T.content(base), T.content(new)
    return {"added": [item(n[i]) for i in n if i not in b], "removed": [item(b[i]) for i in b if i not in n],
            "changed": sorted(changed, key=lambda x: x["id"]),
            "fields": sorted(k for k in set(cb) | set(cn) if k != "edits" and cb.get(k) != cn.get(k))}


def rollback_points(tl: Dict[str, Any]) -> List[Dict[str, Any]]:
    made_by = {p["result_revision"]: p for p in tl["patches"]}
    return [{"revision": r, "patch_id": (made_by.get(r) or {}).get("id"), "instruction": (made_by.get(r) or {}).get("instruction")}
            for r in T.lineage(tl)[1:]]


# ---------- Revoke 기록 ----------

def _undo_file(job_id: str, index: Optional[Path], variant: Optional[str]) -> Path:
    return review_dir(job_id, index) / f"undo-{tag(variant)}.json"


def _undo_stack(job_id: str, index: Optional[Path], variant: Optional[str]) -> List[Dict[str, Any]]:
    return (read_json(_undo_file(job_id, index, variant)) or {}).get("stack", [])


def _undo_push(job_id: str, index: Optional[Path], variant: Optional[str], kind: str, label: str,
               before: Dict[str, Any], after: Dict[str, Any]) -> None:
    stack = _undo_stack(job_id, index, variant)
    if stack and stack[-1]["after"] != before:
        stack = []  # 그 사이 다른 결정이 있었으면 옛 기록은 쓸 수 없다
    stack.append({"kind": kind, "label": label, "at": now(), "before": before, "after": after})
    write_json_atomic(_undo_file(job_id, index, variant), {"version": 1, "stack": stack[-UNDO_MAX:]})


def undo_top(job_id: str, tl: Dict[str, Any], index: Optional[Path], variant: Optional[str]) -> Optional[Dict[str, Any]]:
    stack = _undo_stack(job_id, index, variant)
    return stack[-1] if stack and stack[-1]["after"] == tl else None


# ---------- 상태 ----------

def phase(tl: Dict[str, Any]) -> str:
    if pending(tl):
        return "pending"
    if tl.get("approved_revision") is not None and tl["approved_revision"] == tl["revision"]:
        return "approved"
    return "changed" if tl.get("approved_revision") is not None else "reviewing"


def ab_list(job_id: str, index: Optional[Path] = None) -> List[Dict[str, Any]]:
    d = media_root(index) / job_id / "ab"
    out = []
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        if p.is_dir() and T._VARIANT.fullmatch(p.name):
            tl = read_json(p / "timeline" / "timeline.json")
            if tl:
                out.append({"variant": p.name, "revision": tl["revision"], "phase": phase(tl),
                            "review_url": f"/studio/{job_id}/review?variant={p.name}"})
    return out


def state(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Dict[str, Any]:
    tl = T.get_timeline(job_id, index, variant)
    pend = pending(tl)
    undo = undo_top(job_id, tl, index, variant)
    return {"job_id": job_id, "variant": variant, "phase": phase(tl), "revision": tl["revision"],
            "approved_revision": tl.get("approved_revision"), "approved_at": tl.get("approved_at"),
            "duration_sec": tl.get("duration_sec"), "edit_count": len(tl.get("edits", [])),
            "pending": pend, "diff": diff_summary(T.get_snapshot(job_id, pend["base_revision"], index, variant), tl) if pend else None,
            "patches": tl["patches"][-8:], "rollbacks": tl.get("rollbacks", []), "rollback_points": rollback_points(tl),
            "video": video_info(job_id, tl, index, variant),
            "undo": {"available": undo is not None, "kind": undo and undo["kind"], "label": undo and undo["label"]},
            "ab": ab_list(job_id, index), "can_ab": variant is None}


# ---------- 결정 ----------

def approve(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Dict[str, Any]:
    """대기 패치가 있으면 그 패치 승인, 없으면 최종 승인. {action, patch_id?, timeline}."""
    before = copy.deepcopy(T.get_timeline(job_id, index, variant))
    pend = pending(before)
    if pend:
        T.approve(job_id, pend["id"], index, variant)
        action, label = "patch", f"패치 {pend['id']} 승인"
    else:
        T.final_approve(job_id, index, variant)
        action, label = "final", f"r{before['revision']} 최종 승인"
    after = T.get_timeline(job_id, index, variant)
    if after != before:
        _undo_push(job_id, index, variant, action, label, before, after)
    return {"action": action, "patch_id": pend["id"] if pend else None, "timeline": after}


def revoke(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Dict[str, Any]:
    """마지막 승인을 취소(승인 직전 판 그대로 복원). 기록이 없거나 승인 뒤 바뀌었으면 JobError."""
    tl = T.get_timeline(job_id, index, variant)
    top = undo_top(job_id, tl, index, variant)
    if top is None:
        raise JobError("승인 취소할 승인이 없음(이미 다른 결정이 있었거나 승인한 적 없음) — 이전 지점으로 되돌리려면 거부 → 되돌리기")
    restored = T.restore_exact(job_id, top["before"], top["after"], index, variant)
    stack = _undo_stack(job_id, index, variant)[:-1]
    write_json_atomic(_undo_file(job_id, index, variant), {"version": 1, "stack": stack})
    return {"action": top["kind"], "label": top["label"], "timeline": restored}


def reject(job_id: str, to_revision: Optional[int] = None, index: Optional[Path] = None,
           variant: Optional[str] = None) -> Dict[str, Any]:
    """대기 패치: to_revision이 없거나 base면 Revoke(base 복원), 아니면 그 지점으로 Rollback. 패치가 없으면 to_revision 필수."""
    tl = T.get_timeline(job_id, index, variant)
    pend = pending(tl)
    if pend and (to_revision is None or to_revision == pend["base_revision"]):
        T.reject(job_id, pend["id"], index, variant)
        action = "revoke"
    elif to_revision is None:
        raise JobError("되돌릴 지점(to_revision)을 골라야 함: 대기 패치가 없음")
    else:
        T.rollback(job_id, to_revision, index, variant)
        action = "rollback"
    return {"action": action, "patch_id": pend["id"] if pend else None, "from_revision": tl["revision"],
            "timeline": T.get_timeline(job_id, index, variant)}


def link(job_id: str, text: str, patch_id: Optional[str], variant: Optional[str], action: str,
         index: Optional[Path]) -> Optional[Dict[str, Any]]:
    """수정 지시·거부 사유 → 연결된 피드백(#132 진입점, source=timeline, 단계 approval). 글이 비면 None."""
    return FL.link_feedback(job_id, "approval", text, "timeline",
                            {"kind": "timeline", "patch_id": patch_id, "variant": variant, "action": action}, index)
