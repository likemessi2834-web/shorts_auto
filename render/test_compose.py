"""FFmpeg 멀티 프리셋 렌더러·썸네일 테스트 (T-16, #59).

실행: 저장소 루트에서 `python -m unittest render/test_compose.py`
- 실제 실행: FFmpeg(color·zoompan·overlay·ass 렌더, ffprobe), Pillow 썸네일, studio/jobs·timeline(임시 media 폴더), 스키마 검증.
- 합성 job 2개(채널 2개, 템플릿 3종 전부): discovery-shop = 2초 컬러바 영상(4초 타임라인이라 되감기),
  soldout-item = 영상 소스 없음(채널 프로필 이미지 대체). 음성 = 4초 사인 WAV, alignment = manifest 단어 추정.
- 렌더는 클래스마다 한 번만 하고(draft 4개 + full 1개 + 썸네일 2개) 각 테스트는 결과만 검사한다.
"""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from render import compose, compose_ass, compose_plan as P, templates, voice_align
from render.audio_io import write_wav
from render.common import atomic_write_json, run_cmd

DAY = "2026-12-08"
JOB_SRC, JOB_STILL = f"discovery-shop-{DAY}", f"soldout-item-{DAY}"
DUR = 4.0
LINES = [("ln_01", 0.0, 1.3, "이 디저트 1위 아무도 몰랐다"), ("ln_02", 1.5, 2.2, "3위는 바닐라 푸딩"),
         ("ln_03", 2.3, 3.0, "2위는 초코 케이크"), ("ln_04", 3.1, 3.8, "1위는 크림빵입니다")]


def timeline(job_id):
    lines = [{"id": i, "scene": "sc_01" if i == "ln_01" else "sc_02", "start": s, "end": e, "text": t, "voice": "A"}
             for i, s, e, t in LINES]
    return {"job_id": job_id, "variant": "A", "revision": 0, "aspect_ratio": "9:16", "duration_sec": DUR,
            "voice": {"mode": "single", "voices": {"A": {"role": "main", "profile": "auto:main"}}},
            "scenes": [{"id": "sc_01", "start": 0, "end": 1.5}, {"id": "sc_02", "start": 1.5, "end": DUR}],
            "lines": lines,
            "captions": [{"id": f"cap_{k:02d}", "start": ln["start"], "end": ln["end"], "text": ln["text"],
                          "line": ln["id"]} for k, ln in enumerate(lines, 1)],
            "edits": [
                {"id": "ed_01", "op": "top_caption", "start": 0, "end": DUR, "params": {"text": "아무도 몰랐던 디저트 1위"}},
                {"id": "ed_02", "op": "punch_in", "start": 1.0, "end": 1.6, "target": "sc_01", "params": {"scale_pct": 20}},
                {"id": "ed_03", "op": "motion_card", "start": 1.5, "end": DUR, "target": "sc_02",
                 "params": {"kind": "rank_countdown", "from": 3, "to": 1}},
                {"id": "ed_04", "op": "pause_insert", "start": 2.2, "target": "ln_02", "params": {"duration_sec": 0.1}},
                {"id": "ed_05", "op": "soft_bridge", "start": 3.1, "end": DUR, "target": "sc_02", "params": {}},
                {"id": "ed_06", "op": "keyword_popup", "start": 3.2, "params": {"text": "1위"}},
                {"id": "ed_07", "op": "ducking", "start": 0, "end": DUR, "params": {"gain_db": -14}}],
            "patches": []}


def ffprobe(path):
    out = run_cmd(["ffprobe", "-v", "error", "-show_entries",
                   "stream=codec_type,codec_name,width,height,pix_fmt,sample_rate,r_frame_rate:format=duration,format_name",
                   "-of", "json", path])
    return json.loads(out.decode())


def frame_at(path, t, tmp):
    out = Path(tmp) / f"f_{Path(path).stem}_{t}.png"
    run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", out])
    return np.asarray(Image.open(out).convert("RGB")).astype(int)


class ComposeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="compose-test-")
        cls.tmp = Path(cls._tmp.name)
        cls.index = cls.tmp / "media" / "index.json"
        quiet = lambda *_: None  # noqa: E731
        for job in (JOB_SRC, JOB_STILL):
            P.jobs.create_job(job[:-11], DAY, index=cls.index)
            P.studio_timeline.init_timeline(job, timeline(job), cls.index)
            vdir = P.voice_track.voice_dir(job, cls.index)
            sr = 48000
            write_wav(vdir / "selected.wav", 0.2 * np.sin(2 * np.pi * 440 * np.arange(int(DUR * sr)) / sr), sr)
            entries = [{"id": i, "voice": "A", "text": t, "start": s, "end": e} for i, s, e, t in LINES]
            atomic_write_json(vdir / "alignment.json",
                              voice_align.build_alignment(job, entries, None, "selected.wav", DUR, "manifest"))
        src = P.jobs.element_dir(JOB_SRC, P.SOURCE_EL, cls.index) / "selected.mp4"
        src.parent.mkdir(parents=True, exist_ok=True)
        run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "smptehdbars=s=1280x720:r=30:d=2",
                 "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", src])
        cls.drafts = {}
        for job in (JOB_SRC, JOB_STILL):
            for m in compose.render(job, all_presets=True, draft=True, index=cls.index, log=quiet):
                cls.drafts[(job, m["preset_id"])] = m
        cls.full = compose.render(JOB_SRC, preset_id="white-card", index=cls.index, log=quiet)[0]
        cls.thumbs = {job: compose.thumbs(job, index=cls.index, log=quiet)[0] for job in (JOB_SRC, JOB_STILL)}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def mp4(self, job, pid, draft=True):
        return compose.render_dir(job, self.index, draft) / f"{pid}.mp4"

    def check_video(self, path, w, h):
        info = ffprobe(path)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a = next(s for s in info["streams"] if s["codec_type"] == "audio")
        self.assertEqual((v["width"], v["height"]), (w, h))
        self.assertEqual(v["width"] * 16, v["height"] * 9, "9:16")
        self.assertEqual((v["codec_name"], v["pix_fmt"], v["r_frame_rate"]), ("h264", "yuv420p", "30/1"))
        self.assertEqual((a["codec_name"], a["sample_rate"]), ("aac", "48000"))
        self.assertAlmostEqual(float(info["format"]["duration"]), DUR, delta=0.2)

    def test_every_preset_of_two_channels_draft(self):
        expected = {(JOB_SRC, "white-card"), (JOB_SRC, "teal-night"),
                    (JOB_STILL, "dark-news-yellow"), (JOB_STILL, "amber-alert")}
        self.assertEqual(set(self.drafts), expected)
        self.assertEqual({m["template"] for m in self.drafts.values()}, set(templates.TEMPLATES))
        for (job, pid), m in self.drafts.items():
            with self.subTest(preset=pid):
                self.check_video(self.mp4(job, pid), 540, 960)
                self.assertTrue((compose.render_dir(job, self.index, True) / f"{pid}.json").is_file())
                self.assertTrue(m["draft"])

    def test_full_resolution_render(self):
        path = compose.render_dir(JOB_SRC, self.index) / "white-card.mp4"
        self.check_video(path, 1080, 1920)
        head = path.read_bytes()[:4096]
        self.assertLess(head.find(b"moov"), head.find(b"mdat") if b"mdat" in head else 10 ** 9, "faststart: moov가 앞")
        self.assertEqual(self.full["audio"]["source"], "voice")
        self.assertTrue(self.full["video_source"]["looped"], "2초 소스를 4초 타임라인에 되감아 씀")
        self.assertLessEqual(self.full["video_source"]["max_zoom"], templates.SAFE_CROP_CAP + 1e-6)

    def test_manifest_lists_applied_and_skipped_ops(self):
        m = self.drafts[(JOB_SRC, "white-card")]
        applied = {o["op"] for o in m["ops"]["applied"]}
        skipped = {o["op"]: o["reason"] for o in m["ops"]["skipped"]}
        self.assertEqual(applied, {"top_caption", "punch_in", "motion_card", "pause_insert", "soft_bridge"})
        self.assertEqual(set(skipped), {"keyword_popup", "ducking"})
        self.assertIn("점진 추가", skipped["keyword_popup"])
        self.assertIn("mix.wav 없음", skipped["ducking"])
        card = next(o for o in m["ops"]["applied"] if o["op"] == "motion_card")
        self.assertIn("3위→2위→1위", card["how"])
        self.assertEqual(m["text"]["word_highlight_captions"], 4)
        self.assertEqual(m["direction"]["자막 효과"]["option"], "pop_in_scale_bounce")
        self.assertEqual(self.drafts[(JOB_STILL, "amber-alert")]["video_source"]["kind"], "channel_image")

    def test_layers_visible(self):
        """흰 카드 배경·카드 안 영상·뉴스형 보색 바가 실제 픽셀에 있다."""
        m = self.drafts[(JOB_SRC, "white-card")]
        f = frame_at(self.mp4(JOB_SRC, "white-card"), 0.5, self.tmp)
        self.assertTrue((f[950, 10] > 240).all(), "카드 바깥은 흰 바탕")
        b = m["video_source"]["box_1080"]
        cy, cx = (b["y"] + b["h"] // 2) // 2, (b["x"] + b["w"] // 2) // 2
        self.assertFalse((f[cy - 20:cy + 20, cx - 20:cx + 20] > 240).all(), "카드 안은 영상")
        g = frame_at(self.mp4(JOB_STILL, "dark-news-yellow"), 0.5, self.tmp)
        bar = templates.bar_rect(templates.TEMPLATES["dark-news"],
                                 self.drafts[(JOB_STILL, "dark-news-yellow")]["video_source"]["box_1080"])
        px = g[(bar["y"] + bar["h"] // 2) // 2, 270]
        self.assertTrue(px[0] > 200 and px[1] > 180 and px[2] < 90, f"노랑 보색 바: {px}")

    def test_punch_in_changes_video_layer(self):
        """펀치인 구간(1.0~1.6초)에는 같은 컬러바라도 영상 칸이 확대돼 달라진다."""
        m = self.drafts[(JOB_SRC, "teal-night")]
        b = m["video_source"]["box_1080"]
        y0, y1, x0, x1 = b["y"] // 2 + 4, (b["y"] + b["h"]) // 2 - 4, 4, 536
        path = self.mp4(JOB_SRC, "teal-night")
        before, during = frame_at(path, 0.6, self.tmp), frame_at(path, 1.4, self.tmp)
        self.assertGreater(np.abs(before[y0:y1, x0:x1] - during[y0:y1, x0:x1]).mean(), 5)

    def test_thumbnails(self):
        for job, t in self.thumbs.items():
            with self.subTest(job=job):
                for key, size in (("portrait", (1080, 1920)), ("landscape", (1280, 720))):
                    with Image.open(t[key]) as im:
                        self.assertEqual(im.size, size)
                self.assertEqual(t["title_source"], "상단 캡션")
        self.assertEqual(self.thumbs[JOB_SRC]["frame_source"], "video")
        self.assertAlmostEqual(self.thumbs[JOB_SRC]["frame_at"], 1.2, delta=0.01)
        self.assertEqual(self.thumbs[JOB_STILL]["frame_source"], "channel_image")
        sel = P.jobs.element_dir(JOB_SRC, P.TITLE_EL, self.index) / "selected.json"
        atomic_write_json(sel, {"id": "t1", "text": "편의점 디저트 1위의 비밀"})
        self.addCleanup(lambda: shutil.rmtree(sel.parent))
        out = self.tmp / "thumb_out"
        t = compose.thumbs(JOB_SRC, preset_id="teal-night", out=out, index=self.index, log=lambda *_: None)[0]
        self.assertEqual((t["title"], t["title_source"]), ("편의점 디저트 1위의 비밀", "제목 selected.json"))
        self.assertTrue((out / "teal-night_thumb.png").is_file())

    def test_unknown_template_is_clear_error(self):
        bad = {"preset_id": "glow", "template": "neon-glow", "colors": {"background": "#000000", "title": "#FFFFFF",
               "caption": "#FFFFFF", "accent": "#FFD400"}, "fonts": {"title": "Pretendard-Bold", "body": "Pretendard-Bold"}}
        with self.assertRaises(templates.TemplateError) as cm:
            compose.render_preset(JOB_SRC, bad, draft=True, index=self.index, log=lambda *_: None)
        self.assertIn("neon-glow", str(cm.exception))
        err = io.StringIO()
        with mock.patch.object(compose.P, "presets_for", return_value=[bad]), contextlib.redirect_stderr(err):
            rc = compose.main(["render", JOB_SRC, "--draft", "--index", str(self.index)])
        self.assertEqual(rc, 1)
        self.assertIn("알 수 없는 렌더 템플릿", err.getvalue())

    def test_cli_unknown_preset(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = compose.main(["render", JOB_SRC, "--preset", "nope", "--draft", "--index", str(self.index)])
        self.assertEqual(rc, 1)
        self.assertIn("프리셋 'nope' 없음", err.getvalue())


class PureTest(unittest.TestCase):
    def test_fit_video_safe_crop(self):
        box = templates.TEMPLATES["white-card"]["video"]
        wide = templates.fit_video(3840, 1080, box, extra_zoom=1.24)  # 32:9 → h_min 맞추려면 2.0x 필요
        self.assertTrue(wide["capped"])
        self.assertLessEqual(wide["max_zoom"], templates.SAFE_CROP_CAP + 1e-3)
        self.assertLess(wide["h"], box["h_min"])
        tall = templates.fit_video(1080, 1920, box)
        self.assertEqual((tall["base_zoom"], tall["h"], tall["crop_w"]), (1.0, box["h_max"], 1080))
        hd = templates.fit_video(1920, 1080, box)
        self.assertEqual((hd["base_zoom"], hd["h"]), (1.0, 540))

    def test_punch_clamped_to_cap(self):
        plan = {"punches": [{"start": 1.0, "end": 1.5, "pct": 90}]}
        z, extra, notes = compose.zoom_motion(plan, [2.0], False)
        self.assertLessEqual(extra, templates.SAFE_CROP_CAP + 1e-6)
        self.assertTrue(notes and "Safe Crop" in notes[0])
        self.assertIn("sin(PI", z)

    def test_rank_countdown_follows_lines_and_ass_escape(self):
        tl = timeline(JOB_SRC)
        cards = P.card_events(tl["edits"][2], tl)
        self.assertEqual([(c["text"], c["start"]) for c in cards], [("3위", 1.5), ("2위", 2.3), ("1위", 3.1)])
        self.assertEqual(compose_ass.esc("a{b}\\N"), "a｛b｝＼N")
        self.assertEqual(compose_ass.ts(61.234), "0:01:01.23")


if __name__ == "__main__":
    unittest.main()
