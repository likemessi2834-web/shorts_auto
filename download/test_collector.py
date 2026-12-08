"""collector 순수 함수 테스트 (네트워크·API 키 없음). 실행: python download/test_collector.py"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collector as C  # noqa: E402


class PureHelpers(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(C.parse_iso8601_duration("PT1M30S"), 90.0)
        self.assertEqual(C.parse_iso8601_duration("PT1H2M3S"), 3723.0)
        self.assertEqual(C.parse_iso8601_duration("PT45S"), 45.0)
        self.assertEqual(C.parse_iso8601_duration(""), 0.0)
        self.assertEqual(C.parse_iso8601_duration("garbage"), 0.0)

    def test_parse_utc(self):
        d = C.parse_utc("2026-01-02T03:04:05Z")
        self.assertEqual((d.year, d.hour, d.utcoffset().total_seconds()), (2026, 3, 0))
        self.assertIsNone(C.parse_utc("not a date"))

    def test_hangul_ratio(self):
        self.assertEqual(C.hangul_ratio("가나다"), 1.0)
        self.assertEqual(C.hangul_ratio("abc"), 0.0)
        self.assertEqual(C.hangul_ratio("가a"), 0.5)
        self.assertEqual(C.hangul_ratio("123 !"), 0.0)

    def test_extract_urls(self):
        text = "구매 https://example.com/a?x=1 그리고 https://youtu.be/abc 와 (https://shop.kr/p)"
        self.assertEqual(C.extract_urls(text), ["https://example.com/a?x=1", "https://shop.kr/p"])
        self.assertEqual(C.extract_urls(""), [])

    def test_classify_c05(self):
        cat, why = C.classify_c05("그냥 설명", "")
        self.assertEqual(cat, "GENERAL")
        cat, why = C.classify_c05("쿠팡 파트너스 활동", "")
        self.assertEqual(cat, "SHOP")
        self.assertIn("설명란", why)
        cat, why = C.classify_c05("", "링크 확인 https://shop.kr/x")
        self.assertEqual(cat, "SHOP")
        self.assertIn("고정댓글", why)
        cat, _ = C.classify_c05("구독 https://goo.gl/abc", "")
        self.assertEqual(cat, "GENERAL")


class ScoutNames(unittest.TestCase):
    def test_scout_names_exist(self):
        src = (Path(__file__).resolve().parent / "yt_outlier_scout.py").read_text(encoding="utf-8")
        names = set(re.findall(r"\bC\.(\w+)", src))
        self.assertTrue(names)
        for n in sorted(names):
            self.assertTrue(hasattr(C, n), f"collector.{n} missing")

    def test_main_names(self):
        for n in ("main", "run_all", "run_daily_snapshot", "discover_channels", "find_candidates", "add_channel",
                  "scan_channel_via_api", "say", "QuotaStop", "units_today", "STATS", "DAILY_UNIT_LIMIT",
                  "load_keywords", "is_korean_channel", "learned_ids", "load_rules", "fetch_top_comment"):
            self.assertTrue(hasattr(C, n), n)

    def test_shared_state(self):
        # 분리 후에는 collector가 yt_api와 같은 _USE 객체를 공유해야 한다(분리 전에는 collector 자신).
        owner = sys.modules.get("yt_api", C)
        self.assertIs(C._USE, owner._USE)
        self.assertIs(C.STATS, getattr(sys.modules.get("channel_scan"), "STATS", C.STATS))


if __name__ == "__main__":
    unittest.main(verbosity=2)
