"""타임라인 패치 3지선다(승인 / 수정 / 거부)와 Revoke·Rollback (T-05, #32, FR-08).

레이아웃:
    media/<job id>/timeline/timeline.json        현재 타임라인(정본). revision = 지금 리비전, patches = 전체 패치 이력,
                                                 rollbacks = 대기 패치 없이 한 Rollback 이력
    media/<job id>/timeline/snapshots/<n>.json   리비전 n의 스냅샷. 한 번 쓰면 바꾸지 않는다.
    media/<job id>/ab/<variant>/timeline/...     B버전 타임라인(#55). 모든 공개 함수에 variant=<변주 이름>을 주면
                                                 A와 따로 같은 흐름(승인/수정/거부·Rollback·최종 승인)을 탄다.

- 리비전 번호는 다시 쓰지 않는다. 새 패치의 result_revision = 지금까지 가장 큰 리비전 + 1.
- 거부(Revoke)·수정·Rollback은 해당 스냅샷 내용으로 되돌리고 revision을 그 번호로 바꾼다.
  patches·rollbacks 이력은 되돌리지 않는다(결정 기록은 지우지 않는다).
- 대기 중인 패치는 한 번에 1개. 결정한 뒤에 다음 패치를 올린다.
- 수정(revise)은 패치를 '수정'으로 닫고 base로 되돌린다. 재지시로 만든 타임라인은 propose_patch로 다시 올린다.
- 최종 승인(final_approve)은 대기 패치가 없을 때 approved_revision·approved_at(UTC)을 남긴다(#55).
  이 둘도 이력 필드라 스냅샷 내용이 아니며, 이후 패치·Rollback을 거쳐도 이어진다.
"""
from __future__ import annotations

import copy
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
from job_store import JobError, media_root, now, read_json, validate, write_json_atomic  # noqa: E402

PENDING, APPROVED, REVISED, REJECTED = "대기", "승인", "수정", "거부"
HISTORY = ("revision", "patches", "rollbacks", "approved_revision", "approved_at")  # 스냅샷 내용이 아닌 이력 필드
_CARRIED = HISTORY[2:]  # 내용을 바꿔도 그대로 이어 붙이는 이력(rollbacks·최종 승인)
_VARIANT = re.compile(r"[A-Za-z0-9_-]{1,64}")


def check_variant(variant: Optional[str]) -> Optional[str]:
    """variant 이름 검사(폴더 이름이 된다): 영문·숫자·_·- 1~64자. None = A(원본)."""
    if variant is not None and (not isinstance(variant, str) or not _VARIANT.fullmatch(variant)):
        raise JobError(f"잘못된 variant 이름: {variant!r} (영문·숫자·_·- 1~64자)")
    return variant


def timeline_dir(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Path:
    job_dir = media_root(index) / job_id
    if check_variant(variant) is None:
        return job_dir / "timeline"
    return job_dir / "ab" / variant / "timeline"


def _current(job_id: str, index: Optional[Path], variant: Optional[str]) -> Path:
    return timeline_dir(job_id, index, variant) / "timeline.json"


def _snapshot(job_id: str, revision: int, index: Optional[Path], variant: Optional[str]) -> Path:
    return timeline_dir(job_id, index, variant) / "snapshots" / f"{revision}.json"


def _label(job_id: str, variant: Optional[str]) -> str:
    return job_id if variant is None else f"{job_id}[{variant}]"


def _check_job(job_id: str, index: Optional[Path]) -> None:
    if jobs.get_job(job_id, index)["status"] == jobs.DONE:
        raise JobError(f"{job_id}: 완료된 job의 타임라인은 바꿀 수 없음")


def get_timeline(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Dict[str, Any]:
    tl = read_json(_current(job_id, index, variant))
    if tl is None:
        raise JobError(f"{_label(job_id, variant)}: 타임라인 없음 (init_timeline 먼저)")
    return tl


def get_snapshot(job_id: str, revision: int, index: Optional[Path] = None,
                 variant: Optional[str] = None) -> Dict[str, Any]:
    snap = read_json(_snapshot(job_id, revision, index, variant))
    if snap is None:
        raise JobError(f"{_label(job_id, variant)}: 리비전 {revision} 스냅샷 없음")
    return snap


def content(tl: Dict[str, Any]) -> Dict[str, Any]:
    """이력 필드(HISTORY)를 뺀 타임라인 내용. 두 판이 같은 편집인지 비교할 때 쓴다."""
    return {k: v for k, v in tl.items() if k not in HISTORY}


def lineage(tl: Dict[str, Any]) -> List[int]:
    """현재 리비전부터 0까지 거슬러 올라가는 리비전 목록. [0]은 현재 리비전, [1:]이 Rollback 가능한 지점."""
    parent = {p["result_revision"]: p["base_revision"] for p in tl["patches"]}
    chain = [tl["revision"]]
    while chain[-1] in parent:
        chain.append(parent[chain[-1]])
    return chain


def _with_history(body: Dict[str, Any], tl: Dict[str, Any], revision: int,
                  patches: List[Dict[str, Any]]) -> Dict[str, Any]:
    """내용 + revision·patches, 현재 rollbacks·최종 승인 이력은 그대로 이어 붙인다."""
    body["revision"], body["patches"] = revision, patches
    for k in _CARRIED:
        if tl.get(k) not in (None, []):
            body[k] = tl[k]
    return body


def _save(job_id: str, tl: Dict[str, Any], index: Optional[Path], variant: Optional[str],
          snapshot: bool = False) -> None:
    validate("timeline", tl)
    if snapshot:
        write_json_atomic(_snapshot(job_id, tl["revision"], index, variant), tl)
    write_json_atomic(_current(job_id, index, variant), tl)


def _restored(job_id: str, tl: Dict[str, Any], revision: int, index: Optional[Path],
              variant: Optional[str]) -> Dict[str, Any]:
    """스냅샷 내용 + 현재 patches·rollbacks·최종 승인 이력, revision = 되돌린 번호."""
    return _with_history(content(get_snapshot(job_id, revision, index, variant)), tl, revision, tl["patches"])


def _pending(tl: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return next((p for p in tl["patches"] if p["status"] == PENDING), None)


def _find(tl: Dict[str, Any], patch_id: str) -> Dict[str, Any]:
    for p in tl["patches"]:
        if p["id"] == patch_id:
            return p
    raise JobError(f"패치 없음: {patch_id}")


def _tagged(patched: Dict[str, Any], base: Dict[str, Any], patch_id: str) -> Dict[str, Any]:
    """패치로 새로 생긴 edit에 patch id를 붙인다(이미 있으면 그대로)."""
    out = copy.deepcopy(content(patched))
    old = {e["id"] for e in base.get("edits", [])}
    for e in out.get("edits", []):
        if e.get("id") not in old:
            e.setdefault("patch", patch_id)
    return out


def init_timeline(job_id: str, timeline: Dict[str, Any], index: Optional[Path] = None,
                  variant: Optional[str] = None) -> Dict[str, Any]:
    """script/가 만든 첫 타임라인(revision 0, patches [])을 등록. 같은 내용이면 다시 불러도 그대로.
    variant를 주면 B버전(타임라인 variant 필드 "B")으로 media/<job>/ab/<variant>/timeline/에 둔다."""
    check_variant(variant)
    _check_job(job_id, index)
    if timeline.get("job_id") != job_id:
        raise JobError(f"타임라인 job_id {timeline.get('job_id')!r}가 {job_id}와 다름")
    if variant is not None and timeline.get("variant") != "B":
        raise JobError(f"variant {variant!r} 타임라인은 variant 필드가 'B'여야 함 (지금 {timeline.get('variant')!r})")
    if timeline.get("revision") != 0 or timeline.get("patches") or timeline.get("rollbacks") \
            or "approved_revision" in timeline or "approved_at" in timeline:
        raise JobError("첫 타임라인은 revision 0, patches [], rollbacks·최종 승인 없음이어야 함")
    validate("timeline", timeline)
    if _current(job_id, index, variant).exists():
        if get_snapshot(job_id, 0, index, variant) == timeline:
            return get_timeline(job_id, index, variant)
        raise JobError(f"{_label(job_id, variant)}: 이미 다른 타임라인이 있음 (바꾸려면 패치로)")
    tl = copy.deepcopy(timeline)
    _save(job_id, tl, index, variant, snapshot=True)
    return tl


def propose_patch(job_id: str, instruction: str, patched: Dict[str, Any],
                  ops: Optional[Iterable[str]] = None, index: Optional[Path] = None,
                  variant: Optional[str] = None) -> Dict[str, Any]:
    """패치 엔진(render/)이 만든 타임라인을 '대기' 패치로 올린다: base_revision → result_revision."""
    _check_job(job_id, index)
    if not isinstance(instruction, str) or not instruction.strip():
        raise JobError("패치 지시(instruction)가 필요함")
    if patched.get("job_id") != job_id:
        raise JobError(f"패치 타임라인 job_id {patched.get('job_id')!r}가 {job_id}와 다름")
    tl = get_timeline(job_id, index, variant)
    pend = _pending(tl)
    if pend:
        base = get_snapshot(job_id, pend["base_revision"], index, variant)
        if pend["instruction"] == instruction and _tagged(patched, base, pend["id"]) == content(tl):
            return pend  # 같은 패치를 다시 올린 경우
        raise JobError(f"대기 중인 패치 {pend['id']}를 먼저 승인/수정/거부해야 함")
    pid = f"pt_{len(tl['patches']) + 1:02d}"
    result = max([0] + [p["result_revision"] for p in tl["patches"]]) + 1
    rec = {"id": pid, "instruction": instruction}
    if ops:
        rec["ops"] = list(ops)
    rec.update({"base_revision": tl["revision"], "result_revision": result,
                "status": PENDING, "created_at": now()})
    new = _with_history(_tagged(patched, tl, pid), tl, result, tl["patches"] + [rec])
    _save(job_id, new, index, variant, snapshot=True)
    return rec


def _decide(job_id: str, patch_id: str, status: str, index: Optional[Path], variant: Optional[str],
            extra: Optional[Dict[str, Any]] = None, restore: bool = False) -> Dict[str, Any]:
    _check_job(job_id, index)
    tl = get_timeline(job_id, index, variant)
    p = _find(tl, patch_id)
    extra = extra or {}
    if p["status"] == status and all(p.get(k) == v for k, v in extra.items()):
        return p  # 같은 결정을 다시 보낸 경우
    if p["status"] != PENDING:
        raise JobError(f"{patch_id}은(는) 이미 '{p['status']}'라 {status} 불가 (대기 패치만 결정)")
    p.update(extra)
    p["status"], p["decided_at"] = status, now()
    if restore:
        tl = _restored(job_id, tl, p["base_revision"], index, variant)
    _save(job_id, tl, index, variant)
    return p


def approve(job_id: str, patch_id: str, index: Optional[Path] = None,
            variant: Optional[str] = None) -> Dict[str, Any]:
    """승인: 패치 결과 리비전을 그대로 유지."""
    return _decide(job_id, patch_id, APPROVED, index, variant)


def revise(job_id: str, patch_id: str, instruction: str, index: Optional[Path] = None,
           variant: Optional[str] = None) -> Dict[str, Any]:
    """수정: 재지시를 기록하고 base로 되돌린다. 재지시 결과는 propose_patch로 다시 올린다."""
    if not isinstance(instruction, str) or not instruction.strip():
        raise JobError("수정 지시가 필요함")
    return _decide(job_id, patch_id, REVISED, index, variant, {"revise_instruction": instruction}, restore=True)


def reject(job_id: str, patch_id: str, index: Optional[Path] = None,
           variant: Optional[str] = None) -> Dict[str, Any]:
    """거부(Revoke): 패치 전 리비전(base_revision)으로 되돌린다."""
    return _decide(job_id, patch_id, REJECTED, index, variant, restore=True)


def rollback(job_id: str, to_revision: int, index: Optional[Path] = None,
             variant: Optional[str] = None) -> Dict[str, Any]:
    """현재 리비전의 조상(to_revision)으로 되돌린다. 대기 패치가 있으면 거부로 닫고,
    base보다 이전이면 rollback_to_revision을 남긴다. 대기 패치가 없으면 rollbacks에
    {from_revision, to_revision, at}을 남긴다. 되돌린 타임라인을 돌려준다."""
    _check_job(job_id, index)
    tl = get_timeline(job_id, index, variant)
    pend = _pending(tl)
    if pend is None and to_revision == tl["revision"]:
        return tl  # 이미 그 리비전
    if to_revision not in lineage(tl)[1:]:
        raise JobError(f"리비전 {to_revision}은(는) 현재 리비전 {tl['revision']}의 이전 지점이 아님 "
                       f"(가능: {lineage(tl)[1:]})")
    if pend:
        pend["status"], pend["decided_at"] = REJECTED, now()
        if to_revision != pend["base_revision"]:
            pend["rollback_to_revision"] = to_revision
    else:
        tl.setdefault("rollbacks", []).append(
            {"from_revision": tl["revision"], "to_revision": to_revision, "at": now()})
    tl = _restored(job_id, tl, to_revision, index, variant)
    _save(job_id, tl, index, variant)
    return tl


def final_approve(job_id: str, index: Optional[Path] = None, variant: Optional[str] = None) -> Dict[str, Any]:
    """최종 승인: 현재 리비전을 approved_revision, 시각(UTC ISO)을 approved_at으로 남기고 타임라인을 돌려준다.
    대기 패치가 있으면 거부한다. 같은 리비전이 이미 최종 승인돼 있으면 그대로(시각도 그대로) 돌려준다.
    이후 패치·Rollback으로 리비전이 바뀌면 기록은 남아 있고(approved_revision != revision), 다시 부르면 덮어쓴다."""
    _check_job(job_id, index)
    tl = get_timeline(job_id, index, variant)
    pend = _pending(tl)
    if pend:
        raise JobError(f"대기 중인 패치 {pend['id']}를 먼저 승인/수정/거부해야 최종 승인 가능")
    if tl.get("approved_revision") == tl["revision"] and tl.get("approved_at"):
        return tl
    tl["approved_revision"] = tl["revision"]
    tl["approved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _save(job_id, tl, index, variant)
    return tl


def restore_exact(job_id: str, before: Dict[str, Any], expected_now: Dict[str, Any],
                  index: Optional[Path] = None, variant: Optional[str] = None) -> Dict[str, Any]:
    """검토 화면의 Revoke(승인 취소, #137): 현재 timeline.json이 expected_now(승인 직후 판) 그대로일 때만
    before(승인 직전 판)를 한 글자도 다르지 않게 되돌려 쓴다. 그 사이 다른 결정이 있었으면 JobError('이미 바뀜 … 불가').
    스냅샷·패치 이력은 건드리지 않는다(승인은 둘 다 새로 만들지 않는다)."""
    _check_job(job_id, index)
    cur = get_timeline(job_id, index, variant)
    if cur != expected_now:
        raise JobError(f"{_label(job_id, variant)}: 승인 뒤 타임라인이 이미 바뀌어 승인 취소 불가")
    _save(job_id, copy.deepcopy(before), index, variant)
    return get_timeline(job_id, index, variant)
