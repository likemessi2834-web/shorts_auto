"""순차 위자드 검사 (T-20, #95): 이동 규칙, 수락·교체·반려(→ 스타일 바꾸기)와 이력, 재확인 표시, 생성(202·409·501·SSE),
인박스 → job(source.json·흐름 노드), /studio/{id} 화면, 파일 경로 안전, 실제 media/ 안 건드림.
진짜 Claude·TTS·FFmpeg는 부르지 않는다(가짜 실행기: demo_wizard.fake_runners).
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_wizard  # noqa: E402
import jobs  # noqa: E402
import server  # noqa: E402
import wizard_flow as WF  # noqa: E402
import wizard_run  # noqa: E402
from job_store import DEFAULT_INDEX, write_json_atomic  # noqa: E402

DAY = "2030-03-01"
JOB = f"discovery-shop-{DAY}"
CARDS = [{"id": "dl-001", "source": "naver_datalab", "title": "편의점 반값 도시락", "url": "https://example.com/1",
          "keywords": ["편의점"], "collected_at": "2030-02-28T09:00:00+09:00"},
         {"id": "adv-002", "source": "creator_advisor", "title": "다이소 꿀템", "url": "https://example.com/2",
          "keywords": ["다이소"], "collected_at": "2030-02-28T10:00:00+09:00"}]


def _snapshot(folder: Path):
    if not folder.is_dir():
        return None
    return sorted((p.relative_to(folder).as_posix(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file())


class Base(unittest.TestCase):
    runners = None

    @classmethod
    def setUpClass(cls):
        cls.real_before = _snapshot(DEFAULT_INDEX.parent)

    @classmethod
    def tearDownClass(cls):
        assert _snapshot(DEFAULT_INDEX.parent) == cls.real_before, "실제 media/가 바뀜"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"
        write_json_atomic(self.index.parent / "inbox.json", {"version": 1, "updated": None, "items": CARDS})
        self.calls = []
        runners = demo_wizard.fake_runners(0)
        runners.update(self.runners or {})
        self.app = server.create_app(index=self.index, wizard_runners=runners)
        self.c = TestClient(self.app, base_url="http://127.0.0.1")
        self.events = []
        publish = self.app.state.bus.publish
        self.app.state.bus.publish = lambda *a, **k: self.events.append(publish(*a, **k)) or self.events[-1]
        self.ok("post", "/jobs", json={"channel": "discovery-shop", "date": DAY})

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def req(self, method, url, status, **kw):
        r = self.c.request(method, url, **kw)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def ok(self, method, url, **kw):
        return self.req(method, url, 200, **kw)

    def flow(self, step=None):
        return self.ok("get", f"/jobs/{JOB}/wizard/flow" + (f"?step={step}" if step else ""))

    def steps(self):
        return {s["step"]: s for s in self.flow()["overview"]["steps"]}

    def wait(self):
        t = self.app.state.wizard_gen.threads.get(JOB)
        if t:
            t.join(5)

    def gen(self, step, status=202, **kw):
        out = self.req("post", f"/jobs/{JOB}/wizard/{step}/generate", status, **kw)
        self.wait()
        return out

    def ready(self, step):
        return demo_wizard.write_candidates(self.index, JOB, step)

    def pick_source_and_plan(self):
        self.ok("post", "/inbox/dl-001/to-job", json={"channel": "discovery-shop", "date": DAY})
        self.gen("기획")

    def select_upto(self, last):
        """소재·기획 → last까지 요소 단계를 1순위로 고른다."""
        self.pick_source_and_plan()
        for s in self.flow()["overview"]["steps"]:
            if s["kind"] != "element" or s["optional"]:
                continue
            if s["state"] != jobs.READY:
                self.ready(s["step"])
            self.ok("post", f"/jobs/{JOB}/wizard/{s['step']}/accept")
            if s["step"] == last:
                return


class TestPageAndNavigation(Base):
    def test_page_assets_and_dashboard_link(self):
        r = self.c.get(f"/studio/{JOB}")
        self.assertEqual((r.status_code, r.headers["content-type"].split(";")[0]), (200, "text/html"))
        self.assertIn("순차 위자드", r.text)
        self.assertIn("/dashboard", r.text)
        for name in ("wizard.js", "wizard.css"):
            self.assertEqual(self.c.get(f"/studio/assets/{name}").status_code, 200)
        self.assertEqual(self.c.get("/studio/selection").status_code, 200)  # 채널 스위처 경로는 그대로
        self.assertIn("위자드에서 열기", self.c.get("/dashboard/assets/panel.js").text)

    def test_back_ok_forward_skip_409(self):
        ov = self.flow()["overview"]
        names = [s["step"] for s in ov["steps"]]
        self.assertEqual(names[:4], ["소재", "기획", "훅", "대본"])  # 제목·상단 캡션은 기획 뒤에 생긴다
        self.assertEqual(names[-2:], ["영상 소스", "렌더"])
        self.assertEqual((ov["current"], ov["reach"]), ("소재", "소재"))
        self.assertTrue(all(s["locked"] for s in ov["steps"][1:]))
        self.req("post", f"/jobs/{JOB}/wizard/go", 409, json={"step": "기획"})
        self.req("post", f"/jobs/{JOB}/wizard/go", 422, json={"step": "없는 단계"})
        self.pick_source_and_plan()
        names = [s["step"] for s in self.flow()["overview"]["steps"]]
        self.assertEqual(names[:6], ["소재", "기획", "훅", "제목", "상단 캡션", "대본"])
        self.assertEqual(self.ok("post", f"/jobs/{JOB}/wizard/go", json={"step": "훅"})["current"], "훅")
        self.req("post", f"/jobs/{JOB}/wizard/go", 409, json={"step": "대본"})  # 훅·제목·상단 캡션 건너뛰기
        self.req("post", f"/jobs/{JOB}/wizard/대본/accept", 409)  # 잠긴 단계는 고를 수도 없다
        self.assertEqual(self.ok("post", f"/jobs/{JOB}/wizard/go", json={"step": "소재"})["current"], "소재")  # 뒤로
        self.assertEqual(self.flow()["step"]["step"], "소재")
        ev = [e for e in self.events if e["type"] == "wizard" and e["action"] == "step"]
        self.assertEqual(ev[-1]["step"], "소재")

    def test_optional_video_source_and_render_reach(self):
        self.select_upto("화면 효과")
        st = self.steps()
        self.assertFalse(st["렌더"]["locked"])  # 영상 소스는 건너뛸 수 있다
        self.assertEqual(self.flow()["overview"]["current"], "영상 소스")
        self.gen("렌더")
        self.assertTrue(self.steps()["렌더"]["done"])
        self.assertEqual(self.flow("렌더")["step"]["files"][0]["kind"], "video")

    def test_legacy_put_wizard_no_skip(self):
        self.req("put", f"/jobs/{JOB}/wizard", 409, json={"step": "BGM"})
        self.assertEqual(self.ok("put", f"/jobs/{JOB}/wizard", json={"step": "자막 스타일"})["current"], "자막 스타일")


class TestChoices(Base):
    def test_accept_swap_history_and_next(self):
        self.select_upto("음성")
        pick = self.ready("자막 스타일")
        d = self.flow("자막 스타일")["step"]
        self.assertEqual(d["agent_pick"], pick)
        self.assertTrue(d["candidates"][0]["agent_pick"])
        self.assertIn("데모", d["reason"])
        self.assertEqual({f["kind"] for c in d["candidates"] for f in c["files"]}, {"text", "image"})
        out = self.ok("post", f"/jobs/{JOB}/wizard/자막 스타일/accept")
        self.assertEqual(out["element"]["state"], jobs.SELECTED)
        self.assertEqual(self.flow()["overview"]["current"], "자막 효과")  # 고르면 다음 단계로
        self.ready("자막 효과")
        self.req("post", f"/jobs/{JOB}/wizard/자막 효과/choose", 422, json={"id": "nope"})
        self.ok("post", f"/jobs/{JOB}/wizard/자막 효과/choose", json={"id": "c2"})
        job = jobs.get_job(JOB, self.index)
        h1 = job["elements"]["자막 스타일"]["preselection"]["history"][-1]
        h2 = job["elements"]["자막 효과"]["preselection"]["history"][-1]
        self.assertEqual((h1["action"], h1["agent_pick"]["id"]), ("수락", "c1"))
        self.assertEqual((h2["action"], h2["chosen"]), ("교체", {"id": "c2", "label": "타자기"}))
        self.assertEqual(job["elements"]["자막 효과"]["selected"]["label"], "타자기")
        self.assertTrue(jobs.element_dir(JOB, "자막 효과", self.index).joinpath("selected.json").is_file())
        el_ev = [e for e in self.events if e["type"] == "element"]
        self.assertEqual([e["action"] for e in el_ev[-2:]], ["accepted", "chosen"])

    def test_reject_until_restyle_then_restyle_runner(self):
        self.pick_source_and_plan()
        for i, reason in enumerate(["너무 김", "질문형 말고", "단정형으로"]):
            out = self.ok("post", f"/jobs/{JOB}/wizard/훅/reject", json={"reason": reason})
            self.assertEqual(out["restyle"], i == 2)
            if i < 2:
                self.assertEqual(out["element"]["state"], jobs.REGENERATE)
                self.gen("훅")  # 재생성 = 기획 실행기(engine.plan 경로)
        el = jobs.get_job(JOB, self.index)["elements"]["훅"]
        self.assertEqual((el["state"], el["round"]), (jobs.RESTYLE, 2))
        self.assertEqual([h["action"] for h in el["preselection"]["history"]], ["반려"] * 3)
        self.assertEqual(el["rejections"], ["너무 김", "질문형 말고", "단정형으로"])
        self.req("post", f"/jobs/{JOB}/wizard/훅/reject", 422, json={"reason": " "})
        started = self.gen("훅")
        self.assertEqual(started["runner"], "restyle")
        el = jobs.get_job(JOB, self.index)["elements"]["훅"]
        self.assertEqual((el["state"], el["round"]), (jobs.READY, 0))
        self.assertEqual(len(el["rejections"]), 3)  # 학습 데이터는 남는다


class TestStale(Base):
    def test_reopen_change_marks_dependents(self):
        self.select_upto("자막 스타일")
        self.gen("렌더", 409)  # 앞 단계(자막 효과)가 안 끝나면 렌더도 잠김
        out = self.ok("post", f"/jobs/{JOB}/wizard/대본/reopen")
        self.assertEqual(out["previous"]["id"], "s1")
        st = self.steps()
        self.assertEqual((st["대본"]["state"], st["대본"]["reopened_from"]["id"]), (jobs.GENERATING, "s1"))
        self.assertTrue(st["음성"]["locked"])
        self.assertEqual(self.flow()["overview"]["current"], "대본")
        self.gen("대본")
        self.ok("post", f"/jobs/{JOB}/wizard/대본/choose", json={"id": "s2"})
        st = self.steps()
        self.assertEqual({k for k, v in st.items() if v["stale"]}, {"음성", "자막 스타일"})
        self.assertEqual(st["음성"]["stale"]["because"], "대본")
        self.assertEqual(st["음성"]["state"], jobs.SELECTED)  # 자동으로 다시 만들지 않는다
        self.ok("post", f"/jobs/{JOB}/wizard/음성/recheck")
        self.assertIsNone(self.steps()["음성"]["stale"])
        # 같은 후보를 다시 고르면 표시하지 않는다
        self.ok("post", f"/jobs/{JOB}/wizard/훅/reopen")
        self.gen("훅")
        self.ok("post", f"/jobs/{JOB}/wizard/훅/accept")
        self.assertEqual({k for k, v in self.steps().items() if v["stale"]}, {"자막 스타일"})
        self.req("post", f"/jobs/{JOB}/wizard/자막 효과/reopen", 409)  # 선택 완료만 다시 고르기

    def test_source_change_marks_progressed_steps(self):
        self.select_upto("훅")
        out = self.ok("post", "/inbox/adv-002/to-job", json={"channel": "discovery-shop", "date": DAY})
        self.assertFalse(out["created"])
        self.assertIn("기획", out["stale_marked"])
        self.assertIn("훅", out["stale_marked"])
        self.gen("기획")  # 기획을 다시 만들면 기획 표시는 지우고 뒤 단계를 표시
        st = self.steps()
        self.assertIsNone(st["기획"]["stale"])
        self.assertEqual(st["훅"]["stale"]["because"], "기획")


class TestGenerate(Base):
    gate = threading.Event()

    def setUp(self):
        TestGenerate.gate = threading.Event()
        gate = TestGenerate.gate

        def slow(ctx):
            ctx.progress("천천히 만드는 중")
            gate.wait(5)
            return "느린 실행기 끝"

        def boom(ctx):
            raise RuntimeError("TTS 엔진 없음")

        self.runners = {"plan": slow, "voice": boom}
        super().setUp()

    def test_busy_409_and_sse_phases(self):
        self.ok("post", "/inbox/dl-001/to-job", json={"channel": "discovery-shop", "date": DAY})
        out = self.req("post", f"/jobs/{JOB}/wizard/기획/generate", 202)
        self.assertEqual(out["runner"], "plan")
        self.req("post", f"/jobs/{JOB}/wizard/기획/generate", 409)
        self.req("post", f"/jobs/{JOB}/wizard/go", 200, json={"step": "소재"})  # 이동은 된다
        self.req("post", "/inbox/adv-002/to-job", 409, json={"channel": "discovery-shop", "date": DAY})
        self.assertEqual(self.flow()["generation"]["running"], "기획")
        TestGenerate.gate.set()
        self.wait()
        g = self.flow()["generation"]
        self.assertEqual((g["running"], g["last"]["status"], g["last"]["message"]), (None, "done", "느린 실행기 끝"))
        phases = [e["phase"] for e in self.events if e["type"] == "wizard" and e.get("action") == "generate"]
        self.assertEqual(phases, ["start", "progress", "done"])

    def test_error_event_and_state_conflicts(self):
        self.app.state.wizard_gen.runners["plan"] = demo_wizard.fake_runners(0)["plan"]
        self.select_upto("대본")
        self.gen("음성")
        err = [e for e in self.events if e.get("phase") == "error"][-1]
        self.assertIn("TTS 엔진 없음", err["message"])
        self.assertEqual(self.flow()["generation"]["last"]["status"], "error")
        self.ready("음성")
        self.gen("음성", 409)  # 이미 후보 준비
        self.gen("소재", 501)


class TestDefaultRunners(Base):
    """진짜 실행기 표: 생성기가 없는 조합은 501(진짜 script/·render/는 부르지 않는다)."""

    def setUp(self):
        super().setUp()
        self.app.state.wizard_gen.runners = {k: v for k, v in self.app.state.wizard_gen.runners.items()
                                             if k not in ("direction_regen", "voice_restyle", "video_restyle")}
        self.app.state.wizard_gen.runners["direction_regen"] = wizard_run.run_direction_regen  # #134 진짜 재생성

    def test_direction_regen_real_runner(self):
        """반려 → 재생성(script/direction.regenerate, 임시 index): 반려된 1순위를 빼고 새 후보·1순위 → 후보 준비."""
        self.select_upto("음성")
        self.ready("자막 스타일")
        first = jobs.get_job(JOB, self.index)["elements"]["자막 스타일"]["preselection"]["agent_pick"]["id"]
        self.ok("post", f"/jobs/{JOB}/wizard/자막 스타일/reject", json={"reason": "너무 화려함"})
        self.gen("자막 스타일")
        last = self.flow()["generation"]["last"]
        self.assertEqual(last["status"], "done", last)
        self.assertIn("재생성 후보", last["message"])
        el = jobs.get_job(JOB, self.index)["elements"]["자막 스타일"]
        self.assertEqual(el["state"], jobs.READY)
        self.assertNotEqual(el["preselection"]["agent_pick"]["id"], first)

    def test_missing_generators_501(self):
        self.select_upto("대본")
        self.ready("음성")
        for _ in range(10):
            el = jobs.get_job(JOB, self.index)["elements"]["음성"]
            if el["state"] == jobs.RESTYLE:
                break
            if el["state"] != jobs.READY:
                self.ready("음성")
            self.ok("post", f"/jobs/{JOB}/wizard/음성/reject", json={"reason": "너무 느림"})
        r = self.gen("음성", 501)
        self.assertIn("음성 스타일 바꾸기 생성기가 아직 없음", r["detail"])
        self.assertEqual(self.flow()["generation"]["running"], None)

    def test_resolve_table(self):
        import wizard_run as R
        self.assertEqual(R.resolve("훅", "element", jobs.REGENERATE), "plan")
        self.assertEqual(R.resolve("대본", "element", jobs.GENERATING), "script")
        self.assertEqual(R.resolve("음성", "element", None), "voice")
        self.assertEqual(R.resolve("BGM", "element", jobs.GENERATING), "direction")
        self.assertEqual(R.resolve("BGM", "element", jobs.RESTYLE), "restyle")
        self.assertEqual(R.resolve("음성", "element", jobs.RESTYLE), "voice_restyle")
        self.assertEqual(R.resolve("렌더", "virtual", "대기"), "render")
        self.assertEqual(set(R.DEFAULT_RUNNERS) | set(R.MISSING),
                         {"plan", "script", "voice", "direction", "restyle", "video_source", "render", "source",
                          "direction_regen", "voice_restyle", "video_restyle"})


class TestInboxAndFiles(Base):
    def test_to_job_creates_job_and_source(self):
        out = self.ok("post", "/inbox/dl-001/to-job", json={"channel": "discovery-shop", "date": "2030-03-02"})
        jid = "discovery-shop-2030-03-02"
        self.assertEqual((out["job_id"], out["created"], out["wizard_url"]), (jid, True, f"/studio/{jid}"))
        src = WF.read_source(jid, self.index)
        self.assertEqual({k: src[k] for k in ("inbox_id", "title", "url")},
                         {"inbox_id": "dl-001", "title": "편의점 반값 도시락", "url": "https://example.com/1"})
        self.assertIn("picked_at", src)
        node = next(n for n in self.ok("get", f"/flow/jobs/{jid}")["nodes"] if n["id"] == "inbox")
        self.assertEqual((node["status"], node["detail"]["source"]["inbox_id"]), ("완료", "dl-001"))
        self.assertTrue(self.ok("get", f"/jobs/{jid}/wizard/flow")["overview"]["steps"][0]["done"])
        self.req("post", "/inbox/nope/to-job", 404, json={"channel": "discovery-shop", "date": "2030-03-02"})
        self.req("post", "/inbox/dl-001/to-job", 422, json={"channel": "없는채널", "date": "2030-03-02"})

    def test_file_route_is_confined(self):
        self.select_upto("음성")
        self.ready("효과음")
        f = self.flow("효과음")["step"]["candidates"][0]["files"]
        wav = next(x for x in f if x["kind"] == "audio")
        r = self.c.get(wav["url"])
        self.assertEqual((r.status_code, r.headers["content-type"][:6]), (200, "audio/"))
        for bad in ("../index.json", "../inbox.json", "..%2F..%2Fx", "wizard.json/../../index.json"):
            self.assertEqual(self.c.get(f"/jobs/{JOB}/wizard/file", params={"path": bad}).status_code, 404, bad)
        (WF.job_dir(JOB, self.index) / ".secret").write_text("x", encoding="utf-8")
        self.assertEqual(self.c.get(f"/jobs/{JOB}/wizard/file", params={"path": ".secret"}).status_code, 404)
        self.assertEqual(self.c.get("/jobs/discovery-shop-2031-01-01/wizard/file", params={"path": "a"}).status_code, 404)

    def test_done_job_is_read_only(self):
        self.ok("post", f"/jobs/{JOB}/complete")
        self.req("post", f"/jobs/{JOB}/wizard/go", 409, json={"step": "소재"})
        self.req("post", f"/jobs/{JOB}/wizard/기획/generate", 409)
        self.req("post", "/inbox/dl-001/to-job", 409, json={"channel": "discovery-shop", "date": DAY})
        self.assertEqual(self.flow()["overview"]["status"], "완료")


class TestDemo(unittest.TestCase):
    def test_demo_seed_mid_wizard(self):
        import demo
        tmp = Path(tempfile.mkdtemp())
        try:
            index = demo.seed(tmp / "media")
            j3 = next(j for j in jobs.load_index(index) if j.startswith("soldout-item-"))
            demo_wizard.seed(index, j3)
            app = server.create_app(index=index, wizard_runners=demo_wizard.fake_runners(0))
            c = TestClient(app, base_url="http://127.0.0.1")
            ov = c.get(f"/jobs/{j3}/wizard/flow").json()["overview"]
            st = {s["step"]: s["state"] for s in ov["steps"]}
            self.assertEqual((ov["current"], st["효과음"], st["BGM"], st["배경 스타일"]),
                             ("효과음", jobs.READY, jobs.REGENERATE, jobs.READY))
            kinds = {f["kind"] for x in c.get(f"/jobs/{j3}/wizard/flow").json()["step"]["candidates"] for f in x["files"]}
            self.assertIn("audio", kinds)
            self.assertEqual(c.post(f"/jobs/{j3}/wizard/효과음/accept").status_code, 200)
            self.assertEqual(c.post(f"/jobs/{j3}/wizard/BGM/generate").status_code, 202)  # 데모는 재생성도 가짜로
            app.state.wizard_gen.threads[j3].join(5)
            self.assertEqual(app.state.wizard_gen.status(j3)["last"]["status"], "done")
            with self.assertRaises(ValueError):
                demo_wizard.seed(DEFAULT_INDEX, j3)
            c.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
