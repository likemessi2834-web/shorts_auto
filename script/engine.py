"""포맷별 전개 엔진 (T-09, #44): 소재 → 전개 플랜(plan.json) + 훅·제목·상단 캡션 위자드 후보.

  python -m script.engine plan JOB_ID --material TEXT|--inbox-id ID [--format story|ranking|expose|breaking|auto] [--n 3]

흐름: 지식(prompts/knowledge) 힌트로 구조 후보 → Claude(role=carbon, JSON 스키마)가 구조·beat·후보·1순위 결정
→ 코드가 결정적 규칙 강제(script/rules.py) → 부족하면 사유를 붙여 한 번 다시 묻고, 또 부족하면 실패
→ media/<job id>/plan.json(원자적 쓰기, script/plan.schema.json 검증) → studio.jobs로 후보 저장·후보 준비.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if __name__ == "__main__" and not __package__:  # `python script/engine.py`로 실행해도 동작
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "script"

from . import knowledge as K  # noqa: E402
from . import prompt as P  # noqa: E402
from . import rules as R  # noqa: E402
from . import store as S  # noqa: E402
from .store import EngineError  # noqa: E402

FORMATS = K.FORMATS + ("auto",)
EXTRA = 2  # 규칙에서 빠질 몫까지 n+EXTRA개를 요청하고 n개만 남긴다
Caller = Callable[..., Dict[str, Any]]


def default_call(**kw) -> Dict[str, Any]:
    """Claude 창구(scripts/llm.py). API 한도 소진 시 llm.py가 Claude Code로 넘긴다."""
    sys.path.insert(0, str(S.ROOT / "scripts"))
    import llm  # noqa: E402

    return llm.call_json(effort="high", max_tokens=16000, **kw)


def build_context(job_id: str, material: Dict[str, Any], fmt: str, n: int, kb, opened: Dict[str, Any],
                  states: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    if fmt not in FORMATS:
        raise EngineError(f"알 수 없는 포맷: {fmt} (가능: {', '.join(FORMATS)})")
    if n < 1:
        raise EngineError("--n은 1 이상")
    text = S.material_text(material)
    ch = opened["channel"]
    greetings, greeting_src = R.greeting_patterns(kb)
    lo = K.trigger_setting(kb, "title_formula", "min_chars", R.TITLE_MIN)
    hi = K.trigger_setting(kb, "title_formula", "max_chars", R.TITLE_MAX)
    return {
        "job_id": job_id, "kb": kb, "material": material, "format": fmt, "n": n, "ask_n": n + EXTRA,
        "channel": {"channel_name": ch["channel_name"], "display_name": ch.get("display_name", ""),
                    "concept": ch.get("concept", ""), "voice": ch.get("voice", {})},
        "candidates": K.candidate_structures(kb, text, fmt),
        "matched": K.match_material(kb, text),
        "suggested_triggers": K.suggested_triggers(kb, text),
        "ranking_ids": K.ranking_ids(kb),
        "title_rule": {"min_chars": lo, "max_chars": hi, "odd_first": True, "count": "공백 제외"},
        "caption_words": K.trigger_setting(kb, "three_word_copy", "words", R.CAPTION_WORDS),
        "avoid": K.avoid_words(kb), "greetings": greetings, "greeting_source": greeting_src,
        "ref_ids": [r["id"] for r in kb["reference_cases"]],
        "rejections": {s["element"]: s["rejections"] for s in states.values() if s["rejections"]},
    }


def _persona(raw: Dict[str, Any], sid: str, ctx: Dict[str, Any], log: List[str]) -> Dict[str, Any]:
    pb = raw.get("persona_bundle") if isinstance(raw.get("persona_bundle"), dict) else {}
    default_mode = (ctx["channel"]["voice"] or {}).get("mode") or "single"
    mode, reason = pb.get("voice_mode"), (pb.get("reason") or "").strip()
    if mode not in ("single", "dual"):
        log.append(f"persona_bundle.voice_mode {mode!r} → 채널 기본 {default_mode}")
        mode = default_mode
    if mode == "dual" and not reason:
        log.append("persona_bundle: 이중 보이스 이유가 없어 단일 보이스로")
        mode = "single"

    def val(key: str, fallback: str) -> str:
        return (pb.get(key) or "").strip() or fallback

    return {"topic": val("topic", ctx["material"]["title"]), "structure_id": sid,
            "voice_timbre": val("voice_timbre", "미정"), "prosody": val("prosody", "미정"),
            "voice_mode": mode, "reason": reason}


def process(raw: Any, ctx: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Claude 응답에 결정적 규칙 적용. (결과, 위반 사유). 위반이 있으면 결과는 None."""
    if not isinstance(raw, dict):
        return None, ["응답이 JSON 객체가 아님"]
    n, kb = ctx["n"], ctx["kb"]
    eligible = {c["structure"]["id"]: c for c in ctx["candidates"]}
    sid = raw.get("structure_id")
    problems: List[str] = []
    beats: List[Dict[str, Any]] = []
    log: List[str] = []
    if sid not in eligible:
        problems.append(f"structure_id {sid!r}는 후보({', '.join(eligible)})에 없음")
    else:
        beats, log, v = R.fix_beats(raw.get("beats"), eligible[sid]["structure"], sid in ctx["ranking_ids"])
        problems += v
    hooks, d1 = R.clean_hooks(raw.get("hooks"), ctx["greetings"], ctx["avoid"])
    tr = ctx["title_rule"]
    titles, d2 = R.clean_titles(raw.get("titles"), ctx["avoid"], tr["min_chars"], tr["max_chars"], tr["odd_first"])
    caps, d3 = R.clean_captions(raw.get("top_captions"), ctx["ref_ids"], ctx["avoid"], ctx["caption_words"])
    dropped = d1 + d2 + d3
    for label, kept in (("훅", hooks), ("제목", titles), ("상단 캡션", caps)):
        if len(kept) < n:
            problems.append(f"{label} 후보가 규칙 통과 후 {len(kept)}개 — {n}개 필요")
    if caps and not any(c["variation_basis"] == R.BASIS_NONE for c in caps):
        problems.append(f"상단 캡션에 기본 {ctx['caption_words']}단어 후보가 하나도 없음")
    if problems:
        return None, problems + dropped
    picks = raw.get("picks") if isinstance(raw.get("picks"), dict) else {}
    out = {"structure_id": sid, "structure_reason": (raw.get("structure_reason") or "").strip(),
           "beats": beats, "log": log, "dropped": dropped,
           "persona_bundle": _persona(raw, sid, ctx, log), "elements": {}}
    if caps:
        defaults = [c for c in caps if c["variation_basis"] == R.BASIS_NONE]
        caps = defaults + [c for c in caps if c["variation_basis"] != R.BASIS_NONE]  # 기본 3단어가 앞
    for key, kept, prefix in (("hook", hooks, "h"), ("title", titles, "t"), ("top_caption", caps, "c")):
        label = S.ELEMENTS[key]
        top, chosen, reason = R.pick(kept, picks.get(key), label, n)
        cands = []
        for i, c in enumerate(top, 1):
            c = {k: v for k, v in c.items() if k != "src"}
            c["id"] = f"{prefix}{i}"
            cands.append(c)
            if top[i - 1] is chosen:
                pick = {"id": c["id"], "label": c["text"], "reason": reason}
        out["elements"][key] = {"candidates": cands, "agent_pick": pick}
    return out, []


def _shape(key: str, c: Dict[str, Any]) -> Dict[str, Any]:
    """plan.json 후보 형식으로 필드를 맞춘다."""
    if key == "hook":
        return {"id": c["id"], "text": c["text"], "trigger_ids": list(c.get("trigger_ids") or []),
                "reason": c.get("reason") or ""}
    if key == "title":
        return {"id": c["id"], "text": c["text"], "chars": c["chars"], "keyword": c.get("keyword") or "",
                "hook_word": c.get("hook_word") or "", "reason": c.get("reason") or ""}
    return {k: c[k] for k in ("id", "text", "words", "variation_basis", "variation_ref", "variation_reason")}


def generate(ctx: Dict[str, Any], call: Caller) -> Tuple[Dict[str, Any], int]:
    """Claude에 묻고 규칙을 적용. 부족하면 사유를 붙여 한 번만 다시 묻는다. (결과, 시도 수)."""
    schema = P.response_schema(P.structure_ids(ctx["candidates"]), P.trigger_ids(ctx["kb"]))
    problems: List[str] = []
    for attempt in (1, 2):
        raw = call(system=P.SYSTEM, user=P.user_message(ctx, problems), schema=schema, role="carbon")
        result, problems = process(raw, ctx)
        if result is not None:
            return result, attempt
    raise EngineError("Claude에 두 번 물었지만 규칙을 통과한 후보가 모자람:\n- " + "\n- ".join(problems))


def build_plan(ctx: Dict[str, Any], result: Dict[str, Any], attempts: int,
               states: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    sid = result["structure_id"]
    cand = next(c for c in ctx["candidates"] if c["structure"]["id"] == sid)
    s = cand["structure"]
    elements = {}
    for key, block in result["elements"].items():
        elements[key] = {"element": S.ELEMENTS[key], "stored": states[key]["writable"],
                         "candidates": [_shape(key, c) for c in block["candidates"]],
                         "agent_pick": block["agent_pick"]}
    return {
        "version": 1, "job_id": ctx["job_id"], "channel": ctx["channel"]["channel_name"],
        "format": ctx["format"], "created_at": S.jobs.now(), "material": ctx["material"],
        "structure": {"id": sid, "name": s.get("name", sid), "reason": result["structure_reason"],
                      "ranking": sid in ctx["ranking_ids"], "rules": list(s.get("rules", [])),
                      "hint_reasons": cand["hint_reasons"]},
        "beats": result["beats"], "persona_bundle": result["persona_bundle"], "elements": elements,
        "rules": {"greeting_source": ctx["greeting_source"],
                  "title_chars": [ctx["title_rule"]["min_chars"], ctx["title_rule"]["max_chars"]],
                  "caption_words": ctx["caption_words"], "attempts": attempts,
                  "log": result["log"], "dropped": result["dropped"]},
    }


def plan(job_id: str, material_text: Optional[str] = None, inbox_id: Optional[str] = None,
         fmt: str = "auto", n: int = 3, call: Optional[Caller] = None, index: Optional[Path] = None,
         inbox_path: Optional[Path] = None, knowledge_dir: Optional[Path] = None) -> Dict[str, Any]:
    """전개 플랜을 만들고 plan.json·위자드 후보를 저장한다. 쓴 plan(dict)을 돌려준다."""
    material = S.load_material(material_text, inbox_id, inbox_path)
    try:
        kb = K.load(knowledge_dir)
    except K.KnowledgeError as e:
        raise EngineError(str(e)) from e
    opened = S.ensure_job(job_id, index)
    if opened["job"]["status"] == S.jobs.DONE:
        raise EngineError(f"{job_id}: 완료된 job")
    states = S.element_states(opened["job"])
    if not any(s["writable"] for s in states.values()):
        busy = ", ".join(f"{s['element']}={s['state']}" for s in states.values())
        raise EngineError(f"{job_id}: 새 후보를 받을 요소가 없음({busy}) — 반려(재생성) 후 다시 실행")
    try:
        ctx = build_context(job_id, material, fmt, n, kb, opened, states)
    except K.KnowledgeError as e:
        raise EngineError(str(e)) from e
    result, attempts = generate(ctx, call or default_call)
    data = build_plan(ctx, result, attempts, states)
    S.write_plan(data, index)
    S.store_candidates(data, index)
    return data


def _summary(data: Dict[str, Any], path: Path) -> str:
    lines = [f"[완료] {path}", f"구조: {data['structure']['id']} ({data['structure']['name']})"]
    for b in data["beats"]:
        lines.append(f"  {b['order']}. {b['name']} {b['start_s']}~{b['end_s']}s")
    for key, block in data["elements"].items():
        note = "" if block["stored"] else " (저장 안 함: 이미 후보 준비/선택 완료)"
        lines.append(f"{block['element']}{note} 1순위 {block['agent_pick']['id']}: {block['agent_pick']['label']}")
        lines += [f"  - {c['id']} {c['text']}" for c in block["candidates"]]
    if data["rules"]["log"]:
        lines.append("코드가 고친 것: " + " / ".join(data["rules"]["log"]))
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m script.engine", description="포맷별 전개 플랜(T-09)")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("plan", help="소재 → plan.json + 훅·제목·상단 캡션 후보")
    a.add_argument("job_id")
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--material", help="자유 입력 소재 한 줄")
    src.add_argument("--inbox-id", help="media/inbox.json 후보 id")
    a.add_argument("--format", default="auto", choices=FORMATS)
    a.add_argument("--n", type=int, default=3, help="요소별 후보 수(기본 3)")
    a.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    a.add_argument("--inbox", type=Path, default=None, help="media/inbox.json 경로")
    args = p.parse_args(argv)
    try:
        data = plan(args.job_id, args.material, args.inbox_id, args.format, args.n,
                    index=args.index, inbox_path=args.inbox)
    except (RuntimeError, ValueError) as e:  # EngineError·JobError·llm.LLMError: 사용자에게 그대로 보여 준다
        print(f"[실패] {e}", file=sys.stderr)
        return 1
    print(_summary(data, S.plan_path(args.job_id, args.index)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
