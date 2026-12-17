"""전 과정 지도 노드 상태 (#143). 정의는 flow_map.py, 예전 11칸 상태 계산은 flow.py(그대로 재사용). 읽기 전용.

- 예전 노드와 이어진 지도 노드(legacy): 그 노드의 상태·요약·시각을 그대로 쓴다(소재 POOL·영상 고르기 등 몇 개는 아래에서 따로).
- 따로 계산하는 노드(기록이 있는 것만):
  tpool = 인박스 카드 수, cut = '영상 소스' 요소 상태 + autoclip.json, sup·c_sup = 감독 판정(author=supervisor 피드백),
  voice = 이 job이 고른 목소리(음성 요소), c_fb = 열린 피드백 수.
- 나머지(avail none·근거 없는 part)는 '준비 중'. 기록이 생기면 여기서 계산을 붙인다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow  # noqa: E402
import flow_map as M  # noqa: E402
import jobs  # noqa: E402
from job_store import media_root  # noqa: E402

SOON = flow.SOON


def _st(status: str, summary: str = "", **extra: Any) -> Dict[str, Any]:
    return {"status": status, "summary": summary, "started_at": None, "updated_at": None, **extra}


def _copy(legacy: Dict[str, Any]) -> Dict[str, Any]:
    return {k: legacy.get(k) for k in ("status", "summary", "started_at", "updated_at")}


def _elem(legacy: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    d = legacy.get("detail") or {}
    return next((e for e in (d.get("elements") or []) + (d.get("source") or []) if e.get("name") == name), None)


def _sup_items(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted((f for n in nodes for f in (n.get("notes") or {}).get("feedback", []) if f.get("author") == "supervisor"),
                  key=lambda f: f.get("created_at") or "")


def d_tpool(by: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    cnt = ((by["inbox"].get("detail") or {}).get("inbox_count")) or 0
    return _st(flow.DONE if cnt else flow.WAIT, f"인박스 카드 {cnt}개")


def d_cut(by: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    el = _elem(by["render"], flow.SOURCE)
    clip = media_root(ctx["index"]) / ctx["job_id"] / flow.SOURCE / "autoclip.json"
    tail = " · autoclip 구간 있음" if clip.is_file() else ""
    if el is None:
        return _st(flow.DONE if clip.is_file() else flow.WAIT, ("영상 소스 요소 없음" + tail).strip(" ·"))
    st = flow.element_status([el])
    pick = (el.get("selected") or {}).get("label")
    return _st(st, f"영상 소스 {el['state']}" + (f": {pick}" if pick else "") + tail)


def d_sup(by: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    items = _sup_items(ctx["nodes"])
    if not items:
        return _st(flow.WAIT, "감독 판정 없음")
    last: Dict[str, str] = {}
    for f in items:
        last[f.get("stage")] = f.get("verdict")
    bad = [s for s, v in last.items() if v == "반려"]
    counts = {v: sum(x == v for x in last.values()) for v in ("통과", "주의", "반려")}
    return _st(flow.ERR if bad else flow.DONE, f"단계 {len(last)}개 판정 · 통과 {counts['통과']} · 주의 {counts['주의']} · "
               f"반려 {counts['반려']}", started_at=items[0].get("created_at"), updated_at=items[-1].get("created_at"))


def d_voice(by: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    el = _elem(by["tts"], flow.VOICE)
    if el is None:
        return _st(flow.WAIT, "음성 요소 없음")
    pick = (el.get("selected") or {}).get("label")
    return _st(flow.DONE if el["state"] == jobs.SELECTED else flow.WAIT,
               f"이 job의 목소리: {pick}" if pick else "아직 목소리 안 고름")


def d_fb(by: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    c = [(n.get("notes") or {}).get("counts", {}) for n in ctx["nodes"]]
    total, open_ = sum(x.get("feedback", 0) for x in c), sum(x.get("feedback_open", 0) for x in c)
    if not total:
        return _st(flow.WAIT, "피드백 없음")
    return _st(flow.RUN if open_ else flow.DONE, f"피드백 {total}개 · 열림 {open_}")


DERIVE: Dict[str, Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = {
    "tpool": d_tpool, "cut": d_cut, "sup": d_sup, "c_sup": d_sup, "voice": d_voice, "c_fb": d_fb}


def node_state(n: Dict[str, Any], by: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    fn = DERIVE.get(n["id"])
    if fn:
        try:
            return fn(by, ctx)
        except (OSError, ValueError, KeyError, TypeError) as e:
            return _st(flow.ERR, f"읽기 실패: {type(e).__name__}")
    if n["legacy"] and n["legacy"][0] in by:
        return _copy(by[n["legacy"][0]])
    return _st(SOON, "준비 중 · 아직 기록 없음")


def current_map(nodes: List[Dict[str, Any]], legacy_current: Optional[str]) -> Optional[str]:
    """예전 흐름의 '지금 여기'를 그 노드를 첫 단계로 둔 지도 노드(시안 순서상 처음)로 옮긴다."""
    return next((n["id"] for n in nodes if legacy_current and n["stage"] == legacy_current), None)


def job_map(f: Dict[str, Any], index: Optional[Path]) -> Dict[str, Any]:
    """flow.job_flow 결과 → 지도(영역·노드 상태·연결선)."""
    by = {n["id"]: n for n in f["nodes"]}
    ctx = {"job_id": f["job_id"], "index": index, "nodes": f["nodes"]}
    out = [{**n, **node_state(n, by, ctx)} for n in M.all_nodes()]
    cur = current_map(out, f.get("current"))
    if cur == "tpool":  # 인박스가 머문 곳이면 고르는 단계(소재 선별)를 가리킨다
        cur = "pick"
    return {"zones": M.zones_outline(), "nodes": out, "edges": M.edges(), "current": cur}


def overview_map(flows: List[Dict[str, Any]], index: Optional[Path]) -> Dict[str, Any]:
    """최근 job들의 지도 노드별 상태 개수와 머무는 job."""
    defs = M.all_nodes()
    counts = {n["id"]: {s: 0 for s in flow.STATUSES} for n in defs}
    here: Dict[str, List[str]] = {n["id"]: [] for n in defs}
    per_job: Dict[str, Dict[str, str]] = {}
    where: Dict[str, Optional[str]] = {}
    for f in flows:
        m = job_map(f, index)
        per_job[f["job_id"]] = {n["id"]: n["status"] for n in m["nodes"]}
        where[f["job_id"]] = m["current"]
        for n in m["nodes"]:
            counts[n["id"]][n["status"]] += 1
        if m["current"]:
            here[m["current"]].append(f["job_id"])
    nodes = [{**n, "counts": counts[n["id"]], "here": here[n["id"]]} for n in defs]
    return {"zones": M.zones_outline(), "nodes": nodes, "edges": M.edges(), "total": len(flows), "statuses": per_job,
            "current": where}


def static_map() -> Dict[str, Any]:
    """job 없이 정의만(상태 없음)."""
    return {"zones": M.zones_outline(), "nodes": M.all_nodes(), "edges": M.edges()}

