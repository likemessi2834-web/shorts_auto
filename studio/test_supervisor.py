"""감독 에이전트·감독 RSI 검사 (#129): 증거 모으기, LLM 출력 형식 검사(틀리면 502·저장 없음), 감독 피드백 저장,
동의/반대 경로, RSI 지표 계산, 개선안 propose/approve/reject 버전, 잠금 폴더 제안은 neon 전달, 데모, 실제 media/ 미변경.

실행: 저장소 루트에서 `python -m unittest studio/test_supervisor.py`
Claude는 부르지 않는다: 호출자는 모두 가짜이고, 기본 창구(default_caller)는 불리면 실패하도록 막아 둔다.
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo  # noqa: E402
import feedback  # noqa: E402
import server  # noqa: E402
import supervisor as SV  # noqa: E402
import supervisor_checklist as CL  # noqa: E402
import supervisor_rsi as RSI  # noqa: E402
from job_store import DEFAULT_INDEX  # noqa: E402

DAY = date(2026, 12, 16)
J1, J2, J3 = "pro-secret-item-2026-12-14", "discovery-shop-2026-12-15", "soldout-item-2026-12-16"


def tree(root: Path):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()} if root.exists() else None


class FakeCaller:
    """kwargs를 기록하고 정해 둔 출력(또는 함수 결과)을 돌려준다."""

    def __init__(self, out=None, fail=False):
        self.out, self.fail, self.calls = out, fail, []

    def __call__(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("API 한도")
        return self.out(kw) if callable(self.out) else self.out


def good_review(kw, verdict="주의", where="node"):
    ids = kw["schema"]["properties"]["checked"]["items"]["properties"]["item"].get("enum", [])
    return {"verdict": verdict, "reasons": ["BGM 반려 사유가 새 후보에 없음"],
            "issues": [{"what": "BGM 1순위가 그대로", "where": where, "severity": "중간", "suggestion": "경쾌한 후보로"}],
            "checked": [{"item": i, "result": "근거 없음", "note": ""} for i in ids],
            "missing_evidence": ["BGM 미리듣기 파일"], "confidence": 0.6}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_media = tree(DEFAULT_INDEX.parent)

    @classmethod
    def tearDownClass(cls):
        assert tree(DEFAULT_INDEX.parent) == cls.real_media, "실제 media/가 바뀜"

    def setUp(self):
        self.no_real = mock.patch.object(SV, "default_caller", side_effect=AssertionError("실제 Claude 호출 금지"))
        self.no_real.start()
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.make_index()
        self.caller = FakeCaller(good_review)
        self.app = server.create_app(index=self.index, supervisor_caller=self.caller)
        self.c = TestClient(self.app, base_url="http://127.0.0.1")
        self.events = []
        publish = self.app.state.bus.publish
        self.app.state.bus.publish = lambda *a, **k: self.events.append(publish(*a, **k)) or self.events[-1]

    def make_index(self):
        return demo.seed(self.tmp / "media", DAY)

    def tearDown(self):
        self.c.close()
        self.no_real.stop()
        shutil.rmtree(self.tmp)

    def req(self, method, url, status=200, **kw):
        r = self.c.request(method, url, **kw)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def snapshot(self, job):
        files = [feedback.feedback_path(job, self.index), SV.reviews_path(job, self.index)]
        return [p.read_bytes() if p.exists() else None for p in files]


class TestEvidence(Base):
    def test_gather_direction(self):
        g = SV.gather(J3, "direction", self.index)
        ev = g["evidence"]
        self.assertEqual(ev["stage"]["id"], "direction")
        self.assertIn("node", g["refs"])
        self.assertTrue(any(c["ref"].endswith("/자막 스타일/selected.json") for c in ev["file_contents"]))
        self.assertTrue(any(c["ref"] == f"file:{J3}/plan.json" for c in ev["file_contents"]))  # 단계 맥락 파일
        names = sorted(a["name"] for a in ev["attachments"])
        self.assertEqual(names, ["pop-sfx.wav", "subtitle-ref.png", "thumb-reference.png"])
        lib = next(a for a in ev["attachments"] if a["kind"] == "library")
        self.assertIn("레퍼런스", lib["library_tags"])
        self.assertEqual(sorted(p.name.split("-")[0] for p in g["images"]), ["subtitle", "thumb"])
        self.assertEqual({f["text"] for f in ev["open_user_feedback"]},
                         {"BGM이 너무 잔잔함 — 효과음과 박자 맞춰서", "자막 노랑 강조는 2초 이상 유지"})
        self.assertEqual([p["verdict"] for p in ev["past_supervisor_verdicts"]], ["반려"])
        self.assertTrue(all(a["ref"] in g["refs"] for a in ev["attachments"]))
        self.assertEqual([i["id"] for i in g["checklist"]["items"]][:2], ["direction-1", "direction-2"])

    def test_gather_text_attachment_and_applied_feedback_skipped(self):
        g = SV.gather(J3, "script", self.index)
        att = g["evidence"]["attachments"][0]
        self.assertIn("품절 전에 꼭 보세요", att["text"])
        ev2 = SV.gather(J2, "approval", self.index)["evidence"]
        self.assertEqual(ev2["open_user_feedback"], [])  # 반영함 피드백은 빼고
        self.assertIn("timeline", ev2["node_detail"])

    def test_bad_stage_and_job(self):
        self.req("post", f"/jobs/{J3}/supervisor/nope/review", 422)
        self.req("post", "/jobs/nope-2026-12-16/supervisor/script/review", 404)
        self.assertEqual(self.caller.calls, [])


class TestReview(Base):
    def test_review_stored_as_supervisor_feedback(self):
        out = self.req("post", f"/jobs/{J3}/supervisor/direction/review")
        self.assertEqual(len(self.caller.calls), 1)
        kw = self.caller.calls[0]
        self.assertIn("evidence에 있는 것만", kw["system"])
        self.assertIn("근거 없음", kw["system"])
        self.assertEqual(len(kw["images"]), 2)
        fb, rv = out["feedback"], out["review"]
        self.assertEqual((fb["author"], fb["verdict"], fb["stage"]), ("supervisor", "주의", "direction"))
        self.assertEqual(fb["refs"], [rv["id"], "node"])
        self.assertIn("[주의]", fb["text"])
        self.assertEqual(rv["fb_id"], fb["id"])
        self.assertEqual(rv["model_role"], "carbon")
        self.assertEqual(rv["checklist_version"], 2)  # 데모가 개선안 1건을 승인해 v2
        stored = self.req("get", f"/jobs/{J3}/supervisor?stage=direction")["reviews"]
        self.assertEqual(stored[-1]["id"], rv["id"])
        self.assertEqual([e["type"] for e in self.events], ["supervisor"])
        self.assertEqual(self.events[0]["verdict"], "주의")
        node = next(n for n in self.req("get", f"/flow/jobs/{J3}")["nodes"] if n["id"] == "direction")
        self.assertEqual(node["notes"]["feedback"][-1]["id"], fb["id"])

    def test_supervisor_items_not_in_user_feedback_counts(self):
        node = lambda: next(n for n in self.req("get", f"/flow/jobs/{J3}")["nodes"] if n["id"] == "direction")  # noqa: E731
        before, ov = node()["notes"]["counts"], self.req("get", "/flow/overview")
        self.assertEqual(before, {"attachments": 3, "feedback": 2, "feedback_open": 2})  # 데모 감독 판정 1건은 빠짐
        self.req("post", f"/jobs/{J3}/supervisor/direction/review")
        after = node()
        self.assertEqual(after["notes"]["counts"], before)
        self.assertEqual(sum(f["author"] == "supervisor" for f in after["notes"]["feedback"]), 2)  # 목록에는 남는다
        ov2 = self.req("get", "/flow/overview")
        self.assertEqual((ov2["feedback_open"], ov["feedback_open"]), (2, 2))
        self.assertEqual({j["id"]: j["feedback_open"] for j in ov2["jobs"]}[J3], 2)
        self.assertEqual(feedback.stage_counts(J3, self.index)["direction"],
                         {"attachments": 3, "feedback": 2, "feedback_open": 2})
        self.assertEqual(feedback.stage_counts(J3, self.index)["script"]["feedback"], 0)  # 감독 판정만 있는 단계

    def test_unverified_where_marked(self):
        self.caller.out = lambda kw: good_review(kw, "반려", "file:어딘가/지어낸.json")
        rv = self.req("post", f"/jobs/{J3}/supervisor/direction/review")["review"]
        self.assertTrue(rv["issues"][0]["where_unverified"])
        self.assertEqual(self.req("get", f"/jobs/{J3}/notes")["feedback"][-1]["refs"], [rv["id"]])

    def test_bad_output_is_502_and_nothing_stored(self):
        before = self.snapshot(J3)
        bads = [
            lambda kw: "글자",
            lambda kw: {**good_review(kw), "verdict": "좋음"},
            lambda kw: {k: v for k, v in good_review(kw).items() if k != "confidence"},
            lambda kw: {**good_review(kw), "checked": [{"item": "없는-항목", "result": "충족", "note": ""}]},
            lambda kw: {**good_review(kw), "confidence": 3},
            lambda kw: {**good_review(kw), "reasons": []},
            lambda kw: {**good_review(kw), "extra": 1},
            lambda kw: {**good_review(kw), "reasons": ["  "]},
        ]
        for bad in bads:
            self.caller.out = bad
            self.req("post", f"/jobs/{J3}/supervisor/direction/review", 502)
        self.caller.fail = True
        r = self.req("post", f"/jobs/{J3}/supervisor/direction/review", 502)
        self.assertIn("감독 호출 실패", r["detail"])
        self.assertEqual(self.snapshot(J3), before)
        self.assertEqual(self.events, [])

    def test_one_call_at_a_time(self):
        with SV.inflight("review", J3, "direction"):
            self.req("post", f"/jobs/{J3}/supervisor/direction/review", 409)
        self.assertEqual(self.caller.calls, [])
        self.req("post", f"/jobs/{J3}/supervisor/direction/review")


class TestReactions(Base):
    def test_reaction_route(self):
        sup = next(f for f in feedback.list_feedback(J3, "direction", index=self.index) if f["author"] == "supervisor")
        user = next(f for f in feedback.list_feedback(J3, "direction", index=self.index) if f["author"] == "user")
        url = f"/jobs/{J3}/notes/feedback/{{}}/reactions"
        rec = self.req("post", url.format(sup["id"]), json={"kind": "disagree", "note": "BGM은 괜찮음"})
        self.assertEqual([(r["kind"], r["note"]) for r in rec["reactions"]][-1], ("disagree", "BGM은 괜찮음"))
        self.assertEqual(len(rec["reactions"]), 2)  # 데모의 동의 + 지금 반대(이력은 남김)
        self.assertEqual(self.events[-1]["type"], "supervisor")
        self.assertEqual(self.events[-1]["action"], "reaction")
        self.req("post", url.format(user["id"]), 409, json={"kind": "agree"})
        self.req("post", url.format(sup["id"]), 422, json={"kind": "maybe"})
        self.req("post", url.format("fb-없음"), 404, json={"kind": "agree"})
        stage = RSI.metrics(self.index)["stages"]["direction"]
        self.assertEqual((stage["agree"], stage["disagree"], stage["over_flags"]), (0, 1, 1))  # 마지막 반응만 센다


class TestRsiMath(Base):
    def make_index(self):
        index = self.tmp / "media" / "index.json"
        import jobs
        jobs.create_job("discovery-shop", "2026-12-16", index=index)
        return index

    def test_metrics(self):
        job, t0 = "discovery-shop-2026-12-16", datetime(2026, 12, 16, 9, 0).astimezone()
        clock = iter(range(1000))
        tick = lambda: (t0 + timedelta(minutes=next(clock))).isoformat(timespec="seconds")  # noqa: E731
        with mock.patch.object(feedback, "now", tick):
            add = lambda stage, text, **kw: feedback.add_feedback(job, stage, text, index=self.index, **kw)  # noqa: E731
            applied = add("script", "이미 고친 것")
            feedback.update_feedback(job, applied["id"], status=feedback.APPLIED, index=self.index)
            open_before = add("script", "통과 전부터 열린 문제")
            sup = lambda v: add("script", f"판정 {v}", author="supervisor", verdict=v)  # noqa: E731
            s1, s2, s3, s4, s5 = sup("통과"), sup("주의"), sup("반려"), sup("통과"), sup("통과")
            react = lambda f, k: feedback.add_reaction(job, f["id"], k, index=self.index)  # noqa: E731
            react(s1, "disagree"), react(s1, "agree"), react(s2, "disagree"), react(s3, "agree"), react(s4, "disagree")
            add("script", "통과 뒤 사용자가 잡은 문제")
            add("topic", "통과 판정 없는 단계의 메모")
        m = RSI.metrics(self.index)
        s = m["stages"]["script"]
        self.assertEqual(s["reviews"], 5)
        self.assertEqual(s["verdicts"], {"통과": 3, "주의": 1, "반려": 1})
        self.assertEqual((s["agree"], s["disagree"], s["unreacted"]), (2, 2, 1))
        self.assertEqual(s["agreement_rate"], 0.5)
        self.assertEqual(s["over_flags"], 1)
        self.assertEqual((s["missed_user"], s["missed_disagreed"], s["misses"]), (2, 1, 3))
        self.assertEqual(m["stages"]["topic"]["misses"], 0)
        self.assertIsNone(m["stages"]["topic"]["agreement_rate"])
        self.assertEqual(m["overall"]["reviews"], 5)
        self.assertEqual(m["overall"]["agreement_rate"], 0.5)
        self.assertEqual({c["kind"] for c in m["cases"]}, {"과잉 지적", "통과에 반대", "놓친 문제(사용자가 잡음)"})
        self.assertEqual(self.req("get", "/supervisor/rsi")["overall"]["misses"], 3)

    def test_propose_needs_reviews_and_checklist_read_only(self):
        self.req("post", "/supervisor/rsi/propose", 409)
        self.assertEqual(self.caller.calls, [])
        cl = self.req("get", "/supervisor/checklist")
        self.assertEqual((cl["version"], cl["stored"]), (1, False))
        self.assertFalse(CL.checklist_path(self.index).exists())
        self.assertFalse((self.tmp / "media" / "supervisor").exists())
        ids = [it["id"] for items in cl["stages"].values() for it in items]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(0 < len(items) <= CL.MAX_ITEMS for items in cl["stages"].values()))
        self.assertEqual(set(cl["stages"]), set(n["id"] for n in self.req("get", "/flow/jobs/discovery-shop-2026-12-16")["nodes"]))


class TestProposals(Base):
    def proposal(self, **kw):
        return {"target": "checklist", "stage": "render", "action": "add", "item_id": None,
                "text": "자막이 안전 영역 안에 있는가", "why": "놓친 문제", "evidence": [], **kw}

    def test_demo_state(self):
        m = self.req("get", "/supervisor/rsi")
        self.assertEqual((m["overall"]["reviews"], m["overall"]["agreement_rate"]), (5, 0.75))
        self.assertEqual((m["overall"]["misses"], m["overall"]["over_flags"]), (1, 1))
        self.assertEqual((m["checklist_version"], m["pending"], m["neon"]), (2, 1, 1))
        cl = self.req("get", "/supervisor/checklist")
        self.assertTrue(cl["stored"])
        self.assertIn("제목 요소가 있을 때만", next(i for i in cl["stages"]["script"] if i["id"] == "script-3")["text"])

    def test_propose_approve_reject(self):
        self.caller.out = {"summary": "s", "proposals": [
            self.proposal(), self.proposal(action="remove", item_id="render-2", text=""),
            self.proposal(action="edit", item_id="render-99"),
            self.proposal(text="prompts/knowledge/style_preferences.json에 규칙 추가"),
            self.proposal(target="docs", text="docs/05에 안전 영역 규칙")]}
        out = self.req("post", "/supervisor/rsi/propose")
        kw = self.caller.calls[0]
        self.assertIn("neon", kw["system"])
        self.assertEqual(json.loads(kw["user"].split("\n\n", 1)[1])["metrics"]["overall"]["reviews"], 5)
        self.assertEqual([p["status"] for p in out["created"]], ["대기", "대기", "neon 전달", "neon 전달"])
        self.assertEqual([s["skipped_reason"] for s in out["skipped"]], ["없는 항목 id: 'render-99'"])
        self.assertEqual(self.events[-1]["action"], "propose")
        add, rm, neon1, _ = out["created"]
        r = self.req("post", f"/supervisor/proposals/{add['id']}/approve", json={"note": "좋음"})
        self.assertEqual((r["proposal"]["status"], r["proposal"]["applied_version"]), ("승인", 3))
        cl = r["checklist"]
        self.assertEqual(cl["version"], 3)
        self.assertEqual(cl["changelog"][-1]["proposal_id"], add["id"])
        self.assertEqual(cl["stages"]["render"][-1]["text"], "자막이 안전 영역 안에 있는가")
        self.req("post", f"/supervisor/proposals/{add['id']}/approve", 409)
        self.req("post", f"/supervisor/proposals/{neon1['id']}/approve", 409)
        r = self.req("post", f"/supervisor/proposals/{rm['id']}/reject", json={"note": "필요함"})
        self.assertEqual((r["proposal"]["status"], r["proposal"]["decision_note"]), ("거절", "필요함"))
        self.req("post", f"/supervisor/proposals/{neon1['id']}/reject")
        self.req("post", "/supervisor/proposals/pr-없음/approve", 404)
        self.assertEqual(self.req("get", "/supervisor/checklist")["version"], 3)
        self.assertEqual(len(self.req("get", "/supervisor/proposals?status=neon 전달")["items"]), 2)  # 데모 1 + 지금 1

    def test_full_stage_add_refused(self):
        self.caller.out = {"summary": "s", "proposals": [self.proposal(text=f"항목 {i}") for i in range(6)]}
        created = self.req("post", "/supervisor/rsi/propose")["created"]
        for p in created[:4]:  # render 기본 4개 → 8개까지
            self.req("post", f"/supervisor/proposals/{p['id']}/approve")
        r = self.req("post", f"/supervisor/proposals/{created[4]['id']}/approve", 409)
        self.assertIn("8개", r["detail"])
        self.assertEqual(len(self.req("get", "/supervisor/checklist")["stages"]["render"]), 8)

    def test_bad_propose_output_502(self):
        path = RSI.proposals_path(self.index)
        before = path.read_bytes()
        for bad in [{"summary": "s"}, {"summary": "s", "proposals": [self.proposal(stage="nope")]},
                    {"summary": "s", "proposals": [self.proposal(target="skills")]}, "글자"]:
            self.caller.out = bad
            self.req("post", "/supervisor/rsi/propose", 502)
        self.caller.fail = True
        self.req("post", "/supervisor/rsi/propose", 502)
        self.assertEqual(path.read_bytes(), before)


class TestDemoCaller(unittest.TestCase):
    def test_demo_caller_passes_validation(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            index = demo.seed(tmp / "media", DAY)
            with mock.patch.object(SV, "default_caller", side_effect=AssertionError):
                import demo_supervisor
                out = SV.review(J2, "render", demo_supervisor.demo_caller, index)
                self.assertEqual(out["review"]["verdict"], "주의")
                self.assertIn("데모", out["review"]["reasons"][0])
                prop = RSI.propose(demo_supervisor.demo_caller, index)
                self.assertEqual(prop["created"][0]["status"], "대기")
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
