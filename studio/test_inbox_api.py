"""채널 스위처·소재 인박스 API 검사 (T-19, #94). Claude는 가짜 호출자, media·설정은 임시 폴더.

실행: 저장소 루트에서 `python -m unittest studio/test_inbox_api.py`
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captures  # noqa: E402
import server  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
SENTINEL = "SENTINEL-SECRET-CHANNEL-ID-UCzzzz"


def preset(pid, template="white-card"):
    return {"preset_id": pid, "label": pid, "template": template,
            "colors": {"background": "#FFFFFF", "title": "#111111", "caption": "#FFFFFF", "accent": "#FFD400"},
            "fonts": {"title": "Pretendard-Bold", "body": "Pretendard-Bold"}}


class FakeCaller:
    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.calls = items, fail, []

    def __call__(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("api down")
        return {"period": "2026-12", "items": self.items if self.items is not None else [
            {"keyword": "에어프라이어", "rank": 1, "metric": "+30%", "note": None},
            {"keyword": "겨울 간식", "rank": 2, "metric": None, "note": None}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "channels.json").write_text(json.dumps({
            "defaults": {"ratio": {"views": 0.65, "shopping": 0.35}, "voice": {"mode": "single", "main": None, "narration": None}},
            "channels": [
                {"channel_name": "alpha-ch", "display_name": "알파", "account_code": "acc_a",
                 "default_preset": "p1", "presets": [preset("p1"), preset("p2", "dark-wide")]},
                {"channel_name": "beta-ch", "display_name": "베타", "account_code": "acc_b",
                 "default_preset": "q1", "presets": [preset("q1"), preset("q2")]}]}, ensure_ascii=False), encoding="utf-8")
        (self.tmp / "accounts.json").write_text(json.dumps({"accounts": [
            {"account_code": "acc_a", "youtube": {"channel_id": SENTINEL}},
            {"account_code": "acc_b", "youtube": {"channel_id": SENTINEL + "2"}}]}), encoding="utf-8")
        self.caller = FakeCaller()
        self.index = self.tmp / "media" / "index.json"
        self.app = server.create_app(index=self.index, caller=self.caller, channel_paths={
            "channels": self.tmp / "channels.json", "accounts": self.tmp / "accounts.json"})
        self.c = TestClient(self.app, base_url="http://127.0.0.1")
        self.events = []
        publish = self.app.state.bus.publish
        self.app.state.bus.publish = lambda *a, **k: self.events.append(publish(*a, **k)) or self.events[-1]

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def req(self, method, url, status=200, **kw):
        r = self.c.request(method, url, **kw)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def upload(self, files, status=200, kind="datalab"):
        return self.req("post", "/inbox/captures", status, data={"kind": kind},
                        files=[("files", f) for f in files])


class ChannelTest(Base):
    def test_channels_whitelist_and_no_accounts_leak(self):
        for url in ("/channels", "/channels/alpha-ch/presets", "/studio/selection"):
            text = self.c.get(url).text
            self.assertNotIn(SENTINEL, text)
            self.assertNotIn("acc_a", text)
            self.assertNotIn("youtube", text)
        chs = self.req("get", "/channels")
        self.assertEqual([c["channel_name"] for c in chs], ["alpha-ch", "beta-ch"])
        self.assertEqual(set(chs[0]), {"channel_name", "display_name", "default_preset", "voice", "ratio", "presets"})
        self.assertEqual(set(chs[0]["presets"][0]), {"id", "label", "template", "colors", "fonts"})
        self.assertEqual(chs[0]["ratio"], {"views": 0.65, "shopping": 0.35})

    def test_presets_and_unknown_channel(self):
        out = self.req("get", "/channels/beta-ch/presets")
        self.assertEqual([p["id"] for p in out["presets"]], ["q1", "q2"])
        self.req("get", "/channels/nope/presets", 404)

    def test_selection_default_put_persist_event(self):
        self.assertEqual(self.req("get", "/studio/selection"),
                         {"channel": "alpha-ch", "preset": "p1", "saved": False})
        out = self.req("put", "/studio/selection", json={"channel": "beta-ch", "preset": "q2"})
        self.assertEqual((out["channel"], out["preset"]), ("beta-ch", "q2"))
        self.assertEqual(self.events[-1]["type"], "selection")
        # 새 앱(재시작)도 파일에서 읽는다
        app2 = server.create_app(index=self.index, channel_paths=self.app.state.channel_paths)
        with TestClient(app2, base_url="http://127.0.0.1") as c2:
            self.assertEqual(c2.get("/studio/selection").json()["preset"], "q2")
        self.assertTrue((self.tmp / "media" / "studio_state.json").exists())
        # 프리셋 생략 → 기본
        self.assertEqual(self.req("put", "/studio/selection", json={"channel": "alpha-ch"})["preset"], "p1")

    def test_selection_bad_values(self):
        self.req("put", "/studio/selection", 422, json={"channel": "alpha-ch", "preset": "q1"})
        self.req("put", "/studio/selection", 404, json={"channel": "zzz"})
        self.req("put", "/studio/selection", 422, json={})
        self.assertFalse(self.events)

    def test_stale_saved_selection_falls_back(self):
        (self.tmp / "media").mkdir()
        (self.tmp / "media" / "studio_state.json").write_text(
            json.dumps({"selection": {"channel": "gone", "preset": "x"}}), encoding="utf-8")
        self.assertEqual(self.req("get", "/studio/selection")["channel"], "alpha-ch")


class InboxTest(Base):
    def test_empty_and_news_placeholder(self):
        self.assertEqual(self.req("get", "/inbox")["count"], 0)
        news = self.req("get", "/inbox/news")
        self.assertFalse(news["enabled"])
        self.assertIn("T-23", news["note"])

    def test_capture_to_cards_dedupe_filter_event(self):
        out = self.upload([("a.png", PNG, "image/png")])
        self.assertEqual((out["added"], out["duplicate"]), (2, 0))
        self.assertEqual({c["source"] for c in out["cards"]}, {"naver_datalab"})
        self.assertEqual(self.events[-1]["type"], "inbox")
        self.assertEqual(len(self.caller.calls), 1)
        self.assertTrue((self.tmp / "media" / out["saved"][0]["path"]).exists())
        self.assertTrue(out["saved"][0]["path"].startswith("inbox/captures/"))
        again = self.upload([("a.png", PNG, "image/png")])
        self.assertEqual((again["added"], again["duplicate"]), (0, 2))
        n_events = len(self.events)
        self.upload([("a.png", PNG, "image/png")])
        self.assertEqual(len(self.events), n_events)  # 추가 없으면 알림 없음
        self.upload([("b.png", PNG + b"1", "image/png")], kind="advisor")
        inbox = self.req("get", "/inbox")
        self.assertEqual(inbox["count"], 4)
        self.assertEqual(inbox["sources"], {"naver_datalab": 2, "creator_advisor": 2})
        self.assertEqual(self.req("get", "/inbox?source=creator_advisor")["count"], 2)
        self.assertEqual(self.req("get", "/inbox?q=간식")["count"], 2)
        self.assertEqual(self.req("get", "/inbox?limit=1")["count"], 1)

    def test_capture_limits_and_validation(self):
        self.upload([("a.txt", PNG, "text/plain")], 422)
        self.upload([("a.png", b"not a png", "image/png")], 422)
        self.upload([("a.png", b"", "image/png")], 422)
        self.upload([("big.png", PNG + b"\x00" * captures.MAX_BYTES, "image/png")], 413)
        self.upload([("a%d.png" % i, PNG + bytes([i]), "image/png") for i in range(captures.MAX_FILES + 1)], 422)
        self.upload([("a.png", PNG, "image/png")], 422, kind="bogus")
        self.assertEqual(self.caller.calls, [])
        self.assertFalse((self.tmp / "media" / "inbox" / "captures").exists())  # 하나라도 틀리면 저장 없음
        self.assertEqual(self.req("get", "/inbox")["count"], 0)

    def test_capture_nothing_read_and_caller_failure(self):
        self.caller.items = []
        out = self.upload([("a.png", PNG, "image/png")])
        self.assertEqual(out["added"], 0)
        self.assertIn("키워드가 없음", out["skipped_reason"])
        self.caller.fail = True
        self.upload([("a.png", PNG, "image/png")], 502)

    def test_input_url_and_command_dedupe(self):
        out = self.req("post", "/inbox/input", json={"text": " https://www.youtube.com/watch?v=abc "})
        self.assertEqual((out["added"], out["duplicate"]), (1, 0))
        self.assertEqual(out["cards"][0]["source"], "manual")
        self.assertEqual(out["cards"][0]["raw"]["kind"], "video_url")
        dup = self.req("post", "/inbox/input", json={"text": "https://www.youtube.com/watch?v=abc"})
        self.assertEqual((dup["added"], dup["duplicate"]), (0, 1))
        cmd = self.req("post", "/inbox/input", json={"text": "겨울철 난방비 줄이는 법 만들어줘"})
        self.assertEqual(cmd["cards"][0]["raw"]["kind"], "command")
        self.assertEqual(self.req("get", "/inbox")["count"], 2)
        self.req("post", "/inbox/input", 422, json={"text": "   "})

    def test_openapi_lists_routes(self):
        paths = self.req("get", "/openapi.json")["paths"]
        for p in ("/channels", "/channels/{name}/presets", "/studio/selection", "/inbox", "/inbox/captures",
                  "/inbox/input", "/inbox/news"):
            self.assertIn(p, paths)


if __name__ == "__main__":
    unittest.main()
