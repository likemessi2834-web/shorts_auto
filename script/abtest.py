"""상시 A/B 테스트 B버전 (T-11, #46). 정본: docs/02 FR-09, docs/01 §4, docs/04 §1 E 'A/B 버전(B) 생성'.

  python -m script.abtest propose JOB_ID                   # 승인 직후: "다른 버전(B)을 생성해 성과 테스트를 해볼까요?" + 변주 3종
  python -m script.abtest create JOB_ID --variant KIND     # KIND = ranking_order | narrative_structure | hook_swap

전제(승인/선택 완료): A timeline.json이 있고 대기 패치가 없으며 대본 selected.json이 있다.
변주:
- ranking_order: 카운트다운(훅 뒤 상위 beat) 줄 순서를 beat_id별로 뒤집는다(선정 기준처럼 within beat 줄은 제자리).
  모션 카드 카운트다운 방향(from/to)도 뒤집는다 — 새 편집이 아니라 기존 편집 값 조정, 이유는 A/B 기록에 남긴다.
- narrative_structure: 플랜 beat 전개 순서를 바꾼다. 상위 beat가 3개 이상이면 마지막 beat(결론)를 훅 바로 뒤로(결론 선공개),
  아니면 within beat(랭킹 선정 기준 줄)를 훅 뒤 독립 구간으로(기준 선공개). 대본은 Claude(role=carbon)가 새 순서로
  다시 쓰고 writer.generate의 규칙·재요청을 그대로 탄다.
- hook_swap: plan.json 훅 후보 중 A 훅 다음 순위(1순위 → 나머지 순서)로 첫 줄의 훅만 바꾼다.
B 대본은 모두 rules.clean_script(훅 첫 줄·인사 금지·길이 예산·보이스 규칙)를 다시 통과해야 한다.
B 타임라인은 timeline_build(T-10 기본 편집)로 새로 만들고(A의 상단 캡션 문구·연출 선택·프리셋·보이스는 그대로),
편집 효과는 그 이상 넣지 않는다(편집 효과는 작게 시작해 이유를 적고 하나씩 더한다).

저장(docs/production.md §5와 같은 모양, 변주 종류마다 정본 1개):
    media/<job id>/ab/<변주 종류>/ab_test.json               schemas/ab_test.schema.json 레코드(status 진행)
    media/<job id>/ab/<변주 종류>/script.json · script.tts.json   B 대본(script.schema.json) + TTS 입력
    media/<job id>/ab/<변주 종류>/timeline/timeline.json      B 타임라인(variant B, revision 0)
    media/<job id>/ab/<변주 종류>/timeline/snapshots/0.json    판 0 스냅샷(한 번 쓰면 바꾸지 않는다)
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if __name__ == "__main__" and not __package__:  # `python script/abtest.py`로 실행해도 동작
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "script"

from . import knowledge as K  # noqa: E402
from . import rules as R  # noqa: E402
from . import store as S  # noqa: E402
from . import timeline_build as TB  # noqa: E402
from . import writer as W  # noqa: E402
from .engine import default_call  # noqa: E402,F401  (테스트가 abtest.default_call을 바꿔 끼운다)
from .store import EngineError  # noqa: E402

RANKING, STRUCTURE, HOOK = "ranking_order", "narrative_structure", "hook_swap"
KINDS = (RANKING, STRUCTURE, HOOK)
QUESTION = "다른 버전(B)을 생성해 성과 테스트를 해볼까요?"
PENDING, APPROVED = "대기", "승인"
Caller = Callable[..., Dict[str, Any]]


def ab_dir(job_id: str, kind: str, index: Optional[Path] = None) -> Path:
    return S.media_root(index) / job_id / "ab" / kind


def _approved(job_id: str, index: Optional[Path]) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """(A 타임라인, 대본 selected.json, plan). 승인/선택 완료가 아니면 EngineError."""
    try:
        tl = S.studio_timeline.get_timeline(job_id, index)
    except S.JobError as e:
        raise EngineError(f"{e} — A 타임라인을 만들고 승인한 뒤 B버전을 제안한다") from e
    pend = [p["id"] for p in tl["patches"] if p["status"] == PENDING]
    if pend:
        raise EngineError(f"{job_id}: 대기 중인 패치 {', '.join(pend)}를 먼저 승인/수정/거부해야 B버전을 만든다")
    script = S.read_selected(job_id, W.SCRIPT, index)
    if script is None:
        raise EngineError(f"{job_id}: 대본 selected.json 없음 — 대본을 고른 뒤 B버전을 만든다")
    S.check_schema(S.SCRIPT_SCHEMA, script, "대본 selected.json")
    return tl, script, S.read_plan(job_id, index)


def _tops(beats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [b for b in beats if not b.get("within")]


def _short(text: str, n: int = 18) -> str:
    return text if len(text) <= n else text[:n] + "…"


# ---------- 변주별 준비 (Claude 없이 결정) ----------

def ranking_reorder(plan: Dict[str, Any], script: Dict[str, Any]) -> Tuple[Optional[List[Dict[str, Any]]], str]:
    """(새 줄 순서 또는 None, 설명/이유). 훅 뒤 상위 beat마다 그 beat_id 줄만 뒤집고 within 줄은 제자리."""
    if not plan["structure"].get("ranking"):
        return None, f"랭킹 구조가 아님({plan['structure']['id']})"
    lines = [dict(ln) for ln in script["lines"]]
    moved = []
    for b in _tops(plan["beats"])[1:]:
        idx = [i for i, ln in enumerate(lines) if ln["beat_id"] == b["id"]]
        if len(idx) >= 2:
            vals = [lines[i] for i in idx][::-1]
            for i, v in zip(idx, vals):
                lines[i] = v
            moved.append((b, vals))
    if not moved:
        return None, "순위 줄이 2개 이상인 카운트다운 beat가 없음"
    b, vals = moved[0]
    return lines, (f"랭킹 공개 순서 반전({b['id']}): '{_short(vals[-1]['text'])}' 먼저 → "
                   f"'{_short(vals[0]['text'])}' 먼저 (초반 보상 선제시)")


def structure_order(plan: Dict[str, Any]) -> Tuple[Optional[List[Dict[str, Any]]], str]:
    """(새 beat 목록 또는 None, 설명). 훅은 그대로, 나머지 구간은 원래 길이 비율을 지키며 새 순서로 다시 배치."""
    beats = [dict(b) for b in plan["beats"]]
    tops, inner = _tops(beats), [b for b in beats if b.get("within")]
    if len(tops) >= 3:
        order = [tops[0], tops[-1], *tops[1:-1]]
        desc = f"결론 선공개: '{tops[-1]['name']}'({tops[-1]['id']})를 훅 바로 뒤로"
    elif len(tops) >= 2 and inner:
        for b in inner:
            b.pop("within")
        order = [tops[0], *inner, *tops[1:]]
        desc = f"기준 선공개: '{inner[0]['name']}'({inner[0]['id']})를 훅 뒤 독립 구간으로"
        inner = []
    else:
        return None, "다시 배치할 beat가 없음(훅 뒤 상위 beat 1개, within beat 없음)"
    start, end = min(b["start_s"] for b in order[1:]), max(b["end_s"] for b in order[1:])
    durs = [b["end_s"] - b["start_s"] for b in order[1:]]
    scale, t, old_start = (end - start) / sum(durs), start, {b["id"]: b["start_s"] for b in order}
    for b, d in zip(order[1:], durs):
        b["start_s"], b["end_s"] = round(t, 3), round(t + d * scale, 3)
        t += d * scale
    host = {b["id"]: b for b in order}
    for b in inner:  # 결론 선공개: within beat는 상위 beat와 함께 옮긴다
        h = host[b["within"]]
        off = (b["start_s"] - old_start[h["id"]]) * scale
        d = (b["end_s"] - b["start_s"]) * scale
        b["start_s"] = round(min(h["start_s"] + off, h["end_s"] - d), 3)
        b["end_s"] = round(b["start_s"] + d, 3)
    out = order + inner
    for i, b in enumerate(out, 1):
        b["order"] = i
        b.pop("time_hint", None)  # 원래 구조의 시간 힌트는 새 순서에 맞지 않는다
    return out, desc + " — " + " → ".join(b["id"] for b in order)


def hook_options(plan: Dict[str, Any], script: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A 훅이 아닌 훅 후보, 다음 순위 순(에이전트 1순위 → plan 후보 순서)."""
    block = plan["elements"]["hook"]
    a = R._norm(script["inputs"]["hook"]["text"])
    cands = sorted(block["candidates"], key=lambda c: c["id"] != block["agent_pick"]["id"])
    return [c for c in cands if R._norm(c["text"]) != a]


def _variants(plan: Dict[str, Any], script: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    lines, why_r = ranking_reorder(plan, script)
    beats, why_s = structure_order(plan)
    hooks = hook_options(plan, script)
    a_hook = script["inputs"]["hook"]["text"]
    why_h = (f"초두 훅 교체: '{a_hook}' → '{hooks[0]['text']}' (다음 순위 훅 후보 {hooks[0]['id']})" if hooks
             else "A 훅 말고 다른 훅 후보가 plan.json에 없음")
    return {RANKING: {"available": lines is not None, "description": why_r, "lines": lines},
            STRUCTURE: {"available": beats is not None, "description": why_s, "beats": beats},
            HOOK: {"available": bool(hooks), "description": why_h, "hooks": hooks}}


def propose(job_id: str, index: Optional[Path] = None) -> Dict[str, Any]:
    """승인 직후 B버전 제안: 질문 + 변주 3종(가능 여부, 설명, 이미 만든 것)."""
    tl, script, plan = _approved(job_id, index)
    out = []
    for kind, v in _variants(plan, script).items():
        rec = ab_dir(job_id, kind, index) / "ab_test.json"
        out.append({"type": kind, "available": v["available"], "description": v["description"],
                    "exists": rec.is_file()})
    return {"job_id": job_id, "question": QUESTION, "a_revision": tl["revision"], "variants": out}


# ---------- B버전 만들기 ----------

def _raw(lines: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"lines": [{"beat_id": ln["beat_id"], "voice": ln["voice"], "text": ln["text"],
                       "pause_after_s": ln.get("pause_after_s", 0), "speed": ln.get("speed", 1.0)} for ln in lines]}


def _clean(raw: Dict[str, Any], spec: Dict[str, Any], what: str):
    lines, log, bad = R.clean_script(raw, spec)
    if lines is None:
        raise EngineError(f"B버전({what}) 대본이 대본 규칙을 통과하지 못함:\n- " + "\n- ".join(bad))
    return lines, log


def _swap_hook(spec: Dict[str, Any], script: Dict[str, Any], hooks: List[Dict[str, Any]]):
    """다음 순위 훅부터 차례로 첫 줄의 훅만 바꿔 규칙을 통과하는 첫 후보. (lines, log, 훅 후보)."""
    a_hook, problems = script["inputs"]["hook"]["text"], []
    for h in hooks:
        raw = _raw(script["lines"])
        first = raw["lines"][0]["text"]
        raw["lines"][0]["text"] = first.replace(a_hook, h["text"]) if a_hook in first else h["text"]
        lines, log, bad = R.clean_script(raw, dict(spec, hook=h["text"]))
        if lines is not None:
            return lines, log + [f"B: 첫 줄 훅 교체 {script['inputs']['hook']['id']} → {h['id']}"], h
        problems += [f"{h['id']}: {b}" for b in bad]
    raise EngineError("B버전(hook_swap): 규칙을 통과하는 다른 훅이 없음:\n- " + "\n- ".join(problems))


def _rewrite(spec: Dict[str, Any], script: Dict[str, Any], desc: str, call: Caller):
    """전개 구조 변주: Claude(carbon)가 새 beat 순서로 대본을 다시 쓴다(writer 규칙·재요청 그대로)."""
    block = {"type": STRUCTURE, "description": desc, "beat_order": [b["id"] for b in spec["beats"]],
             "a_script": [{k: ln[k] for k in ("beat_id", "voice", "text")} for ln in script["lines"]],
             "instruction": "A 대본과 같은 사실·같은 훅으로, beats의 새 순서대로 다시 써라. 줄을 옮기기만 하면 "
                            "어색해지는 연결어는 고친다. 새 사실을 더하지 않는다."}

    def wrapped(**kw):
        kw["user"] += "\n\nB버전(A/B 테스트) 지시:\n" + json.dumps(block, ensure_ascii=False, indent=1)
        return call(**kw)

    result, attempts = W.generate(spec, wrapped)
    c = result["chosen"]
    return c["lines"], c["log"] + [f"B: 전개 순서 변주(Claude 시도 {attempts}회)"]


def _flip_countdown(tl: Dict[str, Any]) -> List[str]:
    notes = []
    for e in tl["edits"]:
        p = e.get("params") or {}
        if e["op"] == "motion_card" and p.get("kind") == "rank_countdown" and "from" in p and "to" in p:
            p["from"], p["to"] = p["to"], p["from"]
            notes.append(f"편집 {e['id']} 모션 카드 카운트다운 방향을 {p['to']}→{p['from']}에서 {p['from']}→{p['to']}로"
                         "(순위 공개 순서와 맞춤, 새 편집 추가 없음)")
    return notes


def create(job_id: str, kind: str, call: Optional[Caller] = None, index: Optional[Path] = None,
           knowledge_dir: Optional[Path] = None) -> Dict[str, Any]:
    """B버전 대본·타임라인·A/B 기록을 media/<job>/ab/<kind>/에 쓴다. {record, script, timeline, dir}."""
    if kind not in KINDS:
        raise EngineError(f"알 수 없는 변주: {kind} (가능: {', '.join(KINDS)})")
    tl_a, script, plan = _approved(job_id, index)
    if S.jobs.get_job(job_id, index)["status"] == S.jobs.DONE:
        raise EngineError(f"{job_id}: 완료된 job")
    v = _variants(plan, script)[kind]
    if not v["available"]:
        raise EngineError(f"{job_id}: {kind} B버전을 만들 수 없음 — {v['description']}")
    out_dir = ab_dir(job_id, kind, index)
    if out_dir.exists():
        raise EngineError(f"{job_id}: {kind} B버전이 이미 있음({out_dir}) — 변주 종류마다 1개만 둔다")
    try:
        kb = K.load(knowledge_dir)
    except K.KnowledgeError as e:
        raise EngineError(str(e)) from e
    channel = S.jobs.get_channel(plan["channel"])
    inputs = copy.deepcopy(script["inputs"])
    plan_b = copy.deepcopy(plan)
    desc = v["description"]
    if kind == STRUCTURE:
        plan_b["beats"] = v["beats"]
    spec = W.build_spec(plan_b, inputs, kb, None, channel, 1)
    if kind == RANKING:
        lines, log = _clean(_raw(v["lines"]), spec, kind)
        log.append("B: 카운트다운 줄 순서 반전")
    elif kind == HOOK:
        lines, log, h = _swap_hook(spec, script, v["hooks"])
        inputs["hook"] = {"id": h["id"], "text": h["text"], "source": "agent_pick"}
        desc = f"초두 훅 교체: '{script['inputs']['hook']['text']}' → '{h['text']}' (다음 순위 훅 후보 {h['id']})"
    else:
        lines, log = _rewrite(spec, script, desc, call or default_call)
    script_b = W.script_candidate(job_id, spec, {"lines": lines, "log": log, "reason": desc}, f"b_{kind}", False, inputs)
    top_caption = next((e["params"]["text"] for e in tl_a["edits"]
                        if e["op"] == "top_caption" and (e.get("params") or {}).get("text")), inputs["top_caption"]["text"])
    tl_b = TB.build(job_id, plan_b, script_b, top_caption, channel, tl_a.get("direction"), tl_a.get("preset"))
    tl_b["variant"] = "B"
    if tl_b["voice"]["mode"] == tl_a["voice"]["mode"]:
        tl_b["voice"] = copy.deepcopy(tl_a["voice"])
    notes = _flip_countdown(tl_b) if kind == RANKING else []
    S.jobs.validate("timeline", tl_b)
    base = f"A 리비전 {tl_a['revision']} 기준"
    if tl_a["revision"]:
        base += ", A의 리비전 0 이후 편집은 옮기지 않고 T-10 기본 편집에서 시작"
    tl_path = S.studio_timeline.timeline_dir(job_id, index, kind) / "timeline.json"
    record = {"source_job": job_id, "variant": "B",
              "variation": {"type": kind, "description": "; ".join([desc, base, *notes])},
              "timeline": tl_path.relative_to(S.media_root(index).parent).as_posix(), "status": "진행",
              "created_at": S.jobs.now()}
    S.jobs.validate("ab_test", record)
    S.write_json_atomic(out_dir / "script.json", script_b)
    S.write_json_atomic(out_dir / "script.tts.json", S.tts_lines(script_b["lines"]))
    S.studio_timeline.init_timeline(job_id, tl_b, index, variant=kind)  # 판 0 + 스냅샷(#55: B도 studio 승인 흐름)
    S.write_json_atomic(out_dir / "ab_test.json", record)
    return {"record": record, "script": script_b, "timeline": tl_b, "dir": out_dir}


def _propose_text(out: Dict[str, Any]) -> str:
    lines = [f"[A/B] {out['job_id']} (A 리비전 {out['a_revision']}) {out['question']}"]
    for v in out["variants"]:
        mark = "가능" if v["available"] else "불가"
        lines.append(f"  {v['type']} [{mark}{', 이미 있음' if v['exists'] else ''}] {v['description']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m script.abtest", description="상시 A/B 테스트 B버전(T-11)")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("propose", help="승인 직후 B버전 변주 3종 제안")
    c = sub.add_parser("create", help="B버전 대본·타임라인·A/B 기록 만들기")
    c.add_argument("--variant", required=True, choices=KINDS)
    for s in (a, c):
        s.add_argument("job_id")
        s.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    args = p.parse_args(argv)
    try:
        if args.cmd == "propose":
            print(_propose_text(propose(args.job_id, args.index)))
        else:
            out = create(args.job_id, args.variant, index=args.index)
            tl = out["timeline"]
            print(f"[완료] {out['dir']} (B 타임라인 {tl['duration_sec']}s, 편집 "
                  f"{', '.join(e['op'] for e in tl['edits'])})\n{out['record']['variation']['description']}")
    except (RuntimeError, ValueError) as e:  # EngineError·JobError·llm.LLMError
        print(f"[실패] {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
