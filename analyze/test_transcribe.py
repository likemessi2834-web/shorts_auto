"""transcribe ASR 품질(#106) 테스트 — 실제 모델 없이 합성 데이터·mock만 쓴다.

실행: python -m unittest analyze.test_transcribe
"""

import sys
import types
import unittest
from unittest import mock

from analyze import transcribe


def words_of(texts, step=0.5):
    return [{"text": t, "start": round(i * step, 2), "end": round(i * step + 0.4, 2)} for i, t in enumerate(texts)]


class CollapseRepeatsTest(unittest.TestCase):
    def test_bigram_loop_collapsed(self):
        ws = words_of(["안녕"] + ["못", "봐"] * 80 + ["끝"])
        out, notes = transcribe.collapse_repeats(ws)
        self.assertEqual([w["text"] for w in out], ["안녕", "못", "봐", "못", "봐", "끝"])
        self.assertEqual(len(notes), 1)
        self.assertIn("80회", notes[0])
        # 남긴 단어의 시각은 원본 그대로
        self.assertEqual(out[1]["start"], ws[1]["start"])
        self.assertEqual(out[-1], ws[-1])

    def test_unigram_loop_and_punctuation(self):
        out, _ = transcribe.collapse_repeats(words_of(["네"] * 3 + ["아", "아,", "아.", "아!", "아", "다음"]))
        self.assertEqual([w["text"] for w in out], ["네", "네", "네", "아", "아,", "다음"])

    def test_under_threshold_untouched(self):
        ws = words_of(["진짜", "진짜", "진짜", "진짜", "맛있다"])  # 4회 = 기준 이하
        out, notes = transcribe.collapse_repeats(ws)
        self.assertEqual(out, ws)
        self.assertEqual(notes, [])

    def test_no_repeat_and_empty(self):
        self.assertEqual(transcribe.collapse_repeats([]), ([], []))
        ws = words_of(["가", "나", "다", "라"])
        self.assertEqual(transcribe.collapse_repeats(ws)[0], ws)

    def test_two_separate_loops(self):
        ws = words_of(["a"] * 7 + ["x"] + ["b", "c"] * 6)
        out, notes = transcribe.collapse_repeats(ws)
        self.assertEqual([w["text"] for w in out], ["a", "a", "x", "b", "c", "b", "c"])
        self.assertEqual(len(notes), 2)


class AsrOptionsTest(unittest.TestCase):
    def test_build_options(self):
        self.assertEqual(transcribe.build_asr_options(), {"condition_on_previous_text": False})
        o = transcribe.build_asr_options("  테무 와이프 ")
        self.assertFalse(o["condition_on_previous_text"])
        self.assertEqual((o["initial_prompt"], o["hotwords"]), ("테무 와이프", "테무 와이프"))

    def _run_with_fake_whisperx(self, **kw):
        asr = mock.Mock()
        asr.transcribe.return_value = {"language": "ko", "segments": []}
        fake = types.SimpleNamespace(load_audio=lambda p: [0.0], load_model=mock.Mock(return_value=asr))
        with mock.patch.dict(sys.modules, {"whisperx": fake}), \
                mock.patch.object(transcribe, "resolve_device", return_value="cpu"), \
                mock.patch.object(transcribe, "_vad_safe_globals", return_value=mock.MagicMock()):
            transcribe.run("v.mp4", ".", model="medium", diarize=False, **kw)
        return fake.load_model

    def test_options_passed_to_loader(self):
        lm = self._run_with_fake_whisperx()
        self.assertEqual(lm.call_args.args[0], "medium")
        self.assertEqual(lm.call_args.kwargs["asr_options"], {"condition_on_previous_text": False})
        lm = self._run_with_fake_whisperx(asr_prompt="테무에서 쇼핑한 아빠")
        opts = lm.call_args.kwargs["asr_options"]
        self.assertEqual(opts["initial_prompt"], "테무에서 쇼핑한 아빠")
        self.assertEqual(opts["hotwords"], "테무에서 쇼핑한 아빠")


if __name__ == "__main__":
    unittest.main()
