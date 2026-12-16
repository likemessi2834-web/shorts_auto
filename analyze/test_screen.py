"""analyze/screen.py 테스트 (#110): 합성 프레임으로 루프·상하 분할·줌 리플레이·빨강 글자 후보와 pipeline 병합.

실행: 저장소 루트에서 `python -m unittest analyze.test_screen`
FFmpeg 디코드(frames_array)만 실제 영상(lavfi testsrc)으로 확인하고 나머지는 numpy 배열을 직접 만든다.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from analyze import ffmpeg_tool, pipeline, screen

H, W = screen.FRAME_H, screen.FRAME_W
RNG = np.random.default_rng(3)


def texture(seed, lo=0, hi=255):
    """블러 처리한 난수 무늬(장면 하나). 장면마다 seed가 다르다."""
    r = np.random.default_rng(seed)
    img = cv2.GaussianBlur(r.random((H, W)).astype(np.float32), (0, 0), 3)
    img = (img - img.min()) / (img.max() - img.min())
    return (lo + img * (hi - lo)).astype(np.uint8)


def noisy(img, amp=3):
    return np.clip(img.astype(np.int16) + RNG.integers(-amp, amp + 1, img.shape), 0, 255).astype(np.uint8)


class LoopTest(unittest.TestCase):
    def gray(self, last_seed):
        a, b = texture(1), texture(last_seed)
        return np.stack([noisy(a) for _ in range(3)] + [noisy(texture(9)) for _ in range(24)]
                        + [noisy(b) for _ in range(3)])

    def test_same_ends_with_continuous_audio_is_loop(self):
        note = screen.detect_loop(self.gray(1), 3.0, db=(-20.0, -24.0))
        self.assertEqual(note["tags"], ["loop"])
        self.assertAlmostEqual(note["start"], 2.7)

    def test_different_ends_not_loop(self):
        self.assertIsNone(screen.detect_loop(self.gray(2), 3.0, db=(-20.0, -24.0)))

    def test_audio_gap_or_silence_blocks_loop(self):
        g = self.gray(1)
        self.assertIsNone(screen.detect_loop(g, 3.0, db=(-12.0, -28.0)))  # 음량 차 > 8dB
        self.assertIsNone(screen.detect_loop(g, 3.0, db=(-20.0, -80.0)))  # 끝이 무음
        self.assertIsNotNone(screen.detect_loop(g, 3.0, db=None))  # 오디오 없으면 화면만 판단


class SplitTest(unittest.TestCase):
    def frames(self, n=80, split=(20, 60), y=125, top_static=False):
        out = []
        for i in range(n):
            f = RNG.integers(100, 160, (H, W)).astype(np.uint8)
            if split[0] <= i < split[1]:
                f[:y] = RNG.integers(20, 60, (y, W))
                f[y:] = RNG.integers(190, 240, (H - y, W))
                if top_static:
                    f[:y] = 30
            out.append(f)
        return np.stack(out)

    def test_split_range_found(self):
        notes = screen.detect_split_h(self.frames(), 8.0)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["tags"], ["layout:split_h"])
        self.assertLessEqual(abs(notes[0]["start"] - 2.0), 0.3)
        self.assertLessEqual(abs(notes[0]["end"] - 6.0), 0.3)

    def test_letterbox_with_static_margin_is_not_split(self):
        self.assertEqual(screen.detect_split_h(self.frames(top_static=True), 8.0), [])

    def test_short_boundary_is_not_split(self):
        self.assertEqual(screen.detect_split_h(self.frames(split=(20, 30)), 8.0), [])


class ZoomTest(unittest.TestCase):
    def zoom(self, img, s):
        h, w = img.shape
        ch, cw = int(h / s), int(w / s)
        r0, c0 = (h - ch) // 2, (w - cw) // 2
        return cv2.resize(img[r0:r0 + ch, c0:c0 + cw], (w, h), interpolation=cv2.INTER_CUBIC)

    def frames(self, s):
        a, b = texture(11), texture(12)
        return np.stack([noisy(a) for _ in range(10)] + [noisy(self.zoom(a, s)) for _ in range(8)]
                        + [noisy(b) for _ in range(10)])

    def test_enlarged_cut_is_zoom_replay(self):
        v = screen.detect_zoom_replay(self.frames(2.5), 2.8)
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]["element"], "zoom_replay")
        self.assertAlmostEqual(v[0]["start"], 1.0)
        self.assertAlmostEqual(v[0]["end"], 1.8)  # 다음 컷

    def test_small_scale_and_unrelated_cut_are_not(self):
        self.assertEqual(screen.detect_zoom_replay(self.frames(1.3), 2.8), [])
        a, b = texture(21), texture(22)
        unrelated = np.stack([noisy(a) for _ in range(10)] + [noisy(b) for _ in range(10)])
        self.assertEqual(screen.detect_zoom_replay(unrelated, 2.0), [])


class RedTextTest(unittest.TestCase):
    def frames(self, solid=False, n=40, span=(10, 25)):
        out = []
        for i in range(n):
            f = np.full((H, W, 3), 90, np.uint8)
            if span[0] <= i < span[1]:
                if solid:
                    cv2.rectangle(f, (30, 120), (150, 200), (255, 0, 0), -1)
                else:
                    cv2.putText(f, "WOW", (20, 170), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 0, 0), 2)
            out.append(f)
        return np.stack(out)

    def test_thin_red_strokes_are_candidate(self):
        notes = screen.detect_red_text(self.frames())
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["tags"], ["red_text_candidate"])
        self.assertAlmostEqual(notes[0]["start"], 1.0)
        self.assertAlmostEqual(notes[0]["end"], 2.5)

    def test_solid_red_block_and_no_red_are_not(self):
        self.assertEqual(screen.detect_red_text(self.frames(solid=True)), [])
        self.assertEqual(screen.detect_red_text(self.frames(span=(0, 0))), [])

    def test_spread_vertical_and_edge_red_are_not(self):  # #118: 음식·후미등처럼 세로로 퍼진 빨강, 화면 끝에 걸친 빨강
        spread = np.full((20, H, W, 3), 90, np.uint8)
        for k in range(0, 100, 20):  # 세로로 넓게 흩어진 가는 빨강 선들
            spread[:, 70 + k:72 + k, 70:76] = (255, 0, 0)
        self.assertEqual(screen.detect_red_text(spread), [])
        edge = np.full((20, H, W, 3), 90, np.uint8)
        edge[:, 160:176, 2:6] = (255, 0, 0)  # x≈4, 가는 세로 획
        self.assertEqual(screen.detect_red_text(edge), [])


class RunAndPipelineTest(unittest.TestCase):
    def test_run_combines_detectors(self):
        rgb = RedTextTest().frames()
        with mock.patch.object(ffmpeg_tool, "frames_array", return_value=rgb), \
                mock.patch.object(screen, "_edge_db", return_value=None):
            r = screen.run("x.mp4", ".", duration=4.0)
        self.assertIn("red_text_candidate", [n["tags"][0] for n in r["visual_notes"]])
        self.assertEqual(r["variations"], [])

    def test_available_reports_tool(self):
        ok, reason = screen.available()
        self.assertIsInstance(ok, bool)
        self.assertTrue(reason)

    def test_apply_screen_uses_screen_when_vision_skipped_and_merges_when_ran(self):
        sr = {"visual_notes": [{"start": 5.0, "note": "n", "tags": ["loop"]}],
              "variations": [{"element": "zoom_replay", "start": 7.2, "end": 8.0, "description": "d"}]}
        m = {"variations": [{"element": "desaturate", "start": 9.0, "end": 10.0, "description": "d"}]}
        pipeline._apply_screen(m, sr)
        self.assertEqual([n["tags"] for n in m["visual_notes"]], [["loop"]])
        self.assertEqual([v["element"] for v in m["variations"]], ["zoom_replay", "desaturate"])
        m2 = {"visual_notes": [{"start": 1.0, "end": 2.0, "note": "vision"}]}
        pipeline._apply_screen(m2, sr)
        self.assertEqual([n["start"] for n in m2["visual_notes"]], [1.0, 5.0])
        m3 = {}
        pipeline._apply_screen(m3, {"visual_notes": [], "variations": []})
        self.assertNotIn("visual_notes", m3)  # 빈 결과는 키를 만들지 않는다(vision 미실행 표시 유지)

    def test_assemble_keeps_draft_visual_notes_and_adds_screen_notes(self):
        draft = {"visual_notes": [{"start": 2.0, "note": "gemini"}]}
        measured = {"visual_notes": [{"start": 1.0, "note": "screen", "tags": ["loop"]}]}
        analysis, _ = pipeline.assemble({}, "gemini_web", measured, draft)
        self.assertEqual([n["note"] for n in analysis["visual_notes"]], ["screen", "gemini"])

    def test_skippable_and_tools_include_screen(self):
        self.assertIn("screen", pipeline.SKIPPABLE)
        self.assertIs(pipeline.TOOLS["screen"], screen)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg 없음")
    def test_frames_array_decodes_video(self):
        with tempfile.TemporaryDirectory() as d:
            mp4 = Path(d) / "t.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc=size=320x240:rate=25:duration=2", "-pix_fmt", "yuv420p", str(mp4)], check=True)
            rgb = ffmpeg_tool.frames_array(str(mp4), fps=10, width=60, height=80)
            gray = ffmpeg_tool.frames_array(str(mp4), fps=5, width=60, height=80, pix_fmt="gray")
        self.assertEqual(rgb.shape, (20, 80, 60, 3))
        self.assertEqual(gray.shape, (10, 80, 60))


if __name__ == "__main__":
    unittest.main()
