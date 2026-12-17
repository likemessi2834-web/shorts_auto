"""studio FastAPI 서버 검사 (T-18, #93): 전 엔드포인트, B버전, 오류 코드, 업로드 제한, SSE, OpenAPI.

실행: 저장소 루트에서 `python -m unittest studio/test_server.py`
media는 임시 폴더(create_app(index=...))만 쓴다.
"""
import asyncio
import copy
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
import uvicorn
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api_channels  # noqa: E402
import api_feedback  # noqa: E402
import api_flow  # noqa: E402
import api_inbox  # noqa: E402
import api_notes  # noqa: E402
import api_review  # noqa: E402
import api_supervisor  # noqa: E402
import api_timeline  # noqa: E402
import api_voices  # noqa: E402
import api_wizard  # noqa: E402
import captures  # noqa: E402
import events  # noqa: E402
import server  # noqa: E402
import test_jobs as TJ  # noqa: E402
from job_store import JobError  # noqa: E402

JOB, DAY = TJ.JOB, TJ.DAY
V = "ranking_order"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 16


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"
        self.app = server.create_app(index=self.index)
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

    def last(self, type_):
        return [e for e in self.events if e["type"] == type_][-1]


class TestJobsApi(Base):
    def test_create_get_list_complete(self):
        job = self.ok("get", f"/jobs/{JOB}")
        self.assertEqual((job["id"], job["channel"], job["status"]), (JOB, "discovery-shop", "진행"))
        self.assertEqual(self.ok("post", "/jobs", json={"channel": "discovery-shop", "date": DAY})["id"], JOB)
        self.ok("post", "/jobs", json={"channel": "discovery-shop", "date": "2026-12-09", "elements": ["훅", "BGM"]})
        self.assertEqual([j["id"] for j in self.ok("get", "/jobs")], [JOB, "discovery-shop-2026-12-09"])
        self.assertEqual(self.ok("get", "/jobs/unfinished", params={"today": "2026-12-09"}), [JOB])
        self.assertEqual(self.ok("post", f"/jobs/{JOB}/complete")["status"], "완료")
        self.assertEqual([j["id"] for j in self.ok("get", "/jobs", params={"status": "완료"})], [JOB])
        self.assertEqual(self.last("job")["action"], "completed")

    def test_element_transitions_and_restyle_queue(self):
        base = f"/jobs/{JOB}/elements"
        el = self.ok("post", f"{base}/BGM/ready", json={"agent_pick": {"id": "c1", "label": "잔잔"}, "reason": "레퍼런스"})
        self.assertEqual(el["state"], "후보 준비")
        el = self.ok("post", f"{base}/BGM/select", json={"id": "c2", "label": "빠름"})
        self.assertEqual((el["state"], el["preselection"]["history"][0]["action"]), ("선택 완료", "교체"))
        self.assertEqual(self.last("element"), {**self.last("element"), "element": "BGM", "action": "selected"})
        for i in range(3):
            self.ok("post", f"{base}/훅/ready", json={})
            self.ok("post", f"{base}/훅/reject", json={"reason": f"별로 {i}"})
        self.assertEqual(self.ok("get", "/restyle-queue")[0]["element"], "훅")
        self.assertEqual(self.ok("post", f"{base}/훅/new-brief")["state"], "생성 중")
        self.assertEqual(self.ok("post", base, json={"name": "전환 효과"})["state"], "생성 중")

    def test_error_mapping(self):
        self.req("get", "/jobs/discovery-shop-2030-01-01", 404)
        self.req("post", f"/jobs/{JOB}/elements/없는 요소/ready", 404, json={})
        self.req("post", f"/jobs/{JOB}/elements/BGM/select", 409, json={"id": "c1", "label": "x"})  # 잘못된 전이
        self.req("post", f"/jobs/{JOB}/elements/BGM/ready", 422, json={})  # 연출 요소는 agent_pick 필수
        self.req("post", f"/jobs/{JOB}/elements/BGM/ready", 422, json={"agent_pick": {"id": "../x", "label": "x"}})
        self.req("post", "/jobs", 422, json={"channel": "no-such-channel", "date": DAY})
        self.req("post", "/jobs", 422, json={"channel": "discovery-shop", "date": "2026/12/08"})
        self.req("post", "/jobs", 422, json={"channel": "discovery-shop"})  # 본문 검증(pydantic)
        self.ok("post", f"/jobs/{JOB}/complete")
        self.req("post", f"/jobs/{JOB}/elements", 409, json={"name": "새 요소"})  # 완료된 job

    def test_status_for_table(self):
        cases = {"job 없음: x": 404, "x[B]: 타임라인 없음": 404, "x: 리비전 3 스냅샷 없음": 404, "패치 없음: pt": 404,
                 "대기 중인 패치 pt_01를 먼저": 409, "pt_01은(는) 이미 '승인'라 거부 불가": 409,
                 "잘못된 variant 이름: '..'": 422, "리비전 5은(는) 이전 지점이 아님": 422}
        for msg, code in cases.items():
            with self.subTest(msg=msg):
                self.assertEqual(server.status_for(JobError(msg)), code)
        self.assertEqual(server.status_for(captures.CaptureTooLarge("big")), 413)

    def test_local_only_host_and_cors(self):
        self.assertEqual(self.c.get("/health", headers={"host": "evil.example"}).status_code, 400)
        r = self.c.get("/health", headers={"origin": "http://localhost:3000"})
        self.assertEqual(r.headers.get("access-control-allow-origin"), "http://localhost:3000")
        r = self.c.get("/health", headers={"origin": "http://evil.example"})
        self.assertNotIn("access-control-allow-origin", r.headers)
        self.assertEqual(server.HOST, "127.0.0.1")


class TestWizardApi(Base):
    def test_steps_current_and_back(self):
        w = self.ok("get", f"/jobs/{JOB}/wizard")
        self.assertEqual([s["element"] for s in w["steps"]], TJ.jobs.CORE_DIRECTION)
        self.assertEqual((w["current"], w["position"], w["total"]), ("자막 스타일", 0, 6))
        self.ok("post", f"/jobs/{JOB}/elements/자막 스타일/ready", json={"agent_pick": {"id": "c1", "label": "굵게"}})
        self.ok("post", f"/jobs/{JOB}/elements/자막 스타일/select", json={"id": "c1", "label": "굵게"})
        w = self.ok("get", f"/jobs/{JOB}/wizard")
        self.assertEqual((w["current"], w["steps"][0]["selected"]["id"]), ("자막 효과", "c1"))
        w = self.ok("put", f"/jobs/{JOB}/wizard", json={"step": "자막 스타일"})  # 뒤로 가기
        self.assertEqual((w["current"], w["position"]), ("자막 스타일", 0))
        self.assertEqual(self.ok("get", f"/jobs/{JOB}/wizard")["current"], "자막 스타일")
        self.assertEqual(self.last("wizard")["step"], "자막 스타일")
        self.req("put", f"/jobs/{JOB}/wizard", 422, json={"step": "훅"})  # 기본 요소는 위자드 단계 아님
        self.req("get", "/jobs/discovery-shop-2030-01-01/wizard", 404)
        self.ok("post", f"/jobs/{JOB}/complete")
        self.req("put", f"/jobs/{JOB}/wizard", 409, json={"step": "BGM"})


class TestTimelineApi(Base):
    def setUp(self):
        super().setUp()
        self.tl0 = TJ.initial_timeline()
        self.tlb = dict(copy.deepcopy(self.tl0), variant="B")
        self.ok("post", f"/jobs/{JOB}/timeline", json=self.tl0)
        self.ok("post", f"/jobs/{JOB}/timeline", params={"variant": V}, json=self.tlb)

    def url(self, path=""):
        return f"/jobs/{JOB}/timeline{path}"

    def propose(self, edit_id, instruction="쉼 넣기", variant=None, base=None):
        params = {"variant": variant} if variant else {}
        body = {"instruction": instruction, "timeline": TJ.patched(base or self.tl0, edit_id), "ops": ["pause_insert"]}
        return self.ok("post", self.url("/patches"), params=params, json=body)

    def test_rollback_end_to_end(self):
        """패치 2번 승인 → rollback-points → 0으로 스냅샷 복원 → 내용이 처음과 같다."""
        self.assertEqual(self.propose("ed_06")["result_revision"], 1)
        self.assertEqual(self.ok("post", self.url("/patches/pt_01/approve"))["timeline"]["revision"], 1)
        tl1 = self.ok("get", self.url())
        self.propose("ed_07", "둘째 쉼", base=tl1)
        self.ok("post", self.url("/patches/pt_02/approve"))
        pts = self.ok("get", self.url("/rollback-points"))
        self.assertEqual(pts["revision"], 2)
        self.assertEqual([(p["revision"], p["patch_id"]) for p in pts["points"]], [(1, "pt_01"), (0, None)])
        tl = self.ok("post", self.url("/rollback"), json={"to_revision": 0})
        self.assertEqual((tl["revision"], tl["rollbacks"][0]["from_revision"]), (0, 2))
        self.assertEqual(TJ.T.content(tl), TJ.T.content(self.ok("get", self.url("/snapshots/0"))))
        self.assertEqual(TJ.T.content(self.ok("get", self.url())), TJ.T.content(self.tl0))
        self.assertEqual(self.ok("get", self.url("/snapshots/2"))["revision"], 2)  # 스냅샷은 남는다
        self.assertEqual(self.last("timeline")["action"], "rolled_back")
        self.req("post", self.url("/rollback"), 422, json={"to_revision": 2})  # 0의 이전 지점이 아님
        self.req("get", self.url("/snapshots/9"), 404)

    def test_reject_revise_and_conflicts(self):
        self.propose("ed_06")
        self.req("post", self.url("/patches"), 409,
                 json={"instruction": "다른 지시", "timeline": TJ.patched(self.tl0, "ed_08")})
        self.req("post", self.url("/final-approve"), 409)
        out = self.ok("post", self.url("/patches/pt_01/reject"))
        self.assertEqual((out["patch"]["status"], out["timeline"]["revision"]), ("거부", 0))
        self.req("post", self.url("/patches/pt_01/approve"), 409)  # 이미 거부
        self.req("post", self.url("/patches/pt_99/approve"), 404)
        self.propose("ed_07")
        out = self.ok("post", self.url("/patches/pt_02/revise"), json={"instruction": "더 짧게"})
        self.assertEqual((out["patch"]["revise_instruction"], out["timeline"]["revision"]), ("더 짧게", 0))
        self.req("post", self.url("/patches/pt_02/revise"), 422, json={"instruction": " "})
        self.req("post", self.url(), 409, json=TJ.patched(self.tl0, "ed_09"))  # 다른 첫 타임라인

    def test_final_approve(self):
        self.propose("ed_06")
        self.ok("post", self.url("/patches/pt_01/approve"))
        tl = self.ok("post", self.url("/final-approve"))
        self.assertEqual(tl["approved_revision"], 1)
        self.assertEqual(self.last("timeline")["approved_revision"], 1)

    def test_b_variant_isolated(self):
        rec = self.propose("ed_06", "B 팝업", variant=V, base=self.tlb)
        self.assertEqual(rec["id"], "pt_01")
        self.ok("post", self.url("/patches/pt_01/approve"), params={"variant": V})
        b = self.ok("get", self.url(), params={"variant": V})
        self.assertEqual((b["variant"], b["revision"]), ("B", 1))
        a = self.ok("get", self.url())
        self.assertEqual((a["variant"], a["revision"], a["patches"]), ("A", 0, []))
        self.req("post", self.url("/patches/pt_01/approve"), 404)  # A에는 그 패치가 없다
        pts = self.ok("get", self.url("/rollback-points"), params={"variant": V})
        self.assertEqual([p["revision"] for p in pts["points"]], [0])
        tl = self.ok("post", self.url("/rollback"), params={"variant": V}, json={"to_revision": 0})
        self.assertEqual((tl["revision"], tl["variant"]), (0, "B"))
        self.assertEqual(self.ok("post", self.url("/final-approve"), params={"variant": V})["approved_revision"], 0)
        self.assertNotIn("approved_revision", self.ok("get", self.url()))
        self.assertEqual(self.last("timeline")["variant"], V)
        self.req("get", self.url("/snapshots/0"), 404, params={"variant": "other"})

    def test_bad_variant_and_missing_timeline(self):
        for bad in ("..", "a b", "x" * 65):
            with self.subTest(bad=bad):
                self.assertIn("variant", self.req("get", self.url(), 422, params={"variant": bad})["detail"])
        self.ok("post", "/jobs", json={"channel": "discovery-shop", "date": "2026-12-09"})
        self.req("get", "/jobs/discovery-shop-2026-12-09/timeline", 404)
        self.req("get", self.url("/rollback-points"), 404, params={"variant": "none_yet"})


class TestCapturesApi(Base):
    def upload(self, status, *files):
        return self.req("post", f"/jobs/{JOB}/captures", status,
                        files=[("files", (name, data, "application/octet-stream")) for name, data in files])

    def test_upload_and_list(self):
        out = self.upload(200, ("스튜디오 지표 1.PNG", PNG), ("retention.jpeg", JPG), ("../../evil.webp", WEBP))
        paths = [s["path"] for s in out["saved"]]
        self.assertTrue(all(p.startswith(f"{JOB}/captures/") for p in paths), paths)
        self.assertRegex(paths[0], r"/1-[0-9a-f]{12}\.png$")
        self.assertRegex(paths[1], r"/retention-[0-9a-f]{12}\.jpg$")
        self.assertRegex(paths[2], r"/evil-[0-9a-f]{12}\.webp$")
        for p in paths:
            self.assertTrue((self.tmp / "media" / p).is_file())
        again = self.upload(200, ("again.png", PNG))["saved"][0]
        self.assertEqual((again["bytes"], again["filename"]), (len(PNG), "again.png"))
        self.assertEqual(self.last("capture")["paths"], [again["path"]])
        self.assertEqual(len(self.ok("get", f"/jobs/{JOB}/captures")), 4)
        self.ok("post", f"/jobs/{JOB}/complete")
        self.upload(200, ("after.png", PNG))  # 업로드 완료 job에도 성과 캡처를 올린다

    def test_limits(self):
        cdir = self.tmp / "media" / JOB / "captures"
        self.upload(422, ("a.gif", PNG))  # 형식
        self.upload(422, ("fake.png", JPG))  # 확장자와 내용 불일치
        self.upload(422, ("text.png", b"hello"))
        self.upload(422, ("ok.png", PNG), ("empty.png", b""))  # 하나라도 틀리면 전부 저장 안 함
        with mock.patch.object(captures, "MAX_BYTES", 40):
            self.upload(413, ("big.png", PNG + b"\x00" * 10))
        with mock.patch.object(captures, "MAX_FILES", 2):
            self.upload(422, ("a.png", PNG), ("b.png", PNG), ("c.png", PNG))
        self.assertFalse(cdir.exists() and any(cdir.iterdir()))
        self.req("post", "/jobs/discovery-shop-2030-01-01/captures", 404,
                 files=[("files", ("a.png", PNG, "image/png"))])
        self.req("post", f"/jobs/{JOB}/captures", 422)  # 파일 없음


class TestEvents(unittest.TestCase):
    def test_broadcaster_queue_and_drop_oldest(self):
        async def run():
            bus = events.Broadcaster(queue_size=2)
            q = bus.subscribe()
            for i in range(3):
                bus.publish("job", "j", action=str(i))
            await asyncio.sleep(0)
            got = [q.get_nowait()["action"] for _ in range(q.qsize())]
            bus.unsubscribe(q)
            return got, bus.subscribers
        self.assertEqual(asyncio.run(run()), (["1", "2"], 0))
        self.assertTrue(events.format_event({"id": 3, "type": "job"}).startswith("id: 3\nevent: job\ndata: "))

    def test_sse_over_real_server(self):
        """uvicorn을 127.0.0.1 빈 포트에 띄우고 /events 스트림으로 이벤트·하트비트·job 필터를 받는다."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        app = server.create_app(index=tmp / "media" / "index.json", heartbeat=0.2)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        srv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        th = threading.Thread(target=srv.run, kwargs={"sockets": [sock]}, daemon=True)
        th.start()
        self.addCleanup(th.join, 5)
        self.addCleanup(setattr, srv, "should_exit", True)
        deadline = time.time() + 10
        while not srv.started and time.time() < deadline:
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, timeout=5) as c:
            with c.stream("GET", "/events", params={"job_id": JOB}) as r:
                self.assertEqual(r.headers["content-type"].split(";")[0], "text/event-stream")
                lines = r.iter_lines()
                self.assertEqual(next(lines), ": connected")
                c.post("/jobs", json={"channel": "discovery-shop", "date": "2026-12-09"})  # 다른 job: 걸러짐
                c.post("/jobs", json={"channel": "discovery-shop", "date": DAY})
                got, pings = [], 0
                for line in lines:
                    pings += line == ": ping"
                    got.append(line)
                    if pings and any(g.startswith("data: ") for g in got):
                        break
                    if len(got) > 50:
                        self.fail(got)
        data = [line for line in got if line.startswith("data: ")]
        self.assertEqual(len(data), 1, got)
        self.assertIn(f'"job_id": "{JOB}"', data[0])
        self.assertIn("event: job", got)


class TestOpenApi(unittest.TestCase):
    def test_all_routes_documented(self):
        app = server.create_app()
        spec = TestClient(app, base_url="http://127.0.0.1").get("/openapi.json").json()
        documented = {(m.upper(), p) for p, ops in spec["paths"].items() for m in ops}
        routes = {(m, r.path) for r in [*app.routes, *api_timeline.router.routes, *api_channels.router.routes, *api_inbox.router.routes,
                                                  *api_flow.router.routes, *api_notes.router.routes,
                                                  *api_supervisor.router.routes, *api_wizard.router.routes, *api_review.router.routes,
                                                  *api_feedback.router.routes, *api_voices.router.routes]
                  if getattr(r, "include_in_schema", False) for m in r.methods}
        self.assertEqual(documented, routes)
        expected = {
            ("GET", "/health"), ("GET", "/events"), ("GET", "/jobs"), ("POST", "/jobs"), ("GET", "/jobs/unfinished"),
            ("GET", "/restyle-queue"), ("GET", "/jobs/{job_id}"), ("POST", "/jobs/{job_id}/complete"),
            ("POST", "/jobs/{job_id}/elements"), ("POST", "/jobs/{job_id}/elements/{element}/ready"),
            ("POST", "/jobs/{job_id}/elements/{element}/select"), ("POST", "/jobs/{job_id}/elements/{element}/reject"),
            ("POST", "/jobs/{job_id}/elements/{element}/new-brief"),
            ("GET", "/jobs/{job_id}/wizard"), ("PUT", "/jobs/{job_id}/wizard"),
            ("GET", "/jobs/{job_id}/captures"), ("POST", "/jobs/{job_id}/captures"),
            ("GET", "/jobs/{job_id}/timeline"), ("POST", "/jobs/{job_id}/timeline"),
            ("GET", "/jobs/{job_id}/timeline/snapshots/{revision}"), ("GET", "/jobs/{job_id}/timeline/rollback-points"),
            ("POST", "/jobs/{job_id}/timeline/patches"), ("POST", "/jobs/{job_id}/timeline/patches/{patch_id}/approve"),
            ("POST", "/jobs/{job_id}/timeline/patches/{patch_id}/revise"),
            ("POST", "/jobs/{job_id}/timeline/patches/{patch_id}/reject"),
            ("POST", "/jobs/{job_id}/timeline/rollback"), ("POST", "/jobs/{job_id}/timeline/final-approve"),
            ("GET", "/channels"), ("GET", "/channels/{name}/presets"), ("GET", "/studio/selection"),
            ("PUT", "/studio/selection"), ("GET", "/inbox"), ("GET", "/inbox/news"), ("POST", "/inbox/captures"),
            ("POST", "/inbox/input"), ("GET", "/flow/jobs/{job_id}"), ("GET", "/flow/overview"), ("GET", "/flow/map"),
            ("GET", "/jobs/{job_id}/notes"), ("POST", "/jobs/{job_id}/notes/{stage}/files"),
            ("POST", "/jobs/{job_id}/notes/{stage}/urls"), ("POST", "/jobs/{job_id}/notes/{stage}/library-links"),
            ("PUT", "/jobs/{job_id}/notes/attachments/{att_id}"), ("DELETE", "/jobs/{job_id}/notes/attachments/{att_id}"),
            ("GET", "/jobs/{job_id}/notes/attachments/{att_id}/file"), ("POST", "/jobs/{job_id}/notes/{stage}/feedback"),
            ("PUT", "/jobs/{job_id}/notes/feedback/{fb_id}"), ("GET", "/library"), ("POST", "/library/files"),
            ("POST", "/library/urls"), ("PUT", "/library/{lib_id}"), ("DELETE", "/library/{lib_id}"),
            ("GET", "/library/{lib_id}/file"),
            ("POST", "/jobs/{job_id}/supervisor/{stage}/review"), ("GET", "/jobs/{job_id}/supervisor"),
            ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/reactions"), ("GET", "/supervisor/checklist"),
            ("GET", "/supervisor/rsi"), ("POST", "/supervisor/rsi/propose"), ("GET", "/supervisor/proposals"),
            ("GET", "/jobs/{job_id}/wizard/flow"), ("POST", "/jobs/{job_id}/wizard/go"),
            ("POST", "/jobs/{job_id}/wizard/{step}/accept"), ("POST", "/jobs/{job_id}/wizard/{step}/choose"),
            ("POST", "/jobs/{job_id}/wizard/{step}/reject"), ("POST", "/jobs/{job_id}/wizard/{step}/reopen"),
            ("POST", "/jobs/{job_id}/wizard/{step}/recheck"), ("POST", "/jobs/{job_id}/wizard/{step}/generate"),
            ("GET", "/jobs/{job_id}/wizard/file"), ("POST", "/inbox/{inbox_id}/to-job"),
            ("POST", "/supervisor/proposals/{pid}/approve"), ("POST", "/supervisor/proposals/{pid}/reject"),
            ("GET", "/jobs/{job_id}/notes/feedback/{fb_id}"), ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/respond"),
            ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/rebut"), ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/agree"),
            ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/apply"), ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/confirm"),
            ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/reopen"), ("POST", "/jobs/{job_id}/notes/feedback/{fb_id}/hold"),
            ("GET", "/feedback"), ("GET", "/feedback/stats"), ("GET", "/feedback/groups"), ("POST", "/feedback/groups"),
            ("GET", "/jobs/{job_id}/review"), ("GET", "/jobs/{job_id}/review/video"),
            ("POST", "/jobs/{job_id}/review/approve"), ("POST", "/jobs/{job_id}/review/revoke"),
            ("POST", "/jobs/{job_id}/review/reject"), ("POST", "/jobs/{job_id}/review/revise"),
            ("POST", "/jobs/{job_id}/review/render"), ("GET", "/jobs/{job_id}/review/ab"), ("POST", "/jobs/{job_id}/review/ab"),
            ("GET", "/voices"), ("POST", "/voices"), ("GET", "/voices/{voice_id}/ref"), ("POST", "/voices/{voice_id}/preview"),
            ("GET", "/voices/{voice_id}/preview.wav"), ("DELETE", "/voices/{voice_id}"),
        }
        self.assertEqual(documented, expected)
        timeline_ops = [ops for p, ops in spec["paths"].items() if "/timeline" in p]
        for ops in timeline_ops:
            for op in ops.values():
                self.assertIn("variant", [p["name"] for p in op.get("parameters", [])])
        self.assertIn("text/event-stream", spec["paths"]["/events"]["get"]["responses"]["200"]["content"])


if __name__ == "__main__":
    unittest.main()
