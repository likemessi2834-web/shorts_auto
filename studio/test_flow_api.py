"""흐름 대시보드 검사 (#126): 노드 상태 계산, 전체 보기, 읽기 전용, 404, /dashboard 정적 화면.

실행: 저장소 루트에서 `python -m unittest studio/test_flow_api.py`
예시 데이터는 demo.seed로 임시 폴더에만 만든다(실제 media/는 쓰지 않는다).
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo  # noqa: E402
import flow  # noqa: E402
import server  # noqa: E402
from job_store import DEFAULT_INDEX  # noqa: E402

TODAY = date(2026, 12, 16)
J1, J2, J3 = "pro-secret-item-2026-12-14", "discovery-shop-2026-12-15", "soldout-item-2026-12-16"
ORDER = [n for n, _ in flow.NODES]


def statuses(*s):
    return dict(zip(ORDER, s))


EXPECTED = {
    J1: statuses("완료", "완료", "완료", "완료", "완료", "완료", "완료", "완료", "완료", "완료", "준비 중"),
    J2: statuses("완료", "완료", "완료", "완료", "완료", "완료", "완료", "대기", "준비 중", "대기", "준비 중"),
    J3: statuses("완료", "완료", "완료", "완료", "진행", "대기", "대기", "대기", "준비 중", "대기", "준비 중"),
}


def tree(root: Path):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


class FlowBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_index_existed = DEFAULT_INDEX.exists()
        cls.tmp = Path(tempfile.mkdtemp())
        cls.index = demo.seed(cls.tmp / "media", TODAY)
        cls.c = TestClient(server.create_app(index=cls.index), base_url="http://127.0.0.1")

    @classmethod
    def tearDownClass(cls):
        cls.c.close()
        shutil.rmtree(cls.tmp)

    def get(self, url, status=200):
        r = self.c.get(url)
        self.assertEqual(r.status_code, status, r.text)
        return r.json() if "json" in r.headers.get("content-type", "") else r.text

    def flow(self, job_id):
        return self.get(f"/flow/jobs/{job_id}")

    def node(self, job_id, nid):
        return next(n for n in self.flow(job_id)["nodes"] if n["id"] == nid)


class TestJobFlow(FlowBase):
    def test_status_per_node(self):
        for job_id, want in EXPECTED.items():
            with self.subTest(job=job_id):
                f = self.flow(job_id)
                self.assertEqual([n["id"] for n in f["nodes"]], ORDER)
                self.assertEqual({n["id"]: n["status"] for n in f["nodes"]}, want)
                self.assertTrue(all(n["status"] in flow.STATUSES for n in f["nodes"]))
        self.assertEqual(self.flow(J1)["current"], "capture")
        self.assertEqual(self.flow(J2)["current"], "ab")
        self.assertEqual(self.flow(J3)["current"], "direction")

    def test_edges_include_loop(self):
        edges = self.flow(J1)["edges"]
        self.assertEqual(len([e for e in edges if not e.get("loop")]), len(ORDER) - 1)
        self.assertIn({"from": "rsi", "to": "direction", "loop": True, "label": "다음 영상 연출 제안"}, edges)

    def test_approval_history(self):
        n = self.node(J2, "approval")
        t = n["detail"]["timeline"]
        self.assertEqual(t["counts"], {"대기": 0, "승인": 3, "수정": 1, "거부": 1})
        self.assertEqual((t["revision"], t["approved_revision"]), (5, 5))
        self.assertEqual([(r["from_revision"], r["to_revision"]) for r in t["rollbacks"]], [(4, 1)])
        revised = next(p for p in t["patches"] if p["status"] == "수정")
        self.assertEqual(revised["revise_instruction"], "쉼을 0.5초로 줄여서")
        self.assertIsNotNone(n["duration_sec"])
        self.assertTrue(any(f["path"] == f"{J2}/timeline/timeline.json" for f in n["detail"]["files"]))

    def test_direction_chips_and_rejections(self):
        n = self.node(J3, "direction")
        chips = {c["label"]: c["status"] for c in n["detail"]["chips"]}
        self.assertEqual(chips, {"자막": "완료", "SFX": "진행", "BGM": "진행", "배경": "대기", "화면효과": "대기"})
        self.assertEqual(n["detail"]["wizard"]["current"], "효과음")
        bgm = next(e for e in n["detail"]["elements"] if e["name"] == "BGM")
        self.assertEqual((bgm["state"], bgm["rejections"]), ("재생성", ["너무 잔잔함, 더 경쾌하게"]))
        sub = next(e for e in n["detail"]["elements"] if e["name"] == "자막 스타일")
        self.assertEqual(sub["selected"]["id"], "c2")
        self.assertEqual(sub["history"][-1]["action"], "교체")
        self.assertIn(f"{J3}/자막 스타일/selected.json", [f["path"] for f in sub["files"]])

    def test_script_tts_render_files(self):
        script = self.node(J2, "script")["detail"]["elements"]
        hook = next(e for e in script if e["name"] == "훅")
        self.assertEqual(hook["rejections"], ["첫 문장이 너무 길다"])
        tts = self.node(J2, "tts")["detail"]
        self.assertEqual([f["path"] for f in tts["tts_input"]], [f"{J2}/대본/selected.tts.json"])
        self.assertEqual([f["path"] for f in tts["alignment"]], [f"{J2}/음성/alignment.json"])
        paths = [f["path"] for f in self.node(J2, "render")["detail"]["files"]]
        self.assertIn(f"{J2}/렌더/preset-1.mp4", paths)
        self.assertIn(f"{J2}/믹스/mix.wav", paths)

    def test_ab_upload_capture_rsi(self):
        ab = self.node(J1, "ab")["detail"]["variants"]
        self.assertEqual([(v["variant"], v["status"]) for v in ab], [("ranking_order", "완료")])
        self.assertEqual(ab[0]["record"]["status"], "진행")
        self.assertEqual(len(self.node(J1, "capture")["detail"]["files"]), 2)
        rsi = self.node(J2, "rsi")["detail"]
        self.assertEqual(rsi["preselection_actions"].get("반려"), 1)
        self.assertEqual(rsi["style_preferences"]["path"], "prompts/knowledge/style_preferences.json")

    def test_inbox_and_topic(self):
        inbox = self.node(J1, "inbox")["detail"]
        self.assertEqual((inbox["material"]["id"], inbox["card"]["source"]), ("adv-002", "creator_advisor"))
        self.assertEqual(self.node(J3, "inbox")["summary"], "직접 입력: 품절템 재입고 알림 꿀팁")
        self.assertEqual(self.node(J2, "topic")["detail"]["format"], "story")

    def test_unknown_job_404(self):
        self.get("/flow/jobs/discovery-shop-2030-01-01", 404)
        self.get("/flow/jobs/nope", 404)


class TestOverviewAndPages(FlowBase):
    def test_overview_counts(self):
        o = self.get("/flow/overview")
        self.assertEqual((o["total"], [j["id"] for j in o["jobs"]]), (3, [J3, J2, J1]))
        nodes = {n["id"]: n for n in o["nodes"]}
        self.assertEqual(nodes["direction"]["counts"]["완료"], 2)
        self.assertEqual(nodes["direction"]["counts"]["진행"], 1)
        self.assertEqual(nodes["upload"]["counts"]["준비 중"], 2)
        self.assertEqual({k: n["here"] for k, n in nodes.items() if n["here"]},
                         {"direction": [J3], "ab": [J2], "capture": [J1]})
        for n in o["nodes"]:
            self.assertEqual(sum(n["counts"].values()), 3)
        self.assertEqual(self.get("/flow/overview?limit=1")["total"], 1)

    def test_read_only(self):
        before = tree(self.tmp)
        for j in EXPECTED:
            self.flow(j)
        self.get("/flow/overview")
        self.get("/dashboard")
        self.assertEqual(tree(self.tmp), before)
        self.assertEqual(DEFAULT_INDEX.exists(), self.real_index_existed)

    def test_dashboard_static(self):
        r = self.c.get("/dashboard")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        self.assertIn("제작 흐름", r.text)
        for asset in ("dashboard.css", "graph.js", "panel.js", "dashboard.js"):
            with self.subTest(asset=asset):
                self.assertIn(f"/dashboard/assets/{asset}", r.text)
                a = self.c.get(f"/dashboard/assets/{asset}")
                self.assertEqual(a.status_code, 200)
                self.assertNotIn("http://", a.text.replace("http://www.w3.org", ""))  # CDN 없음
        self.assertEqual(self.c.get("/dashboard/assets/../server.py").status_code, 404)


class TestDerivationEdges(unittest.TestCase):
    """복사본에서 기록을 바꿔 RSI 완료·깨진 파일 오류를 확인한다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.index = demo.seed(cls.tmp / "media", TODAY)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_rsi_done_with_ab_results(self):
        rec = self.tmp / "media" / J1 / "ab" / "ranking_order" / "ab_test.json"
        data = json.loads(rec.read_text(encoding="utf-8"))
        data["results"] = {"a": {"retention_pct": 70, "captured_at": "2026-12-16T10:00:00+09:00"},
                           "b": {"retention_pct": 80}, "winner": "B"}
        rec.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        rsi = next(n for n in flow.job_flow(J1, self.index)["nodes"] if n["id"] == "rsi")
        self.assertEqual(rsi["status"], "완료")
        self.assertEqual(rsi["detail"]["ab_results"][0]["winner"], "B")

    def test_broken_file_marks_only_that_node(self):
        (self.tmp / "media" / J3 / "plan.json").write_text("{깨짐", encoding="utf-8")
        f = flow.job_flow(J3, self.index)
        st = {n["id"]: n["status"] for n in f["nodes"]}
        self.assertEqual((st["inbox"], st["topic"], st["script"]), ("오류", "오류", "완료"))

    def test_seed_refuses_real_media(self):
        with self.assertRaises(ValueError):
            demo.seed(DEFAULT_INDEX.parent, TODAY)


if __name__ == "__main__":
    unittest.main()
