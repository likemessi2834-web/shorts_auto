"""채널 정본·프리셋 로드 검사: python -m unittest config/test_channels.py"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import channels_loader as C  # noqa: E402

EXPECTED = {"discovery-shop": "ch1_story", "pro-secret-item": "ch2_pro",
            "soldout-item": "ch3_fomo", "inside-story-shop": "ch4_mix"}


def _with(mutate) -> Path:
    data = json.loads(C.CHANNELS.read_text(encoding="utf-8"))
    mutate(data)
    f = Path(tempfile.mkdtemp()) / "channels.json"
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return f


class ChannelsTest(unittest.TestCase):
    def test_four_existing_channels_load(self):
        chans = C.load_channels()
        self.assertEqual({c["channel_name"]: c["account_code"] for c in chans}, EXPECTED)

    def test_every_preset_loads(self):
        for ch in C.load_channels():
            self.assertTrue(2 <= len(ch["presets"]) <= 4)
            for p in ch["presets"]:
                got = C.get_preset(ch["channel_name"], p["preset_id"])
                self.assertIn("accent", got["colors"])
                self.assertTrue(got["template"] and got["fonts"]["title"])

    def test_default_preset_and_defaults_merge(self):
        ch = C.get_channel("discovery-shop")
        self.assertEqual(C.get_preset("discovery-shop")["preset_id"], ch["default_preset"])
        self.assertEqual(ch["ratio"], {"views": 0.65, "shopping": 0.35})
        self.assertEqual(ch["voice"]["mode"], "single")
        self.assertEqual(ch["youtube"]["handle"], "@발견상점-h7j5m")

    def test_fonts_exist_in_render_assets(self):
        fonts = Path(__file__).resolve().parent.parent / "render" / "assets" / "fonts"
        for ch in C.load_channels():
            for p in ch["presets"]:
                for f in p["fonts"].values():
                    self.assertTrue((fonts / f"{f}.otf").exists(), f)

    def test_rejects_bad_name(self):
        f = _with(lambda d: d["channels"][0].update(channel_name="Discovery_Shop"))
        with self.assertRaises(C.ChannelConfigError):
            C.load_channels(channels=f)

    def test_rejects_too_many_presets(self):
        def m(d):
            p = d["channels"][3]["presets"]
            p.append(dict(copy.deepcopy(p[0]), preset_id="extra"))
        with self.assertRaises(C.ChannelConfigError):
            C.load_channels(channels=_with(m))

    def test_rejects_unknown_account_and_bad_color(self):
        f = _with(lambda d: d["channels"][1].update(account_code="ch9_none"))
        with self.assertRaises(C.ChannelConfigError):
            C.load_channels(channels=f)
        f = _with(lambda d: d["channels"][0]["presets"][0]["colors"].update(accent="yellow"))
        with self.assertRaises(C.ChannelConfigError):
            C.load_channels(channels=f)


if __name__ == "__main__":
    unittest.main()
