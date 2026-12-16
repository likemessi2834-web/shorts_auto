"""피드백 루프 데모 (#132): `python studio/server.py --demo`가 부른다(임시 media만, Claude 안 부름).

seed(index): demo.seed 뒤에 진짜 루프 함수(feedback_loop·feedback_apply·feedback_center)를 가짜 호출자로 돌려
  - 한 바퀴 다 돈 것: 비판 → 재반박 → 수용 → 합의(패치) → 반영됨 → 확인(닫힘)  [discovery-shop, 3지선다]
  - 응답함(내 결정 필요): 효과음 톤이 안 맞음 → 수용 + 재생성 제안      [soldout-item, 연출]
  - 위자드 반려 사유에서 온 것: 보류(확인 방법 제안)                   [soldout-item, 대본·훅]
  - 반영됨(확인 대기): 감독 체크리스트 제안(대기)으로 반영               [pro-secret-item, 렌더]
  - 감독 반대 메모에서 온 것: 열림 / 반복 피드백 2건 → 규칙 후보(neon 전달)
demo_caller: 데모 버튼용 가짜 응답. 첫 응답은 비판(반론 포함), 재반박 뒤에는 수용 + 단계에 맞는 반영 방법.
demo_patcher: 데모 '패치' 반영. 타임라인은 바꾸지 않고 가짜 대기 패치 기록만 돌려준다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback as FB  # noqa: E402
import feedback_apply as FA  # noqa: E402
import feedback_center as FC  # noqa: E402
import feedback_loop as FL  # noqa: E402
import jobs  # noqa: E402
from job_store import DEFAULT_INDEX  # noqa: E402

ACTION_BY_STAGE = {"direction": ("regenerate", "효과음"), "approval": ("patch", "timeline"), "script": ("wizard_swap", "훅"),
                   "render": ("checklist", "render")}


def _payload(user: str) -> Dict[str, Any]:
    try:
        return json.loads(user.split("\n\n", 1)[1])
    except (IndexError, ValueError):
        return {}


def response(stance: str, reasons: List[str], action: str = "none", target: str = "", detail: str = "",
             counter: Optional[List[str]] = None, verify: str = "", refs: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"stance": stance, "reasons": reasons, "evidence_refs": refs or ["node"], "counter_points": counter or [],
            "how_to_verify": verify, "proposed_action": {"type": action, "target": target, "detail": detail}}


def demo_caller(system: str = "", user: str = "", schema: Any = None, **_: Any) -> Dict[str, Any]:
    props = (schema or {}).get("properties", {})
    data = _payload(user)
    if "rule_text" in props:
        texts = [f["text"] for f in data.get("feedback", [])]
        return {"title": "(데모) 반복 피드백 규칙", "rule_text": "(데모) " + " / ".join(texts)[:300],
                "why": "데모 모드: Claude를 부르지 않은 가짜 요약", "target": "docs/production.md"}
    fb, thread = data.get("feedback", {}), data.get("thread", [])
    rebutted = any(t.get("kind") == "rebuttal" for t in thread)
    typ, target = ACTION_BY_STAGE.get(fb.get("stage"), ("checklist", fb.get("stage", "")))
    if not rebutted:
        return response("비판", ["데모 모드: 가짜 응답 — 증거상 지금 결과가 단계 규칙을 지키고 있음"],
                        counter=["바꾸면 앞 단계와 어긋날 수 있음(데모)"], verify="미리보기를 한 번 더 보고 근거를 들어 반박해 보세요")
    return response("수용", ["데모 모드: 반박 근거를 받아들임"], typ, target, f"(데모) {fb.get('text', '')}"[:200],
                    verify="반영 뒤 미리보기로 확인")


def demo_patcher(job_id: str, instruction: str, ops: List[Dict[str, Any]], index: Optional[Path] = None) -> Dict[str, Any]:
    import timeline as T
    rev = T.get_timeline(job_id, index).get("revision", 0)
    return {"id": "pt_demo", "instruction": instruction, "base_revision": rev, "result_revision": rev + 1,
            "status": "대기", "demo": True}


def _scripted(*outs: Dict[str, Any]):
    it = iter(outs)
    return lambda **_: next(it)


def seed(index: Path) -> Dict[str, str]:
    if Path(index).resolve() == DEFAULT_INDEX.resolve():
        raise ValueError("demo_feedback.seed는 실제 media/에 쓰지 않는다")
    ids = sorted(jobs.load_index(index))
    j1 = next(j for j in ids if j.startswith("pro-secret-item-"))
    j2 = next(j for j in ids if j.startswith("discovery-shop-"))
    j3 = next(j for j in ids if j.startswith("soldout-item-"))
    out: Dict[str, str] = {}

    # 1) 한 바퀴: 비판 → 재반박 → 수용 → 합의(패치) → 반영됨 → 닫힘
    a = FB.add_feedback(j2, "approval", "결론 앞 쉼을 1초로 늘려 줘 — 반전이 묻힘", index=index)
    call = _scripted(
        response("비판", ["지금 쉼 0.5초는 이전 수정 지시('쉼을 0.5초로 줄여서')로 정한 값", "쉼이 1초를 넘으면 이탈 구간이 됨"],
                 counter=["1초 쉼은 직전 패치에서 길다고 줄인 것과 반대", "반전 강조는 쉼보다 자막 강조로도 가능"],
                 verify="3지선다 패치 이력에서 '결론 앞에 0.5초 쉼' 판을 다시 들어 보기"),
        response("수용", ["반전 직전 0.3초 정지 + 효과음이면 길이를 크게 늘리지 않고 강조 가능"], "patch", "timeline",
                 "결론 직전 0.7초 쉼 + 강조 효과음", verify="새 판(r+1) 미리보기에서 반전 대사 앞 쉼 확인"))
    FL.respond(j2, a["id"], call, index)
    FL.rebut(j2, a["id"], "반전 대사가 이 영상의 핵심이라 쉼이 짧으면 안 들림. 0.5초는 다른 영상 기준이었음", index)
    FL.respond(j2, a["id"], call, index)
    FL.agree(j2, a["id"], note="0.7초로 타협", index=index)
    FA.apply(j2, a["id"], index, patcher=demo_patcher)
    FL.confirm(j2, a["id"], "미리보기 확인함", index)
    out["closed"] = a["id"]

    # 2) 응답함(내 결정 필요)
    b = FB.add_feedback(j3, "direction", "효과음 1순위 '뽁 팝'이 영상 톤(폭로형)과 안 맞음", index=index)
    FL.respond(j3, b["id"], _scripted(response(
        "수용", ["폭로형 구성(plan.json)에는 가벼운 팝보다 긴장감 있는 효과음이 맞음", "효과음은 아직 후보 준비 상태라 바꾸기 쉬움"],
        "regenerate", "효과음", "긴장감 있는 효과음으로 재생성(뽁 팝 제외)", verify="재생성 뒤 1순위 미리듣기")), index)
    out["answered"] = b["id"]

    # 3) 위자드 반려 사유 → 보류
    c = FL.link_feedback(j3, "script", "훅이 너무 길다 — 2초 안에 끝내기", "wizard",
                         {"kind": "wizard", "step": "훅", "action": "reject"}, index)
    FL.respond(j3, c["id"], _scripted(response(
        "보류", ["훅 음성 길이를 잴 파일이 아직 없음(음성 전 단계)"], verify="음성 단계 뒤 훅 첫 문장 길이(초)를 보고 다시 판단")), index)
    out["wizard"] = c["id"]

    # 4) 반영됨(확인 대기): 체크리스트 제안
    d = FB.add_feedback(j1, "render", "자막이 아래 UI에 가려지는지 매번 확인해 줘", index=index)
    FL.respond(j1, d["id"], _scripted(response(
        "수용", ["렌더 체크리스트에 안전 영역 항목이 아직 대기 상태"], "checklist", "render",
        "자막이 9:16 아래쪽 UI 가림 영역(하단 20%) 밖에 있는가", verify="체크리스트 제안 승인 뒤 다음 감독 검토에서 항목 확인")), index)
    FL.agree(j1, d["id"], index=index)
    FA.apply(j1, d["id"], index)
    out["wait"] = d["id"]

    # 5) 감독 반대 메모 → 연결된 피드백(열림)
    sup = next((f for f in FB.load_items(j3, index) if f.get("author") == "supervisor" and f.get("reactions")
                and f["reactions"][-1]["kind"] == "disagree"), None)
    if sup:
        e = FL.link_feedback(j3, sup["stage"], sup["reactions"][-1]["note"], "supervisor",
                             {"kind": "supervisor", "fb_id": sup["id"], "verdict": sup.get("verdict")}, index)
        out["supervisor"] = e["id"]

    # 6) 반복 피드백 → 규칙 후보(neon 전달)
    f1 = FB.add_feedback(j1, "script", "훅 첫 문장에 숫자를 넣어 줘", index=index)
    f2 = FB.add_feedback(j2, "script", "훅에 구체적 숫자가 없어서 약함", index=index)
    FC.group([{"job_id": j1, "fb_id": f1["id"]}, {"job_id": j2, "fb_id": f2["id"]}],
             text="훅 첫 문장에 구체적 숫자(가격·시간·순위)를 넣는다", title="훅 숫자 규칙", target="docs/production.md",
             index=index)
    return out
