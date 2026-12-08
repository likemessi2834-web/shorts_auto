"""소재 수집기 테스트 (네트워크·API 키·yt-dlp 없음). 실행: python -m unittest download/test_materials.py"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402
import materials  # noqa: E402
from sources import capture, common, creator_advisor, manual, news_rss, ytdlp  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
FIELDS = {"id", "source", "title", "url", "keywords", "collected_at", "raw"}


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def assert_format(tc: unittest.TestCase, c: dict):
    tc.assertEqual(set(c), FIELDS)
    tc.assertIsInstance(c["keywords"], list)
    tc.assertIsInstance(c["raw"], dict)
    tc.assertTrue(c["id"] and c["title"] is not None)


class NewsRss(unittest.TestCase):
    def test_parse(self):
        cs = news_rss.parse_rss(fx("news_rss.xml"))
        self.assertEqual(len(cs), 3)
        for c in cs:
            assert_format(self, c)
        self.assertEqual(cs[0]["title"], "\"월 30만원으로 1억 만든다?\" 직장인 재테크 열풍")  # 매체 접미사 제거
        p0, p1, p2 = (c["raw"]["title_patterns"] for c in cs)
        self.assertTrue(p0["has_number"] and p0["has_quote"])
        self.assertTrue(p1["ends_exclaim"])
        self.assertFalse(p2["ends_question"])
        self.assertEqual(p2["length_no_space"], len("올겨울한파언제까지이어지나"))

    def test_collect_with_fake_fetch_and_failure(self):
        def fetch(url, **_):
            if "bad" in url:
                raise OSError("down")
            return fx("news_rss.xml")
        cs, skip = news_rss.collect(urls=["http://ok", "http://bad"], fetch=fetch)
        self.assertIsNone(skip)
        self.assertEqual(len(cs), 3)
        cs, skip = news_rss.collect(urls=["http://bad"], fetch=fetch)
        self.assertEqual(cs, [])
        self.assertIn("실패", skip)


class Capture(unittest.TestCase):
    def _img(self, d: str) -> Path:
        p = Path(d) / "datalab.png"
        p.write_bytes(b"\x89PNG\r\n\x1a\n")  # 내용은 쓰지 않음(Claude 호출을 가짜로 바꿈)
        return p

    def test_capture_to_candidates(self):
        seen = {}

        def call(**kw):
            seen.update(kw)
            return {"period": "2026-11-08~2026-12-08", "items": [
                {"keyword": "손난로", "rank": 1, "metric": "+340%", "note": None},
                {"keyword": "손난로", "rank": 1, "metric": None, "note": None},
                {"keyword": "  ", "rank": None, "metric": None, "note": None},
                {"keyword": "에어 프라이어", "rank": 2, "metric": None, "note": "급상승"}]}
        with tempfile.TemporaryDirectory() as d:
            img = self._img(d)
            cs, skip = capture.import_captures([img], "datalab", call=call)
        self.assertIsNone(skip)
        self.assertEqual([c["title"] for c in cs], ["손난로", "에어 프라이어"])
        for c in cs:
            assert_format(self, c)
            self.assertEqual((c["source"], c["raw"]["via"]), ("naver_datalab", "capture"))
        self.assertEqual(cs[0]["raw"]["metric"], "+340%")
        self.assertEqual(seen["images"], [img])
        self.assertIn("지어내지", seen["system"])

    def test_bad_kind_missing_file_and_empty(self):
        self.assertIn("kind", capture.import_captures([Path("x.png")], "news")[1])
        self.assertIn("파일 없음", capture.import_captures([Path("/nope/x.png")], "advisor")[1])
        with tempfile.TemporaryDirectory() as d:
            cs, skip = capture.import_captures([self._img(d)], "advisor", call=lambda **k: {"period": None, "items": []})
        self.assertEqual((cs, "캡처에서 읽은 키워드가 없음"), (cs, skip))
        self.assertEqual(cs, [])

    def test_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            p.write_text("NEWS_RSS_URLS=https://a,https://b\n# c\nOTHER='xyz'\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                env = common.load_env(p)
        self.assertEqual((env["NEWS_RSS_URLS"], env["OTHER"]), ("https://a,https://b", "xyz"))


class Advisor(unittest.TestCase):
    def test_parse_text(self):
        cs = creator_advisor.parse_text(fx("advisor_paste.txt"))
        self.assertEqual([c["title"] for c in cs], ["겨울 캠핑 난로", "에어프라이어 감자튀김", "전기장판 추천", "롱패딩 세탁법"])
        self.assertEqual(cs[0]["raw"]["metric"], "+120%")
        self.assertIsNone(cs[2]["raw"]["metric"])
        for c in cs:
            assert_format(self, c)

    def test_csv_and_file(self):
        csv_text = "순위,키워드,검색량\n1,겨울 이불,900\n2,전기요,700\n"
        self.assertEqual([c["title"] for c in creator_advisor.parse_csv(csv_text)], ["겨울 이불", "전기요"])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "kw.csv"
            p.write_text(csv_text, encoding="utf-8")
            cs, skip = creator_advisor.import_file(p)
            self.assertEqual((len(cs), skip), (2, None))
            self.assertIn("파일 없음", creator_advisor.import_file(Path(d) / "none.txt")[1])


class Ytdlp(unittest.TestCase):
    def test_build_command_and_id(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        self.assertEqual(ytdlp.video_id(url), "dQw4w9WgXcQ")
        self.assertEqual(ytdlp.video_id("https://youtu.be/dQw4w9WgXcQ?t=3"), "dQw4w9WgXcQ")
        cmd = ytdlp.build_command(url, Path("/x/y"))
        self.assertEqual(cmd[0], "yt-dlp")
        self.assertEqual(cmd[-1], url)
        for flag in ("--write-subs", "--write-info-json", "--no-playlist", "--merge-output-format"):
            self.assertIn(flag, cmd)
        self.assertIn(str(Path("/x/y") / "%(id)s.%(ext)s"), cmd)

    def test_missing_binary_skips(self):
        cs, skip = ytdlp.collect(url="https://youtu.be/dQw4w9WgXcQ", which=lambda _: None,
                                 run=lambda *a, **k: self.fail("호출되면 안 됨"))
        self.assertEqual((cs, skip), ([], "yt-dlp 미설치"))

    def test_collect_with_fake_run(self):
        with tempfile.TemporaryDirectory() as d:
            def run(cmd, **_):
                out = Path(cmd[cmd.index("-o") + 1]).parent
                (out / "dQw4w9WgXcQ.info.json").write_text(fx("ytdlp_info.json"), encoding="utf-8")
                return mock.Mock(returncode=0)
            cs, skip = ytdlp.collect(url="https://youtu.be/dQw4w9WgXcQ", root=Path(d), run=run, which=lambda _: "/bin/yt-dlp")
            self.assertIsNone(skip)
            assert_format(self, cs[0])
            self.assertEqual(cs[0]["raw"]["subtitle_langs"], ["en", "ko"])
            cs, skip = ytdlp.collect(url="https://youtu.be/dQw4w9WgXcQ", root=Path(d),
                                     run=lambda *a, **k: mock.Mock(returncode=1), which=lambda _: "x")
            self.assertIn("실패", skip)


class Manual(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(manual.from_input("https://www.youtube.com/watch?v=abc")["raw"]["kind"], "video_url")
        self.assertEqual(manual.from_input("https://news.example.com/a/1")["raw"]["kind"], "article_url")
        c = manual.from_input("겨울 난방비 절약 쇼츠 만들어줘")
        self.assertEqual(c["raw"]["kind"], "command")
        assert_format(self, c)
        with self.assertRaises(ValueError):
            manual.from_input("  ")


class Inbox(unittest.TestCase):
    def test_merge_dedup_idempotent_atomic(self):
        cs = news_rss.parse_rss(fx("news_rss.xml"))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "inbox.json"
            self.assertEqual(inbox.merge(cs, p), (3, 0))
            self.assertEqual(inbox.merge(cs, p), (0, 3))
            self.assertEqual(len(inbox.load(p)["items"]), 3)
            self.assertEqual(os.listdir(p.parent), ["inbox.json"])  # 임시 파일 없음
            with mock.patch("os.replace", side_effect=OSError("fail")):
                with self.assertRaises(OSError):
                    inbox.merge([manual.from_input("새 명령")], p)
            self.assertEqual(os.listdir(p.parent), ["inbox.json"])  # 실패해도 정리됨
            self.assertEqual(len(inbox.load(p)["items"]), 3)  # 기존 파일 보존


class Cli(unittest.TestCase):
    def test_help_exits_zero(self):
        for argv in (["--help"], ["collect", "--help"]):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                materials.main(argv)
            self.assertEqual(cm.exception.code, 0)

    def test_collect_continues_after_skip_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "inbox.json"
            boom = mock.Mock(side_effect=RuntimeError("x"))
            ok = mock.Mock(return_value=(news_rss.parse_rss(fx("news_rss.xml")), None))
            skip = mock.Mock(return_value=([], "yt-dlp 미설치"))
            with mock.patch.dict(materials.COLLECTORS, {"ytdlp": skip, "boom": boom, "news_rss": ok}):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    added = materials.run_collect(["ytdlp", "boom", "nope", "news_rss"], p, [])
            self.assertEqual(added, 3)
            out = buf.getvalue()
            self.assertIn("[건너뜀] ytdlp", out)
            self.assertIn("[실패] boom", out)
            self.assertIn("알 수 없는 소스", out)

    def test_add_url_import_list(self):
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d) / "inbox.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(materials.main(["add-url", "https://news.example.com/a", "--inbox", p]), 0)
                self.assertEqual(materials.main(["import-advisor", str(FIX / "advisor_paste.txt"), "--inbox", p]), 0)
                self.assertEqual(materials.main(["list", "--inbox", p]), 0)
            self.assertIn("총 5건", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
