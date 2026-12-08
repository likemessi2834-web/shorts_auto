"""yt_publisher 순수 함수·CLI 테스트 (브라우저·네트워크 없음). 실행: python skills/youtube-publisher/test_yt_publisher.py"""
import datetime as dt
import importlib
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_MODULES = []
for _n in ("yt_publisher", "browser", "setup_channel", "publish", "comment_metrics"):
    try:
        _MODULES.append(importlib.import_module(_n))
    except ImportError:
        pass


def fn(name):
    """분리 전후 모두 동작하도록, 존재하는 모듈에서 이름을 찾는다."""
    for m in _MODULES:
        if hasattr(m, name):
            return getattr(m, name)
    raise AttributeError(name)


FAKE_STUDIO = """채널 분석
주요 측정항목
조회수
1.2천
시청 시간(단위: 시간)
3.5
구독자 수
12
48시간 조회수
1,500
72
%
계속 시청함
좋아요
게시 이후
34
"""


class Helpers(unittest.TestCase):
    def test_num(self):
        num = fn("num")
        self.assertEqual(num("조회수 1,234회", "조회수"), 1234.0)
        self.assertEqual(num("조회수 1.5천", "조회수"), 1500.0)
        self.assertEqual(num("조회수 2만", "조회수"), 20000.0)
        self.assertIsNone(num("없음", "조회수"))

    def test_ampm_kr_date(self):
        self.assertEqual(fn("ampm")("00:05"), "오전 12:05")
        self.assertEqual(fn("ampm")("14:00"), "오후 2:00")
        self.assertEqual(fn("ampm")("12:30"), "오후 12:30")
        self.assertEqual(fn("kr_date")(dt.date(2026, 12, 8)), "2026. 12. 8.")

    def test_pin_mark(self):
        pm = fn("pin_mark")
        self.assertEqual(pm("🔥 안녕하세요 구매 링크\n두번째 줄"), "안녕하세요 구매 링크")
        self.assertLessEqual(len(pm("가" * 100)), 24)

    def test_parse_studio_overview(self):
        r = fn("parse_studio_overview")(FAKE_STUDIO)
        self.assertEqual(r["views"], 1200.0)
        self.assertEqual(r["watch_hours"], 3.5)
        self.assertEqual(r["subs_gained"], 12.0)
        self.assertEqual(r["views_48h"], 1500.0)
        self.assertIsNone(r["avg_view_duration_pct"])

    def test_load_account(self):
        a = fn("load_account")("ch1_story")
        self.assertEqual(a["account_code"], "ch1_story")
        self.assertIn("youtube", a)

    def test_root(self):
        self.assertTrue((fn("ROOT") / "config" / "accounts.json").is_file())


class Cli(unittest.TestCase):
    def test_help(self):
        p = subprocess.run([sys.executable, str(HERE / "yt_publisher.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("publish", p.stdout)
        self.assertIn("--wait-comment", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
