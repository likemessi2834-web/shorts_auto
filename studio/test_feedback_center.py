"""피드백 센터 검사 (#132): 필터·내 결정 필요·지표 계산, 묶음 → 규칙 후보, 예전 상태(열림·반영함·보류) 하위 호환,
화면 경로(센터·대시보드·위자드 버튼), 데모 seed와 데모 가짜 호출자. 공통 준비(Base, 가짜 호출자)는 test_feedback_loop.py.

실행: 저장소 루트에서 `python -m unittest studio/test_feedback_loop.py studio/test_feedback_center.py`
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_feedback  # noqa: E402
import demo_wizard  # noqa: E402
import feedback as FB  # noqa: E402
import feedback_apply as FA  # noqa: E402
import feedback_center as FC  # noqa: E402
import feedback_loop as FL  # noqa: E402
import jobs  # noqa: E402
from job_store import DEFAULT_INDEX, JobError  # noqa: E402
from test_feedback_loop import J1, J2, J3, Base, Fake, resp  # noqa: E402


class TestCenter(Base):
    def test_filters_needs_me_and_stats(self):
        a = self.fb(J3, "direction", "가")
        self.req("post", self.url(a["id"], "respond"))  # 응답함 → 내 결정 필요
        b = self.agreed({"type": "none"}, J1, "render", "나")
        self.req("post", self.url(b["id"], "apply", J1))  # 반영됨(확인 대기) → 내 결정 필요
        c = self.agreed({"type": "none"}, J2, "script", "다")
        self.req("post", self.url(c["id"], "apply", J2))
        self.req("post", self.url(c["id"], "confirm", J2))
        mine = self.req("get", "/feedback?needs_me=true")
        self.assertEqual({f["id"] for f in mine["items"]}, {a["id"], b["id"]})
        self.assertEqual(mine["needs_me"], 2)
        self.assertEqual([f["id"] for f in self.req("get", f"/feedback?job={J1}&stage=render&author=user")["items"]][0], b["id"])
        self.assertTrue(all(f["status"] == "닫힘" for f in self.req("get", "/feedback?status=닫힘")["items"]))
        self.assertTrue(all(f["author"] == "supervisor" for f in self.req("get", "/feedback?author=supervisor")["items"]))
        self.assertEqual(self.req("get", "/feedback?source=wizard")["items"], [])
        everything = FC.all_feedback(author="user", index=self.index)
        st = self.req("get", "/feedback/stats")
        o = st["overall"]
        hold = sum(f["status"] == "보류" for f in everything)
        applied = sum(FC._applied(f) for f in everything)
        self.assertEqual((o["total"], o["hold"], o["applied"]), (len(everything), hold, applied))
        self.assertEqual(o["applied_rate"], round(applied / (len(everything) - hold), 3))
        self.assertEqual(o["needs_me"], 2)
        self.assertEqual(st["by_stage"]["render"]["total"], sum(f["stage"] == "render" for f in everything))
        self.assertEqual(st["stances"], {"비판": 3})

    def test_stats_math_exact(self):
        idx = self.tmp / "solo" / "index.json"
        jobs.create_job("discovery-shop", "2031-01-01", index=idx)
        jid = "discovery-shop-2031-01-01"
        clock = iter(["2031-01-01T10:00:00+09:00", "2031-01-01T10:00:00+09:00"] + ["2031-01-01T12:00:00+09:00"] * 40)
        with mock.patch.object(FB, "now", side_effect=lambda: next(clock)), mock.patch.object(FL, "now", return_value="t"):
            f = FB.add_feedback(jid, "script", "하나", index=idx)
            FL.respond(jid, f["id"], Fake(resp("수용")), idx)
            FL.agree(jid, f["id"], {"type": "none"}, index=idx)
            FA.apply(jid, f["id"], idx)
            FL.confirm(jid, f["id"], index=idx)
            g = FB.add_feedback(jid, "script", "둘", index=idx)
            FL.hold(jid, g["id"], index=idx)
            FB.add_feedback(jid, "render", "셋", index=idx)
        o = FC.stats(idx)["overall"]
        self.assertEqual((o["total"], o["closed"], o["hold"], o["applied"], o["applied_rate"], o["avg_hours"]),
                         (3, 1, 1, 1, 0.5, 2.0))
        self.assertEqual(FC.stats(idx)["by_source"]["node"]["total"], 3)

    def test_groups_manual_and_claude(self):
        a, b = self.fb(J1, "script", "훅에 숫자"), self.fb(J2, "script", "숫자가 없음")
        items = [{"job_id": J1, "fb_id": a["id"]}, {"job_id": J2, "fb_id": b["id"]}]
        self.req("post", "/feedback/groups", 422, json={"items": items[:1], "text": "x"})
        self.req("post", "/feedback/groups", 422, json={"items": items})  # 직접 묶기는 글 필요
        rc = self.req("post", "/feedback/groups", json={"items": items, "text": "훅 첫 문장에 숫자", "target": "docs/production.md"})
        self.assertEqual((rc["status"], rc["by"], len(rc["refs"])), ("neon 전달", "user", 2))
        self.app.state.feedback_caller = Fake({"title": "t", "rule_text": "규칙", "why": "반복", "target": "skills/x"})
        rc = self.req("post", "/feedback/groups", json={"items": items, "use_claude": True})
        self.assertEqual((rc["by"], rc["text"]), ("claude", "규칙"))
        self.app.state.feedback_caller = Fake({"title": "t"})
        self.req("post", "/feedback/groups", 502, json={"items": items, "use_claude": True})
        self.assertEqual(len(self.req("get", "/feedback/groups")["items"]), 2)


class TestBackwardCompat(Base):
    def test_old_statuses_read_and_migrated_only_on_change(self):
        path = FB.feedback_path(J1, self.index)
        old = {"version": 1, "items": [
            {"id": "fb-old1", "stage": "render", "text": "예전", "status": "반영함", "author": "user", "verdict": None,
             "applied_to": "렌더 다시", "refs": [], "created_at": "2026-12-14T10:00:00+09:00", "updated_at": "2026-12-14T11:00:00+09:00",
             "history": [{"at": "2026-12-14T10:00:00+09:00", "by": "user", "status": "열림", "applied_to": ""},
                         {"at": "2026-12-14T11:00:00+09:00", "by": "user", "status": "반영함", "applied_to": "렌더 다시"}],
             "reactions": []},
            {"id": "fb-old2", "stage": "render", "text": "보류한 것", "status": "보류", "author": "user", "verdict": None,
             "applied_to": "", "refs": [], "created_at": "2026-12-14T10:00:00+09:00", "updated_at": "2026-12-14T10:00:00+09:00",
             "history": [], "reactions": []}]}
        path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        raw = path.read_bytes()
        f = self.req("get", self.url("fb-old1", job=J1))
        self.assertEqual((f["status"], [h["status"] for h in f["history"]], f["source"], f["thread"][0]["kind"]),
                         ("닫힘", ["열림", "닫힘"], "node", "feedback"))
        self.req("get", f"/jobs/{J1}/notes")
        self.req("get", "/feedback")
        self.req("get", "/feedback/stats")
        self.req("get", f"/flow/jobs/{J1}")
        self.assertEqual(path.read_bytes(), raw)  # 읽기만으로는 파일을 다시 쓰지 않는다
        self.assertEqual(FC.stats(self.index)["by_stage"]["render"]["avg_hours"], 1.0)
        out = self.req("put", self.url("fb-old2", job=J1), json={"status": "반영함"})  # 예전 상태 이름도 받는다
        self.assertEqual(out["status"], "닫힘")
        self.req("put", self.url("fb-old2", job=J1), 422, json={"status": "응답함"})  # 루프 상태는 버튼으로만
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([i["status"] for i in data["items"]], ["반영함", "닫힘"])  # 바뀐 것만 새 모양
        out = self.req("post", self.url("fb-old1", "reopen", J1))
        self.assertEqual(out["status"], "열림")
        self.assertEqual(FB.norm_status("반영함"), "닫힘")
        self.assertTrue(FB.is_active("응답함") and not FB.is_active("반영함"))


class TestPagesAndDemo(Base):
    def test_pages(self):
        r = self.c.get("/feedback/center")
        self.assertEqual((r.status_code, r.headers["content-type"].split(";")[0]), (200, "text/html"))
        self.assertIn("내 결정 필요", r.text)
        for name in ("thread.js", "center.js", "thread.css", "center.css"):
            self.assertEqual(self.c.get(f"/feedback/assets/{name}").status_code, 200, name)
        dash = self.c.get("/dashboard").text
        self.assertIn("피드백 센터", dash)
        self.assertIn("/feedback/assets/thread.js", dash)
        self.assertIn("피드백 센터", self.c.get(f"/studio/{J3}").text)
        js = self.c.get("/feedback/assets/thread.js").text
        for label in ("Claude 응답 받기", "반박", "동의", "반영 실행", "확인", "다시 열기"):
            self.assertIn(label, js)
        self.assertIn("FbThread.box", self.c.get("/dashboard/assets/notes.js").text)

    def test_demo_seed(self):
        demo_wizard.seed(self.index, J3)
        out = demo_feedback.seed(self.index)
        closed = FB.get_feedback(J2, out["closed"], self.index)
        self.assertEqual(closed["status"], "닫힘")
        kinds = [(t["kind"], t.get("stance")) for t in closed["thread"]]
        self.assertEqual(kinds, [("feedback", None), ("response", "비판"), ("rebuttal", None), ("response", "수용"),
                                 ("agree", None), ("applied", None), ("confirm", None)])
        self.assertEqual(FB.get_feedback(J3, out["answered"], self.index)["status"], "응답함")
        self.assertEqual(FB.get_feedback(J3, out["wizard"], self.index)["source"], "wizard")
        self.assertEqual(FB.get_feedback(J1, out["wait"], self.index)["status"], "반영됨(확인 대기)")
        self.assertEqual(FB.get_feedback(J3, out["supervisor"], self.index)["source"], "supervisor")
        self.assertEqual(len(FC.list_rules(self.index)), 1)
        # 데모 버튼용 가짜 호출자: 첫 응답 비판, 반박 뒤 수용 + 단계별 반영 방법
        f = FB.add_feedback(J3, "direction", "x", index=self.index)
        self.assertEqual(FL.respond(J3, f["id"], demo_feedback.demo_caller, self.index)["thread"][-1]["stance"], "비판")
        FL.rebut(J3, f["id"], "근거", self.index)
        t = FL.respond(J3, f["id"], demo_feedback.demo_caller, self.index)["thread"][-1]
        self.assertEqual((t["stance"], t["proposed_action"]["type"]), ("수용", "regenerate"))
        with self.assertRaises(ValueError):
            demo_feedback.seed(DEFAULT_INDEX)
        with self.assertRaises(JobError):
            FL.rebut(J3, f["id"], "   ", self.index)


if __name__ == "__main__":
    unittest.main()
