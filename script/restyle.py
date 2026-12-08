"""스타일 바꾸기 새 브리프 (T-11, #46). 정본 규칙: docs/production.md §3·§4.

  python -m script.restyle queue                       # 스타일 바꾸기 대기 목록(job, 요소, 반려 사유)
  python -m script.restyle brief JOB_ID ELEMENT [--n 3]

재생성 2회 뒤에도 반려된 요소(state '스타일 바꾸기')를 같은 방식으로 다시 돌리지 않고 neon(role=neon)이 방향을 새로 잡는다.
입력(brief_inputs.py): 레퍼런스 분석 + 이 요소의 반려 사유 전체(모든 라운드)·반려된 후보 + 같은 채널 과거 선택.
- 글 요소(훅·제목·상단 캡션·대본): Claude가 brief + 새 후보 → 코드 규칙(rules.py: 인사 금지·글자 수·단어 수·대본 규칙)
  + 반려된 문구와 같은 후보 제거 → 부족하면 사유를 붙여 한 번 다시 묻고, 또 부족하면 실패(상태는 그대로).
- 연출 요소(style_preferences.json items): 반려된 1순위 option을 빼고 남은 option을 이유와 함께 다시 낸다.
  모두 반려됐으면 Claude가 새 option을 제안하고 후보 파일에 proposed_new_option(확장 규칙 후보)으로 표시한다.
  style_preferences.json(prompts/, 잠금)은 고치지 않는다 — 반영은 neon이 확장 규칙대로 한다.
성공하면 media/<job>/<요소>/brief.json을 쓰고 studio jobs.new_brief(round 0, 생성 중) → 후보 파일 → 후보 준비.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if __name__ == "__main__" and not __package__:  # `python script/restyle.py`로 실행해도 동작
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "script"

from . import brief_inputs as BI  # noqa: E402
from . import engine as E  # noqa: E402
from . import knowledge as K  # noqa: E402
from . import prompt as P  # noqa: E402
from . import rules as R  # noqa: E402
from . import store as S  # noqa: E402
from . import writer as W  # noqa: E402
from .engine import default_call  # noqa: E402,F401  (테스트가 restyle.default_call을 바꿔 끼운다)
from .store import EngineError  # noqa: E402

TEXT = {name: key for key, name in S.ELEMENTS.items()}  # 훅·제목·상단 캡션 → plan 키
LIST_KEY = {"hook": "hooks", "title": "titles", "top_caption": "top_captions"}  # prompt.response_schema 항목
PREFIX = {"hook": "rh", "title": "rt", "top_caption": "rc", "script": "rs"}  # 새 후보 id(이전 라운드 id와 구분)
NEW_OPTION = "proposed_new_option"
EXTENSION_NOTE = ("docs/production.md §3 확장 규칙 후보: neon 승인 후 prompts/knowledge/style_preferences.json "
                  "options에 추가한다(지금은 이 job 후보로만 쓴다)")
Caller = Callable[..., Dict[str, Any]]

SYSTEM = """너는 neon(상위 판단 모델)이다. 한 요소의 후보가 재생성 2회 뒤에도 모두 반려되어 '스타일 바꾸기'로 넘어왔다
(docs/production.md §4). 같은 방식으로 다시 돌리지 말고 방향을 새로 잡아 새 브리프와 새 후보를 낸다.
- 입력: rejections = 이 요소의 반려 사유 전체(모든 라운드), rejected = 반려된 후보, channel_picks = 같은 채널에서 과거에
  선택된 후보, references = 레퍼런스 분석(analyze/ 결과)과 닮은 지식 사례.
- brief.direction: 새 방향 한 단락. brief.avoid: 반려 사유에서 뽑은 피할 점(사유마다 하나 이상).
  brief.keep: channel_picks에서 다시 조합할 점(없으면 빈 목록). brief.references_used: 참고한 분석 path나 reference_cases id.
- 새 후보는 rejected와 문구·접근이 분명히 달라야 한다. 반려된 문구를 그대로 다시 쓰지 않는다.
- 사실이 아닌 내용을 지어내지 않는다. avoid_words는 쓰지 않는다.
- problems_last_time이 있으면 지난 응답이 코드 규칙에서 걸린 이유다. 모두 고쳐서 다시 낸다."""

TEXT_RULES = {
    "hook": "훅(0~2초): 주제 명확성 + 호기심 공백. 상투적 인사(greeting_patterns)로 시작 금지. "
            "trigger_ids에는 실제로 쓴 hook_triggers id.",
    "title": "제목: 핵심 키워드 + 후킹 어휘 − TMI. 공백 제외 글자 수는 title_rule 범위, 홀수 길이 우선.",
    "top_caption": "상단 캡션: 기본 caption_rule.default_words 단어(이 후보가 하나 이상 있어야 한다). 바꿀 때만 "
                   "variation_basis keyword(variation_ref = 캡션에 든 핵심 키워드) 또는 reference(variation_ref = "
                   "reference_cases id)와 variation_reason. 기본 단어 수면 basis none, ref·reason은 빈 문자열.",
}
DIRECTION_RULES = """연출 요소: options 중 rejected_options(라운드마다 반려된 1순위)는 다시 1순위로 내지 않는다.
- 남은 option이 있으면 options에 남은 option마다 이유(반려 사유를 어떻게 피하는지, 채널 과거 선택과 어떻게 맞는지)를 쓰고
  pick에 1순위 id와 이유. - 남은 option이 없으면 new_options에 지금 목록에 없는 새 option(id는 영문 snake_case)을 제안하고
  pick.index로 1순위."""

_S = {"type": "string"}
BRIEF = P._obj({"direction": _S, "avoid": {"type": "array", "items": _S}, "keep": {"type": "array", "items": _S},
                "references_used": {"type": "array", "items": _S}})


def _with_brief(schema: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(schema)
    out["properties"] = {"brief": BRIEF, **out["properties"]}
    out["required"] = ["brief"] + [k for k in out["required"] if k != "brief"]
    return out


def _brief(raw: Any) -> Dict[str, Any]:
    b = raw.get("brief") if isinstance(raw, dict) and isinstance(raw.get("brief"), dict) else {}
    lists = {k: [s.strip() for s in b.get(k) or [] if isinstance(s, str) and s.strip()]
             for k in ("avoid", "keep", "references_used")}
    return {"direction": (b.get("direction") or "").strip(), **lists}


def _ask(call: Caller, system: str, user: Callable[[List[str]], str], schema: Dict[str, Any],
         check: Callable[[Any], Tuple[Optional[Dict[str, Any]], List[str]]]):
    """neon에 묻고 코드 규칙으로 검사. 부족하면 사유를 붙여 한 번만 다시 묻는다. (결과, 응답, 시도 수)."""
    problems: List[str] = []
    for attempt in (1, 2):
        raw = call(system=system, user=user(problems), schema=schema, role="neon")
        result, problems = check(raw)
        if result is not None:
            return result, raw, attempt
    raise EngineError("스타일 바꾸기: neon에 두 번 물었지만 규칙을 통과한 후보가 모자람:\n- " + "\n- ".join(problems))


def _message(body: Dict[str, Any], problems: List[str], what: str) -> str:
    if problems:
        body = dict(body, problems_last_time=problems)
    return f"아래 JSON 입력으로 새 브리프와 {what}을(를) 응답 스키마대로만 답하라.\n\n" + \
        json.dumps(body, ensure_ascii=False, indent=1)


# ---------- 글 요소: 훅·제목·상단 캡션 ----------

def _clean(key: str, cands: Any, ctx: Dict[str, Any]):
    if key == "hook":
        return R.clean_hooks(cands, ctx["greetings"], ctx["avoid"])
    if key == "title":
        tr = ctx["title_rule"]
        return R.clean_titles(cands, ctx["avoid"], tr["min_chars"], tr["max_chars"], tr["odd_first"])
    return R.clean_captions(cands, ctx["ref_ids"], ctx["avoid"], ctx["caption_words"])


def _text_check(key: str, ctx: Dict[str, Any], rejected: List[str]):
    label, n = S.ELEMENTS[key], ctx["n"]

    def check(raw: Any):
        if not isinstance(raw, dict):
            return None, ["응답이 JSON 객체가 아님"]
        kept, dropped = _clean(key, raw.get("candidates"), ctx)
        fresh = []
        for c in kept:
            if BI.same_as_rejected(c["text"], rejected):
                dropped.append(f"{label} '{c['text']}': 반려된 후보와 같음 — 새 방향으로 다시 쓴다")
            else:
                fresh.append(c)
        problems = [f"{label} 후보가 규칙 통과 후 {len(fresh)}개 — {n}개 필요"] if len(fresh) < n else []
        if key == "top_caption" and fresh and not any(c["variation_basis"] == R.BASIS_NONE for c in fresh):
            problems.append(f"상단 캡션에 기본 {ctx['caption_words']}단어 후보가 하나도 없음")
        if problems:
            return None, problems + dropped
        if key == "top_caption":
            fresh = [c for c in fresh if c["variation_basis"] == R.BASIS_NONE] + \
                    [c for c in fresh if c["variation_basis"] != R.BASIS_NONE]
        top, chosen, reason = R.pick(fresh, raw.get("pick"), label, n)
        cands = []
        for i, c in enumerate(top, 1):
            shaped = E._shape(key, dict({k: v for k, v in c.items() if k != "src"}, id=f"{PREFIX[key]}{i}"))
            cands.append(shaped)
            if c is chosen:
                pick = {"id": shaped["id"], "label": shaped["text"], "reason": reason}
        return {"candidates": cands, "agent_pick": pick, "dropped": dropped}, []

    return check


def _text_body(key: str, ctx: Dict[str, Any], plan: Dict[str, Any], inputs: Dict[str, Any]) -> Dict[str, Any]:
    rules: Dict[str, Any] = {"rule": TEXT_RULES[key], "avoid_words": ctx["avoid"]}
    if key == "hook":
        rules.update(hook_triggers=[P._brief(t) for t in ctx["kb"]["hook_triggers"]], greeting_patterns=ctx["greetings"])
    elif key == "title":
        rules["title_rule"] = ctx["title_rule"]
    else:
        rules.update(caption_rule={"default_words": ctx["caption_words"]}, reference_ids=ctx["ref_ids"])
    return {"element": S.ELEMENTS[key], "count": ctx["ask_n"], "channel": ctx["channel"], "material": plan["material"],
            "structure": {k: plan["structure"][k] for k in ("id", "name")},
            "beats": [{k: b[k] for k in ("id", "name", "summary")} for b in plan["beats"]], **rules, **inputs}


def _restyle_text(job_id: str, key: str, el: Dict[str, Any], plan: Dict[str, Any], opened, kb, n: int,
                  call: Caller, index: Optional[Path]) -> Dict[str, Any]:
    states = S.element_states(opened["job"])
    ctx = E.build_context(job_id, plan["material"], plan["format"], n, kb, opened, states)
    inputs = BI.collect(job_id, S.ELEMENTS[key], el, plan, kb, index, key)
    item = P.response_schema([plan["structure"]["id"]], P.trigger_ids(kb))["properties"][LIST_KEY[key]]
    schema = _with_brief(P._obj({"candidates": item, "pick": P._obj({"index": {"type": "integer"}, "reason": _S})}))
    body = _text_body(key, ctx, plan, inputs)
    result, raw, attempts = _ask(call, SYSTEM, lambda pr: _message(body, pr, f"{S.ELEMENTS[key]} 후보 {ctx['ask_n']}개"),
                                 schema, _text_check(key, ctx, inputs["rejected"]))
    plan = copy.deepcopy(plan)
    plan["elements"][key] = {"element": S.ELEMENTS[key], "stored": True, "candidates": result["candidates"],
                             "agent_pick": result["agent_pick"]}
    ids = ", ".join(c["id"] for c in result["candidates"])
    plan["rules"]["log"].append(f"스타일 바꾸기 {S.jobs.now()}: {S.ELEMENTS[key]} 새 브리프 → 후보 {ids}")
    S.validate_plan(plan)
    brief = _write_brief(job_id, S.ELEMENTS[key], "text", inputs, raw, result, attempts, index)
    S.jobs.new_brief(job_id, S.ELEMENTS[key], index=index)
    S.write_plan(plan, index)
    S.store_candidates(plan, index, keys=[key])
    return brief


# ---------- 글 요소: 대본 ----------

def _restyle_script(job_id: str, el: Dict[str, Any], plan: Dict[str, Any], opened, kb, n: int, call: Caller,
                    index: Optional[Path]) -> Dict[str, Any]:
    picks = S.resolve_picks(plan, index)
    spec = W.build_spec(plan, picks, kb, el, opened["channel"], n)
    inputs = BI.collect(job_id, W.SCRIPT, el, plan, kb, index, None)
    schema = _with_brief(P.script_schema([b["id"] for b in spec["beats"]]))

    def user(problems: List[str]) -> str:
        return P.script_message(spec, problems) + "\n\n스타일 바꾸기 입력(새 브리프의 근거):\n" + \
            json.dumps(inputs, ensure_ascii=False, indent=1)

    result, raw, attempts = _ask(call, SYSTEM + "\n\n" + P.SCRIPT_SYSTEM, user, schema, lambda r: W.process(r, spec))
    cands = W.script_candidates(job_id, spec, result, picks, prefix=PREFIX["script"])
    top = next(c for c in cands if c["agent_pick"])
    out = {"candidates": cands, "agent_pick": {"id": top["id"], "label": W._label(top), "reason": result["reason"]},
           "dropped": result["dropped"]}
    brief = _write_brief(job_id, W.SCRIPT, "text", inputs, raw, out, attempts, index)
    S.jobs.new_brief(job_id, W.SCRIPT, index=index)
    W.store_scripts(job_id, cands, result["reason"], index)
    return brief


# ---------- 연출 요소 ----------

def _direction_check(options: List[Dict[str, Any]], remaining: List[str], fav: Optional[str], n: int):
    known = {o["id"] for o in options}

    def keep_remaining(raw: Dict[str, Any]):
        reasons = {o.get("id"): (o.get("reason") or "").strip() for o in raw.get("options") or [] if isinstance(o, dict)}
        order = [i for i in reasons if i in remaining] + [i for i in remaining if i not in reasons]
        by_id = {o["id"]: o for o in options}
        cands = [dict(by_id[i], restyle_reason=reasons.get(i) or "남은 option(이유 없음)") for i in order]
        raw_pick = raw.get("pick") if isinstance(raw.get("pick"), dict) else {}
        pid = raw_pick.get("id") if raw_pick.get("id") in remaining else (fav or order[0])
        why = (raw_pick.get("reason") or "").strip() if pid == raw_pick.get("id") else \
            f"(neon 1순위가 남은 option이 아니어서 {'채널 과거 선택' if pid == fav else '남은 첫 option'}으로)"
        return {"candidates": cands, "pick_id": pid, "reason": why or reasons.get(pid, "")}, []

    def propose_new(raw: Dict[str, Any]):
        cands, dropped = [], []
        for o in [o for o in raw.get("new_options") or [] if isinstance(o, dict)]:
            oid, name = (o.get("id") or "").strip(), (o.get("name") or "").strip()
            if not S.CHOICE_ID_RE.match(oid) or not name:
                dropped.append(f"새 option {oid!r}: id(영문·숫자·_·-)나 name이 올바르지 않음")
            elif oid in known or oid in {c["id"] for c in cands}:
                dropped.append(f"새 option {oid!r}: 이미 있는 option id — 목록에 없는 새 option을 낸다")
            else:
                cands.append({"id": oid, "name": name, "description": (o.get("description") or "").strip(),
                              "source": "neon 스타일 바꾸기 제안", "status": "proposed", NEW_OPTION: True,
                              "extension_rule": EXTENSION_NOTE, "restyle_reason": (o.get("reason") or "").strip()})
        if not cands:
            return None, ["새 option이 하나도 남지 않음"] + dropped
        cands = cands[:n]
        raw_pick = raw.get("pick") if isinstance(raw.get("pick"), dict) else {}
        idx = raw_pick.get("index")
        pid = cands[idx]["id"] if isinstance(idx, int) and 0 <= idx < len(cands) else cands[0]["id"]
        return {"candidates": cands, "pick_id": pid, "reason": (raw_pick.get("reason") or "").strip(),
                "dropped": dropped}, []

    def check(raw: Any):
        if not isinstance(raw, dict):
            return None, ["응답이 JSON 객체가 아님"]
        return keep_remaining(raw) if remaining else propose_new(raw)

    return check


def _direction_schema(remaining: List[str]) -> Dict[str, Any]:
    if remaining:
        ids = {"type": "string", "enum": list(remaining)}
        return _with_brief(P._obj({"options": {"type": "array", "items": P._obj({"id": ids, "reason": _S})},
                                   "pick": P._obj({"id": ids, "reason": _S})}))
    new = P._obj({"id": _S, "name": _S, "description": _S, "reason": _S})
    return _with_brief(P._obj({"new_options": {"type": "array", "items": new},
                               "pick": P._obj({"index": {"type": "integer"}, "reason": _S})}))


def _restyle_direction(job_id: str, item: Dict[str, Any], el: Dict[str, Any], plan: Optional[Dict[str, Any]], kb,
                       n: int, call: Caller, index: Optional[Path]) -> Dict[str, Any]:
    name = item["name"]
    options = [o for o in item.get("options") or [] if isinstance(o, dict) and o.get("id")]
    rejected = BI.rejected_option_ids(el)
    remaining = [o["id"] for o in options if o["id"] not in rejected]
    inputs = BI.collect(job_id, name, el, plan, kb, index, None)
    fav = BI.favorite(inputs["channel_picks"], remaining)
    by_id = {o["id"]: o for o in options}
    body = {"element": name, "style_item": {k: item[k] for k in ("id", "name", "description") if k in item},
            "rule": DIRECTION_RULES,
            "options": [{k: o[k] for k in ("id", "name", "description", "accept", "replace") if k in o} for o in options],
            "rejected_options": [{"id": i, "name": by_id.get(i, {}).get("name", i)} for i in rejected],
            "remaining_options": remaining, "new_option_count": n, **inputs}
    if plan:
        body["material"] = plan["material"]
    what = "남은 option의 이유와 1순위" if remaining else f"새 option 최대 {n}개"
    result, raw, attempts = _ask(call, SYSTEM, lambda pr: _message(body, pr, what), _direction_schema(remaining),
                                 _direction_check(options, remaining, fav, n))
    pick = next(c for c in result["candidates"] if c["id"] == result["pick_id"])
    label = pick.get("name") or pick["id"]
    tag = "새 option 제안(확장 규칙 후보)" if not remaining else f"반려된 {', '.join(rejected)} 제외"
    reason = f"스타일 바꾸기: {tag}; {result['reason'] or pick['restyle_reason']}".strip()
    files = {c["id"]: {**c, "job_id": job_id, "element": name, "style_item": item.get("id"),
                       "agent_pick": c["id"] == pick["id"]} for c in result["candidates"]}
    out = {"candidates": result["candidates"], "agent_pick": {"id": pick["id"], "label": label, "reason": reason},
           "excluded": rejected, "new_options": not remaining, "dropped": result.get("dropped", [])}
    brief = _write_brief(job_id, name, "direction", inputs, raw, out, attempts, index)
    S.jobs.new_brief(job_id, name, index=index)
    S.write_candidates(job_id, name, files, index)
    S.jobs.candidates_ready(job_id, name, agent_pick={"id": pick["id"], "label": label}, reason=reason, index=index)
    return brief


# ---------- 공통 ----------

def brief_path(job_id: str, element: str, index: Optional[Path] = None) -> Path:
    return S.jobs.element_dir(job_id, element, index) / "brief.json"


def _write_brief(job_id: str, element: str, kind: str, inputs: Dict[str, Any], raw: Any, out: Dict[str, Any],
                 attempts: int, index: Optional[Path]) -> Dict[str, Any]:
    """media/<job>/<요소>/brief.json: 이 요소의 현재 브리프(정본 1개, 새 스타일 바꾸기 때 덮어쓴다)."""
    brief = {"job_id": job_id, "element": element, "kind": kind, "created_at": S.jobs.now(), "by": "neon",
             "inputs": inputs, "brief": _brief(raw), "candidates": [c["id"] for c in out["candidates"]],
             "agent_pick": out["agent_pick"], "attempts": attempts}
    for k in ("excluded", "new_options", "dropped"):
        if k in out:
            brief[k] = out[k]
    S.write_json_atomic(brief_path(job_id, element, index), brief)
    return dict(brief, candidate_data=out["candidates"])


def restyle(job_id: str, element: str, n: int = 3, call: Optional[Caller] = None, index: Optional[Path] = None,
            knowledge_dir: Optional[Path] = None) -> Dict[str, Any]:
    """스타일 바꾸기 요소에 새 브리프를 쓰고 새 후보로 round 0·후보 준비까지. brief(dict)를 돌려준다."""
    if n < 1:
        raise EngineError("--n은 1 이상")
    opened = S.ensure_job(job_id, index)
    job = opened["job"]
    if job["status"] == S.jobs.DONE:
        raise EngineError(f"{job_id}: 완료된 job")
    el = job["elements"].get(element)
    if el is None or el["state"] != S.jobs.RESTYLE:
        state = el["state"] if el else "없음"
        raise EngineError(f"{job_id}: {element}이(가) '{state}' 상태 — 스타일 바꾸기(재생성 2회 후 반려)만 새 브리프를 쓴다")
    try:
        kb = K.load(knowledge_dir)
        items = {it["name"]: it for it in K.style_elements(knowledge_dir)}
    except K.KnowledgeError as e:
        raise EngineError(str(e)) from e
    plan = S.read_plan(job_id, index) if S.plan_path(job_id, index).is_file() else None
    call = call or default_call
    if element in TEXT or element == W.SCRIPT:
        if plan is None:
            raise EngineError(f"{job_id}: plan.json 없음 — 글 요소 새 브리프에는 전개 플랜이 필요")
        if element == W.SCRIPT:
            return _restyle_script(job_id, el, plan, opened, kb, n, call, index)
        return _restyle_text(job_id, TEXT[element], el, plan, opened, kb, n, call, index)
    if element in items:
        return _restyle_direction(job_id, items[element], el, plan, kb, n, call, index)
    raise EngineError(f"{element}: script/가 새 브리프를 쓰는 요소가 아님(글: {', '.join([*TEXT, W.SCRIPT])}, "
                      f"연출: {', '.join(items)})")


def _summary(b: Dict[str, Any]) -> str:
    lines = [f"[완료] {b['job_id']} {b['element']}: 새 브리프 → round 0, 후보 준비 (시도 {b['attempts']}회)",
             f"방향: {b['brief']['direction'] or '(없음)'}", f"반려 사유 {len(b['inputs']['rejections'])}건, "
             f"채널 과거 선택 {len(b['inputs']['channel_picks'])}건, 분석 {len(b['inputs']['references']['analyses'])}건"]
    for c in b["candidate_data"]:
        mark = " ← 1순위" if c["id"] == b["agent_pick"]["id"] else ""
        extra = " [새 option 제안]" if c.get(NEW_OPTION) else ""
        text = c.get("text") or c.get("name") or (c.get("lines") or [{}])[0].get("text", "")
        lines.append(f"  {c['id']} {text}{extra}{mark}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m script.restyle", description="스타일 바꾸기 새 브리프(T-11)")
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("queue", help="스타일 바꾸기 대기 목록")
    b = sub.add_parser("brief", help="새 브리프 → 새 후보(round 0, 후보 준비)")
    b.add_argument("job_id")
    b.add_argument("element", help="요소 이름(훅·제목·상단 캡션·대본·연출 요소)")
    b.add_argument("--n", type=int, default=3, help="새 후보 수(기본 3)")
    for a in (q, b):
        a.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    args = p.parse_args(argv)
    try:
        if args.cmd == "queue":
            rows = S.jobs.restyle_queue(args.index)
            print("\n".join(f"{r['job_id']} {r['element']}: {' / '.join(r['rejections'])}" for r in rows)
                  or "스타일 바꾸기 대기 없음")
        else:
            print(_summary(restyle(args.job_id, args.element, args.n, index=args.index)))
    except (RuntimeError, ValueError) as e:  # EngineError·JobError·llm.LLMError: 사용자에게 그대로 보여 준다
        print(f"[실패] {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
