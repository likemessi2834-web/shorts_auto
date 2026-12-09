"""3지선다 패치 엔진 (T-17, #92, FR-08): 표준 용어 지시 → 타임라인 패치(대기) → 승인 / 수정 / 거부(Revoke·Rollback).

사용:
  python -m render.patch propose JOB_ID -i "1초에 20% 펀치인" --term 펀치인 --start 1.0 --target sc_01 --param scale_pct=20
  python -m render.patch propose JOB_ID -i "..." --ops ops.json        # op 여러 개(JSON 배열 파일 또는 문자열)
  python -m render.patch approve JOB_ID [--patch pt_03]
  python -m render.patch revise  JOB_ID -i "25%로 다시" --term 펀치인 --start 1.0 --param scale_pct=25
  python -m render.patch reject  JOB_ID [--patch pt_03] [--to-revision 2] [--yes]
  (모호한 지시는 패치하지 않고 되묻는다: 종료 코드 2)
  python -m render.patch status  JOB_ID | terms | doctor [--backend openchatcut]

상태·파일은 studio/timeline.py가 정본으로 관리한다(이 모듈은 그 공개 함수만 부른다):
- propose: 현재 판에 op를 적용한 새 타임라인을 '대기' 패치로 올린다. 새 판 번호 = 지금까지 가장 큰 번호 + 1, 스냅샷 기록.
- approve: 대기 패치의 결과 판을 현재 판으로 확정(스키마 검증을 통과해야 함).
- revise: 대기 패치를 '수정'으로 닫고(재지시 기록) 같은 base 판에서 재지시 op로 새 대기 패치를 만든다.
- reject: 대기 패치면 거부(Revoke, base 판 복원 / --to-revision이면 더 이전 판으로 Rollback).
  대기 패치가 없으면 마지막 승인 패치를 Rollback(그 패치의 base 판으로). 스냅샷은 다시 쓰지 않는다.
op·params 규격: render/PATCH_OPS.md, 용어 표: render/patch_ops.py TERMS.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .common import ROOT
from .patch_backends import BACKENDS, PatchBackend, get_backend, op_name, validate_timeline
from .patch_ops import DECISIONS, NOT_EDITS, OPS, TERMS, PatchError, questions

for _p in (ROOT / "studio",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import timeline as studio_timeline  # noqa: E402  (studio/timeline.py)
from job_store import JobError  # noqa: E402

PENDING, APPROVED = studio_timeline.PENDING, studio_timeline.APPROVED
NEEDS = "needs_clarification"  # 되묻기 결과: 아무것도 쓰지 않고 질문만 돌려준다


def clarification(tl: Dict[str, Any], instruction: str, ops: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """모호한 지시면 {"status": NEEDS, "instruction", "questions"}, 아니면 None. 추측해서 패치하지 않는다."""
    qs = [q for item in ops if isinstance(item, dict) for q in questions(item, tl, instruction)]
    if not ops:
        qs.append("어떤 편집을 할지 알려 주세요")
    return {"status": NEEDS, "instruction": instruction, "questions": qs} if qs else None


def _content(tl: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in tl.items() if k not in studio_timeline.HISTORY}


def _pending(tl: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return next((p for p in tl["patches"] if p["status"] == PENDING), None)


def _op_names(ops: List[Dict[str, Any]]) -> List[str]:
    names: List[str] = []
    for item in ops:
        if item.get("action", "add") != "add" and "op" not in item and "term" not in item:
            continue  # update·remove는 op 이름 없이 edit id만 줄 수 있다
        n = op_name(item)
        if n not in names:
            names.append(n)
    return names


def _patched(base: Dict[str, Any], ops: List[Dict[str, Any]], backend: Optional[PatchBackend]) -> Dict[str, Any]:
    new = (backend or get_backend()).apply(base, ops)
    if _content(new) == _content(base):
        raise PatchError("패치 결과가 지금 판과 같음(바뀐 내용 없음)")
    return new


def _which_pending(tl: Dict[str, Any], patch_id: Optional[str]) -> Dict[str, Any]:
    pend = _pending(tl)
    if pend is None:
        raise PatchError("대기 중인 패치가 없음 (python -m render.patch status)")
    if patch_id and patch_id != pend["id"]:
        raise PatchError(f"{patch_id}은(는) 대기 패치가 아님 (대기: {pend['id']})")
    return pend


def propose(job_id: str, instruction: str, ops: Iterable[Dict[str, Any]], backend: Optional[PatchBackend] = None,
            index: Optional[Path] = None) -> Dict[str, Any]:
    """현재 판 + op → '대기' 패치 기록(새 판 번호·스냅샷). 패치 기록을 돌려준다.
    모호하면 아무것도 쓰지 않고 되묻기 결과(status = NEEDS)를 돌려준다."""
    ops = list(ops)
    tl = studio_timeline.get_timeline(job_id, index)
    ask = clarification(tl, instruction, ops)
    if ask:
        return ask
    new = _patched(tl, ops, backend)
    return studio_timeline.propose_patch(job_id, instruction, new, ops=_op_names(ops) or None, index=index)


def approve(job_id: str, patch_id: Optional[str] = None, index: Optional[Path] = None) -> Dict[str, Any]:
    """승인: 대기 패치의 결과 판을 현재 판으로 확정. 현재 timeline.json이 스키마를 어기면 승인하지 않는다."""
    tl = studio_timeline.get_timeline(job_id, index)
    pend = _which_pending(tl, patch_id)
    try:
        validate_timeline(tl)
    except PatchError as e:
        raise PatchError(f"{pend['id']} 승인 불가 — {e}") from e
    return studio_timeline.approve(job_id, pend["id"], index)


def revise(job_id: str, instruction: str, ops: Iterable[Dict[str, Any]], patch_id: Optional[str] = None,
           backend: Optional[PatchBackend] = None, index: Optional[Path] = None) -> Dict[str, Any]:
    """수정: 대기 패치를 '수정'(재지시 기록)으로 닫고 같은 base 판에서 재지시 op로 새 대기 패치를 만든다.
    재지시 op가 잘못되면 아무것도 바꾸지 않는다(모호하면 되묻기 결과). 새 패치 기록을 돌려준다."""
    ops = list(ops)
    tl = studio_timeline.get_timeline(job_id, index)
    pend = _which_pending(tl, patch_id)
    base = studio_timeline.get_snapshot(job_id, pend["base_revision"], index)
    ask = clarification(base, instruction, ops)
    if ask:
        return ask
    new = _patched(base, ops, backend)
    studio_timeline.revise(job_id, pend["id"], instruction, index)
    return studio_timeline.propose_patch(job_id, instruction, new, ops=_op_names(ops) or None, index=index)


def reject(job_id: str, patch_id: Optional[str] = None, to_revision: Optional[int] = None,
           confirm: bool = False, index: Optional[Path] = None) -> Dict[str, Any]:
    """거부: 대기 패치면 Revoke(base 판) 또는 to_revision으로 Rollback. 대기 패치가 없으면 승인 패치를 Rollback
    (patch_id 또는 현재 판을 만든 승인 패치 → 그 base 판, to_revision이 있으면 그 판).
    최신이 아닌 승인 패치를 되돌리면 그 뒤 판도 사라지므로 confirm 없이는 되묻기 결과(status = NEEDS)를 돌려준다.
    {"action": "revoke"|"rollback", "patch", "from_revision", "revision"}을 돌려준다."""
    tl = studio_timeline.get_timeline(job_id, index)
    pend = _pending(tl)
    if pend:
        _which_pending(tl, patch_id)
        if to_revision is None or to_revision == pend["base_revision"]:
            studio_timeline.reject(job_id, pend["id"], index)
            action = "revoke"
        else:
            studio_timeline.rollback(job_id, to_revision, index)
            action = "rollback"
        p = pend
    else:
        if patch_id:
            p = next((x for x in tl["patches"] if x["id"] == patch_id), None)
            if p is None or p["status"] != APPROVED:
                raise PatchError(f"{patch_id}: 승인된 패치가 아님 — 되돌릴 수 없음")
            later = [x["id"] for x in tl["patches"] if x["status"] == APPROVED
                     and p["result_revision"] < x["result_revision"] <= tl["revision"]]
            if p["result_revision"] != tl["revision"] and not confirm:
                return {"status": NEEDS, "instruction": f"{patch_id} 되돌리기", "lost": later,
                        "questions": [f"{patch_id}는 최신 판이 아님: 판 {tl['revision']} → {p['base_revision']}로 "
                                      f"돌아가면 그 뒤 승인 {', '.join(later) or '편집'}도 함께 사라짐. 진행할까요?"]}
        else:
            p = next((x for x in reversed(tl["patches"])
                      if x["status"] == APPROVED and x["result_revision"] == tl["revision"]), None)
            if p is None and to_revision is None:
                raise PatchError(f"현재 판 {tl['revision']}을 만든 승인 패치가 없음 (--to-revision으로 지정)")
        target = to_revision if to_revision is not None else p["base_revision"]
        studio_timeline.rollback(job_id, target, index)
        action = "rollback"
    now = studio_timeline.get_timeline(job_id, index)
    return {"action": action, "patch": p["id"] if p else None, "from_revision": tl["revision"],
            "revision": now["revision"]}


def status(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    tl = studio_timeline.get_timeline(job_id, index)
    return {"job_id": job_id, "revision": tl["revision"], "pending": _pending(tl), "patches": tl["patches"],
            "rollbacks": tl.get("rollbacks", []), "edits": len(tl.get("edits", []))}


# ---- CLI ----

def _value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def ops_from_args(args) -> List[Dict[str, Any]]:
    """--ops(JSON 파일·문자열) 또는 단일 op 플래그(--term/--action/--edit/--start/--end/--target/--param)."""
    if args.ops:
        p = Path(args.ops)
        data = json.loads(p.read_text(encoding="utf-8") if p.is_file() else args.ops)
        return data if isinstance(data, list) else [data]
    item: Dict[str, Any] = {}
    for key in ("term", "action", "edit", "start", "end", "target"):
        if getattr(args, key) is not None:
            item[key] = getattr(args, key)
    params = {}
    for kv in args.param or []:
        if "=" not in kv:
            raise PatchError(f"--param은 이름=값 형식: {kv!r}")
        k, v = kv.split("=", 1)
        params[k.strip()] = _value(v.strip())
    if params:
        item["params"] = params
    if not item:
        raise PatchError("op가 없음: --term ... 또는 --ops ...")
    return [item]


def _print_patch(tag: str, p: Dict[str, Any]) -> None:
    print(f"{tag}: {p['id']} [{p['status']}] 판 {p['base_revision']} → {p.get('result_revision')} "
          f"({', '.join(p.get('ops') or [])}) \"{p['instruction']}\"")


def _print_ask(r: Dict[str, Any]) -> int:
    print("되묻기(아무것도 바꾸지 않음):")
    for q in r["questions"]:
        print(f"  - {q}")
    return 2


def _print_terms() -> None:
    by_op: Dict[str, List[str]] = {}
    for term, op in TERMS.items():
        by_op.setdefault(op, []).append(term)
    for op, spec in OPS.items():
        params = ", ".join(f"{n}{'*' if s.get('required') else ''}" for n, s in spec["params"].items()) or "-"
        print(f"{op:20s} {' · '.join(by_op.get(op, []))}  | params: {params}")
    for op, why in NOT_EDITS.items():
        print(f"{op:20s} {' · '.join(by_op.get(op, []))}  | {why}")
    print("결정 용어: " + ", ".join(f"{k}→{v}" for k, v in DECISIONS.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.patch", description="3지선다 타임라인 패치 엔진 (T-17)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("propose", help="표준 용어 op → 대기 패치(새 판)")
    a = sub.add_parser("approve", help="승인: 대기 패치 확정")
    rv = sub.add_parser("revise", help="수정: 재지시로 같은 base 판에서 다시 패치")
    rj = sub.add_parser("reject", help="거부: Revoke(대기 패치) 또는 Rollback(승인 패치)")
    st = sub.add_parser("status", help="현재 판·대기 패치·이력")
    sub.add_parser("terms", help="표준 용어 → op·params 표")
    dr = sub.add_parser("doctor", help="패치 백엔드 사용 가능 여부")
    for p in (pr, a, rv, rj, st):
        p.add_argument("job_id")
        p.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    for p in (a, rv, rj):
        p.add_argument("--patch", default=None, help="패치 id(pt_xx). 기본: 대기 패치 / 현재 판의 승인 패치")
    for p in (pr, rv):
        p.add_argument("-i", "--instruction", required=True, help="사용자의 표준 용어 지시(원문)")
        p.add_argument("--ops", default=None, help="op 목록 JSON(파일 경로 또는 문자열)")
        p.add_argument("--term", default=None, help="표준 용어·별칭·op id (예: 펀치인, punch_in)")
        p.add_argument("--action", choices=("add", "update", "remove"), default=None)
        p.add_argument("--edit", default=None, help="update·remove 대상 edit id(ed_xx)")
        p.add_argument("--start", type=float, default=None)
        p.add_argument("--end", type=float, default=None)
        p.add_argument("--target", default=None, help="scene/line/caption id")
        p.add_argument("--param", action="append", help="이름=값 (여러 번). 값은 JSON으로 읽고 실패하면 문자열")
    for p in (pr, rv, dr):
        p.add_argument("--backend", choices=sorted(BACKENDS), default=None, help="기본 timeline")
    rj.add_argument("--to-revision", type=int, default=None, help="이 판으로 Rollback(현재 판의 이전 판만)")
    rj.add_argument("--yes", action="store_true", help="최신이 아닌 승인 패치 Rollback을 확인 없이 진행")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # Windows 콘솔(cp949)에서 '—' 등으로 죽지 않게
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        if args.cmd == "terms":
            _print_terms()
        elif args.cmd == "doctor":
            names = [args.backend] if args.backend else sorted(BACKENDS)
            for n in names:
                d = get_backend(n).doctor()
                print(f"{d['backend']}: {'사용 가능' if d['available'] else '사용 불가'} — {d['detail']}")
        elif args.cmd == "propose":
            rec = propose(args.job_id, args.instruction, ops_from_args(args), get_backend(args.backend), args.index)
            if rec.get("status") == NEEDS:
                return _print_ask(rec)
            _print_patch("대기", rec)
            print("다음: approve(승인) / revise -i ...(수정) / reject(거부)")
        elif args.cmd == "revise":
            rec = revise(args.job_id, args.instruction, ops_from_args(args), args.patch,
                         get_backend(args.backend), args.index)
            if rec.get("status") == NEEDS:
                return _print_ask(rec)
            _print_patch("수정 → 새 대기", rec)
        elif args.cmd == "approve":
            _print_patch("승인", approve(args.job_id, args.patch, args.index))
            print(f"렌더: python -m render.compose render {args.job_id}")
        elif args.cmd == "reject":
            r = reject(args.job_id, args.patch, args.to_revision, args.yes, args.index)
            if r.get("status") == NEEDS:
                return _print_ask(r)
            print(f"{'거부(Revoke)' if r['action'] == 'revoke' else 'Rollback'}: {r['patch'] or '-'} "
                  f"판 {r['from_revision']} → {r['revision']}")
        else:
            s = status(args.job_id, args.index)
            print(f"{s['job_id']}: 현재 판 {s['revision']}, edit {s['edits']}개, 패치 {len(s['patches'])}건, "
                  f"Rollback {len(s['rollbacks'])}건")
            for p in s["patches"]:
                _print_patch("  ", p)
            if not s["pending"]:
                print("대기 패치 없음")
    except (PatchError, JobError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
