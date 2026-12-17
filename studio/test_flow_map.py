"""전 과정 지도 검사 (#143): 정의 무결성, job 지도 상태, 전체 보기 개수, 예전 API 호환, 화면 파일.

실행: 저장소 루트에서 `python -m unittest studio/test_flow_map.py`
예시 데이터는 demo.seed로 임시 폴더에만 만든다(실제 media/는 쓰지 않는다).
"""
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
import flow_map as M  # noqa: E402
import server  # noqa: E402

TODAY = date(2026, 12, 16)
J1, J2, J3 = "pro-secret-item-2026-12-14", "discovery-shop-2026-12-15", "soldout-item-2026-12-16"


class TestDefinition(unittest.TestCase):
    def test_ids_unique_and_edges_valid(self):
        ids = [n["id"] for n in M.all_nodes()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 26)
        for e in M.edges():
            with self.subTest(edge=e):
                self.assertIn(e["from"], ids)
                self.assertIn(e["to"], ids)
                self.assertIn(e["kind"], ("flow", "learn"))
        self.assertEqual(len([e for e in M.edges() if e["kind"] == "flow"]), len(M.FLOW))
        self.assertIn({"from": "theory", "to": "vault", "kind": "learn", "label": "이론 저장"}, M.edges())

    def test_zones_match_draft(self):
        zs = M.zones_outline()
        self.assertEqual([z["id"] for z in zs], ["A", "B", "C", "D", "E", "F", "Z"])
        b = next(z for z in zs if z["id"] == "B")
        self.assertEqual([s["title"] for s in b["subs"]], ["B1 수집", "B2 기획", "B3 렌더"])
        placed = [i for z in zs for i in z["nodes"] + [x for s in z["subs"] for x in s["nodes"]]]
        self.assertEqual(sorted(placed), sorted(n["id"] for n in M.all_nodes()))

    def test_every_legacy_node_mapped(self):
        legacy = {nid for nid, _ in flow.NODES}
        used = {x for n in M.all_nodes() for x in n["legacy"]}
        self.assertEqual(used, legacy)
        for n in M.all_nodes():
            with self.subTest(node=n["id"]):
                self.assertIn(n["avail"], M.AVAIL)
                self.assertTrue(set(t["kind"] for t in n["tags"]) <= set(M.TAG_KINDS))
                self.assertEqual(n["stage"], n["legacy"][0] if n["legacy"] else None)

    def test_gate_and_score_rule(self):
        by = {n["id"]: n for n in M.all_nodes()}
        self.assertTrue(by["upchk"]["gate"])
        self.assertEqual([n["id"] for n in M.all_nodes() if n["gate"]], ["upchk"])
        for nid in ("goal", "score"):
            self.assertIn("쇼핑 스티커 있음 → 조회수×클릭률", by[nid]["rule"])
            self.assertIn("없음 → 조회수", by[nid]["rule"])
        self.assertEqual(by["tpool"]["pool"][-1], "+ 발견되면 추가")


class MapBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.index = demo.seed(cls.tmp / "media", TODAY)
        cls.c = TestClient(server.create_app(index=cls.index), base_url="http://127.0.0.1")

    @classmethod
    def tearDownClass(cls):
        cls.c.close()
        shutil.rmtree(cls.tmp)

    def get(self, url):
        r = self.c.get(url)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def mapped(self, job_id):
        f = self.get(f"/flow/jobs/{job_id}")
        return f, {n["id"]: n for n in f["map"]["nodes"]}


class TestJobMap(MapBase):
    def test_backward_compatible_keys(self):
        f, _ = self.mapped(J2)
        self.assertEqual([n["id"] for n in f["nodes"]], [nid for nid, _ in flow.NODES])
        self.assertEqual(f["edges"], flow.EDGES)
        self.assertEqual(set(f["map"]), {"zones", "nodes", "edges", "current"})
        o = self.get("/flow/overview")
        self.assertEqual([n["id"] for n in o["nodes"]], [nid for nid, _ in flow.NODES])
        self.assertIn("map", o)

    def test_statuses(self):
        f, by = self.mapped(J3)
        for n in by.values():
            self.assertIn(n["status"], flow.STATUSES)
        legacy = {n["id"]: n["status"] for n in f["nodes"]}
        for mid, lid in (("plan", "topic"), ("script", "script"), ("tts", "tts"), ("dir", "direction"),
                         ("render", "render"), ("review", "approval"), ("ab", "ab"), ("metric", "capture")):
            self.assertEqual(by[mid]["status"], legacy[lid], mid)
        for mid in ("nopool", "mpool", "type", "pkg", "upchk", "score", "cmt", "effect", "c_cost", "vault", "goal"):
            self.assertEqual(by[mid]["status"], "준비 중", mid)
        self.assertEqual(f["map"]["current"], "dir")
        self.assertEqual(by["sup"]["status"], "오류")  # 반려 판정이 있다
        self.assertIn("반려 1", by["sup"]["summary"])
        self.assertEqual(by["cut"]["status"], "대기")
        self.assertEqual(by["c_fb"]["status"], "진행")
        self.assertTrue(by["tpool"]["summary"].startswith("인박스 카드"))

    def test_done_job(self):
        _, by = self.mapped(J1)
        for mid in ("pick", "plan", "cut", "render", "review", "ab", "up", "metric", "voice", "sup"):
            self.assertEqual(by[mid]["status"], "완료", mid)

    def test_autoclip_marks_cut(self):
        clip = self.tmp / "media" / J3 / "영상 소스" / "autoclip.json"
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_text("{}", encoding="utf-8")
        try:
            _, by = self.mapped(J3)
            self.assertIn("autoclip", by["cut"]["summary"])
        finally:
            clip.unlink()

    def test_static_map(self):
        m = self.get("/flow/map")
        self.assertEqual(len(m["nodes"]), len(M.all_nodes()))
        self.assertNotIn("status", m["nodes"][0])


class TestOverviewMap(MapBase):
    def test_counts(self):
        o = self.get("/flow/overview")["map"]
        self.assertEqual(o["total"], 3)
        by = {n["id"]: n for n in o["nodes"]}
        for n in o["nodes"]:
            self.assertEqual(sum(n["counts"].values()), 3, n["id"])
        self.assertEqual(by["pkg"]["counts"]["준비 중"], 3)
        self.assertEqual(by["dir"]["counts"]["완료"], 2)
        self.assertEqual({k: n["here"] for k, n in by.items() if n["here"]}, {"dir": [J3], "ab": [J2], "metric": [J1]})
        self.assertEqual(set(o["statuses"]), {J1, J2, J3})
        self.assertEqual(o["statuses"][J3]["dir"], "진행")
        self.assertEqual(o["current"], {J1: "metric", J2: "ab", J3: "dir"})


class TestPage(MapBase):
    def test_assets(self):
        html = self.c.get("/dashboard").text
        for asset in ("map.js", "map.css", "dashboard.js", "panel.js"):
            with self.subTest(asset=asset):
                self.assertIn(f"/dashboard/assets/{asset}", html)
                a = self.c.get(f"/dashboard/assets/{asset}")
                self.assertEqual(a.status_code, 200)
                self.assertNotIn("http://", a.text.replace("http://www.w3.org", ""))
        self.assertIn('id="mapRows"', html)
        self.assertIn('id="wires"', html)


if __name__ == "__main__":
    unittest.main()
