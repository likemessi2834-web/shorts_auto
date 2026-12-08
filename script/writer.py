"""대본 후보(단일/이중 보이스)와 첫 timeline.json (T-10, #45).

  python -m script.writer draft JOB_ID [--n 3]
  python -m script.writer timeline JOB_ID

draft: media/<job>/plan.json + 고른 훅·제목·상단 캡션(selected.json, 없으면 plan의 agent_pick — 어느 쪽인지 기록)
  → Claude(role=carbon, JSON 스키마)가 대본 n+1개 → 코드 규칙(rules.clean_script: 보이스 태그·beat 순서·
  인사 금지·길이) → 부족하면 사유를 붙여 한 번 다시 묻고, 또 부족하면 실패
  → 대본 후보 n개: candidates/<id>.json(script.schema.json) + <id>.tts.json(render/tts.py --dual 입력) → 후보 준비.
timeline: 대본 selected.json 필수 → timeline_build로 revision 0 → studio/timeline.py init_timeline으로 저장
  → style_preferences.json 연출 요소마다 후보 + 1순위(first_choice) 선제안(direction.py).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if __name__ == "__main__" and not __package__:  # `python script/writer.py`로 실행해도 동작
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "script"

from . import direction as D  # noqa: E402
from . import knowledge as K  # noqa: E402
from . import prompt as P  # noqa: E402
from . import rules as R  # noqa: E402
from . import store as S  # noqa: E402
from . import timeline_build as TB  # noqa: E402
from .engine import default_call  # noqa: E402,F401  (테스트가 writer.default_call을 바꿔 끼운다)
from .store import EngineError  # noqa: E402

SCRIPT = "대본"  # media/index.json 요소 이름(job 스키마 기본 요소)
EXTRA = 1  # 규칙에서 빠질 몫까지 n+EXTRA개를 요청한다(대본은 길어서 1개만 더)
BUDGET_RATIO = 0.85  # 글자 예산 = 플랜 끝 × 글자/초 × 이 비율(줄 간격·휴지 몫을 뺀다)
Caller = Callable[..., Dict[str, Any]]


def build_spec(plan: Dict[str, Any], picks: Dict[str, Dict[str, Any]], kb, element: Optional[Dict[str, Any]],
               channel: Dict[str, Any], n: int) -> Dict[str, Any]:
    greetings, _ = R.greeting_patterns(kb)
    tts = S.tts_settings()
    end = max(b["end_s"] for b in plan["beats"])
    keys = ("id", "name", "start_s", "end_s", "summary", "within")
    return {
        "plan": plan, "beats": [{k: b[k] for k in keys if k in b} for b in plan["beats"]],
        "voice_mode": plan["persona_bundle"]["voice_mode"], "picks": picks, "hook": picks["hook"]["text"],
        "greetings": greetings, "avoid": K.avoid_words(kb), "cps": R.KO_CHARS_PER_SEC, "gap": tts["gap"],
        "speed_range": tts["speed_range"], "end_s": end, "min_fill": R.MIN_FILL, "budget_chars": int(end * R.KO_CHARS_PER_SEC * BUDGET_RATIO),
        "n": n, "ask_n": n + EXTRA, "rejections": list(element["rejections"]) if element else [],
        "channel": {k: channel.get(k, "") for k in ("channel_name", "display_name", "concept")},
    }


def process(raw: Any, spec: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Claude 응답에 대본 규칙 적용. (결과, 위반 사유). 규칙을 통과한 대본이 n개 미만이면 결과는 None."""
    scripts = raw.get("scripts") if isinstance(raw, dict) else None
    if not isinstance(scripts, list):
        return None, ["응답에 scripts 목록이 없음"]
    kept: List[Dict[str, Any]] = []
    problems: List[str] = []
    for i, s in enumerate(scripts):
        lines, log, bad = R.clean_script(s, spec)
        if lines is None:
            problems += [f"대본 #{i}: {b}" for b in bad]
        else:
            reason = (s.get("reason") or "").strip()
            kept.append({"src": i, "lines": lines, "log": log, "reason": reason})
    if len(kept) < spec["n"]:
        return None, [f"대본 후보가 규칙 통과 후 {len(kept)}개 — {spec['n']}개 필요"] + problems
    raw_pick = raw.get("pick") if isinstance(raw.get("pick"), dict) else None
    top, chosen, reason = R.pick(kept, raw_pick, SCRIPT, spec["n"])
    return {"top": top, "chosen": chosen, "reason": reason, "dropped": problems}, []


def generate(spec: Dict[str, Any], call: Caller) -> Tuple[Dict[str, Any], int]:
    schema = P.script_schema([b["id"] for b in spec["beats"]])
    problems: List[str] = []
    for attempt in (1, 2):
        raw = call(system=P.SCRIPT_SYSTEM, user=P.script_message(spec, problems), schema=schema, role="carbon")
        result, problems = process(raw, spec)
        if result is not None:
            return result, attempt
    raise EngineError("Claude에 두 번 물었지만 규칙을 통과한 대본이 모자람:\n- " + "\n- ".join(problems))


def _label(c: Dict[str, Any]) -> str:
    first = c["lines"][0]["text"]
    return f"{first[:30]}{'…' if len(first) > 30 else ''} ({len(c['lines'])}줄, 약 {c['est_duration_s']}초)"


def draft(job_id: str, n: int = 3, call: Optional[Caller] = None, index: Optional[Path] = None,
          knowledge_dir: Optional[Path] = None) -> Dict[str, Any]:
    """대본 후보 n개를 만들어 후보 준비로 저장한다. {picks, candidates, agent_pick, attempts, dropped}."""
    if n < 1:
        raise EngineError("--n은 1 이상")
    plan = S.read_plan(job_id, index)
    opened = S.ensure_job(job_id, index)
    if opened["job"]["status"] == S.jobs.DONE:
        raise EngineError(f"{job_id}: 완료된 job")
    el = opened["job"]["elements"].get(SCRIPT)
    if el and el["state"] not in S.WRITABLE:
        raise EngineError(f"{job_id}: 대본이 '{el['state']}' 상태라 새 후보를 받지 않음 — 반려(재생성) 후 다시 실행")
    try:
        kb = K.load(knowledge_dir)
    except K.KnowledgeError as e:
        raise EngineError(str(e)) from e
    picks = S.resolve_picks(plan, index)
    spec = build_spec(plan, picks, kb, el, opened["channel"], n)
    result, attempts = generate(spec, call or default_call)
    cands = script_candidates(job_id, spec, result, picks)
    pick = store_scripts(job_id, cands, result["reason"], index)
    return {"job_id": job_id, "picks": picks, "candidates": cands, "agent_pick": dict(pick, reason=result["reason"]),
            "attempts": attempts, "dropped": result["dropped"]}


def script_candidate(job_id: str, spec: Dict[str, Any], c: Dict[str, Any], cid: str, agent_pick: bool,
                     inputs: Dict[str, Any]) -> Dict[str, Any]:
    """규칙을 통과한 대본 1개 → script.schema.json 형식(검증까지). 스타일 바꾸기·B버전(T-11)도 쓴다."""
    cand = {"job_id": job_id, "element": SCRIPT, "id": cid, "agent_pick": agent_pick,
            "voice_mode": spec["voice_mode"], "chars_per_sec": spec["cps"], "line_gap_s": spec["gap"],
            "est_duration_s": c["lines"][-1]["end_s"], "plan_end_s": spec["end_s"], "inputs": inputs,
            "reason": c["reason"], "log": c["log"], "lines": c["lines"]}
    S.check_schema(S.SCRIPT_SCHEMA, cand, "대본 후보")
    return cand


def script_candidates(job_id: str, spec: Dict[str, Any], result: Dict[str, Any], picks: Dict[str, Any],
                      prefix: str = "s") -> List[Dict[str, Any]]:
    return [script_candidate(job_id, spec, c, f"{prefix}{i}", c is result["chosen"], picks)
            for i, c in enumerate(result["top"], 1)]


def store_scripts(job_id: str, cands: List[Dict[str, Any]], reason: str, index: Optional[Path] = None) -> Dict[str, str]:
    """대본 후보 파일(<id>.json + <id>.tts.json)을 쓰고 후보 준비로. 에이전트 1순위 {id, label}을 돌려준다."""
    files: Dict[str, Any] = {}
    for c in cands:
        files[c["id"]] = c
        files[f"{c['id']}.tts.json"] = S.tts_lines(c["lines"])
    S.write_candidates(job_id, SCRIPT, files, index)
    top = next(c for c in cands if c["agent_pick"])
    pick = {"id": top["id"], "label": _label(top)}
    S.jobs.candidates_ready(job_id, SCRIPT, agent_pick=pick, reason=reason, index=index)
    return pick


def build_timeline(job_id: str, index: Optional[Path] = None, knowledge_dir: Optional[Path] = None) -> Dict[str, Any]:
    """선택된 대본 → timeline.json revision 0 저장 → 연출 요소 선제안. {timeline, picks, direction}."""
    plan = S.read_plan(job_id, index)
    script = S.read_selected(job_id, SCRIPT, index)
    if script is None:
        state = (S.jobs.get_job(job_id, index)["elements"].get(SCRIPT) or {}).get("state")
        raise EngineError(f"{job_id}: 대본 selected.json 없음(대본 상태 '{state}') — "
                          f"draft로 후보를 만들고 위자드에서 대본을 고른 뒤 다시 실행")
    S.check_schema(S.SCRIPT_SCHEMA, script, "대본 selected.json")
    try:
        items = K.style_elements(knowledge_dir)
    except K.KnowledgeError as e:
        raise EngineError(str(e)) from e
    channel = S.jobs.get_channel(plan["channel"])
    preset = next(p for p in channel["presets"] if p["preset_id"] == channel["default_preset"])
    picks = S.resolve_picks(plan, index)
    job = S.jobs.get_job(job_id, index)
    tl = TB.build(job_id, plan, script, picks["top_caption"]["text"], channel,
                  D.selected_direction(job, items), preset["preset_id"])
    saved = S.studio_timeline.init_timeline(job_id, tl, index)
    report = D.preselect(job_id, items, preset, index)
    return {"timeline": saved, "picks": picks, "direction": report}


def _picks_text(picks: Dict[str, Dict[str, Any]]) -> List[str]:
    return [f"{S.ELEMENTS[k]}: {v['text']} ({'사용자 선택' if v['source'] == 'selected' else '에이전트 1순위'})"
            for k, v in picks.items()]


def _draft_summary(out: Dict[str, Any]) -> str:
    lines = [f"[완료] 대본 후보 {len(out['candidates'])}개 (시도 {out['attempts']}회)", *_picks_text(out["picks"])]
    for c in out["candidates"]:
        mark = " ← 1순위" if c["agent_pick"] else ""
        lines.append(f"  {c['id']} {c['voice_mode']} 약 {c['est_duration_s']}s/{c['plan_end_s']}s{mark}")
        lines += [f"    [{ln['voice']}] {ln['text']}" for ln in c["lines"]]
    return "\n".join(lines)


def _timeline_summary(out: Dict[str, Any], path: Path) -> str:
    tl = out["timeline"]
    lines = [f"[완료] {path} (revision {tl['revision']}, {tl['duration_sec']}s, 보이스 {tl['voice']['mode']}, "
             f"프리셋 {tl['preset']})", "초기 편집: " + ", ".join(e["op"] for e in tl["edits"])]
    for r in out["direction"]:
        what = f"1순위 {r['pick']['label']}" if r["action"] == "선제안" else r["why"]
        lines.append(f"  {r['element']}: {r['action']} — {what}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m script.writer", description="대본 후보·첫 timeline.json (T-10)")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft", help="plan.json + 고른 훅·제목·상단 캡션 → 대본 후보(+TTS 입력 JSON)")
    d.add_argument("job_id")
    d.add_argument("--n", type=int, default=3, help="대본 후보 수(기본 3)")
    t = sub.add_parser("timeline", help="선택된 대본 → timeline.json revision 0 + 연출 요소 선제안")
    t.add_argument("job_id")
    for a in (d, t):
        a.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    args = p.parse_args(argv)
    try:
        if args.cmd == "draft":
            print(_draft_summary(draft(args.job_id, args.n, index=args.index)))
        else:
            out = build_timeline(args.job_id, index=args.index)
            path = S.studio_timeline.timeline_dir(args.job_id, args.index) / "timeline.json"
            print(_timeline_summary(out, path))
    except (RuntimeError, ValueError) as e:  # EngineError·JobError·llm.LLMError: 사용자에게 그대로 보여 준다
        print(f"[실패] {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
