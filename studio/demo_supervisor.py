"""감독 에이전트 예시 데이터와 데모용 가짜 호출자 (#129). Claude를 부르지 않는다.

- seed(index, j1, j2, j3): demo.seed가 부른다(임시 media만). 실제 review()/propose() 코드를 가짜 호출자로 돌려
  판정 5건(통과·주의·반려), 동의·반대(과잉 지적 1건), 통과 뒤 사용자가 직접 잡은 문제(놓친 문제 1건),
  개선안 3건(1건 승인 → 체크리스트 v2, 1건 대기, 1건 neon 전달)을 만든다.
- demo_caller: `server.py --demo`에서 '감독 검토 실행'·'개선안 받기' 버튼이 쓰는 가짜 호출자.
  체크리스트 항목을 모두 '근거 없음'으로 두는 주의 판정을 낸다(데모라고 이유에 적는다).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback  # noqa: E402
import supervisor as SV  # noqa: E402
import supervisor_rsi as RSI  # noqa: E402


def _payload(user: str) -> Dict[str, Any]:
    try:
        return json.loads(user.split("\n\n", 1)[1])
    except (IndexError, ValueError):
        return {}


def demo_caller(system: str = "", user: str = "", schema: Any = None, **_: Any) -> Dict[str, Any]:
    data = _payload(user)
    if "verdict" in (schema or {}).get("properties", {}):
        items = data.get("checklist", {}).get("items", [])
        return {"verdict": "주의", "reasons": ["데모 모드: Claude를 부르지 않은 가짜 판정입니다"], "issues": [],
                "checked": [{"item": it["id"], "result": "근거 없음", "note": "데모"} for it in items],
                "missing_evidence": ["데모 모드라 실제 검토 안 함"], "confidence": 0.1}
    stages = data.get("metrics", {}).get("stages", {})
    worst = max(stages, key=lambda s: stages[s].get("misses", 0), default="render")
    return {"summary": "데모 모드: 가짜 개선안입니다", "proposals": [
        {"target": "checklist", "stage": worst, "action": "add", "item_id": None,
         "text": "(데모) 사용자가 직접 잡은 문제와 같은 종류를 다시 확인했는가", "why": "데모", "evidence": []}]}


def _review(job: str, stage: str, verdict: str, reasons: List[str], issues: List[Dict[str, str]], index: Path,
            missing: List[str] = ()) -> Dict[str, Any]:
    def call(user: str = "", **_: Any) -> Dict[str, Any]:
        items = _payload(user).get("checklist", {}).get("items", [])
        res = "충족" if verdict == "통과" else "미흡"
        return {"verdict": verdict, "reasons": reasons, "issues": issues, "missing_evidence": list(missing),
                "checked": [{"item": it["id"], "result": res if i == 0 else "충족", "note": ""} for i, it in enumerate(items)],
                "confidence": 0.7}
    return SV.review(job, stage, caller=call, index=index)["feedback"]


def seed(index: Path, j1: str, j2: str, j3: str, clock: Any) -> None:
    clock.tick(5)
    fb = _review(j2, "script", "통과", ["훅이 0~2초에 주제와 반전 질문을 함께 던짐", "plan.json 3단 beats가 대본에 그대로 있음"],
                 [], index)
    feedback.add_reaction(j2, fb["id"], "agree", index=index)
    clock.tick(3)
    fb = _review(j2, "approval", "주의", ["최종 승인은 됐지만 Rollback 뒤 패치 이유가 짧음"],
                 [{"what": "Rollback(r1) 뒤 'BGM 볼륨 한 단계 낮춤' 패치에 이유가 없음", "where": "node",
                   "severity": "중간", "suggestion": "왜 되돌렸는지 한 줄 남기기"}], index)
    feedback.add_reaction(j2, fb["id"], "agree", "맞음, 다음부터 이유 적기", index=index)
    clock.tick(4)
    fb = _review(j3, "direction", "반려", ["BGM 반려 사유('너무 잔잔함')가 새 후보에 반영되지 않음"],
                 [{"what": "BGM 1순위가 여전히 잔잔한 피아노", "where": "node", "severity": "높음",
                   "suggestion": "경쾌한 112bpm 이상 후보로 다시"}], index)
    feedback.add_reaction(j3, fb["id"], "agree", index=index)
    clock.tick(2)
    fb = _review(j3, "script", "주의", ["제목이 아직 없어 제목 공식(15~30자)을 확인할 수 없음"],
                 [{"what": "제목 요소 없음", "where": "node", "severity": "중간", "suggestion": "제목 후보 만들기"}],
                 index, missing=["제목 후보"])
    feedback.add_reaction(j3, fb["id"], "disagree", "제목은 업로드 때 정함 — 대본 단계에서 지적할 일 아님", index=index)
    clock.tick(3)
    _review(j1, "render", "통과", ["9:16 최종 렌더와 믹스가 있음"], [], index)
    clock.tick(30)
    miss = feedback.add_feedback(j1, "render", "썸네일 글자가 9:16 위쪽 UI에 가려서 잘림 — 감독이 못 봄", index=index)
    clock.tick(10)
    feedback.update_feedback(j1, miss["id"], status=feedback.APPLIED, applied_to="썸네일 글자를 아래로 내려 다시 렌더", index=index)

    def propose_call(**_: Any) -> Dict[str, Any]:
        return {"summary": "놓친 문제 1건(렌더 안전 영역), 과잉 지적 1건(대본 단계 제목)", "proposals": [
            {"target": "checklist", "stage": "script", "action": "edit", "item_id": "script-3",
             "text": "제목 요소가 있을 때만: 핵심 키워드 + 후킹 어휘 − TMI, 공백 제외 15~30자(없으면 근거 없음, 주의 사유 아님)",
             "why": "제목이 없는 대본 단계에서 주의를 낸 것에 사용자가 반대", "evidence": [f"{j3}/script"]},
            {"target": "checklist", "stage": "render", "action": "add", "item_id": None,
             "text": "자막·썸네일 글자가 9:16 안전 영역(위·아래 UI에 가리는 곳) 안에 있는가",
             "why": "통과 뒤 사용자가 썸네일 글자 잘림을 직접 잡음", "evidence": [f"{j1}/render"]},
            {"target": "prompts", "stage": "render", "action": "add", "item_id": None,
             "text": "prompts/briefs/video-analysis.md에 '안전 영역 침범' 추출 필드 추가",
             "why": "레퍼런스 분석에서도 같은 기준을 쓰도록", "evidence": [f"{j1}/render"]}]}

    out = RSI.propose(propose_call, index)
    clock.tick(5)
    RSI.approve(out["created"][0]["id"], "대본 단계 제목 지적은 빼기", index)
