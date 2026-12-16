"""노드별 첨부·피드백·참고 자료 서랍 검사 (#128): 형식·크기·내용 검사, 경로 탈출 차단, URL 규칙, 피드백 수명,
서랍 연결(복사 없음), 흐름 배지 개수, SSE note 이벤트, 실제 media/ 미변경.

실행: 저장소 루트에서 `python -m unittest studio/test_notes_api.py`
media는 모두 임시 폴더다.
"""
import io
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
import events  # noqa: E402
import feedback  # noqa: E402
import flow  # noqa: E402
import notes  # noqa: E402
import server  # noqa: E402
import uploads  # noqa: E402
from job_store import DEFAULT_INDEX, JobError  # noqa: E402

JOB, DAY = "discovery-shop-2026-12-09", "2026-12-09"
PNG = demo.tiny_png((10, 20, 30))
WAV = demo.tiny_wav()
OK_FILES = {
    "a.png": PNG, "b.jpg": b"\xff\xd8\xff\xe0" + b"\x00" * 20, "c.webp": b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 8,
    "d.gif": b"GIF89a" + b"\x00" * 20, "e.mp4": b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 16,
    "f.mov": b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 16, "g.mp3": b"ID3\x04\x00" + b"\x00" * 20, "h.wav": WAV,
    "i.m4a": b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 16, "j.pdf": b"%PDF-1.7\n" + b"x" * 20,
    "k.txt": "한글 메모\n".encode("utf-8"), "l.md": "# 제목\n- 항목\n".encode("utf-8"),
}


def tree(root: Path):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()} if root.exists() else None


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_media = tree(DEFAULT_INDEX.parent)

    @classmethod
    def tearDownClass(cls):
        assert tree(DEFAULT_INDEX.parent) == cls.real_media, "실제 media/가 바뀜"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"
        self.media = self.index.parent
        self.app = server.create_app(index=self.index)
        self.c = TestClient(self.app, base_url="http://127.0.0.1")
        self.events = []
        publish = self.app.state.bus.publish
        self.app.state.bus.publish = lambda *a, **k: self.events.append(publish(*a, **k)) or self.events[-1]
        self.req("post", "/jobs", json={"channel": "discovery-shop", "date": DAY})
        self.events.clear()

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def req(self, method, url, status=200, **kw):
        r = self.c.request(method, url, **kw)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def upload(self, stage, files, status=200, url=None, **data):
        return self.req("post", url or f"/jobs/{JOB}/notes/{stage}/files", status, data=data,
                        files=[("files", f) for f in files])

    def stage_files(self, stage):
        d = self.media / JOB / "notes" / stage
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


class TestUploads(Base):
    def test_all_types_saved_and_served(self):
        out = self.upload("direction", list(OK_FILES.items()), tags="자막, #참고", memo="메모 한 줄")
        self.assertEqual(len(out["saved"]), len(OK_FILES))
        for rec, (name, data) in zip(out["saved"], OK_FILES.items()):
            with self.subTest(name=name):
                self.assertEqual((rec["name"], rec["kind"], rec["stage"], rec["bytes"]), (name, "file", "direction", len(data)))
                self.assertEqual((rec["tags"], rec["memo"]), (["자막", "참고"], "메모 한 줄"))
                self.assertTrue(rec["path"].startswith(f"{JOB}/notes/direction/"), rec["path"])
                r = self.c.get(f"/jobs/{JOB}/notes/attachments/{rec['id']}/file")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.content, data)
                self.assertEqual(r.headers["content-type"].split(";")[0], uploads.mime_of(uploads.ext_of(name)).split(";")[0])
                self.assertEqual(r.headers["x-content-type-options"], "nosniff")
                self.assertTrue(r.headers["content-disposition"].startswith("inline"))
        r = self.c.get(f"/jobs/{JOB}/notes/attachments/{out['saved'][0]['id']}/file", params={"download": 1})
        self.assertTrue(r.headers["content-disposition"].startswith("attachment"))
        self.assertEqual(self.events[-1]["type"], "note")
        self.assertEqual((self.events[-1]["action"], self.events[-1]["stage"]), ("attached", "direction"))
        self.assertTrue(events.format_event(self.events[-1]).split("\n")[1] == "event: note")
        listed = self.req("get", f"/jobs/{JOB}/notes", params={"stage": "direction"})
        self.assertEqual(len(listed["attachments"]), len(OK_FILES))

    def test_rejections_save_nothing(self):
        bad = [("x.exe", b"MZ" + b"\x00" * 20), ("x.svg", b"<svg/>"), ("x.pdf", PNG), ("x.png", b"%PDF-1.4 hello world"),
               ("x.txt", b"\xff\xfe\x00bad"), ("y.txt", "ok\x00nul".encode()), ("x.md", b"\xc3\x28 broken"),
               ("x.wav", b"RIFF\x00\x00\x00\x00AVI " + b"\x00" * 8), ("e.png", b""), ("noext", b"abc")]
        for name, data in bad:
            with self.subTest(name=name):
                self.upload("script", [("good.png", PNG), (name, data)], 422)
                self.assertEqual(self.stage_files("script"), [])
        self.assertFalse((self.media / JOB / "notes" / "attachments.json").exists())
        self.upload("script", [(f"{i}.png", PNG + bytes([i])) for i in range(uploads.MAX_FILES + 1)], 422)
        self.assertEqual(self.stage_files("script"), [])
        self.assertFalse(self.events)

    def test_size_limits_413(self):
        with mock.patch.dict(uploads.LIMITS, {"image": 100}):
            self.upload("render", [("big.png", PNG + b"\x00" * 200)], 413)
        self.assertEqual(self.stage_files("render"), [])

    def test_large_video_streams_in_chunks(self):
        """끝없는 스트림도 한도에서 멈춘다(메모리에 다 올리지 않음), 임시 파일은 남지 않는다."""
        class Endless:
            def __init__(self):
                self.reads, self.max_n = 0, 0

            def read(self, n=-1):
                self.reads += 1
                self.max_n = max(self.max_n, n)
                return (b"\x00\x00\x00\x18ftypmp42" + b"\x00" * (n - 12)) if self.reads == 1 else b"\x00" * n
        src = Endless()
        with mock.patch.dict(uploads.LIMITS, {"video": 5 * uploads.MB}):
            with self.assertRaises(uploads.TooLarge):
                notes.add_files(JOB, "render", [(src, "huge.mp4")], index=self.index)
        self.assertEqual(src.max_n, uploads.CHUNK)
        self.assertLessEqual(src.reads, 7)
        self.assertEqual(self.stage_files("render"), [])

    def test_dedupe_same_content(self):
        first = self.upload("tts", [("v.wav", WAV)])["saved"][0]
        again = self.upload("tts", [("renamed.wav", WAV)])["saved"][0]
        self.assertEqual((again["id"], again["duplicate"]), (first["id"], True))
        self.assertEqual(len(self.stage_files("tts")), 1)
        other = self.upload("script", [("v.wav", WAV)])["saved"][0]  # 다른 단계는 따로
        self.assertNotEqual(other["id"], first["id"])

    def test_meta_update_and_delete(self):
        rec = self.upload("topic", [("a.png", PNG)])["saved"][0]
        out = self.req("put", f"/jobs/{JOB}/notes/attachments/{rec['id']}", json={"tags": ["a", "a", "b"], "memo": "새 메모"})
        self.assertEqual((out["tags"], out["memo"]), (["a", "b"], "새 메모"))
        self.req("put", f"/jobs/{JOB}/notes/attachments/{rec['id']}", 422, json={"memo": "x" * 3000})
        self.req("delete", f"/jobs/{JOB}/notes/attachments/{rec['id']}")
        self.assertEqual(self.stage_files("topic"), [])
        self.req("delete", f"/jobs/{JOB}/notes/attachments/{rec['id']}", 404)
        self.req("get", f"/jobs/{JOB}/notes/attachments/{rec['id']}/file", 404)


class TestSafety(Base):
    def test_traversal_blocked(self):
        for stage in ("..", "../x", "..%2F..%2Fx", "notes", "DIRECTION"):
            with self.subTest(stage=stage):
                r = self.c.post(f"/jobs/{JOB}/notes/{stage}/files", files=[("files", ("a.png", PNG))])
                self.assertIn(r.status_code, (404, 422), r.text)
        self.req("post", "/jobs/..%2F..%2Fsecret/notes/script/files", 404, files=[("files", ("a.png", PNG))])
        self.req("get", "/jobs/nope-2026-01-01/notes", 404)
        # 이름에 경로가 섞여도 파일은 단계 폴더 안에만
        rec = self.upload("script", [("..\\..\\evil.png", PNG)])["saved"][0]
        self.assertRegex(rec["path"], rf"^{JOB}/notes/script/evil-[0-9a-f]{{12}}\.png$")
        # 기록의 path를 media 밖으로 바꿔도 내려주지 않는다
        secret = self.tmp / "secret.png"
        secret.write_bytes(PNG)
        ap = self.media / JOB / "notes" / "attachments.json"
        data = json.loads(ap.read_text(encoding="utf-8"))
        data["items"][0]["path"] = "../secret.png"
        ap.write_text(json.dumps(data), encoding="utf-8")
        self.req("get", f"/jobs/{JOB}/notes/attachments/{rec['id']}/file", 404)
        for url in ("/library/..%2F..%2Fsecret/file", f"/jobs/{JOB}/notes/attachments/..%2Fsecret.png/file"):
            self.assertEqual(self.c.get(url).status_code, 404, url)

    def test_url_scheme(self):
        rec = self.req("post", f"/jobs/{JOB}/notes/inbox/urls", json={"url": "https://example.com/a?b=1", "tags": ["출처"]})
        self.assertEqual((rec["kind"], rec["url"], rec["path"], rec["source"]), ("url", "https://example.com/a?b=1", None, "url"))
        self.req("post", f"/jobs/{JOB}/notes/inbox/urls", json={"url": "http://localhost:8000/x", "name": "로컬"})
        for bad in ("javascript:alert(1)", "file:///C:/Windows/win.ini", "ftp://x.com/a", "http://", "data:text/html,x",
                    "https://exa mple.com", "", "//example.com"):
            with self.subTest(url=bad):
                self.req("post", f"/jobs/{JOB}/notes/inbox/urls", 422, json={"url": bad})
                self.req("post", "/library/urls", 422, json={"url": bad})
        self.req("get", f"/jobs/{JOB}/notes/attachments/{rec['id']}/file", 404)  # URL은 가져오지 않는다


class TestFeedback(Base):
    def test_lifecycle(self):
        fb = self.req("post", f"/jobs/{JOB}/notes/direction/feedback", json={"text": "  BGM 더 경쾌하게  "})
        self.assertEqual((fb["text"], fb["status"], fb["author"], fb["verdict"], fb["reactions"]),
                         ("BGM 더 경쾌하게", "열림", "user", None, []))
        self.assertEqual(self.events[-1]["action"], "feedback_added")
        out = self.req("put", f"/jobs/{JOB}/notes/feedback/{fb['id']}",
                       json={"status": "반영함", "applied_to": "BGM 재생성 r2"})
        # 예전 상태 '반영함'은 #132부터 '닫힘'으로 저장·표시한다(하위 호환 매핑)
        self.assertEqual((out["status"], out["applied_to"], len(out["history"])), ("닫힘", "BGM 재생성 r2", 2))
        out = self.req("put", f"/jobs/{JOB}/notes/feedback/{fb['id']}", json={"text": "고친 내용"})
        self.assertEqual((out["text"], len(out["history"])), ("고친 내용", 2))
        out = self.req("put", f"/jobs/{JOB}/notes/feedback/{fb['id']}", json={"status": "보류"})
        self.assertEqual([h["status"] for h in out["history"]], ["열림", "닫힘", "보류"])
        self.req("put", f"/jobs/{JOB}/notes/feedback/{fb['id']}", 422, json={"status": "완료"})
        self.req("put", f"/jobs/{JOB}/notes/feedback/fb-nope", 404, json={"status": "열림"})
        self.req("post", f"/jobs/{JOB}/notes/direction/feedback", 422, json={"text": "   "})
        self.req("post", f"/jobs/{JOB}/notes/nope/feedback", 422, json={"text": "x"})
        listed = self.req("get", f"/jobs/{JOB}/notes")["feedback"]
        self.assertEqual([f["status"] for f in listed], ["보류"])

    def test_supervisor_room_for_129(self):
        sup = feedback.add_feedback(JOB, "script", "훅이 3초를 넘김", author="supervisor", verdict="주의", index=self.index)
        self.assertEqual((sup["author"], sup["verdict"]), ("supervisor", "주의"))
        with self.assertRaises(JobError):
            feedback.add_feedback(JOB, "script", "x", author="user", verdict="반려", index=self.index)
        with self.assertRaises(JobError):
            feedback.add_feedback(JOB, "script", "x", author="robot", index=self.index)
        out = feedback.add_reaction(JOB, sup["id"], "disagree", "3초 이내임", index=self.index)
        self.assertEqual([(r["by"], r["kind"]) for r in out["reactions"]], [("user", "disagree")])
        with self.assertRaises(JobError):
            feedback.add_reaction(JOB, sup["id"], "maybe", index=self.index)
        self.assertEqual(len(feedback.list_feedback(JOB, author="supervisor", index=self.index)), 1)


class TestLibrary(Base):
    def test_library_link_without_copy(self):
        lib = self.upload(None, [("ref.png", PNG)], url="/library/files", tags="썸네일,레퍼런스", memo="빨강")["saved"][0]
        self.assertTrue(lib["path"].startswith("library/files/"))
        self.assertEqual(self.events[-1]["action"], "library_added")
        url = self.req("post", "/library/urls", json={"url": "https://example.com/v", "tags": ["훅"]})
        listing = self.req("get", "/library")
        self.assertEqual((listing["count"], listing["tags"]), (2, {"썸네일": 1, "레퍼런스": 1, "훅": 1}))
        self.assertEqual([i["id"] for i in self.req("get", "/library", params={"tag": "훅"})["items"]], [url["id"]])
        self.assertEqual([i["id"] for i in self.req("get", "/library", params={"q": "빨"})["items"]], [lib["id"]])
        self.assertEqual(self.c.get(f"/library/{lib['id']}/file").content, PNG)

        link = self.req("post", f"/jobs/{JOB}/notes/direction/library-links", json={"library_id": lib["id"], "memo": "색감"})
        self.assertEqual((link["kind"], link["path"], link["library_id"], link["missing"]),
                         ("library", lib["path"], lib["id"], False))
        self.assertEqual(self.stage_files("direction"), [])  # 복사 없음
        self.assertEqual(self.c.get(f"/jobs/{JOB}/notes/attachments/{link['id']}/file").content, PNG)
        again = self.req("post", f"/jobs/{JOB}/notes/direction/library-links", json={"library_id": lib["id"]})
        self.assertEqual((again["id"], again["duplicate"]), (link["id"], True))
        self.req("post", f"/jobs/{JOB}/notes/direction/library-links", 404, json={"library_id": "lib-nope"})
        self.req("put", f"/library/{lib['id']}", json={"tags": ["새태그"]})
        got = self.req("get", f"/jobs/{JOB}/notes", params={"stage": "direction"})["attachments"][0]
        self.assertEqual(got["library_tags"], ["새태그"])

        self.req("delete", f"/library/{lib['id']}", 409)  # 연결돼 있으면 지우지 않는다
        self.req("delete", f"/jobs/{JOB}/notes/attachments/{link['id']}")
        self.assertTrue((self.media / lib["path"]).exists())  # 연결만 끊음
        self.req("delete", f"/library/{lib['id']}")
        self.assertFalse((self.media / lib["path"]).exists())
        self.req("delete", f"/library/{lib['id']}", 404)


class TestFlowIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.index = demo.seed(cls.tmp / "media", date(2026, 12, 16))
        cls.c = TestClient(server.create_app(index=cls.index), base_url="http://127.0.0.1")
        cls.j3 = "soldout-item-2026-12-16"

    @classmethod
    def tearDownClass(cls):
        cls.c.close()
        shutil.rmtree(cls.tmp)

    def node(self, nid):
        return next(n for n in self.c.get(f"/flow/jobs/{self.j3}").json()["nodes"] if n["id"] == nid)

    def test_counts_and_overview(self):
        d = self.node("direction")["notes"]
        self.assertEqual(d["counts"], {"attachments": 3, "feedback": 2, "feedback_open": 2})
        kinds = sorted(a["kind"] for a in d["attachments"])
        self.assertEqual(kinds, ["file", "file", "library"])
        self.assertEqual(self.node("script")["notes"]["counts"]["attachments"], 1)
        o = self.c.get("/flow/overview").json()
        self.assertEqual(o["feedback_open"], 2)
        self.assertEqual({n["id"]: n["feedback_open"] for n in o["nodes"] if n["feedback_open"]}, {"direction": 2})
        self.assertEqual({j["id"]: j["feedback_open"] for j in o["jobs"]}[self.j3], 2)
        fb = d["feedback"][0]
        self.c.put(f"/jobs/{self.j3}/notes/feedback/{fb['id']}", json={"status": "반영함"})
        self.assertEqual(self.node("direction")["notes"]["counts"]["feedback_open"], 1)
        self.c.put(f"/jobs/{self.j3}/notes/feedback/{fb['id']}", json={"status": "열림"})

    def test_broken_notes_do_not_break_flow(self):
        before = {n["id"]: n["status"] for n in flow.job_flow(self.j3, self.index)["nodes"]}
        p = feedback.feedback_path(self.j3, self.index)
        saved = p.read_bytes()
        p.write_text("{깨짐", encoding="utf-8")
        try:
            f = flow.job_flow(self.j3, self.index)
            self.assertEqual({n["id"]: n["status"] for n in f["nodes"]}, before)
            self.assertTrue(f["nodes"][0]["notes"]["error"])
        finally:
            p.write_bytes(saved)

    def test_dashboard_assets(self):
        html = self.c.get("/dashboard").text
        for asset in ("notes.js", "notes.css"):
            self.assertIn(f"/dashboard/assets/{asset}", html)
            text = self.c.get(f"/dashboard/assets/{asset}").text
            self.assertNotIn("http://", text.replace("http://www.w3.org", ""))  # CDN 없음
        for needle in ('id="drawerBtn"', 'id="panelTabs"', 'id="drawer"'):
            self.assertIn(needle, html)

    def test_reading_creates_nothing(self):
        j1 = "pro-secret-item-2026-12-14"
        self.assertFalse(notes.attachments_path(j1, self.index).exists())
        self.c.get(f"/flow/jobs/{j1}")
        self.c.get(f"/jobs/{j1}/notes")
        self.c.get("/library")
        self.assertFalse(notes.attachments_path(j1, self.index).exists())


if __name__ == "__main__":
    unittest.main()
