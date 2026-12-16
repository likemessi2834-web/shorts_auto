"""analyze/ 파이프라인 테스트 (T-07, #34).

실행: 저장소 루트에서 `python -m unittest analyze/test_pipeline.py`
- 실제 실행: FFmpeg(길이·오디오·키프레임·음량·채도), 장면 분할(PySceneDetect 있으면 + FFmpeg 대체 경로), 스키마 검증.
- 모의(mock): WhisperX·Qwen3-VL 호출, Demucs 하위 프로세스 — 실제 출력과 같은 구조를 돌려준다.
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from analyze import cues, ffmpeg_tool, pipeline, scenes, separate, transcribe, vision
from analyze import common
from analyze.common import ROOT, has_module

SAMPLE = json.loads((ROOT / "schemas" / "samples" / "analysis.sample.json").read_text(encoding="utf-8"))
BRIEF = ROOT / "prompts" / "briefs" / "video-analysis.md"
PARTIAL = ["sfx_timeline", "bgm_mood", "variations"]  # 로컬 도구는 일부만 측정 → 늘 pending

# WhisperX align + assign_word_speakers 결과 형태 (숫자 단어는 시각이 빠지는 경우가 있다)
FAKE_WHISPERX = {"language": "ko", "segments": [
    {"start": 0.1, "end": 1.4, "speaker": "SPEAKER_00", "words": [
        {"word": "차쟁이", "start": 0.12, "end": 0.58, "score": 0.93, "speaker": "SPEAKER_00"},
        {"word": "와이프", "start": 0.61, "end": 0.98, "score": 0.91, "speaker": "SPEAKER_00"},
        {"word": "몰래", "start": 1.0, "end": 1.31, "score": 0.95, "speaker": "SPEAKER_00"}]},
    {"start": 2.1, "end": 3.0, "speaker": "SPEAKER_01", "words": [
        {"word": "3초", "speaker": "SPEAKER_01"},
        {"word": "컷", "start": 2.6, "end": 2.9, "score": 0.8, "speaker": "SPEAKER_01"}]}]}

# Qwen3-VL 답 (장면별). 하나는 코드펜스를 붙여 파서가 견디는지 본다.
FAKE_VL = {
    "sc_01": '{"note": "빨간 배경 앞 제품 클로즈업", "tags": ["closeup"], "subject_area_ratio": 0.8,'
             ' "captions": [{"text": "차쟁이 가습기 공개", "role": "top_fixed", "style": "상단 흰 글자", "size": "large"}]}',
    "sc_02": '```json\n{"note": "파란 배경, 물 붓기", "tags": ["functional_metaphor"], "subject_area_ratio": 0.7,'
             ' "captions": [{"text": "(주유 아님)", "role": "subtitle", "style": "작은 회색", "size": "small"}]}\n```',
    "sc_03": '{"note": "흑백 전환된 화면", "tags": ["desaturate"], "subject_area_ratio": 0.9, "captions": []}',
}


def fake_transcribe_run(video, workdir, audio=None, **_):
    assert audio and Path(audio).is_file(), "WhisperX 입력 WAV가 있어야 한다"
    return {"transcript": transcribe.normalize(FAKE_WHISPERX, "ko"), "notes": ["mock whisperx"]}


def fake_vision_run(video, workdir, frames=(), **_):
    out = []
    for fr in frames:
        assert Path(fr["path"]).is_file(), "키프레임 JPG가 있어야 한다"
        out.append(dict(fr, **vision.parse_reply(FAKE_VL.get(fr.get("scene"), "{}"))))
    return {"frames": out, "model": "mock-qwen3-vl"}


def fake_demucs_cmd(args, timeout=None):
    """`python -m demucs --two-stems vocals -n M -o OUT ... MIX` 의 파일 출력을 흉내 낸다."""
    args = [str(a) for a in args]
    assert args[1:3] == ["-m", "demucs"] and "--two-stems" in args
    model_dir = Path(args[args.index("-o") + 1]) / args[args.index("-n") + 1]
    model_dir.mkdir(parents=True)
    for stem in separate.STEMS:  # 모의: 원본 믹스를 그대로 스템으로 쓴다 (톤+효과음 포함)
        shutil.copy(args[-1], model_dir / f"{stem}.wav")
    return b""


@contextlib.contextmanager
def heavy_mocks(transcribe_ok=True, vision_ok=True, separate_ok=True):
    with contextlib.ExitStack() as st:
        for mod, ok, name in ((transcribe, transcribe_ok, "WhisperX"), (vision, vision_ok, "Qwen3-VL"),
                              (separate, separate_ok, "Demucs")):
            st.enter_context(mock.patch.object(
                mod, "available", return_value=(True, f"mock {name}") if ok else (False, f"{name} 미설치(테스트)")))
        st.enter_context(mock.patch.object(transcribe, "run", side_effect=fake_transcribe_run))
        st.enter_context(mock.patch.object(vision, "run", side_effect=fake_vision_run))
        st.enter_context(mock.patch.object(separate, "run_cmd", side_effect=fake_demucs_cmd))
        yield


def make_test_video(path):
    """6초: 빨강 2초 → 파랑 2초 → 회색 2초(흑백 전환), 440Hz 톤 + 3.0초 타격음 + 4.5~5.0초 무음."""
    subprocess.run([
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=red:s=320x568:d=2:r=25",
        "-f", "lavfi", "-i", "color=c=blue:s=320x568:d=2:r=25",
        "-f", "lavfi", "-i", "color=c=gray:s=320x568:d=2:r=25",
        "-f", "lavfi", "-i", "sine=f=440:d=6:sample_rate=44100",
        "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0[v];"
        "[3]volume='if(between(t,3,3.15),7,if(between(t,4.5,5),0,2))':eval=frame[a]",
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(path)], check=True)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="analyze-test-"))
        cls.video = cls.tmp / "source.mp4"
        make_test_video(cls.video)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def out(self, name):
        return self.tmp / name / "analysis"

    def run_pipeline(self, name, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            return pipeline.analyze(self.video, self.out(name), **kw)


class TestFFmpeg(Base):
    def test_probe(self):
        info = ffmpeg_tool.probe(self.video)
        self.assertAlmostEqual(info["duration_sec"], 6.0, delta=0.1)
        self.assertEqual((info["fps"], info["width"], info["height"], info["has_audio"]), (25.0, 320, 568, True))

    def test_extract_audio_16k_mono(self):
        wav = ffmpeg_tool.extract_audio(self.video, self.tmp / "a" / "audio.wav")
        out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(wav)],
                             capture_output=True, check=True).stdout
        st = json.loads(out)["streams"][0]
        self.assertEqual((st["sample_rate"], st["channels"], st["codec_name"]), ("16000", 1, "pcm_s16le"))

    def test_extract_frames(self):
        items = ffmpeg_tool.extract_frames(self.video, [{"at": 1.0}, {"at": 5.0}], self.tmp / "frames")
        self.assertEqual(len(items), 2)
        self.assertTrue(all(Path(i["path"]).stat().st_size > 0 for i in items))


class TestScenes(Base):
    def assertThreeScenes(self, result):
        sc = result["scenes"]
        self.assertEqual([s["id"] for s in sc], ["sc_01", "sc_02", "sc_03"])
        for got, want in zip([s["start"] for s in sc[1:]], [2.0, 4.0]):
            self.assertAlmostEqual(got, want, delta=0.1)
        self.assertEqual((sc[0]["start"], sc[-1]["end"]), (0.0, 6.0))

    @unittest.skipUnless(has_module("scenedetect"), "PySceneDetect 미설치")
    def test_pyscenedetect(self):
        self.assertThreeScenes(scenes.run(self.video, self.tmp, 6.0, backend="pyscenedetect"))

    def test_ffmpeg_fallback(self):
        result = scenes.run(self.video, self.tmp, 6.0, backend="ffmpeg")
        self.assertEqual(result["backend"], "ffmpeg")
        self.assertThreeScenes(result)

    def test_to_scenes_without_cuts(self):
        self.assertEqual(scenes.to_scenes([], 5.0), [{"id": "sc_01", "start": 0.0, "end": 5.0}])


class TestCues(Base):
    def test_sfx_and_sound_cut_from_audio(self):
        result = cues.run(self.video, self.tmp, 6.0, bgm_stem=self.video)
        kinds = {e["kind"]: e for e in result["sfx_timeline"]}
        self.assertAlmostEqual(kinds["point_sfx"]["at"], 3.0, delta=0.1)
        self.assertAlmostEqual(kinds["sound_cut"]["at"], 4.5, delta=0.15)
        self.assertEqual(result["swell_points"], [])

    def test_sfx_bgm_drums_rejected_real_hit_kept(self):  # #108
        win = 0.05
        env = [-35.0] * 600
        for k in range(8, 600, 10):  # 0.5초마다 BGM 킥: 직전 +10dB, 정점이 스템 상위 10% 부근
            env[k] = env[k + 1] = -25.0
        env[400:406] = [-12.0] * 6  # 진짜 효과음: 스템 상위보다 훨씬 큼(+13dB)
        pts = [e for e in cues.detect_sfx(env, win) if e["kind"] == "point_sfx"]
        self.assertEqual(len(pts), 1)
        self.assertAlmostEqual(pts[0]["at"], 20.0, delta=0.15)

    def test_sfx_min_gap_keeps_stronger(self):  # #108
        env = [-45.0] * 100 + [-25.0] * 3 + [-45.0] * 7 + [-15.0] * 3 + [-45.0] * 87  # 0.5초 간격 두 히트(BGM 위)
        pts = [e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "point_sfx"]
        self.assertEqual([e["at"] for e in pts], [5.5])
        far = env[:100] + [-25.0] * 3 + [-45.0] * 27 + [-15.0] * 3 + [-45.0] * 67
        self.assertEqual(len([e for e in cues.detect_sfx(far, 0.05) if e["kind"] == "point_sfx"]), 2)

    def test_sfx_only_stem_skips_relative_filter(self):  # #108: 효과음뿐인 스템(08번)은 BGM 기준을 적용하지 않음
        env = ([-48.0] * 30 + [-30.0] * 20) * 3  # 40%가 큰 소리 = 지속 BGM 없음
        self.assertFalse(cues._has_bgm(env))
        self.assertEqual(len([e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "point_sfx"]), 3)

    def test_sound_cut_needs_sustained_bgm_before(self):  # #114
        env = [-30.0] * 100 + [-70.0] * 8 + [-30.0] * 92  # 계속되던 BGM이 0.4초 끊김 = Music Drop
        cuts = [e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "sound_cut"]
        self.assertEqual([e["at"] for e in cuts], [5.0])
        # 효과음뿐인 스템(소리 사이 무음): 무음이 Music Drop으로 오인되면 안 된다
        env = ([-60.0] * 20 + [-25.0] * 16 + [-70.0] * 8) * 6
        self.assertFalse(cues._has_bgm(env))
        self.assertEqual([e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "sound_cut"], [])
        # BGM 스템이어도 직전에 소리가 0.5초 이어지지 않았으면(3프레임 소리 뒤 무음) 끊김이 아니다: 첫 끊김만 인정
        env = [-30.0] * 100 + [-70.0] * 40 + [-30.0] * 3 + [-70.0] * 8 + [-30.0] * 49
        self.assertEqual(len([e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "sound_cut"]), 1)

    def test_sound_cut_tolerates_brief_dip_before(self):  # #118: 07 9.6초 — 끊기기 0.5초 전 한 블록이 얕게 빠져도 BGM이 이어지던 것
        env = [-30.0] * 100 + [-56.0] * 2 + [-45.0] * 2 + [-28.0] * 6 + [-70.0] * 10 + [-30.0] * 80
        self.assertEqual([e["at"] for e in cues.detect_sfx(env, 0.05) if e["kind"] == "sound_cut"], [5.5])
        env = [-30.0] * 100 + [-28.0] * 2 + [-56.0] * 2 + [-28.0] * 2 + [-56.0] * 2 + [-28.0] * 2 + [-70.0] * 10 + [-30.0] * 80  # 두 블록이 빠지면 아님
        self.assertEqual([e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "sound_cut"], [])

    def test_sustained_texture_between_bgm(self):  # #114: BGM이 빠진 틈의 질감 소리(10번 7.5~9.95초)
        env = [-22.0] * 60 + [-40.0, -44.0, -38.0, -42.0, -39.0] * 8 + [-22.0] * 60
        pts = [e for e in cues.detect_sfx(env, 0.05) if e["kind"] == "point_sfx"]
        self.assertEqual(len(pts), 1)
        self.assertEqual(pts[0]["label"], cues.SUSTAIN_LABEL)
        self.assertAlmostEqual(pts[0]["at"], 3.0, delta=0.3)
        self.assertGreaterEqual(pts[0]["duration_sec"], 1.5)
        ev = [dict(pts[0])]
        cues.classify_sfx(ev, [1000] * 16000, 16000)  # 분류가 지속음 라벨을 덮어쓰지 않는다
        self.assertEqual(ev[0]["label"], cues.SUSTAIN_LABEL)

    def test_sustained_texture_rejects_fade_silence_and_sfx_only(self):  # #114
        fade_in = [-40.0] * 40 + [-22.0] * 160  # 시작이 조용: 한쪽만 BGM
        self.assertEqual(cues.detect_sustained(fade_in, 0.05), [])
        silence = [-22.0] * 60 + [-70.0] * 40 + [-22.0] * 60  # 무음(silent_db 미만)은 지속음이 아님
        self.assertEqual(cues.detect_sustained(silence, 0.05), [])
        short = [-22.0] * 60 + [-40.0] * 20 + [-22.0] * 60  # 1초: 너무 짧음
        self.assertEqual(cues.detect_sustained(short, 0.05), [])
        sfx_only = ([-55.0] * 30 + [-30.0] * 20) * 4  # BGM 없는 스템
        self.assertEqual(cues.detect_sustained(sfx_only, 0.05), [])

    def test_sfx_labels_by_spectrum(self):  # #108
        import numpy as np
        sr = 16000
        t = np.arange(int(0.5 * sr)) / sr
        thump = np.sin(2 * np.pi * 60 * t) * np.exp(-t * 6)
        tick = np.random.default_rng(1).standard_normal(int(0.04 * sr))
        tick = np.convolve(tick, [1, -1])[:len(tick)]  # 고역 강조 노이즈
        sweep = np.sin(2 * np.pi * (300 * t + 3000 * t * t))  # 300Hz → 3.3kHz로 오르는 휙
        mid = np.sin(2 * np.pi * 800 * t)  # 중역 지속음: 어느 쪽도 아님
        pcm = lambda x: (x / (abs(x).max() + 1e-9) * 20000).astype(np.int16)
        self.assertEqual(cues.classify_sfx_segment(pcm(thump) / 32768.0, sr, 0.5), "hit")
        self.assertEqual(cues.classify_sfx_segment(pcm(thump) / 32768.0, sr, 3.0), "other")
        self.assertEqual(cues.classify_sfx_segment(pcm(tick) / 32768.0, sr, 0.04), "click")
        self.assertEqual(cues.classify_sfx_segment(pcm(sweep) / 32768.0, sr, 0.5), "swoosh")
        self.assertEqual(cues.classify_sfx_segment(pcm(mid) / 32768.0, sr, 0.5), "other")
        ev = [{"at": 0.0, "kind": "point_sfx", "label": cues.POINT_LABEL, "duration_sec": 0.5},
              {"at": 0.0, "kind": "sound_cut", "label": cues.CUT_LABEL, "duration_sec": 0.5}]
        cues.classify_sfx(ev, pcm(thump), sr)
        self.assertEqual(ev[0]["label"], cues.SFX_LABELS["hit"])
        self.assertEqual(ev[1]["label"], cues.CUT_LABEL)

    def test_desaturate_variation(self):
        var = cues.run(self.video, self.tmp, 6.0)["variations"]
        self.assertEqual(len(var), 1)
        self.assertEqual(var[0]["element"], "desaturate")
        self.assertAlmostEqual(var[0]["start"], 4.0, delta=0.25)

    def test_no_stem_means_not_measured(self):
        self.assertIsNone(cues.run(self.video, self.tmp, 6.0)["sfx_timeline"])

    def test_swell_synthetic(self):
        self.assertEqual(cues.detect_swells([-30.0] * 40 + [-15.0] * 40, 0.05), [2.0])


    def test_swell_relative_quiet_stem(self):
        env = [-60.0] * 100 + [-45.0] * 100  # 작은 스템(중앙값 -52)도 +15dB 상승이면 잡는다(절대 -30dBFS 기준 아님)
        self.assertEqual(cues.detect_swells(env, 0.05), [5.0])
        self.assertEqual(cues.detect_swells(env, 0.05, min_after=-30.0), [])  # 절대 기준을 직접 주면 예전처럼 동작
        self.assertEqual(cues.detect_swells([-80.0] * 200, 0.05), [])

    def test_swell_speech_leak_excluded(self):
        env = [-60.0] * 100 + [-45.0] * 100
        voc_rise = [-30.0] * 100 + [-15.0] * 100  # 보컬도 같은 시점에 +15dB 상승 → 말소리 누설
        self.assertEqual(cues.detect_swells(env, 0.05, vocals_env=voc_rise), [])
        voc_flat = [-20.0] * 200
        self.assertEqual(cues.detect_swells(env, 0.05, vocals_env=voc_flat), [])  # 조용한 스템 + 보컬이 말하는 중
        voc_pause = [-20.0] * 98 + [-45.0] * 6 + [-20.0] * 96  # 정점 순간 말이 쉬는 틈 → 진짜 효과음/BGM
        self.assertEqual(cues.detect_swells(env, 0.05, vocals_env=voc_pause), [5.0])
        loud = [-40.0] * 100 + [-25.0] * 100  # 조용하지 않은 스템은 보컬이 말해도 막지 않음
        self.assertEqual(cues.detect_swells(loud, 0.05, vocals_env=voc_flat), [5.0])

    def test_swell_sustained_rise_vs_spike(self):  # #107
        sustained = [-40.0] * 200 + [-20.0] * 70 + [-40.0] * 30  # 10번: 3.5초 유지되는 BGM 상승
        self.assertEqual(cues.detect_swells(sustained, 0.05), [10.0])
        spike = [-40.0] * 100 + [-10.0] * 2 + [-40.0] * 98  # 0.1초 스파이크
        self.assertEqual(cues.detect_swells(spike, 0.05), [])

    def test_swell_rise_with_vocals_rising_too(self):  # #107: 말과 함께 BGM이 훨씬 크게 오르면 진짜 상승
        env = [-40.0] * 200 + [-20.0] * 70 + [-40.0] * 30
        voc = [-30.0] * 200 + [-18.0] * 100  # 보컬 +12dB, BGM +20dB
        self.assertEqual(cues.detect_swells(env, 0.05, vocals_env=voc), [10.0])

    def test_swell_bursty_stem_is_no_bgm(self):  # #107: 08번 — 대부분 조용하고 효과음만 터지는 스템
        env = ([-58.0] * 40 + [-25.0] * 30) * 4
        self.assertEqual(cues.detect_swells(env, 0.05), [])

    def test_swell_late_peak_excluded_on_quiet_stem(self):
        # 조용한 스템에서 짧은 소리 A 바로 뒤(0.8초)에 더 큰 소리 B → A 후보는 정점이 뒤쪽(B)이라 제외. B는 파일 끝이라 후보 없음
        voc = [-20.0] * 160 + [-45.0] * 30  # 두 소리 모두 보컬 휴지 구간
        only_a = [-60.0] * 160 + [-30.0] * 12 + [-60.0] * 18
        self.assertEqual(cues.detect_swells(only_a, 0.05, vocals_env=voc), [8.0])
        a_then_b = [-60.0] * 160 + [-30.0] * 12 + [-60.0] * 3 + [-20.0] * 8 + [-60.0] * 7
        self.assertEqual(cues.detect_swells(a_then_b, 0.05, vocals_env=voc), [])


class TestAdapters(Base):
    def test_available_shape(self):
        for mod in pipeline.TOOLS.values():
            ok, reason = mod.available()
            self.assertIsInstance(ok, bool)
            self.assertTrue(reason)

    def test_separate_mocked_yields_vocals_wav(self):
        work = self.tmp / "sep"
        with mock.patch.object(separate, "run_cmd", side_effect=fake_demucs_cmd):
            stems = separate.run(self.video, work)
        self.assertEqual(Path(stems["vocals"]), work / "stems" / "vocals.wav")
        self.assertTrue(Path(stems["vocals"]).is_file() and Path(stems["no_vocals"]).is_file())
        self.assertEqual(sorted(p.name for p in (work / "stems").iterdir()), ["no_vocals.wav", "vocals.wav"])

    def test_transcribe_normalize(self):
        tr = transcribe.normalize(FAKE_WHISPERX, "ko")
        self.assertEqual(tr["speakers"], ["SPEAKER_00", "SPEAKER_01"])
        filled = tr["words"][3]  # 시각이 빠진 '3초' → 이전 단어 끝·다음 단어 시작으로 보간
        self.assertEqual((filled["text"], filled["start"], filled["end"]), ("3초", 1.31, 2.6))

    def test_vision_summarize(self):
        sc = [{"id": "sc_01", "start": 0, "end": 2}, {"id": "sc_02", "start": 2, "end": 4}]
        frames = [dict(it, **vision.parse_reply(FAKE_VL[it["scene"]])) for it in vision.sample_times(sc, 4.0)]
        v = vision.summarize(frames, sc)
        self.assertEqual(v["subject_area_ratio"]["overall"], 0.75)
        self.assertTrue(v["subject_area_ratio"]["closeup"])
        self.assertEqual([c["role"] for c in v["caption_style_hierarchy"]], ["top_fixed", "bracket_note"])
        self.assertIsNone(vision.summarize([{"at": 1, "start": 0, "end": 2, "note": "x"}], None)["subject_area_ratio"])


class TestSettings(unittest.TestCase):
    def test_config_file(self):
        cfg = common.settings()
        self.assertEqual(cfg["_meta"]["id"], "analysis")
        self.assertEqual((cfg["cues"]["sfx_jump_db"], cfg["cues"]["silent_db"], cfg["cues"]["swell_rise_db"]),
                         (8.0, -50.0, 6.0))
        for section, key in [("whisper", "model"), ("vision", "model_id"), ("demucs", "model")]:
            self.assertTrue(cfg[section][key])

    def test_precedence_cli_env_config(self):
        cfg = common.settings("whisper")["model"]
        with mock.patch.dict(os.environ, {"ANALYZE_WHISPER_MODEL": ""}):
            self.assertEqual(common.setting("whisper", "model", None, "ANALYZE_WHISPER_MODEL"), cfg)
        with mock.patch.dict(os.environ, {"ANALYZE_WHISPER_MODEL": "small"}):
            self.assertEqual(common.setting("whisper", "model", None, "ANALYZE_WHISPER_MODEL"), "small")
            self.assertEqual(common.setting("whisper", "model", "medium", "ANALYZE_WHISPER_MODEL"), "medium")
        with mock.patch.dict(os.environ, {"ANALYZE_DEVICE": "cpu"}):
            self.assertEqual(common.resolve_device(), "cpu")
            self.assertEqual(common.resolve_device("cuda"), "cuda")

    def test_cue_thresholds_come_from_config(self):
        env = [-30.0] * 40 + [-26.0] * 40  # 4dB 상승: 기본 6dB로는 Swell 아님
        self.assertEqual(cues.detect_swells(env, 0.05), [])
        with mock.patch.object(cues, "settings", return_value={"swell_rise_db": 3.0, "silent_db": -50.0}):
            self.assertEqual(cues.detect_swells(env, 0.05), [2.0])


class TestPipeline(Base):
    def read(self, name, file="analysis.json"):
        return json.loads((self.out(name) / file).read_text(encoding="utf-8"))

    def test_end_to_end_local(self):
        with heavy_mocks():
            code, report = self.run_pipeline("full", meta={"job_id": "ch-sense-solve-2026-12-08"})
        self.assertEqual(code, 0, report)
        a = self.read("full")
        self.assertEqual(pipeline.validate(a), [])
        self.assertEqual(a["route"], "local")
        self.assertEqual(len(a["scenes"]), 3)
        self.assertEqual(a["transcript"]["language"], "ko")
        self.assertTrue(a["subject_area_ratio"]["closeup"])
        self.assertTrue(Path(a["stems"]["vocals"]).is_file())
        self.assertIn("point_sfx", {e["kind"] for e in a["sfx_timeline"]})
        self.assertEqual(a["variations"][0]["element"], "desaturate")
        self.assertEqual(set(report["tools"]), set(pipeline.TOOLS))
        for name, t in report["tools"].items():  # #118: 실행한 도구는 소요 시간(초)이 남는다
            if t["status"] == "ran":
                self.assertGreaterEqual(t["seconds"], 0, name)
        self.assertTrue(all(t["status"] == "ran" for t in report["tools"].values()))
        self.assertEqual(a["pending"], PARTIAL)

    def test_skip_separate_still_valid(self):
        with heavy_mocks():
            code, report = self.run_pipeline("nosep", skip=["separate"])
        self.assertEqual(code, 0)
        a = self.read("nosep")
        self.assertNotIn("stems", a)
        self.assertEqual(a["sfx_timeline"], [])
        self.assertEqual(report["tools"]["separate"]["status"], "skipped")
        self.assertTrue(any(p.startswith("sfx_timeline: 측정 안 됨") for p in report["pending"]))
        self.assertEqual(a["pending"], PARTIAL)  # sfx_timeline=[]은 '없음'이 아니라 '측정 안 됨'

    def test_missing_vision_writes_analysis_with_pending(self):
        with heavy_mocks(vision_ok=False):
            code, report = self.run_pipeline("novision")
        self.assertEqual(code, 0, report)
        a = self.read("novision")
        self.assertEqual(pipeline.validate(a), [])
        self.assertIsNone(a["subject_area_ratio"])  # 가짜 값 없이 null + pending
        self.assertEqual(a["caption_style_hierarchy"], [])
        self.assertNotIn("visual_notes", a)
        self.assertEqual(a["pending"], ["subject_area_ratio", "sfx_timeline", "bgm_mood",
                                        "caption_style_hierarchy", "variations"])
        self.assertEqual(report["tools"]["vision"]["status"], "missing")
        self.assertTrue(any(p.startswith("subject_area_ratio: 측정 안 됨") for p in report["pending"]))

    def test_draft_pending_fields_are_not_taken_from_draft(self):
        draft = {k: SAMPLE[k] for k in pipeline.FIVE}
        draft.update(subject_area_ratio=None, variations=[], pending=["subject_area_ratio", "variations"])
        with heavy_mocks(vision_ok=False, separate_ok=False):
            code, _ = self.run_pipeline("draftpend", route="gemini_web", draft=draft, skip=["cues"])
        self.assertEqual(code, 0)
        a = self.read("draftpend")
        self.assertEqual(a["pending"], ["subject_area_ratio", "variations"])
        self.assertEqual(a["sfx_timeline"], SAMPLE["sfx_timeline"])
        with heavy_mocks(separate_ok=False):  # 로컬 Qwen3-VL이 측정하면 초안의 pending을 채운다
            self.run_pipeline("draftfill", route="gemini_web", draft=draft, skip=["cues"])
        a = self.read("draftfill")
        self.assertTrue(a["subject_area_ratio"]["closeup"])
        self.assertEqual(a["pending"], ["variations"])

    def test_missing_transcribe_gemini_route_with_draft(self):
        draft = {k: SAMPLE[k] for k in pipeline.FIVE}
        with heavy_mocks(transcribe_ok=False, vision_ok=False, separate_ok=False):
            code_local, _ = self.run_pipeline("nolocal", draft=draft)
            code, report = self.run_pipeline("gemini", route="gemini_web", draft=draft)
        self.assertEqual(code_local, 2)  # route=local은 transcript 필수
        r = self.read("nolocal", "analysis.report.json")
        self.assertEqual([m.split(":")[0] for m in r["missing_required"]], ["transcript"])
        self.assertEqual(code, 0, report)
        a = self.read("gemini")
        self.assertEqual(a["route"], "gemini_web")
        self.assertEqual(a["bgm_mood"], SAMPLE["bgm_mood"])  # 5대 필드는 초안 우선
        self.assertEqual(len(a["scenes"]), 3)  # 로컬 측정값은 그대로 들어간다
        self.assertEqual((report["pending"], a["pending"]), ([], []))

    def test_brief_example_merges_as_draft(self):
        """브리프의 JSON 예시가 스키마 필드명·형태와 어긋나지 않게 한다(--draft 병합 후 검증)."""
        block = re.search(r"```json\n(.*?)```", BRIEF.read_text(encoding="utf-8"), re.S).group(1)
        draft = json.loads(block)
        self.assertEqual(set(pipeline.FIVE) - set(draft), set())
        analysis, origin = pipeline.assemble({"duration_sec": 14.5}, "gemini_web", {}, draft)
        self.assertEqual(pipeline.validate(analysis), [])
        self.assertTrue(all(origin[k] == "draft" for k in pipeline.FIVE if k not in draft["pending"]))
        self.assertEqual({k: v for k, v in analysis.items() if k not in ("source", "route")}, draft)

    def test_empty_draft_swell_does_not_overwrite_measured(self):
        draft = {k: json.loads(json.dumps(SAMPLE[k])) for k in pipeline.FIVE}
        draft["bgm_mood"] = {"segments": SAMPLE["bgm_mood"]["segments"], "swell_points": []}
        measured = {"bgm_mood": {"segments": [], "swell_points": [3.2, 9.9]}}
        a, origin = pipeline.assemble({"duration_sec": 14.5}, "gemini_web", measured, draft)
        self.assertEqual(a["bgm_mood"]["swell_points"], [3.2, 9.9])
        self.assertEqual(a["bgm_mood"]["segments"], SAMPLE["bgm_mood"]["segments"])
        # 로컬 측정이 없으면 초안 값을 그대로 쓴다
        a, _ = pipeline.assemble({"duration_sec": 14.5}, "gemini_web", {}, draft)
        self.assertEqual(a["bgm_mood"], draft["bgm_mood"])
        # 로컬이 빈 sfx_timeline이면 초안의 비어 있지 않은 값을 쓴다
        a, _ = pipeline.assemble({}, "gemini_web", {"sfx_timeline": []}, draft)
        self.assertEqual(a["sfx_timeline"], draft["sfx_timeline"])

    def test_per_scene_count_mismatch_noted_and_local_kept(self):
        draft = {k: json.loads(json.dumps(SAMPLE[k])) for k in pipeline.FIVE}
        draft["subject_area_ratio"] = {"overall": 0.4, "closeup": False, "per_scene": [
            {"scene": "sc_01", "ratio": 0.4}, {"scene": "sc_02", "ratio": 0.4}]}
        local = {"overall": 0.5, "closeup": False, "per_scene": [{"scene": "sc_01", "ratio": 0.5}]}
        notes = []
        a, origin = pipeline.assemble({}, "gemini_web", {"subject_area_ratio": local}, draft, notes)
        self.assertEqual(a["subject_area_ratio"], local)
        self.assertEqual(origin["subject_area_ratio"], "local")
        self.assertEqual(len(notes), 1)
        self.assertIn("Gemini 장면 수 2 ≠ 로컬 1", notes[0])

    def test_doctor(self):
        buf = io.StringIO()
        code = pipeline.doctor(out=buf)
        self.assertEqual(code, 0)
        for name in list(pipeline.TOOLS) + ["jsonschema"]:
            self.assertIn(name, buf.getvalue())

    def test_cli_run_and_bad_skip(self):
        out = self.out("cli")
        with heavy_mocks(), contextlib.redirect_stdout(io.StringIO()) as buf:
            code = pipeline.main(["run", str(self.video), "--out", str(out), "--skip", "separate",
                                  "--scene-backend", "ffmpeg", "--title", "테스트"])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertEqual(self.read("cli")["source"]["title"], "테스트")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            pipeline.main(["run", str(self.video), "--out", str(out), "--skip", "nope"])


if __name__ == "__main__":
    unittest.main()
