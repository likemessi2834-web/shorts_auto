"""9:16 프리뷰·3지선다·A/B 배너 검사 (T-21, #137): 화면, 상태, 승인(패치·최종), Revoke(승인 직전 판 그대로),
수정(되묻기 왕복·연결된 피드백·미리보기 렌더), 거부·Rollback, A/B 만들기(가짜 실행기)·B 검토, 영상 파일 경로 안전, 실제 media/ 미변경.
Claude·진짜 렌더·TTS는 부르지 않는다(가짜 해석기·가짜 렌더: demo_review). 패치 엔진은 진짜 render.patch(타임라인 파일만 바꿈).

실행: 저장소 루트에서 `python -m unittest studio/test_review_api.py`
"""
import copy
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_review  # noqa: E402
import demo_wizard  # noqa: E402
import feedback as FB  # noqa: E402
import review as R  # noqa: E402
import server  # noqa: E402
import timeline as T  # noqa: E402
from job_store import DEFAULT_INDEX, ROOT  # noqa: E402

STUDIO = Path(__file__).resolve().parent


def _snapshot(folder: Path):
    if not folder.is_dir():
        return None
    return sorted((p.relative_to(folder).as_posix(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file())


class Base(unittest.TestCase):
    hooks_extra = None

    @classmethod
    def setUpClass(cls):
        cls.real_before = _snapshot(DEFAULT_INDEX.parent)
        cls.seed_dir = Path(tempfile.mkdtemp())  # 렌더까지 끝난 job을 한 번만 만들고 테스트마다 복사(FFmpeg 호출 줄임)
        cls.seed_job = demo_review.seed(cls.seed_dir / "media" / "index.json")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.seed_dir, ignore_errors=True)
        assert _snapshot(DEFAULT_INDEX.parent) == cls.real_before, "실제 media/가 바뀜"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(self.seed_dir / "media", self.tmp / "media")
        self.index = self.tmp / "media" / "index.json"
        self.job = self.seed_job  # 렌더까지 끝난 job + 대기 패치 pt_01 (r0 → r1)
        hooks = {**demo_review.fake_hooks(), **(self.hooks_extra or {})}
        self.app = server.create_app(index=self.index, review_hooks=hooks,
                                     wizard_runners={**demo_wizard.fake_runners(0), "render": demo_review.fake_render(0)})
        self.c = TestClient(self.app, base_url="http://127.0.0.1")
        self.events = []
        publish = self.app.state.bus.publish
        self.app.state.bus.publish = lambda *a, **k: self.events.append(publish(*a, **k)) or self.events[-1]

    def tearDown(self):
        for t in [*self.app.state.wizard_gen.threads.values(), *self.app.state.review_tasks.threads.values()]:
            t.join(10)  # 백그라운드 렌더·B 만들기가 임시 폴더를 쓰는 중이면 기다린다
        self.c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, method, url, status=200, **kw):
        r = self.c.request(method, url, **kw)
        self.assertEqual(r.status_code, status, r.text)
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r

    def u(self, suffix="", variant=None):
        return f"/jobs/{self.job}/review{suffix}" + (f"?variant={variant}" if variant else "")

    def tl(self, variant=None):
        return T.get_timeline(self.job, self.index, variant)

    def wait_render(self):
        t = self.app.state.wizard_gen.threads.get(self.job)
        if t:
            t.join(10)

    def wait_task(self, key):
        t = self.app.state.review_tasks.threads.get((self.job, key))
        if t:
            t.join(10)

    def last(self, type_, **match):
        got = [e for e in self.events if e["type"] == type_ and all(e.get(k) == v for k, v in match.items())]
        self.assertTrue(got, f"{type_} {match} 이벤트 없음: {[(e['type'], e.get('action')) for e in self.events]}")
        return got[-1]

    def reject_pending(self):
        self.req("post", self.u("/reject"), json={})

    def propose(self, instruction="2초 지점에 0.5초 휴지 삽입"):
        return self.req("post", self.u("/revise"), json={"instruction": instruction})


class TestPageAndState(Base):
    def test_page_assets_and_entry(self):
        r = self.c.get(f"/studio/{self.job}/review")
        self.assertEqual((r.status_code, r.headers["content-type"].split(";")[0]), (200, "text/html"))
        self.assertIn("검토", r.text)
        for name in ("review.js", "review.css"):
            self.assertEqual(self.c.get(f"/review/assets/{name}").status_code, 200)
        self.assertEqual(self.c.get(f"/studio/{self.job}?variant=x").status_code, 200)  # 위자드 쪽 경로는 그대로
        js = self.c.get("/review/assets/review.js").text
        self.assertIn("Revoke(승인 취소)", js)
        self.assertIn("이 영상의 B버전을 만들어 볼까요?", js + self.req("get", self.u("/ab"))["question"])

    def test_state_shape_pending_diff_and_video(self):
        st = self.req("get", self.u())
        self.assertEqual((st["phase"], st["revision"], st["pending"]["id"]), ("pending", 1, "pt_01"))
        self.assertEqual(st["diff"]["added"][0]["op"], "pause_insert")
        self.assertIn("휴지", st["diff"]["added"][0]["label"])
        self.assertEqual([p["revision"] for p in st["rollback_points"]], [0])
        self.assertFalse(st["undo"]["available"])
        self.assertTrue(st["can_ab"])
        if demo_review.find_ffmpeg():
            v = st["video"]
            self.assertTrue(v["exists"] and v["url"].startswith(f"/jobs/{self.job}/review/video?which=latest"))
            self.assertEqual((v["revision"], v["stale"], v["before"]["revision"]), (1, False, 0))
            r = self.c.get(v["url"])
            self.assertEqual((r.status_code, r.headers["content-type"]), (200, "video/mp4"))
            self.assertGreater(len(r.content), 1000)
            self.assertEqual(self.c.get(v["before"]["url"]).status_code, 200)
            part = self.c.get(v["url"], headers={"Range": "bytes=0-99"})
            self.assertIn(part.status_code, (200, 206))
            if part.status_code == 206:
                self.assertEqual(len(part.content), 100)

    def test_stale_when_timeline_moved_past_preview(self):
        if not demo_review.find_ffmpeg():
            self.skipTest("FFmpeg 없음")
        self.reject_pending()  # r1 → r0, 영상은 r1 기준
        v = self.req("get", self.u())["video"]
        self.assertEqual((v["revision"], v["stale"]), (1, True))

    def test_video_route_confined(self):
        for bad in ("../../index", "x", ""):
            self.assertEqual(self.c.get(self.u("/video") + f"?which={bad}").status_code, 422)
        self.assertEqual(self.c.get(f"/jobs/{self.job}/review?variant=../../x").status_code, 422)
        self.assertEqual(self.c.get(f"/jobs/{self.job}/review/video?variant=a/b").status_code, 422)
        self.assertEqual(self.c.get(self.u("/video", "nope")).status_code, 404)  # 없는 변주: 타임라인 없음이 아니라 영상 없음
        self.assertEqual(self.c.get("/jobs/nope-2030-01-01/review").status_code, 404)

    def test_no_render_yet(self):
        for f in (self.index.parent / self.job).rglob("*.mp4"):
            f.unlink()
        v = self.req("get", self.u())["video"]
        self.assertFalse(v["exists"])
        self.assertEqual(self.c.get(self.u("/video")).status_code, 404)


class TestApproveRevoke(Base):
    def test_approve_pending_patch_then_revoke_restores_exact(self):
        before = copy.deepcopy(self.tl())
        out = self.req("post", self.u("/approve"))
        self.assertEqual((out["action"], out["patch_id"], out["offer_ab"]), ("patch", "pt_01", True))
        self.assertEqual(self.tl()["patches"][0]["status"], "승인")
        self.assertTrue(out["state"]["undo"]["available"])
        self.assertEqual(self.last("timeline", action="approved")["patch_id"], "pt_01")
        rv = self.req("post", self.u("/revoke"))
        self.assertEqual(rv["action"], "patch")
        self.assertEqual(self.tl(), before)  # 한 글자도 다르지 않게(패치 '대기', decided_at 없음)
        self.assertEqual(rv["state"]["phase"], "pending")
        self.assertFalse(rv["state"]["undo"]["available"])
        self.req("post", self.u("/revoke"), 409)
        self.assertEqual(self.last("timeline", action="revoked")["undone"], "patch")

    def test_final_approve_then_revoke_restores_prior_approval_fields(self):
        self.req("post", self.u("/approve"))  # 패치 승인
        first = copy.deepcopy(self.tl())
        self.assertNotIn("approved_revision", first)
        out = self.req("post", self.u("/approve"))
        self.assertEqual((out["action"], out["state"]["phase"]), ("final", "approved"))
        approved = copy.deepcopy(self.tl())
        self.assertEqual(approved["approved_revision"], 1)
        self.req("post", self.u("/approve"))  # 같은 판 재승인: 그대로, Revoke 기록 안 늘림
        self.assertEqual(self.tl(), approved)
        self.req("post", self.u("/revoke"))
        self.assertEqual(self.tl(), first)  # approved_revision·approved_at 없던 상태로
        self.req("post", self.u("/revoke"))  # 그 앞의 패치 승인도 차례로
        self.assertEqual(self.tl()["patches"][0]["status"], "대기")
        self.req("post", self.u("/revoke"), 409)

    def test_revoke_restores_older_approval_not_just_removes(self):
        """이미 최종 승인(r1)이 있는 상태에서 새 패치 승인 → 최종 승인(r2) → Revoke → approved_revision 1·원래 시각."""
        self.req("post", self.u("/approve"))
        self.req("post", self.u("/approve"))
        old = copy.deepcopy(self.tl())
        self.propose()
        self.req("post", self.u("/approve"))
        self.req("post", self.u("/approve"))
        self.assertEqual(self.tl()["approved_revision"], 2)
        self.req("post", self.u("/revoke"))
        self.req("post", self.u("/revoke"))
        cur = self.tl()
        self.assertEqual((cur["approved_revision"], cur["approved_at"]), (old["approved_revision"], old["approved_at"]))
        self.assertEqual(cur["patches"][1]["status"], "대기")

    def test_revoke_refused_after_other_decision(self):
        self.req("post", self.u("/approve"))
        self.propose()  # 승인 뒤 새 패치 → 옛 승인 취소는 불가(상태가 갈라짐)
        st = self.req("get", self.u())
        self.assertFalse(st["undo"]["available"])
        self.req("post", self.u("/revoke"), 409)
        self.assertEqual(self.tl()["patches"][0]["status"], "승인")

    def test_restore_exact_checks_current(self):
        before = copy.deepcopy(self.tl())
        self.req("post", self.u("/approve"))
        after = copy.deepcopy(self.tl())
        with self.assertRaises(Exception):
            T.restore_exact(self.job, before, before, self.index)  # 현재가 expected_now와 다르면 거부
        self.assertEqual(self.tl(), after)
        self.assertEqual(T.restore_exact(self.job, before, after, self.index), before)


class TestRevise(Base):
    def test_clarification_round_trip_writes_nothing_until_answered(self):
        before = copy.deepcopy(self.tl())
        n_fb = len(FB.load_items(self.job, self.index))
        r = self.req("post", self.u("/revise"), json={"instruction": "펀치인 걸어줘"})  # 몇 초부터? → 되묻기
        self.assertEqual(r["status"], "needs_clarification")
        self.assertTrue(any("start" in q or "몇 초" in q for q in r["questions"]), r)
        self.assertEqual(self.tl(), before)  # 아무것도 안 씀
        self.assertEqual(len(FB.load_items(self.job, self.index)), n_fb)
        again = self.req("post", self.u("/revise"), json={"instruction": "펀치인 걸어줘\n[되묻기 답] 몇 초부터 → 3초"})
        self.assertEqual(again["status"], "proposed")
        self.assertEqual(again["revised_patch_id"], "pt_01")  # 대기 패치를 '수정'으로 닫고 새 패치
        t = self.tl()
        self.assertEqual([p["status"] for p in t["patches"]], ["수정", "대기"])
        new_edit = [e for e in t["edits"] if e.get("patch") == "pt_02"]
        self.assertEqual((new_edit[0]["op"], new_edit[0]["start"]), ("punch_in", 3.0))
        self.assertEqual(self.last("timeline", action="revised")["patch_id"], "pt_02")

    def test_fake_patcher_clarification_then_proposal(self):
        calls = []

        def patcher(job_id, instruction, ops, index, variant, revise_patch_id):
            calls.append((instruction, revise_patch_id))
            if len(calls) == 1:
                return {"status": "needs_clarification", "questions": ["어느 장면인가요?"]}
            tl = T.get_timeline(job_id, index, variant)
            new = copy.deepcopy(T.content(tl))
            new["edits"].append({"id": "ed_90", "op": "caption_invert", "start": 4.0})
            if revise_patch_id:
                T.revise(job_id, revise_patch_id, instruction, index, variant)
            return T.propose_patch(job_id, instruction, new, ["caption_invert"], index, variant)

        self.app.state.review_hooks["patcher"] = patcher
        r = self.req("post", self.u("/revise"), json={"instruction": "자막 반전 넣어줘"})
        self.assertEqual((r["status"], r["questions"]), ("needs_clarification", ["어느 장면인가요?"]))
        self.assertEqual(self.tl()["patches"][0]["status"], "대기")
        r = self.req("post", self.u("/revise"), json={"instruction": "자막 반전 4초 장면"})
        self.assertEqual((r["status"], r["patch"]["id"]), ("proposed", "pt_02"))
        self.assertEqual([c[1] for c in calls], ["pt_01", "pt_01"])

    def test_claude_failure_is_502_and_writes_nothing(self):
        def boom(instruction, tl):
            raise RuntimeError("API 키 없음")
        self.app.state.review_hooks["instruct"] = boom
        before = copy.deepcopy(self.tl())
        r = self.c.post(self.u("/revise"), json={"instruction": "펀치인 3초"})
        self.assertEqual(r.status_code, 502)
        self.assertEqual(self.tl(), before)
        self.req("post", self.u("/revise"), 422, json={"instruction": "   "})

    def test_unknown_term_asks_and_given_ops_skip_interpreter(self):
        r = self.req("post", self.u("/revise"), json={"instruction": "더 멋지게 해줘"})
        self.assertEqual(r["status"], "needs_clarification")
        self.app.state.review_hooks["instruct"] = lambda *a: self.fail("ops가 있으면 해석기를 부르지 않음")
        r = self.req("post", self.u("/revise"), json={"instruction": "휴지 0.4초", "ops": [
            {"term": "휴지 삽입", "start": 5.0, "params": {"duration_sec": 0.4}}]})
        self.assertEqual(r["status"], "proposed")

    def test_instruction_creates_linked_feedback_and_event(self):
        r = self.propose("2초 지점에 0.5초 휴지 삽입")
        fb = FB.get_feedback(self.job, r["feedback_id"], self.index)
        self.assertEqual((fb["source"], fb["stage"], fb["text"]), ("timeline", "approval", "2초 지점에 0.5초 휴지 삽입"))
        self.assertEqual((fb["link"]["kind"], fb["link"]["patch_id"], fb["link"]["variant"]), ("timeline", "pt_01", None))
        self.assertEqual(self.last("feedback", action="linked")["ids"], [r["feedback_id"]])
        self.propose("2초 지점에 0.5초 휴지 삽입")  # 같은 요청 반복도 멱등(새 패치 규칙은 별개)

    def test_revise_without_pending_proposes_new_patch(self):
        self.reject_pending()
        r = self.propose("2초 지점에 0.5초 휴지 삽입")
        self.assertEqual((r["revised_patch_id"], r["patch"]["id"]), (None, "pt_02"))
        self.assertEqual(self.last("timeline", action="proposed")["patch_id"], "pt_02")

    def test_revise_starts_preview_render_with_before_after(self):
        r = self.propose()
        self.assertTrue(r["render"]["started"], r["render"])
        self.wait_render()
        ev = [e for e in self.events if e["type"] == "wizard" and e.get("phase")]
        self.assertEqual([e["phase"] for e in ev if e["phase"] != "progress"], ["start", "done"])
        v = self.req("get", self.u())["video"]
        t = self.tl()
        self.assertEqual((v["revision"], v["stale"]), (t["revision"], False))
        self.assertEqual(v["before"]["revision"], 1 if demo_review.find_ffmpeg() else None)
        self.assertTrue(R.before_path(self.job, self.index, None).is_file())

    def test_render_busy_409_and_explicit_render(self):
        gen = self.app.state.wizard_gen
        gen.busy[self.job] = "렌더"
        self.req("post", self.u("/render"), 409)
        gen.busy.clear()
        self.req("post", self.u("/render"), 202)
        self.wait_render()
        self.assertEqual(self.req("get", self.u())["video"]["revision"], 1)


class TestReject(Base):
    def test_reject_pending_with_reason_links_feedback(self):
        r = self.req("post", self.u("/reject"), json={"reason": "쉼이 너무 길어요"})
        self.assertEqual((r["action"], r["patch_id"]), ("revoke", "pt_01"))
        self.assertEqual((self.tl()["revision"], self.tl()["patches"][0]["status"]), (0, "거부"))
        fb = FB.get_feedback(self.job, r["feedback_id"], self.index)
        self.assertEqual((fb["source"], fb["link"]["action"], fb["link"]["patch_id"]), ("timeline", "reject", "pt_01"))
        self.assertEqual(self.last("timeline", action="rejected")["patch_id"], "pt_01")

    def test_reject_without_reason_makes_no_feedback(self):
        r = self.req("post", self.u("/reject"), json={})
        self.assertIsNone(r["feedback_id"])

    def test_rollback_picker_to_earlier_point(self):
        self.req("post", self.u("/approve"))
        self.propose()
        self.req("post", self.u("/approve"))
        self.assertEqual(self.tl()["revision"], 2)
        pts = self.req("get", self.u())["rollback_points"]
        self.assertEqual([p["revision"] for p in pts], [1, 0])
        self.req("post", self.u("/reject"), 422, json={})  # 대기 패치가 없으면 지점을 골라야
        r = self.req("post", self.u("/reject"), json={"to_revision": 0, "reason": "처음부터 다시"})
        self.assertEqual((r["action"], self.tl()["revision"]), ("rollback", 0))
        self.assertEqual(self.tl()["rollbacks"][0]["to_revision"], 0)
        self.assertEqual(self.last("timeline", action="rolled_back")["revision"], 0)
        self.req("post", self.u("/reject"), 422, json={"to_revision": 7})

    def test_pending_with_rollback_to_earlier(self):
        self.req("post", self.u("/approve"))
        self.propose()
        r = self.req("post", self.u("/reject"), json={"to_revision": 0})
        self.assertEqual((r["action"], self.tl()["revision"]), ("rollback", 0))
        self.assertEqual(self.tl()["patches"][1]["status"], "거부")


class TestAb(Base):
    def approve_all(self):
        self.req("post", self.u("/approve"))
        return self.req("post", self.u("/approve"))

    def test_banner_options_then_create_then_variant_review(self):
        out = self.approve_all()
        self.assertTrue(out["offer_ab"])
        opts = self.req("get", self.u("/ab"))
        self.assertEqual([v["type"] for v in opts["variants"]], ["ranking_order", "narrative_structure", "hook_swap"])
        self.assertTrue(all(v["label"] and v["help"] and not v["exists"] for v in opts["variants"]))
        r = self.req("post", self.u("/ab"), 202, json={"kind": "ranking_order"})
        self.assertEqual((r["status"], r["key"]), ("started", "ab:ranking_order"))
        self.wait_task("ab:ranking_order")
        self.assertEqual(self.last("timeline", action="ab_created")["variant"], "ranking_order")
        phases = [e["phase"] for e in self.events if e["type"] == "review"]
        self.assertEqual([p for p in phases if p != "progress"], ["start", "done"])
        opts = self.req("get", self.u("/ab"))
        done = next(v for v in opts["variants"] if v["type"] == "ranking_order")
        self.assertTrue(done["exists"])
        self.assertEqual(done["review_url"], f"/studio/{self.job}/review?variant=ranking_order")
        self.assertEqual(self.c.get(done["review_url"]).status_code, 200)
        # B 검토: 같은 3지선다(승인·수정·Revoke)가 변주 타임라인에서 동작
        st = self.req("get", self.u("", "ranking_order"))
        self.assertEqual((st["variant"], st["revision"], st["phase"], st["can_ab"]), ("ranking_order", 0, "reviewing", False))
        self.assertEqual(self.tl("ranking_order")["variant"], "B")
        r = self.req("post", self.u("/revise", "ranking_order"), json={"instruction": "3초에 0.4초 휴지 삽입"})
        self.assertEqual((r["status"], r["patch"]["id"]), ("proposed", "pt_01"))
        self.assertTrue(r["render"]["started"])  # 데모 가짜 B 렌더(Tasks)
        self.wait_task("render:ranking_order")
        self.assertEqual(self.tl()["revision"], 1)  # A는 그대로
        fb = FB.get_feedback(self.job, r["feedback_id"], self.index)
        self.assertEqual(fb["link"]["variant"], "ranking_order")
        out = self.req("post", self.u("/approve", "ranking_order"))
        self.assertFalse(out["offer_ab"])
        self.req("post", self.u("/revoke", "ranking_order"))
        self.assertEqual(self.tl("ranking_order")["patches"][0]["status"], "대기")
        self.assertEqual(self.tl()["patches"][0]["status"], "승인")  # A 기록은 따로
        self.req("post", self.u("/approve", "ranking_order"))
        self.req("post", self.u("/approve", "ranking_order"))
        self.assertEqual(self.tl("ranking_order")["approved_revision"], 1)
        v = self.req("get", self.u("", "ranking_order"))["video"]
        self.assertTrue(v["exists"] is True or not demo_review.find_ffmpeg())

    def test_create_rules(self):
        self.req("post", self.u("/ab"), 409, json={"kind": "hook_swap"})  # 대기 패치 pt_01이 남아 있음
        self.approve_all()
        self.req("post", self.u("/ab"), 422, json={"kind": "bogus"})
        self.req("post", self.u("/ab"), 202, json={"kind": "hook_swap"})
        self.wait_task("ab:hook_swap")
        self.req("post", self.u("/ab"), 409, json={"kind": "hook_swap"})  # 종류마다 1개
        self.req("post", self.u("/ab"), 202, json={"kind": "narrative_structure"})
        self.wait_task("ab:narrative_structure")
        self.assertEqual(sorted(v["variant"] for v in self.req("get", self.u())["ab"]), ["hook_swap", "narrative_structure"])

    def test_runner_failure_is_reported_not_raised(self):
        def boom(job_id, kind, index, progress):
            raise RuntimeError("대본 생성 실패")
        self.app.state.review_hooks["ab_create"] = boom
        self.approve_all()
        self.req("post", self.u("/ab"), 202, json={"kind": "hook_swap"})
        self.wait_task("ab:hook_swap")
        err = [e for e in self.events if e["type"] == "review" and e["phase"] == "error"]
        self.assertIn("대본 생성 실패", err[0]["message"])
        last = self.req("get", self.u("/ab"))["tasks"]["last"]["ab:hook_swap"]
        self.assertEqual(last["status"], "error")
        self.assertEqual(self.req("get", self.u())["ab"], [])

    def test_variant_review_without_render_hook_says_not_supported(self):
        self.approve_all()
        self.req("post", self.u("/ab"), 202, json={"kind": "hook_swap"})
        self.wait_task("ab:hook_swap")
        del self.app.state.review_hooks["render_variant"]
        self.req("post", self.u("/render", "hook_swap"), 501)
        r = self.req("post", self.u("/revise", "hook_swap"), json={"instruction": "3초에 0.4초 휴지 삽입"})
        self.assertFalse(r["render"]["started"])
        self.assertIn("B버전", r["render"]["reason"])


class TestMisc(unittest.TestCase):
    def test_chips_are_standard_terms(self):
        sys.path.insert(0, str(ROOT))
        from render.patch_ops import TERMS, resolve_term
        js = (STUDIO / "static" / "review" / "review.js").read_text(encoding="utf-8")
        chips = re.findall(r'\["([^"]+)", "[^"]+", "[^"]+"\]', js.split("const CHIPS")[1].split("const PHASE")[0])
        self.assertGreaterEqual(len(chips), 12)
        for term in chips:
            self.assertIn(resolve_term(term), set(TERMS.values()), term)

    def test_entry_links_exist(self):
        self.assertIn("/review", (STUDIO / "static" / "wizard" / "wizard.js").read_text(encoding="utf-8"))
        self.assertIn("/review", (STUDIO / "static" / "dashboard" / "panel.js").read_text(encoding="utf-8"))
        self.assertIn("/review", (STUDIO / "static" / "feedback" / "thread.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
