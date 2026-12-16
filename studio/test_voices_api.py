"""보이스 라이브러리 검사 (T-22, #140): 목록·화면, 업로드 검사, 가짜 실행기 등록(SSE 단계), 바쁨 409, 미리듣기(503·성공),
삭제(채널 기본 보이스면 409), 파일 경로 안전, 실제 media/·media/voices 미변경. Demucs·WhisperX·TTS는 부르지 않는다(demo_voices.FakeLib).

실행: 저장소 루트에서 `python -m unittest studio/test_voices_api.py`
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_voices  # noqa: E402
import server  # noqa: E402
import uploads  # noqa: E402
from job_store import DEFAULT_INDEX, ROOT  # noqa: E402

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64
HTML = {"Accept": "text/html"}


def _snap(folder: Path):
    if not folder.is_dir():
        return None
    return sorted((p.relative_to(folder).as_posix(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file())


class Base(unittest.TestCase):
    delay = 0.0
    use_voice = None  # 채널 기본 보이스로 쓸 id

    @classmethod
    def setUpClass(cls):
        cls.real = (_snap(DEFAULT_INDEX.parent), _snap(ROOT / "media" / "voices"))

    @classmethod
    def tearDownClass(cls):
        assert (_snap(DEFAULT_INDEX.parent), _snap(ROOT / "media" / "voices")) == cls.real, "실제 media/가 바뀜"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.lib = demo_voices.FakeLib(self.tmp / "voices", delay=self.delay)
        demo_voices.seed(self.lib)
        cfg = json.loads((ROOT / "config" / "channels.json").read_text(encoding="utf-8"))
        if self.use_voice:
            cfg["channels"][0]["voice"] = {"mode": "single", "main": self.use_voice, "narration": None}
        (self.tmp / "channels.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.staging = self.tmp / "staging"
        self.app = server.create_app(index=self.tmp / "media" / "index.json", voice_lib=self.lib, voices_staging=self.staging,
                                     channel_paths={"channels": self.tmp / "channels.json", "accounts": ROOT / "config" / "accounts.json"})
        self.events = []
        orig = self.app.state.bus.publish
        self.app.state.bus.publish = lambda t, j=None, **f: (self.events.append((t, f)), orig(t, j, **f))[1]
        self.c = TestClient(self.app, base_url="http://127.0.0.1")

    def join(self, kind):
        t = self.app.state.voice_tasks.threads.get(kind)
        if t:
            t.join(10)

    def voice_events(self, kind):
        return [f for t, f in self.events if t == "voice" and f.get("action") == "task" and f.get("kind") == kind]

    def post(self, data=None, name="예시.mp4", body=MP4, **kw):
        return self.c.post("/voices", data=data or {}, files={"file": (name, body, "application/octet-stream")}, **kw)


class TestList(Base):
    use_voice = "demo-main"

    def test_list_fields_and_used_by(self):
        d = self.c.get("/voices").json()
        self.assertEqual([v["id"] for v in d["voices"]], ["demo-main", "demo-narrator"])
        v = d["voices"][0]
        self.assertEqual(set(v), {"id", "name", "role", "engine", "ref_duration_sec", "ref_text", "created_at", "source", "used_by"})
        self.assertEqual(v["used_by"][0]["slot"], "main")
        self.assertEqual(d["voices"][1]["used_by"], [])
        self.assertNotIn("dir", json.dumps(d))
        self.assertEqual(d["tasks"]["running"], {})

    def test_page_for_browser_json_otherwise(self):
        r = self.c.get("/voices", headers=HTML)
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        self.assertIn("MP4를 끌어다 놓으면 바로 등록", r.text)
        self.assertIn("다른 크리에이터 목소리는 시험·비교용입니다. 실제 채널 사용은 따로 결정하세요.", r.text)
        for f in ("voices.js", "voices.css"):
            self.assertEqual(self.c.get(f"/voices/assets/{f}").status_code, 200)
        self.assertIn("application/json", self.c.get("/voices").headers["content-type"])

    def test_links_from_dashboard_and_wizard(self):
        self.assertIn('href="/voices"', self.c.get("/dashboard").text)
        self.assertIn("보이스 관리", self.c.get("/studio/any-job").text)


class TestRegister(Base):
    def test_success_with_phases(self):
        r = self.post({"name": "새 목소리", "role": "narration"})
        self.assertEqual(r.status_code, 202, r.text)
        self.assertEqual(r.json()["status"], "started")
        self.join("register")
        ev = self.voice_events("register")
        self.assertEqual([e["phase"] for e in ev][0], "start")
        self.assertEqual(ev[-1]["phase"], "done")
        steps = [e["step"] for e in ev if e["phase"] == "progress"]
        self.assertEqual(steps, ["분리", "받아쓰기", "문장 맞추기"])
        self.assertEqual(ev[-1]["step"], "등록 완료")
        self.assertEqual(ev[-1]["percent"], 100)
        self.assertEqual(self.lib.registered[0]["role"], "narration")
        self.assertTrue(self.lib.registered[0]["exists"], "등록기가 받은 원본 파일이 있어야 함")
        ids = [v["id"] for v in self.c.get("/voices").json()["voices"]]
        self.assertEqual(len(ids), 3)
        self.assertIn(("voice", "registered"), [(t, f.get("action")) for t, f in self.events])
        self.assertEqual(list(self.staging.glob("reg-*")), [], "임시 업로드는 끝나면 지움")

    def test_name_defaults_to_filename_and_ref_text_skips_transcribe(self):
        self.post({"ref_text": "직접 쓴 대본"}, name="내 영상.mp4")
        self.join("register")
        self.assertEqual(self.lib.registered[0]["name"], "내 영상")
        self.assertEqual(self.lib.registered[0]["ref_text"], "직접 쓴 대본")
        self.assertNotIn("받아쓰기", [e["step"] for e in self.voice_events("register") if e["phase"] == "progress"])

    def test_same_name_gets_new_id(self):
        for _ in range(2):
            self.post({"name": "abc"})
            self.join("register")
        ids = sorted(v["id"] for v in self.c.get("/voices").json()["voices"])
        self.assertIn("abc", ids)
        self.assertIn("abc-2", ids)

    def test_upload_validation(self):
        before = len(self.c.get("/voices").json()["voices"])
        self.assertEqual(self.post(name="a.txt", body=b"hello").status_code, 422)
        self.assertEqual(self.post(name="a.mp4", body=b"not a video at all, just text....").status_code, 422)
        self.assertEqual(self.post(name="a.png", body=b"\x89PNG\r\n\x1a\n" + b"0" * 40).status_code, 422)
        self.assertEqual(self.post({"role": "boss"}).status_code, 422)
        self.assertEqual(self.post({"engine": "xtts"}).status_code, 422)
        self.assertEqual(self.post(name="a.mp4", body=b"").status_code, 422)
        self.assertEqual(self.c.post("/voices").status_code, 422)
        self.assertEqual(self.lib.registered, [])
        self.assertEqual(len(self.c.get("/voices").json()["voices"]), before)
        self.assertEqual(list(self.staging.glob("reg-*")), [], "실패한 업로드의 임시 폴더는 남지 않음")
        self.assertEqual(self.app.state.voice_tasks.status()["running"], {})

    def test_wav_and_mp3_ok_but_too_large_413(self):
        self.assertEqual(self.post(name="a.wav", body=WAV).status_code, 202)
        self.join("register")
        old = dict(uploads.LIMITS)
        uploads.LIMITS["video"] = 100
        self.addCleanup(uploads.LIMITS.update, old)
        r = self.post(name="big.mp4", body=MP4 + b"\x00" * 200)
        self.assertEqual(r.status_code, 413, r.text)
        self.assertEqual(list(self.staging.glob("reg-*")), [])

    def test_error_reported_and_cleaned(self):
        self.lib.fail = "Demucs 실패 흉내"
        self.assertEqual(self.post({"name": "bad"}).status_code, 202)
        self.join("register")
        last = self.voice_events("register")[-1]
        self.assertEqual(last["phase"], "error")
        self.assertIn("Demucs 실패 흉내", last["message"])
        self.assertEqual(len(self.c.get("/voices").json()["voices"]), 2)
        self.assertEqual(list(self.staging.glob("reg-*")), [])
        self.lib.fail = None  # 실패 뒤에도 다시 등록 가능
        self.assertEqual(self.post({"name": "ok"}).status_code, 202)
        self.join("register")


class TestBusy(Base):
    delay = 0.4

    def test_second_register_409(self):
        r = self.post({"name": "first"})
        self.assertEqual(r.status_code, 202)
        r2 = self.post({"name": "second"})
        self.assertEqual(r2.status_code, 409, r2.text)
        self.assertEqual(self.c.get("/voices").json()["tasks"]["running"], {"register": "first"})
        self.join("register")
        self.assertEqual([v["name"] for v in self.c.get("/voices").json()["voices"] if v["id"] == "first"], ["first"])
        self.assertEqual(len(self.lib.registered), 1)

    def test_second_preview_409(self):
        self.assertEqual(self.c.post("/voices/demo-main/preview", json={"text": "안녕"}).status_code, 202)
        self.assertEqual(self.c.post("/voices/demo-main/preview", json={"text": "안녕"}).status_code, 409)
        self.join("preview")


class TestPreview(Base):
    def test_503_when_tts_down(self):
        self.lib.tts_up = False
        r = self.c.post("/voices/demo-main/preview", json={"text": "안녕하세요"})
        self.assertEqual(r.status_code, 503)
        self.assertIn("GPT-SoVITS", r.json()["detail"])
        self.assertIn("켜 주세요", r.json()["detail"])
        self.assertEqual(self.lib.previews, [])
        self.assertEqual(self.app.state.voice_tasks.status()["running"], {})

    def test_success_serves_wav(self):
        self.assertEqual(self.c.get("/voices/demo-main/preview.wav").status_code, 404)
        r = self.c.post("/voices/demo-main/preview", json={"text": "안녕하세요"})
        self.assertEqual(r.status_code, 202, r.text)
        self.join("preview")
        self.assertEqual(self.voice_events("preview")[-1]["phase"], "done")
        w = self.c.get(r.json()["url"])
        self.assertEqual(w.status_code, 200)
        self.assertEqual(w.headers["content-type"], "audio/wav")
        self.assertEqual(w.content[:4], b"RIFF")
        self.assertEqual(self.lib.previews, [("demo-main", "안녕하세요")])

    def test_input_checks(self):
        self.assertEqual(self.c.post("/voices/demo-main/preview", json={"text": "  "}).status_code, 422)
        self.assertEqual(self.c.post("/voices/demo-main/preview", json={"text": "가" * 121}).status_code, 422)
        self.assertEqual(self.c.post("/voices/demo-main/preview", json={"text": "안녕", "engine": "xtts"}).status_code, 422)
        self.assertEqual(self.c.post("/voices/nope/preview", json={"text": "안녕"}).status_code, 404)

    def test_preview_error_event(self):
        self.lib.preview = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("합성 실패 흉내"))
        self.assertEqual(self.c.post("/voices/demo-main/preview", json={"text": "안녕"}).status_code, 202)
        self.join("preview")
        self.assertEqual(self.voice_events("preview")[-1]["phase"], "error")


class TestDelete(Base):
    use_voice = "demo-main"

    def test_delete_and_in_use_409(self):
        r = self.c.delete("/voices/demo-main")
        self.assertEqual(r.status_code, 409)
        self.assertIn("채널 기본 보이스", r.json()["detail"])
        self.assertTrue((self.lib.root() / "demo-main" / "profile.json").is_file())
        r = self.c.delete("/voices/demo-narrator")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse((self.lib.root() / "demo-narrator").exists())
        self.assertEqual(self.c.delete("/voices/demo-narrator").status_code, 404)
        self.assertIn(("voice", "deleted"), [(t, f.get("action")) for t, f in self.events])

    def test_delete_removes_preview(self):
        self.c.post("/voices/demo-narrator/preview", json={"text": "안녕"})
        self.join("preview")
        self.assertEqual(self.c.get("/voices/demo-narrator/preview.wav").status_code, 200)
        self.c.delete("/voices/demo-narrator")
        self.assertEqual(self.c.get("/voices/demo-narrator/preview.wav").status_code, 404)


class TestFiles(Base):
    def test_ref_served(self):
        r = self.c.get("/voices/demo-main/ref")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content[:4], b"RIFF")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_confinement(self):
        for bad in ("..", "%2e%2e", "a%2f..%2f..", "UPPER", "demo main", "x" * 80):
            for tail in ("ref", "preview.wav"):
                self.assertIn(self.c.get(f"/voices/{bad}/{tail}").status_code, (404, 405), bad)
        self.assertEqual(self.c.delete("/voices/..").status_code, 404)
        self.assertEqual(self.c.get("/voices/nope/ref").status_code, 404)
        # 프로필이 경로를 가리켜도 보이스 폴더 밖 파일은 내보내지 않는다
        secret = self.tmp / "secret.wav"
        secret.write_bytes(b"RIFFsecret")
        pf = self.lib.root() / "demo-main" / "profile.json"
        prof = json.loads(pf.read_text(encoding="utf-8"))
        prof["ref_wav"] = "../../secret.wav"
        pf.write_text(json.dumps(prof), encoding="utf-8")
        r = self.c.get("/voices/demo-main/ref")  # 파일 이름만 쓰므로 폴더 안에 없으면 404
        self.assertEqual(r.status_code, 404)
        self.assertNotIn(b"secret", r.content)
        prof["ref_wav"] = "missing.wav"
        pf.write_text(json.dumps(prof), encoding="utf-8")
        self.assertEqual(self.c.get("/voices/demo-main/ref").status_code, 404)


if __name__ == "__main__":
    unittest.main()
