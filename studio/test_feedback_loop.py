"""피드백 루프·피드백 센터 검사 (#132): 상태 전이(잘못된 전이 409), Claude 응답 형식(틀리면 502·저장 없음), 재반박 라운드,
반영 경로마다 이미 있는 함수를 부르는지(가짜 실행기·패처), 위자드·타임라인·감독 진입점의 연결된 피드백, 센터 필터·내 결정 필요·
지표 계산·하위 호환·화면·데모는 test_feedback_center.py. 실제 media/ 미변경.

실행: 저장소 루트에서 `python -m unittest studio/test_feedback_loop.py`
Claude는 부르지 않는다: 호출자는 모두 가짜이고, 기본 창구(default_caller)는 불리면 실패하도록 막아 둔다.
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo  # noqa: E402
import demo_feedback  # noqa: E402
import demo_wizard  # noqa: E402
import feedback as FB  # noqa: E402
import feedback_apply as FA  # noqa: E402
import feedback_center as FC  # noqa: E402
import feedback_loop as FL  # noqa: E402
import jobs  # noqa: E402
import server  # noqa: E402
import supervisor_checklist as CL  # noqa: E402
import supervisor_rsi as RSI  # noqa: E402
import timeline as T  # noqa: E402
import wizard_flow as WF  # noqa: E402
from job_store import DEFAULT_INDEX  # noqa: E402

DAY = date(2026, 12, 16)
J1, J2, J3 = "pro-secret-item-2026-12-14", "discovery-shop-2026-12-15", "soldout-item-2026-12-16"


def tree(root: Path):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()} if root.exists() else None


class Fake:
    """kwargs를 기록하고 정해 둔 출력을 차례로(마지막은 반복) 돌려준다. fail이면 예외."""

    def __init__(self, *outs, fail=False):
        self.outs, self.fail, self.calls = list(outs), fail, []

    def __call__(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("API 한도")
        out = self.outs[min(len(self.calls), len(self.outs)) - 1]
        return out(kw) if callable(out) else out


def resp(stance="비판", action="none", target="", detail="", refs=("node",), counter=("반론",), verify="미리보기 확인"):
    return demo_feedback.response(stance, [f"{stance} 이유"], action, target, detail, list(counter), verify, list(refs))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_media = tree(DEFAULT_INDEX.parent)
        cls.tpl = Path(tempfile.mkdtemp())
        demo.seed(cls.tpl / "media", DAY)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tpl, ignore_errors=True)
        assert tree(DEFAULT_INDEX.parent) == cls.real_media, "실제 media/가 바뀜"

    def setUp(self):
        self.no_real = mock.patch.object(FL, "default_caller", side_effect=AssertionError("실제 Claude 호출 금지"))
        self.no_real.start()
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(self.tpl / "media", self.tmp / "media")
        self.index = self.tmp / "media" / "index.json"
        self.caller = Fake(resp())
        self.patcher = mock.Mock(side_effect=lambda job, ins, ops, index=None: {
            "id": "pt_99", "base_revision": 3, "result_revision": 4})
        self.app = server.create_app(index=self.index, feedback_caller=self.caller, feedback_patcher=self.patcher,
                                     wizard_runners=demo_wizard.fake_runners(0))
        self.c = TestClient(self.app, base_url="http://127.0.0.1")
        self.events = []
        publish = self.app.state.bus.publish
        self.app.state.bus.publish = lambda *a, **k: self.events.append(publish(*a, **k)) or self.events[-1]

    def tearDown(self):
        self.c.close()
        self.no_real.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, method, url, status=200, **kw):
        r = self.c.request(method, url, **kw)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def fb(self, job=J3, stage="direction", text="BGM이 아직 잔잔함"):
        return self.req("post", f"/jobs/{job}/notes/{stage}/feedback", json={"text": text})

    def url(self, fb_id, act="", job=J3):
        return f"/jobs/{job}/notes/feedback/{fb_id}" + (f"/{act}" if act else "")

    def agreed(self, action, job=J3, stage="direction", text="BGM이 아직 잔잔함"):
        f = self.fb(job, stage, text)
        self.req("post", self.url(f["id"], "respond", job))
        return self.req("post", self.url(f["id"], "agree", job), json={"action": action})


class TestStateMachine(Base):
    def test_full_loop_and_invalid_transitions(self):
        f = self.fb()
        self.assertEqual((f["status"], f["source"], [t["kind"] for t in f["thread"]]), ("열림", "node", ["feedback"]))
        for act, body in (("rebut", {"text": "x"}), ("agree", {}), ("apply", None), ("confirm", {}), ("reopen", {})):
            r = self.req("post", self.url(f["id"], act), 409, json=body)
            self.assertIn("잘못된 전이", r["detail"])
        self.caller.outs = [resp("비판", counter=("0.5초 쉼은 직전 지시로 정한 값",)),
                            resp("수용", "regenerate", "효과음", "더 경쾌하게")]
        out = self.req("post", self.url(f["id"], "respond"))
        last = out["thread"][-1]
        self.assertEqual((out["status"], last["kind"], last["by"], last["stance"]), ("응답함", "response", "claude", "비판"))
        self.assertEqual((last["counter_points"], last["evidence_refs"]), (["0.5초 쉼은 직전 지시로 정한 값"], ["node"]))
        self.assertEqual(self.events[-1]["type"], "feedback")
        self.assertEqual(self.events[-1]["stance"], "비판")
        out = self.req("post", self.url(f["id"], "rebut"), json={"text": "이번 영상은 반전이 핵심"})
        self.assertEqual((out["status"], out["thread"][-1]["kind"]), ("열림", "rebuttal"))
        out = self.req("post", self.url(f["id"], "respond"))  # 둘째 라운드: 대화 이력이 프롬프트에 들어간다
        payload = json.loads(self.caller.calls[1]["user"].split("\n\n", 1)[1])
        self.assertEqual([t["kind"] for t in payload["thread"]], ["feedback", "response", "rebuttal"])
        self.assertEqual(out["thread"][-1]["stance"], "수용")
        self.req("post", self.url(f["id"], "confirm"), 409)
        out = self.req("post", self.url(f["id"], "agree"))  # action 없으면 Claude 제안 그대로
        self.assertEqual((out["status"], out["action"]["type"], out["action"]["target"]), ("합의", "regenerate", "효과음"))
        out = self.req("post", self.url(f["id"], "agree"), json={"action": {"type": "none"}})  # 합의 안에서 방법 바꾸기
        self.assertEqual(out["action"]["type"], "none")
        self.req("post", self.url(f["id"], "agree"), 422, json={"action": {"type": "delete_all"}})
        out = self.req("post", self.url(f["id"], "apply"))
        self.assertEqual((out["status"], out["thread"][-1]["kind"], out["thread"][-1]["ok"]), ("반영됨(확인 대기)", "applied", True))
        out = self.req("post", self.url(f["id"], "confirm"), json={"note": "확인"})
        self.assertEqual(out["status"], "닫힘")
        self.req("post", self.url(f["id"], "hold"), 409)
        out = self.req("post", self.url(f["id"], "reopen"), json={"note": "다시 보니 아님"})
        self.assertEqual((out["status"], out["action"]), ("열림", None))
        out = self.req("post", self.url(f["id"], "hold"))
        self.assertEqual(out["status"], "보류")
        self.assertEqual([h["status"] for h in out["history"]],
                         ["열림", "응답함", "열림", "응답함", "합의", "반영됨(확인 대기)", "닫힘", "열림", "보류"])
        self.assertEqual(len(self.caller.calls), 2)  # 버튼 1번 = 1호출

    def test_supervisor_item_not_in_loop(self):
        sup = next(f for f in FB.load_items(J3, self.index) if f["author"] == "supervisor")
        self.req("post", self.url(sup["id"], "respond"), 409)
        self.assertEqual(self.caller.calls, [])
        self.req("post", self.url("fb-nope", "respond"), 404)


class TestRespond(Base):
    def check_502(self, caller, msg):
        f = self.fb()
        self.app.state.feedback_caller = caller
        before = FB.feedback_path(J3, self.index).read_bytes()
        r = self.req("post", self.url(f["id"], "respond"), 502)
        self.assertIn(msg, r["detail"])
        self.assertEqual(FB.feedback_path(J3, self.index).read_bytes(), before)  # 저장 없음

    def test_bad_outputs_502(self):
        bad_action = resp()
        bad_action["proposed_action"]["type"] = "delete"
        for caller, msg in [(Fake("문자열"), "JSON 객체"), (Fake({"stance": "수용"}), "형식 오류"),
                            (Fake(bad_action), "형식 오류"), (Fake(resp("비판", counter=())), "반론"),
                            (Fake(resp("보류", verify="")), "확인 방법"), (Fake(resp("수용", refs=("file:지어냄",))), "근거 ref"),
                            (Fake(fail=True), "호출 실패")]:
            with self.subTest(msg=msg):
                self.check_502(caller, msg)

    def test_unverified_refs_and_evidence(self):
        self.caller.outs = [resp("수용", refs=("node", "file:없는파일", "direction-1"))]
        f = self.fb()
        out = self.req("post", self.url(f["id"], "respond"))
        t = out["thread"][-1]
        self.assertEqual((t["evidence_refs"], t["unverified_refs"]), (["node", "direction-1"], ["file:없는파일"]))
        kw = self.caller.calls[0]
        self.assertIn("비판", kw["system"])
        self.assertIn("받아쓰지", kw["user"])
        payload = json.loads(kw["user"].split("\n\n", 1)[1])
        self.assertEqual(payload["feedback"]["text"], "BGM이 아직 잔잔함")
        self.assertIn("file_contents", payload["evidence"])  # 감독 증거 모으기 재사용
        self.assertIn("BGM", payload["wizard_steps"])
        self.assertIsNotNone(kw["images"])  # 첨부 이미지도 같이

    def test_inflight_409(self):
        f = self.fb()
        with FL.SV.inflight("feedback", J3, f["id"]):
            self.req("post", self.url(f["id"], "respond"), 409)


class TestApply(Base):
    def test_regenerate_rejects_then_generates(self):
        with mock.patch.object(WF, "reject", wraps=WF.reject) as rej:
            out = self.agreed({"type": "regenerate", "target": "효과음", "detail": "더 경쾌하게"})
            out = self.req("post", self.url(out["id"], "apply"))
            self.assertEqual(rej.call_args.args[:3], (J3, "효과음", "더 경쾌하게"))
        FA.WATCHERS[(J3, out["id"])].join(5)
        rec = FB.get_feedback(J3, out["id"], self.index)
        last = rec["thread"][-1]
        self.assertEqual((rec["status"], last["kind"], last["ok"]), ("반영됨(확인 대기)", "applied", True))
        r = last["results"][0]
        self.assertEqual((r["kind"], r["step"], r["rejected"], r["runner"]), ("wizard_generate", "효과음", True, "direction_regen"))
        self.assertTrue(r["url"].startswith(f"/studio/{J3}?step="))
        self.assertEqual(jobs.get_job(J3, self.index)["elements"]["효과음"]["state"], jobs.READY)
        self.assertIn("applied", [e["action"] for e in self.events if e["type"] == "feedback"])

    def test_regenerate_locked_step_fails_back_to_agreed(self):
        out = self.agreed({"type": "regenerate", "target": "영상 소스"})
        r = self.req("post", self.url(out["id"], "apply"), 409)
        self.assertIn("불가", r["detail"])
        rec = FB.get_feedback(J3, out["id"], self.index)
        self.assertEqual((rec["status"], rec["thread"][-1]["ok"]), ("합의", False))

    def test_patch_calls_patcher(self):
        out = self.agreed({"type": "patch", "target": "timeline", "detail": "결론 앞 0.7초 쉼", "ops": [{"term": "쉼"}]},
                          J2, "approval", "쉼이 짧음")
        out = self.req("post", self.url(out["id"], "apply", J2))
        self.assertEqual(self.patcher.call_args.args, (J2, "결론 앞 0.7초 쉼", [{"term": "쉼"}]))
        r = out["thread"][-1]["results"][0]
        self.assertEqual((out["status"], r["kind"], r["patch_id"], r["result_revision"]), ("반영됨(확인 대기)", "timeline_patch", "pt_99", 4))
        self.patcher.side_effect = lambda *a, **k: {"status": "needs_clarification", "questions": ["몇 초?"]}
        out = self.agreed({"type": "patch", "detail": "쉼"}, J2, "approval", "또")
        r = self.req("post", self.url(out["id"], "apply", J2), 409)
        self.assertIn("몇 초?", r["detail"])

    def test_default_patcher_is_render_patch(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        with mock.patch("render.patch.propose", return_value={"id": "pt_x"}) as p:
            self.assertEqual(FA.default_patcher(J2, "지시", [], index=self.index), {"id": "pt_x"})
        self.assertEqual(p.call_args.args, (J2, "지시", []))

    def test_wizard_swap_reopens_selected(self):
        with mock.patch.object(WF, "reopen", wraps=WF.reopen) as ro:
            out = self.agreed({"type": "wizard_swap", "target": "자막 스타일"})
            out = self.req("post", self.url(out["id"], "apply"))
        ro.assert_called_once()
        r = out["thread"][-1]["results"][0]
        self.assertEqual((r["kind"], r["step"]), ("wizard_reopen", "자막 스타일"))
        self.assertEqual(jobs.get_job(J3, self.index)["elements"]["자막 스타일"]["state"], jobs.GENERATING)

    def test_checklist_creates_pending_proposal(self):
        v = CL.load_checklist(self.index)["version"]
        out = self.agreed({"type": "checklist", "target": "direction", "detail": "BGM bpm이 반려 사유와 맞는가"})
        out = self.req("post", self.url(out["id"], "apply"))
        r = out["thread"][-1]["results"][0]
        p = next(x for x in RSI.list_proposals(index=self.index) if x["id"] == r["proposal_id"])
        self.assertEqual((p["status"], p["stage"], p["text"], p["origin"]), ("대기", "direction", "BGM bpm이 반려 사유와 맞는가", "feedback"))
        self.assertEqual(CL.load_checklist(self.index)["version"], v)  # 승인 전에는 그대로

    def test_rule_candidate_and_locked_targets_go_to_neon(self):
        for action in ({"type": "rule_candidate", "target": "docs/production.md", "detail": "훅에 숫자"},
                       {"type": "checklist", "target": "prompts/briefs/x.md", "detail": "프롬프트 고치기"},
                       {"type": "regenerate", "target": "config/routing.json", "detail": "모델 바꾸기"}):
            with self.subTest(action=action["type"]):
                out = self.agreed(action)
                out = self.req("post", self.url(out["id"], "apply"))
                r = out["thread"][-1]["results"][0]
                self.assertEqual((r["kind"], r["status"]), ("rule_candidate", "neon 전달"))
        self.assertEqual(len(FC.list_rules(self.index)), 3)


class TestEntryPoints(Base):
    def test_wizard_reject_and_swap_reason(self):
        n = len(FB.load_items(J3, self.index))
        out = self.req("post", f"/jobs/{J3}/wizard/효과음/choose", json={"id": "c1"})  # 이유 없음 → 만들지 않음
        self.assertNotIn("feedback_id", out)
        self.assertEqual(len(FB.load_items(J3, self.index)), n)
        self.req("post", f"/jobs/{J3}/wizard/효과음/reopen")
        demo_wizard.write_candidates(self.index, J3, "효과음")
        out = self.req("post", f"/jobs/{J3}/wizard/효과음/reject", json={"reason": "너무 튐"})
        f = FB.get_feedback(J3, out["feedback_id"], self.index)
        self.assertEqual((f["source"], f["stage"], f["text"], f["link"]),
                         ("wizard", "direction", "너무 튐", {"kind": "wizard", "step": "효과음", "action": "reject"}))
        demo_wizard.write_candidates(self.index, J3, "효과음")
        out = self.req("post", f"/jobs/{J3}/wizard/효과음/choose", json={"id": "c2", "reason": "스와이프가 전환에 맞음"})
        f = FB.get_feedback(J3, out["feedback_id"], self.index)
        self.assertEqual((f["source"], f["link"]["action"], f["link"]["chosen"]), ("wizard", "swap", "c2"))

    def test_timeline_revise_instruction(self):
        tl = T.get_timeline(J2, self.index)
        body = {k: v for k, v in tl.items() if k not in ("revision", "patches", "approved_revision", "approved_at")}
        p = self.req("post", f"/jobs/{J2}/timeline/patches", json={"instruction": "훅 자막 크게", "timeline": body})
        out = self.req("post", f"/jobs/{J2}/timeline/patches/{p['id']}/revise", json={"instruction": "조금만 크게"})
        f = FB.get_feedback(J2, out["feedback_id"], self.index)
        self.assertEqual((f["source"], f["stage"], f["link"]["patch_id"]), ("timeline", "approval", p["id"]))
        self.req("post", f"/jobs/{J2}/timeline/patches/{p['id']}/revise", json={"instruction": "조금만 크게"})  # 다시 보내도 1건
        self.assertEqual(len([x for x in FB.load_items(J2, self.index) if x["source"] == "timeline"]), 1)
        self.caller.outs = [lambda kw: resp("비판", refs=("node",))]
        out = self.req("post", self.url(f["id"], "respond", J2))
        payload = json.loads(self.caller.calls[0]["user"].split("\n\n", 1)[1])
        self.assertEqual(payload["origin"]["timeline_patch"]["id"], p["id"])
        self.assertEqual(out["status"], "응답함")

    def test_supervisor_disagree_note(self):
        sup = next(f for f in FB.load_items(J3, self.index) if f["author"] == "supervisor")
        out = self.req("post", self.url(sup["id"], "reactions"), json={"kind": "disagree", "note": "과잉 지적"})
        f = FB.get_feedback(J3, out["feedback_id"], self.index)
        self.assertEqual((f["source"], f["author"], f["link"]["fb_id"]), ("supervisor", "user", sup["id"]))
        out = self.req("post", self.url(sup["id"], "reactions"), json={"kind": "agree", "note": "맞음"})
        self.assertNotIn("feedback_id", out)
        out = self.req("post", self.url(sup["id"], "reactions"), json={"kind": "disagree"})
        self.assertNotIn("feedback_id", out)


if __name__ == "__main__":
    unittest.main()
