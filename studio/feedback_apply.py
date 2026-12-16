"""피드백 반영 (#132): 합의한 반영 방법(action)을 이미 있는 함수로 실행하거나 넘긴다. 새 반영 로직은 만들지 않는다.

apply(job, fb_id, gen, patcher, lock, bus):  합의 → (반영 중) → 반영됨(확인 대기), 실패하면 합의로 되돌리고 applied 턴에 오류.
  regenerate   → 위자드 단계 재생성: 후보 준비면 wizard_flow.reject(사유 = 피드백), 선택 완료면 wizard_flow.reopen,
                 그 뒤 wizard_run.Generator.start (백그라운드). 끝나면 감시 스레드가 applied 턴을 적는다(그동안 '반영 중').
  patch        → render.patch.propose → studio/timeline.propose_patch '대기' 패치(3지선다에서 승인·수정·거부).
                 patcher(job, instruction, ops, index)로 바꿀 수 있다(테스트·데모). 모호하면(되묻기) 실패로 기록.
  wizard_swap  → 선택 완료면 wizard_flow.reopen(다시 고르기), 후보 준비면 위자드 링크만(거기서 교체).
  checklist    → supervisor_rsi.add_proposal: 감독 체크리스트 개선안 '대기'(승인해야 적용).
  rule_candidate, 또는 target이 잠금 폴더(docs/·prompts/·config/·schemas/·skills/) → feedback_center 규칙 후보 'neon 전달'.
  none         → 반영 없음(그대로 확인 대기).
결과 링크(results)는 {kind, …, url?}: 리비전·패치 id·파일·체크리스트 제안 id·규칙 후보 id.
"""
from __future__ import annotations

import re
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback as FB  # noqa: E402
import feedback_center as FC  # noqa: E402
import feedback_loop as FL  # noqa: E402
import jobs  # noqa: E402
import notes  # noqa: E402
import wizard_flow as WF  # noqa: E402
from job_store import ROOT, JobError  # noqa: E402

LOCKED = re.compile(r"(^|[\s`'\"(])(docs|prompts|config|schemas|skills)/")
STAGE_STEP = {"inbox": WF.SOURCE, "topic": WF.PLAN, "script": "대본", "tts": WF.VOICE, "render": WF.RENDER}
WATCHERS: Dict[Tuple[str, str], threading.Thread] = {}  # (job, fb) → 재생성 감시 스레드(테스트가 join)
Patcher = Callable[..., Dict[str, Any]]


class ApplyFailed(JobError):
    """반영 실패: 기록은 남기고(합의로 되돌림) 409로 알린다(메시지에 '불가')."""


def default_patcher(job_id: str, instruction: str, ops: List[Dict[str, Any]], index: Optional[Path] = None) -> Dict[str, Any]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from render import patch
    return patch.propose(job_id, instruction, ops, index=index)


def wizard_url(job_id: str, step: str) -> str:
    return f"/studio/{quote(job_id)}?step={quote(step)}"


def _step(job_id: str, rec: Dict[str, Any], action: Dict[str, Any], index: Optional[Path]) -> str:
    names = WF.step_names(jobs.get_job(job_id, index))
    for cand in (action.get("target"), (rec.get("link") or {}).get("step"), STAGE_STEP.get(rec["stage"])):
        if cand in names:
            return cand
    raise ApplyFailed(f"반영 불가: 위자드 단계를 모름(target {action.get('target')!r}, 가능: {', '.join(names)})")


def _step_info(job_id: str, step: str, index: Optional[Path]) -> Dict[str, Any]:
    return next(s for s in WF.overview(job_id, index)["steps"] if s["step"] == step)


def _finish(job_id: str, fb_id: str, ok: bool, results: List[Dict[str, Any]], text: str,
            index: Optional[Path]) -> Dict[str, Any]:
    turn = FL._turn("claude", "applied", text, ok=ok, results=results)

    def fn(r: Dict[str, Any]) -> None:
        r["thread"].append(turn)
        r["status"] = FB.WAIT_CONFIRM if ok else FB.AGREED
        if ok:
            r["applied_to"] = text[:FB.MAX_APPLIED]
    return FB.mutate(job_id, fb_id, fn, "user", index)


def _regenerate(job_id: str, rec: Dict[str, Any], action: Dict[str, Any], index: Optional[Path], gen,
                lock, on_done: Optional[Callable[[Dict[str, Any]], None]]) -> Dict[str, Any]:
    if gen is None:
        raise ApplyFailed("반영 불가: 위자드 생성기가 연결되지 않음")
    from wizard_run import NoGenerator
    step = _step(job_id, rec, action, index)
    gen.check_idle(job_id)
    s = _step_info(job_id, step, index)
    pre: Dict[str, Any] = {}
    reason = (action.get("detail") or rec["text"])[:1000]
    if s["kind"] == "element" and s["state"] == jobs.READY:
        pre = {"rejected": True, "restyle": WF.reject(job_id, step, reason, index)["restyle"]}
    elif s["kind"] == "element" and s["state"] == jobs.SELECTED:
        pre = {"reopened": True, "previous": WF.reopen(job_id, step, index)["previous"]}
    try:
        started = gen.start(job_id, step, {})
    except NoGenerator as e:
        raise ApplyFailed(f"반영 불가: {e}") from e
    FB.mutate(job_id, rec["id"], lambda r: r.update(status=FB.APPLYING), "user", index)

    def watch() -> None:
        t = gen.threads.get(job_id)
        if t is not None:
            t.join()
        last = gen.status(job_id)["last"] or {}
        ok = last.get("status") == "done"
        res = [{"kind": "wizard_generate", "step": step, "runner": started.get("runner"), **pre,
                "message": last.get("message"), "url": wizard_url(job_id, step)}]
        with lock or notes._LOCK:
            out = _finish(job_id, rec["id"], ok, res, f"{step} 재생성 {'완료' if ok else '실패'}: {last.get('message', '')}",
                          index)
        if on_done:
            on_done(out)

    w = threading.Thread(target=watch, name=f"feedback-apply-{rec['id']}", daemon=True)
    WATCHERS[(job_id, rec["id"])] = w
    w.start()
    return FB.get_feedback(job_id, rec["id"], index)


def _sync(job_id: str, rec: Dict[str, Any], action: Dict[str, Any], index: Optional[Path],
          patcher: Optional[Patcher]) -> Tuple[List[Dict[str, Any]], str]:
    typ, ref = action["type"], [f"{job_id}/{rec['id']}"]
    if typ == "rule_candidate" or LOCKED.search(" " + action.get("target", "")) or LOCKED.search(action.get("detail", "")):
        rc = FC.add_rule(action.get("detail") or rec["text"], action.get("target", ""),
                         [{"job_id": job_id, "fb_id": rec["id"]}], why=rec["text"][:500], index=index)
        return [{"kind": "rule_candidate", "id": rc["id"], "status": rc["status"], "target": rc["target"],
                 "url": "/feedback/center#rules"}], f"규칙 후보 {rc['id']} → neon 전달(잠금 폴더는 neon이 정본을 고친다)"
    if typ == "patch":
        instruction = (action.get("detail") or rec["text"]).strip()
        out = (patcher or default_patcher)(job_id, instruction, action.get("ops") or [], index=index)
        if out.get("status") == "needs_clarification":
            raise ApplyFailed("반영 불가: 패치 지시가 모호함 — " + " / ".join(out.get("questions") or []) +
                              " (동의할 때 표준 용어 ops를 주거나 지시를 고쳐 다시)")
        return [{"kind": "timeline_patch", "patch_id": out["id"], "base_revision": out.get("base_revision"),
                 "result_revision": out.get("result_revision"), "url": f"/dashboard#{quote(job_id)}"}], \
            f"타임라인 대기 패치 {out['id']} (r{out.get('base_revision')}→r{out.get('result_revision')}) — 3지선다에서 결정"
    if typ == "wizard_swap":
        step = _step(job_id, rec, action, index)
        s = _step_info(job_id, step, index)
        if s["kind"] == "element" and s["state"] == jobs.SELECTED:
            prev = WF.reopen(job_id, step, index)["previous"]
            return [{"kind": "wizard_reopen", "step": step, "previous": prev, "url": wizard_url(job_id, step)}], \
                f"{step} 다시 고르기(이전 '{(prev or {}).get('label', '')}') — 위자드에서 다른 후보 선택"
        if s["kind"] == "element" and s["state"] == jobs.READY:
            return [{"kind": "wizard_link", "step": step, "url": wizard_url(job_id, step)}], f"{step}: 위자드에서 다른 후보로 교체"
        raise ApplyFailed(f"반영 불가: {step}이(가) '{s['state']}' 상태라 교체할 후보가 없음")
    if typ == "checklist":
        import supervisor_rsi as RSI
        stage = action.get("target") if action.get("target") in notes.stage_ids() else rec["stage"]
        p = RSI.add_proposal(stage, action.get("detail") or rec["text"], f"피드백 {rec['id']}: {rec['text'][:300]}",
                             ref, index=index)
        return [{"kind": "checklist_proposal", "proposal_id": p["id"], "status": p["status"],
                 "base_version": p["base_version"], "url": "/dashboard#rsi"}], \
            f"감독 체크리스트 개선안 {p['id']} ({p['status']}) — 승인하면 v{p['base_version'] + 1}"
    return [], "반영 없음(합의: 바꾸지 않음)"


def apply(job_id: str, fb_id: str, index: Optional[Path] = None, gen=None, patcher: Optional[Patcher] = None,
          lock=None, on_done: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """합의한 반영 방법 실행. 실패하면 applied 턴(ok=False)을 남기고 ApplyFailed(409)."""
    rec = FB.get_feedback(job_id, fb_id, index)
    FL._need(rec, [FB.AGREED], "반영 실행")
    action = rec.get("action") or {"type": "none", "target": "", "detail": ""}
    try:
        if action["type"] == "regenerate" and not LOCKED.search(" " + action.get("target", "")):
            return _regenerate(job_id, rec, action, index, gen, lock, on_done)
        results, text = _sync(job_id, rec, action, index, patcher)
    except JobError as e:
        _finish(job_id, fb_id, False, [], f"반영 실패: {e}", index)
        raise ApplyFailed(str(e) if "불가" in str(e) else f"반영 불가: {e}") from e
    except Exception as e:  # noqa: BLE001  (패치 엔진 오류 등)
        _finish(job_id, fb_id, False, [], f"반영 실패: {type(e).__name__}: {e}"[:500], index)
        raise ApplyFailed(f"반영 불가: {type(e).__name__}: {e}"[:500]) from e
    return _finish(job_id, fb_id, True, results, text, index)
