"""보이스 등록 테스트 (T-12, #47).

실행: 저장소 루트에서 `python -m unittest render/test_voices.py`
- 실제 실행: FFmpeg(테스트 MP4 생성, 오디오 추출, silencedetect, 음량 곡선, 구간 자르기).
- 모의(mock): Demucs(separate.run), WhisperX(transcribe.run) — 실제와 같은 출력 형태.
"""

import contextlib
import io
import json
import math
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from analyze import separate, transcribe
from render import segment, voices
from render.engines import get_engine
from render.common import ToolError, list_profiles, load_profile, to_wav, wav_info

RULE = {"min_sec": 5.0, "max_sec": 15.0, "target_sec": 9.0, "min_level_db": -35.0,
        "max_silence_ratio": 0.25, "silence_db": -40.0, "silence_min_sec": 0.25,
        "break_silence_sec": 0.8, "envelope_win_sec": 0.05, "hq_sample_rate": 44100}

# (종류, 초, 진폭). 정답: 6.5~18.5초의 12초 연속 발화 (나머지는 짧거나·작거나·끊김이 많다)
LAYOUT = ([("sil", 1.5, 0), ("tone", 3.0, 0.3), ("sil", 2.0, 0), ("speech", 12.0, 0.3), ("sil", 2.0, 0),
           ("tone", 10.0, 0.02), ("sil", 1.5, 0)]
          + [("tone", 1.0, 0.3), ("sil", 0.6, 0)] * 9 + [("sil", 1.5, 0)])
BEST = (6.5, 18.5)


def write_wav(path, layout, sr=16000):
    """layout = [(종류, 초, 진폭)] → PCM16 모노 WAV. speech = 0.5초마다 음 높이가 바뀌는 톤."""
    frames = bytearray()
    t0 = 0
    for kind, sec, amp in layout:
        n = int(sec * sr)
        for i in range(n):
            t = (t0 + i) / sr
            freq = (220, 330, 260, 410)[int(i / sr / 0.5) % 4] if kind == "speech" else 440
            v = 0 if kind == "sil" else amp * math.sin(2 * math.pi * freq * t)
            frames += int(v * 32767).to_bytes(2, "little", signed=True)
        t0 += n
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(bytes(frames))
    return Path(path)


def make_mp4(wav, out):
    from render.common import run_cmd
    dur = wav_info(wav)["duration_sec"]
    run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s=160x284:d={dur}",
             "-i", wav, "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", out])
    return Path(out)


def fake_separate_run(video, workdir, **_):
    """Demucs 모의: 원본 오디오를 그대로 vocals로 쓴다 (stems/ 아래, 실제와 같은 경로)."""
    stems = Path(workdir) / "stems"
    return {"vocals": str(to_wav(video, stems / "vocals.wav", 44100, channels=2)),
            "no_vocals": str(to_wav(video, stems / "no_vocals.wav", 44100, channels=2))}


def fake_transcribe_run(video, workdir, audio=None, **kw):
    assert audio and Path(audio).is_file(), "참조 구간 WAV가 있어야 한다"
    assert kw.get("diarize") is False and kw.get("language") == "ko"
    return {"transcript": {"language": "ko", "words": [
        {"text": "안녕하세요", "start": 0.1, "end": 0.6}, {"text": "반갑습니다", "start": 0.7, "end": 1.2}]},
        "notes": ["mock whisperx"]}


@contextlib.contextmanager
def mocks(demucs=True, whisper=True, transcribe_fn=fake_transcribe_run):
    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(separate, "available", return_value=(
            (True, "mock Demucs") if demucs else (False, "demucs 미설치(테스트)"))))
        sep = st.enter_context(mock.patch.object(separate, "run", side_effect=fake_separate_run))
        st.enter_context(mock.patch.object(transcribe, "available", return_value=(
            (True, "mock WhisperX") if whisper else (False, "whisperx 미설치(테스트)"))))
        tr = st.enter_context(mock.patch.object(transcribe, "run", side_effect=transcribe_fn))
        yield sep, tr


class SegmentPickTest(unittest.TestCase):
    """pick_segment는 순수 함수 — 측정값만 주고 확인한다."""

    def test_long_run_is_cut_at_target(self):
        seg = segment.pick_segment(30.0, [], [-20.0] * 600, 0.05, RULE)
        self.assertEqual((seg["start"], seg["end"], seg["cut"]), (0.0, 9.0, True))

    def test_prefers_word_boundary_over_cut(self):
        sil = [(0.0, 1.0), (13.0, 14.0)]  # 1~13초 발화(12초), 14~40 발화(26초)
        env = [-120.0 if (t < 20 or 260 <= t < 280) else -20.0 for t in range(800)]
        seg = segment.pick_segment(40.0, sil, env, 0.05, RULE)
        self.assertEqual((seg["start"], seg["end"], seg["cut"]), (1.0, 13.0, False))

    def test_filters_quiet_and_choppy(self):
        quiet = segment.pick_segment(10.0, [], [-50.0] * 200, 0.05, RULE)
        self.assertIsNone(quiet, "평균 음량이 min_level_db 아래면 고르지 않는다")
        choppy = [(t + 1.0, t + 1.6) for t in [i * 1.6 for i in range(9)]]  # 1초 말 + 0.6초 쉼
        self.assertIsNone(segment.pick_segment(14.4, choppy, [-20.0] * 288, 0.05, RULE))

    def test_too_short_everywhere(self):
        self.assertIsNone(segment.pick_segment(4.0, [], [-20.0] * 80, 0.05, RULE))

    def test_speech_runs_merge_short_gaps(self):
        runs = segment.speech_runs(10.0, [(2.0, 2.3), (5.0, 7.0)], 0.8)
        self.assertEqual([(r[0], r[1]) for r in runs], [(0.0, 5.0), (7.0, 10.0)])


class RegisterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="voices-test-")
        tmp = Path(cls._tmp.name)
        cls.wav = write_wav(tmp / "src.wav", LAYOUT)
        cls.mp4 = make_mp4(cls.wav, tmp / "src.mp4")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self._vd = tempfile.TemporaryDirectory(prefix="voices-dir-")
        self.vdir = Path(self._vd.name)
        p = mock.patch.dict(os.environ, {"TTS_VOICES_DIR": str(self.vdir)})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self._vd.cleanup)

    def leftovers(self):
        return [p.name for p in self.vdir.iterdir() if p.name.startswith(".")]

    def test_measure_and_pick_on_real_audio(self):
        m = segment.measure(str(self.mp4), RULE)
        self.assertAlmostEqual(m["duration"], 48.0, delta=0.2)
        seg = segment.pick_segment(m["duration"], m["silences"], m["envelope"], m["win"], RULE)
        self.assertAlmostEqual(seg["start"], BEST[0], delta=0.3)
        self.assertAlmostEqual(seg["end"], BEST[1], delta=0.3)
        self.assertTrue(5.0 <= seg["duration"] <= 15.0)

    def test_register_with_demucs_and_whisperx(self):
        with mocks() as (sep, tr):
            p = voices.register(self.mp4, "host_a", name="메인 진행", role="main", log=lambda *_: None)
        sep.assert_called_once()
        tr.assert_called_once()
        d = Path(p["dir"])
        self.assertEqual(sorted(x.name for x in d.iterdir()), ["profile.json", "ref.wav", "ref_hq.wav"])
        ref, hq = wav_info(d / "ref.wav"), wav_info(d / "ref_hq.wav")
        self.assertEqual((ref["sample_rate"], ref["channels"]), (get_engine().ref_sample_rate, 1))  # 기본 엔진 기준
        self.assertEqual((hq["sample_rate"], hq["channels"]), (44100, 1))
        self.assertAlmostEqual(ref["duration_sec"], BEST[1] - BEST[0], delta=0.5)
        self.assertEqual(p["separation"]["method"], "demucs")
        self.assertEqual((p["ref_text"], p["ref_text_source"]), ("안녕하세요 반갑습니다", "whisperx"))
        self.assertEqual((p["id"], p["name"], p["role"], p["source"]), ("host_a", "메인 진행", "main", "src.mp4"))
        self.assertAlmostEqual(p["segment"]["start"], BEST[0], delta=0.3)
        self.assertIn("created_at", p)
        self.assertEqual(p["engine_hints"]["ref_sample_rates"]["gpt_sovits"], 32000)
        self.assertEqual(self.leftovers(), [])

    def test_fallback_to_raw_audio_without_demucs(self):
        with mocks(demucs=False) as (sep, _):
            p = voices.register(self.mp4, "raw1", log=lambda *_: None)
        sep.assert_not_called()
        self.assertEqual(p["separation"]["method"], "none")
        self.assertIn("미설치", p["separation"]["note"])
        self.assertAlmostEqual(p["segment"]["end"], BEST[1], delta=0.3)

    def test_requires_ref_text_without_whisperx(self):
        with mocks(whisper=False) as (sep, tr):
            with self.assertRaises(ToolError) as cm:
                voices.register(self.mp4, "nowhisper", log=lambda *_: None)
            self.assertIn("--ref-text", str(cm.exception))
            sep.assert_not_called()  # 무거운 작업 전에 멈춘다
            self.assertFalse((self.vdir / "nowhisper").exists())
            p = voices.register(self.mp4, "nowhisper", ref_text="직접 적은 대본", log=lambda *_: None)
            tr.assert_not_called()
        self.assertEqual((p["ref_text"], p["ref_text_source"]), ("직접 적은 대본", "manual"))

    def test_reregister_overwrites_and_failure_keeps_old(self):
        with mocks():
            voices.register(self.mp4, "same", name="첫째", log=lambda *_: None)
            voices.register(self.mp4, "same", name="둘째", role="narration", log=lambda *_: None)
        p = load_profile("same")
        self.assertEqual((p["name"], p["role"]), ("둘째", "narration"))

        def boom(*a, **k):
            raise ToolError("WhisperX 실패(테스트)")
        with mocks(transcribe_fn=boom):
            with self.assertRaises(ToolError):
                voices.register(self.mp4, "same", name="셋째", log=lambda *_: None)
        self.assertEqual(load_profile("same")["name"], "둘째", "실패하면 기존 보이스가 그대로 남는다")
        self.assertEqual(self.leftovers(), [])

    def test_max_sec_override(self):
        with mocks():
            p = voices.register(self.mp4, "short", max_sec=10.0, log=lambda *_: None)
        self.assertLessEqual(p["segment"]["duration"], 10.0 + 1e-6)

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            voices.register(self.mp4, "../escape", ref_text="x")
        with self.assertRaises(FileNotFoundError):
            voices.register(self.vdir / "none.mp4", "ok", ref_text="x")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = voices.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_cli_register_list_show_delete(self):
        with mocks(whisper=False):
            rc, out, _ = self.run_cli("register", str(self.mp4), "--id", "v1", "--name", "해설",
                                      "--role", "narration", "--ref-text", "대본")
        self.assertEqual(rc, 0, out)
        rc, out, _ = self.run_cli("list")
        self.assertIn("v1", out)
        self.assertIn("narration", out)
        rc, out, _ = self.run_cli("show", "v1")
        self.assertEqual(json.loads(out)["name"], "해설")
        self.assertEqual(self.run_cli("delete", "v1")[0], 0)
        self.assertEqual(list_profiles(), [])
        rc, _, err = self.run_cli("show", "v1")
        self.assertEqual(rc, 1)
        self.assertIn("등록되지 않은", err)
        self.assertEqual(self.run_cli("delete", "v1")[0], 1)
        self.assertEqual(self.leftovers(), [])


if __name__ == "__main__":
    unittest.main()
