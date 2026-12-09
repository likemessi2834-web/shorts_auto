"""로컬 TTS 테스트 (T-12, #47).

실행: 저장소 루트에서 `python -m unittest render/test_tts.py`
- 실제 실행: FFmpeg(샘플레이트 변환, 휴지·줄 이어 붙이기, 참조 WAV 리샘플).
- 모의(mock): TTS 엔진(짧은 사인파 WAV를 쓰는 가짜 엔진), CosyVoice2 모듈, GPT-SoVITS HTTP.
"""

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from render import engines, tts
from render.common import ToolError, atomic_write_json, clamp_speed, settings, wav_info
from render.engines import Engine
from render.test_voices import write_wav

HAS_NUMPY = importlib.util.find_spec("numpy") is not None


class FakeEngine(Engine):
    """글자 수 × 0.05초 / 배속 길이의 사인파를 22.05kHz로 쓴다."""
    name = "fake"
    calls = []

    def available(self):
        return True, "fake"

    def synthesize(self, text, voice_profile, out_wav, *, speed=1.0, **opts):
        FakeEngine.calls.append({"text": text, "voice": voice_profile["id"], "speed": speed})
        write_wav(out_wav, [("tone", round(0.05 * len(text) / speed, 3), 0.3)], sr=22050)
        return Path(out_wav)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="tts-test-")
        self.tmp = Path(self._tmp.name)
        self.vdir = self.tmp / "voices"
        FakeEngine.calls = []
        for p in (mock.patch.dict(os.environ, {"TTS_VOICES_DIR": str(self.vdir)}),
                  mock.patch.dict(engines.ENGINES, {"fake": FakeEngine})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)

    def make_voice(self, vid, role="main", duration=6.0):
        d = self.vdir / vid
        d.mkdir(parents=True)
        write_wav(d / "ref.wav", [("tone", duration, 0.3)], sr=16000)
        write_wav(d / "ref_hq.wav", [("tone", duration, 0.3)], sr=44100)
        atomic_write_json(d / "profile.json", {
            "id": vid, "name": vid, "role": role, "ref_wav": "ref.wav", "ref_sample_rate": 16000,
            "ref_hq_wav": "ref_hq.wav", "ref_text": f"{vid} 참조 대본",
            "segment": {"start": 1.0, "end": 1.0 + duration, "duration": duration}})
        return d

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tts.main(list(argv))
        return rc, out.getvalue(), err.getvalue()


class SpeedAndEngineTest(Base):
    def test_speed_clamped_to_range(self):
        self.assertEqual(clamp_speed(1.5), (1.18, True))
        self.assertEqual(clamp_speed(0.5), (0.95, True))
        self.assertEqual(clamp_speed(1.05), (1.05, False))
        self.assertEqual(clamp_speed(None), (1.0, False))

    def test_engine_selection(self):
        self.assertEqual(engines.engine_name(), settings("default_engine"), "인자·환경변수 없으면 config 기본값")
        with mock.patch.dict(os.environ, {"TTS_ENGINE": "gpt_sovits"}):
            self.assertEqual(engines.engine_name(), "gpt_sovits")
            self.assertEqual(engines.engine_name("cosyvoice2"), "cosyvoice2", "CLI 인자가 우선")
        self.assertIsInstance(engines.get_engine("fake"), FakeEngine)
        with self.assertRaises(ValueError):
            engines.engine_name("f5_tts")

    def test_doctor(self):
        with mock.patch.dict(os.environ, {"TTS_ENGINE": "fake"}):
            rc, out, _ = self.cli("doctor")
        self.assertEqual(rc, 0)
        self.assertIn("engine:fake (기본)", out)
        self.assertIn("engine:gpt_sovits", out)
        with mock.patch.object(FakeEngine, "available", return_value=(False, "없음")), \
                mock.patch.dict(os.environ, {"TTS_ENGINE": "fake"}):
            self.assertEqual(self.cli("doctor")[0], 1)

    def test_cosyvoice_unavailable_reason(self):
        with mock.patch.object(engines, "missing_modules", return_value=["cosyvoice", "torch"]):
            ok, why = engines.CosyVoice2Engine().available()
        self.assertFalse(ok)
        self.assertIn("TTS_COSYVOICE_DIR", why)


class SayTest(Base):
    def test_say_writes_output_and_clamps_speed(self):
        self.make_voice("host")
        out = self.tmp / "out" / "say.wav"
        rc, stdout, err = self.cli("say", "--voice", "host", "--text", "안녕하세요 여러분", "--out", str(out),
                                   "--engine", "fake", "--speed", "1.5")
        self.assertEqual(rc, 0, err)
        self.assertEqual(FakeEngine.calls[0]["speed"], 1.18)
        info = wav_info(out)
        self.assertEqual((info["sample_rate"], info["channels"]), (48000, 1))
        self.assertAlmostEqual(info["duration_sec"], 0.05 * 9 / 1.18, delta=0.03)
        self.assertEqual([p.name for p in out.parent.iterdir()], ["say.wav"], "임시 파일이 남지 않는다")

    def test_pause_inserted_after_commas(self):
        self.make_voice("host")
        out = self.tmp / "pause.wav"
        rc, _, err = self.cli("say", "--voice", "host", "--text", "하나, 둘, 셋이요", "--out", str(out),
                              "--engine", "fake", "--pause", "0.2")
        self.assertEqual(rc, 0, err)
        self.assertEqual([c["text"] for c in FakeEngine.calls], ["하나,", "둘,", "셋이요"])
        self.assertAlmostEqual(wav_info(out)["duration_sec"], 0.05 * (3 + 2 + 3) + 0.4, delta=0.03)

    def test_say_errors(self):
        rc, _, err = self.cli("say", "--voice", "nobody", "--text", "x", "--out", str(self.tmp / "a.wav"),
                              "--engine", "fake")
        self.assertEqual((rc, "등록되지 않은" in err), (1, True))
        self.make_voice("host")
        with mock.patch.object(FakeEngine, "available", return_value=(False, "모델 없음")):
            rc, _, err = self.cli("say", "--voice", "host", "--text", "x", "--out", str(self.tmp / "a.wav"),
                                  "--engine", "fake")
        self.assertEqual(rc, 1)
        self.assertIn("모델 없음", err)

    def test_dual_per_line_files_and_concat(self):
        self.make_voice("main1", "main")
        self.make_voice("narr1", "narration")
        lines = self.tmp / "lines.json"
        lines.write_text(json.dumps([
            {"voice": "A", "text": "첫 문장입니다"},
            {"voice": "B", "text": "해설로 정리하면", "speed": 0.98},
            {"voice": "a", "text": "끝입니다"}], ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "dual" / "dual.wav"
        rc, _, err = self.cli("say", "--dual", str(lines), "--out", str(out), "--engine", "fake")
        self.assertEqual(rc, 0, err)
        names = sorted(p.name for p in (out.parent / "dual_lines").iterdir())
        self.assertEqual(names, ["line_01_A.wav", "line_02_B.wav", "line_03_A.wav"])
        self.assertEqual([c["voice"] for c in FakeEngine.calls], ["main1", "narr1", "main1"])
        self.assertEqual([c["speed"] for c in FakeEngine.calls], [1.0, 0.98, 1.0])
        m = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(m["voices"], {"A": "main1", "B": "narr1"})
        total = sum(wav_info(out.parent / "dual_lines" / n)["duration_sec"] for n in names) + 2 * m["gap_sec"]
        self.assertAlmostEqual(wav_info(out)["duration_sec"], total, delta=0.03)
        ends = [(x["start"], x["end"]) for x in m["lines"]]
        self.assertTrue(all(a < b for a, b in ends) and ends[1][0] > ends[0][1])
        self.assertAlmostEqual(ends[-1][1], wav_info(out)["duration_sec"], delta=0.03)

    def test_dual_voice_resolution(self):
        self.make_voice("main1", "main")
        self.make_voice("other", "main")
        lines = self.tmp / "l.json"
        lines.write_text(json.dumps({"voices": {"A": "other"}, "lines": [
            {"voice": "A", "text": "가"}, {"voice": "B", "text": "나"}]}), encoding="utf-8")
        rc, _, err = self.cli("say", "--dual", str(lines), "--out", str(self.tmp / "d.wav"), "--engine", "fake")
        self.assertEqual(rc, 1)
        self.assertIn("narration", err, "B(해설) 보이스가 없으면 알려 준다")
        rc, _, err = self.cli("say", "--dual", str(lines), "--out", str(self.tmp / "d.wav"), "--engine", "fake",
                              "--voice-b", "main1")
        self.assertEqual(rc, 0, err)
        self.assertEqual([c["voice"] for c in FakeEngine.calls], ["other", "main1"])


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class GptSovitsTest(Base):
    def test_request_and_response(self):
        d = self.make_voice("host", duration=6.0)
        profile = json.loads((d / "profile.json").read_text(encoding="utf-8")) | {"dir": str(d)}
        wav = self.tmp / "g.wav"
        write_wav(wav, [("tone", 0.3, 0.3)], sr=32000)
        seen = {}

        def fake_http(req, timeout):
            seen.update(url=req.full_url, method=req.get_method(), body=json.loads(req.data), timeout=timeout,
                        ctype=req.get_header("Content-type"))
            return FakeResp(wav.read_bytes())
        out = self.tmp / "out" / "gs.wav"
        with mock.patch.object(engines, "_http", side_effect=fake_http):
            engines.GptSovitsEngine().synthesize("안녕하세요", profile, out, speed=1.08)
        self.assertEqual((seen["url"], seen["method"], seen["ctype"]),
                         ("http://127.0.0.1:9880/tts", "POST", "application/json"))
        body = seen["body"]
        self.assertEqual((body["text"], body["text_lang"], body["prompt_lang"]), ("안녕하세요", "ko", "ko"))
        self.assertEqual((body["prompt_text"], body["speed_factor"], body["media_type"]), ("host 참조 대본", 1.08, "wav"))
        self.assertTrue(Path(body["ref_audio_path"]).is_absolute())
        self.assertEqual(wav_info(body["ref_audio_path"])["sample_rate"], 32000, "엔진 샘플레이트로 리샘플")
        self.assertEqual(out.read_bytes(), wav.read_bytes())

    def test_errors(self):
        d = self.make_voice("host")
        profile = json.loads((d / "profile.json").read_text(encoding="utf-8")) | {"dir": str(d)}
        err = urllib.error.HTTPError("http://x/tts", 400, "bad", {}, io.BytesIO(b'{"message": "tts failed"}'))
        with mock.patch.object(engines, "_http", side_effect=err):
            with self.assertRaisesRegex(ToolError, "400.*tts failed"):
                engines.GptSovitsEngine().synthesize("x", profile, self.tmp / "e.wav")
        with mock.patch.object(engines, "_http", side_effect=urllib.error.URLError("refused")):
            self.assertFalse(engines.GptSovitsEngine().available()[0])
        long_profile = dict(profile, segment={"duration": 12.0})
        lim = engines.engine_settings("gpt_sovits")
        with self.assertRaisesRegex(ToolError, f"{lim['min_ref_sec']:g}~{lim['max_ref_sec']:g}초"):
            engines.GptSovitsEngine().build_request("x", long_profile)


@unittest.skipUnless(HAS_NUMPY, "numpy 필요")
class CosyVoice2AdapterTest(Base):
    """가짜 cosyvoice 모듈로 Python API 호출 형태(신·구 시그니처)를 확인한다."""

    def fake_modules(self, new_api=True):
        import numpy as np
        calls = {}

        class CosyVoice2:
            sample_rate = 24000

            def __init__(self, model_dir, **kw):
                calls["init"] = (model_dir, kw)

            if new_api:
                def inference_zero_shot(self, tts_text, prompt_text, prompt_wav, zero_shot_spk_id="",
                                        stream=False, speed=1.0, text_frontend=True):
                    calls["infer"] = (tts_text, prompt_text, prompt_wav, stream, speed, text_frontend)
                    for _ in range(2):
                        yield {"tts_speech": np.full((1, 2400), 0.1, dtype=np.float32)}
            else:
                def inference_zero_shot(self, tts_text, prompt_text, prompt_speech_16k, zero_shot_spk_id="",
                                        stream=False, speed=1.0):
                    calls["infer"] = (tts_text, prompt_text, prompt_speech_16k, stream, speed)
                    yield {"tts_speech": np.full((1, 4800), 0.1, dtype=np.float32)}

        mods = {n: types.ModuleType(n) for n in ("cosyvoice", "cosyvoice.cli", "cosyvoice.cli.cosyvoice",
                                                 "cosyvoice.utils", "cosyvoice.utils.file_utils")}
        mods["cosyvoice.cli.cosyvoice"].CosyVoice2 = CosyVoice2
        mods["cosyvoice.utils.file_utils"].load_wav = lambda p, sr: ("TENSOR", p, sr)
        return mods, calls

    def run_adapter(self, new_api):
        d = self.make_voice("host")
        profile = json.loads((d / "profile.json").read_text(encoding="utf-8")) | {"dir": str(d)}
        mods, calls = self.fake_modules(new_api)
        out = self.tmp / "cv.wav"
        with mock.patch.dict(sys.modules, mods):
            eng = engines.CosyVoice2Engine(model_dir=str(self.tmp / "model"))
            eng.synthesize("안녕하세요", profile, out, speed=1.1)
            eng.synthesize("두 번째", profile, out, speed=1.0)  # 모델은 한 번만 올린다
        return calls, out, d

    def test_new_api_passes_path(self):
        calls, out, d = self.run_adapter(True)
        self.assertEqual(calls["init"], (str(self.tmp / "model"), {"load_jit": False, "load_trt": False, "fp16": False}))
        text, prompt_text, prompt, stream, speed, frontend = calls["infer"]
        self.assertEqual((prompt_text, prompt, stream, frontend), ("host 참조 대본", str(d / "ref.wav"), False, True))
        info = wav_info(out)
        self.assertEqual((info["sample_rate"], info["duration_sec"]), (24000, 0.2))

    def test_old_api_loads_16k_tensor(self):
        calls, out, d = self.run_adapter(False)
        self.assertEqual(calls["infer"][2], ("TENSOR", str(d / "ref.wav"), 16000))
        self.assertEqual(wav_info(out)["duration_sec"], 0.2)


if __name__ == "__main__":
    unittest.main()
