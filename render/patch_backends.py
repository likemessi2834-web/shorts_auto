"""패치 백엔드 인터페이스 (T-17, #92): 타임라인 + 패치 op 목록 → 새 타임라인 내용.

- TimelineBackend(기본): timeline.json(정본)을 직접 고친다. op 규격(patch_ops.OPS)과 schemas/timeline.schema.json으로 검증.
  렌더는 기존 FFmpeg 렌더러(python -m render.compose)가 맡는다.
- OpenChatCutBackend(선택): OpenChatCut이 설치돼 로컬 MCP 엔드포인트가 열려 있을 때만 쓰는 어댑터. 지금은 스텁이다.
  doctor()로 엔드포인트가 응답하는지만 본다. OpenChatCut은 AGPL이라 코드를 가져오지 않고 MCP 호출만 한다(설치는 T-27).

패치 op 1건(dict):
    {"op": "punch_in" | "term": "펀치인",        # 둘 중 하나. term은 표준 용어·별칭(patch_ops.TERMS)
     "action": "add" | "update" | "remove",     # 기본 add
     "edit": "ed_02",                            # update·remove 대상 edit id
     "start": 1.0, "end": 1.6, "target": "sc_01", "params": {...}}
"""
from __future__ import annotations

import copy
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, List

from .common import ROOT
from .patch_ops import OPS, PatchError, check_params, resolve_term

for _p in (ROOT / "studio",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from job_store import JobError, validate  # noqa: E402  (studio/job_store.py)

ACTIONS = ("add", "update", "remove")
EDIT_KEYS = {"op", "term", "action", "edit", "start", "end", "target", "params"}
EDIT_ID_RE = re.compile(r"^ed_(\d+)$")
OPENCHATCUT_URL = "http://localhost:5199/api/external-mcp/mcp"
OPENCHATCUT_ENV = "OPENCHATCUT_MCP_URL"


def refs_of(tl: Dict[str, Any]) -> set:
    """edit target·ref params로 쓸 수 있는 id(scene·line·caption)."""
    return {x["id"] for k in ("scenes", "lines", "captions") for x in tl.get(k, [])}


def validate_timeline(tl: Dict[str, Any]) -> None:
    """schemas/timeline.schema.json 검증. 어기면 PatchError."""
    try:
        validate("timeline", tl)
    except JobError as e:
        raise PatchError(str(e)) from e


def op_name(item: Dict[str, Any]) -> str:
    name = item.get("op", item.get("term"))
    if isinstance(name, (list, tuple)) and len(name) == 1:
        name = name[0]
    if isinstance(name, (list, tuple)):
        raise PatchError(f"편집 후보가 여럿이라 정할 수 없음(되묻기 필요): {list(name)}")
    if name is None:
        raise PatchError(f"패치 op에 op 또는 term이 필요함: {item!r}")
    return resolve_term(name)


def _next_id(edits: List[Dict[str, Any]]) -> str:
    nums = [int(m.group(1)) for e in edits for m in [EDIT_ID_RE.match(e.get("id", ""))] if m]
    return f"ed_{max([0] + nums) + 1:02d}"


def _time(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise PatchError(f"{what}는 초(숫자)여야 함: {v!r}")
    return v


def _check_span(e: Dict[str, Any], dur: float) -> None:
    if not 0 <= e["start"] <= dur:
        raise PatchError(f"{e['op']}: start {e['start']}초가 영상 길이 0~{dur}초 밖")
    if "end" in e and not e["start"] < e["end"] <= dur:
        raise PatchError(f"{e['op']}: end {e['end']}초는 start({e['start']})보다 크고 {dur}초 이하여야 함")


def _added(item: Dict[str, Any], op: str, tl: Dict[str, Any], refs: set) -> Dict[str, Any]:
    spec, dur = OPS[op], float(tl["duration_sec"])
    if "start" in item:
        start = _time(item["start"], "start")
    elif "start" in spec:
        start = spec["start"]
    else:
        raise PatchError(f"{op}: start(초)가 필요함")
    e: Dict[str, Any] = {"id": _next_id(tl["edits"]), "op": op, "start": start}
    params = check_params(op, item.get("params"), refs)
    span = params.get(spec["span_param"]) if "span_param" in spec else spec.get("span")
    if "end" in item:
        e["end"] = _time(item["end"], "end")
    elif span == "all":
        e["end"] = dur
    elif span:
        e["end"] = round(min(start + span, dur), 3)
    if item.get("target") is not None:
        e["target"] = item["target"]
    if params:
        e["params"] = params
    return e


def _find_edit(tl: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    eid = item.get("edit")
    hit = next((e for e in tl["edits"] if e["id"] == eid), None)
    if hit is None:
        raise PatchError(f"{item.get('action')}: 타임라인에 없는 edit id {eid!r}")
    return hit


def apply_ops(timeline: Dict[str, Any], ops: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """op 목록을 순서대로 적용한 새 타임라인(원본은 그대로). 이력 필드(revision·patches)는 건드리지 않는다."""
    tl = copy.deepcopy(timeline)
    tl.setdefault("edits", [])
    refs, dur = refs_of(tl), float(tl["duration_sec"])
    ops = list(ops)
    if not ops:
        raise PatchError("패치 op가 비어 있음")
    for item in ops:
        if not isinstance(item, dict):
            raise PatchError(f"패치 op는 객체여야 함: {item!r}")
        extra = sorted(set(item) - EDIT_KEYS)
        if extra:
            raise PatchError(f"패치 op의 모르는 키 {extra} (가능: {sorted(EDIT_KEYS)})")
        action = item.get("action", "add")
        if action not in ACTIONS:
            raise PatchError(f"action은 {ACTIONS} 중 하나: {action!r}")
        if item.get("target") is not None and item["target"] not in refs:
            raise PatchError(f"target {item['target']!r}가 타임라인 scene/line/caption id가 아님")
        if action == "add":
            e = _added(item, op_name(item), tl, refs)
            tl["edits"].append(e)
        elif action == "remove":
            tl["edits"].remove(_find_edit(tl, item))
            continue
        else:
            e = _find_edit(tl, item)
            if ("op" in item or "term" in item) and op_name(item) != e["op"]:
                raise PatchError(f"{e['id']}는 {e['op']}라 {op_name(item)}로 바꿀 수 없음 (remove 후 add)")
            for k in ("start", "end"):
                if k in item:
                    e[k] = _time(item[k], k)
            if item.get("target") is not None:
                e["target"] = item["target"]
            if item.get("params"):
                e["params"] = {**(e.get("params") or {}), **check_params(e["op"], item["params"], refs, partial=True)}
        _check_span(e, dur)
    validate_timeline(tl)
    return tl


class PatchBackend:
    """패치 백엔드 공통 인터페이스."""
    name = ""

    def doctor(self) -> Dict[str, Any]:
        """{"backend", "available", "detail"}"""
        raise NotImplementedError

    def apply(self, timeline: Dict[str, Any], ops: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        raise NotImplementedError


class TimelineBackend(PatchBackend):
    """기본: timeline.json을 직접 패치(검증 포함). 외부 프로그램이 필요 없다."""
    name = "timeline"

    def doctor(self) -> Dict[str, Any]:
        return {"backend": self.name, "available": True,
                "detail": "timeline.json 직접 패치 + schemas/timeline.schema.json 검증 (렌더: python -m render.compose)"}

    def apply(self, timeline, ops):
        return apply_ops(timeline, ops)


class OpenChatCutBackend(PatchBackend):
    """선택 어댑터(스텁): OpenChatCut 로컬 MCP 엔드포인트. 설치·연동은 T-27 이후."""
    name = "openchatcut"

    def __init__(self, url: str = None, timeout: float = 1.0):
        self.url = url or os.environ.get(OPENCHATCUT_ENV) or OPENCHATCUT_URL
        self.timeout = timeout

    def probe(self) -> bool:
        """엔드포인트가 HTTP로 응답하면(오류 코드 포함) True, 연결이 안 되면 False."""
        try:
            with urllib.request.urlopen(self.url, timeout=self.timeout):
                return True
        except urllib.error.HTTPError:
            return True  # 서버는 떠 있음(MCP는 GET에 4xx를 줄 수 있음)
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def doctor(self) -> Dict[str, Any]:
        up = self.probe()
        return {"backend": self.name, "available": up,
                "detail": (f"MCP 엔드포인트 응답 있음: {self.url} (어댑터는 아직 스텁)" if up else
                           f"OpenChatCut 미설치 또는 꺼짐: {self.url} 응답 없음 (설치는 T-27)")}

    def apply(self, timeline, ops):
        if not self.probe():
            raise PatchError(f"OpenChatCut 백엔드 사용 불가: 설치되지 않음(T-27) — {self.url} 응답 없음. "
                             "기본 백엔드(--backend timeline)를 쓰세요")
        raise PatchError("OpenChatCut 백엔드 사용 불가: MCP 어댑터가 아직 스텁(T-27 설치 후 구현). "
                         "기본 백엔드(--backend timeline)를 쓰세요")


BACKENDS = {TimelineBackend.name: TimelineBackend, OpenChatCutBackend.name: OpenChatCutBackend}


def get_backend(name: str = None) -> PatchBackend:
    name = name or TimelineBackend.name
    if name not in BACKENDS:
        raise PatchError(f"모르는 패치 백엔드 {name!r} (가능: {sorted(BACKENDS)})")
    return BACKENDS[name]()
