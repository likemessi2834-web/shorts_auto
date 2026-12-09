"""analyze/voice.py 테스트 (#109): 합성 신호(건조 vs 잔향, 12kHz 차단, 가짜 임베딩 군집)와 variations 병합.

실행: 저장소 루트에서 `python -m unittest analyze.test_voice`
CAM++ ONNX는 쓰지 않는다(저장소 밖 모델). 임베딩 단계는 가짜 벡터로 군집화만 검증하고,
run()은 모델 경로를 없는 파일로 줘서 degraded 경로를 검증한다.
"""

import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from analyze import pipeline, voice

SR = 44100
RNG = np.random.default_rng(7)


def speechlike(n, f0=140.0):
    """n샘플: 모음처럼 배음이 많은 유성음 + 음절 진폭 변조(약 4Hz)."""
    t = np.arange(n) / SR
    y = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 40))
    env = 0.55 + 0.45 * np.sin(2 * np.pi * 4 * t)
    y = y * 0.1 + RNG.standard_normal(n) * 0.03  # 마찰음 같은 광대역 성분(12kHz 이상에도 에너지)
    return (y * env).astype("float32")


def build(words, total, reverb=False, lowpass=None, noise=0.0, decorrelate=False):
    """단어 구간(start,end)에 음성을 넣은 신호. reverb: 0.5초 잔향, noise: 상시 잡음 진폭."""
    x = np.zeros(int(total * SR), dtype="float32")
    for a, b in words:
        i, j = int(a * SR), int(b * SR)
        x[i:j] += speechlike(j - i)
    if reverb:
        n = int(0.5 * SR)
        ir = (RNG.standard_normal(n) * np.exp(-np.arange(n) / (0.12 * SR))).astype("float32")
        ir[0] = 1.0
        x = np.convolve(x, ir)[:len(x)].astype("float32")
    if lowpass:
        from scipy.signal import butter, sosfilt
        x = sosfilt(butter(8, lowpass, fs=SR, output="sos"), x).astype("float32")
    if noise:
        x = x + (RNG.standard_normal(len(x)) * noise).astype("float32")
    if decorrelate:  # 오른쪽 채널은 약간 시간 어긋난 다른 혼합(스테레오 녹음 흉내)
        right = np.roll(x, 211) * 0.6 + (RNG.standard_normal(len(x)) * 0.01).astype("float32")
        return np.stack([x, right.astype("float32")], axis=1)
    return np.stack([x, x], axis=1)


WORDS_T = [(0.2, 0.7), (0.9, 1.5), (1.7, 2.3), (2.9, 3.5), (3.7, 4.3), (4.9, 5.5)]  # 틈 0.2~0.6초


def words_of(spans):
    return [{"text": f"w{i}", "start": a, "end": b} for i, (a, b) in enumerate(spans)]


class SegmentTest(unittest.TestCase):
    def test_join_split_and_short_merge(self):
        w = words_of([(0.0, 0.5), (0.6, 1.2), (1.3, 1.9),      # 틈 0.1 → 한 구간
                      (2.5, 2.9),                               # 짧은 구간(0.4) → 이웃에 붙음
                      (5.0, 5.6), (5.7, 6.3)])
        segs = voice.segment_words(w)
        # 짧은 단어(2.5~2.9)는 앞 구간과의 틈 0.6, 뒤 구간과의 틈 2.1 → 틈이 작은 앞 구간에 붙는다
        self.assertEqual([s["idx"] for s in segs], [[0, 1, 2, 3], [4, 5]])
        self.assertAlmostEqual(segs[0]["end"], 2.9)

    def test_long_segment_split_at_largest_gap(self):
        spans = [(i * 0.55, i * 0.55 + 0.45) for i in range(10)]  # 틈 0.1, 전체 5.4초
        spans[5] = (spans[5][0] + 0.15, spans[5][1] + 0.15)       # 5번째 앞 틈만 0.25 → 여기서 쪼갠다
        spans = spans[:6] + [(a + 0.15, b + 0.15) for a, b in spans[6:]]
        segs = voice.segment_words(words_of(spans))
        self.assertGreaterEqual(len(segs), 2)
        self.assertEqual(sorted(i for s in segs for i in s["idx"]), list(range(10)))
        self.assertTrue(all(s["end"] - s["start"] <= voice.SEG_MAX_SEC + 0.01 for s in segs))


class AcousticTest(unittest.TestCase):
    def feats(self, **kw):
        w = words_of(WORDS_T)
        data = build(WORDS_T, 6.5, **kw)
        seg = {"start": WORDS_T[0][0], "end": WORDS_T[-1][1], "idx": list(range(len(w)))}
        return voice.segment_features(data, SR, w, seg, None)

    def test_dry_vs_reverberant(self):
        dry, wet = self.feats(), self.feats(reverb=True, noise=0.003)
        self.assertLess(dry["gap_db"], -45)                    # 틈이 디지털 무음
        self.assertGreater(wet["gap_db"], dry["gap_db"] + 15)  # 잔향·잡음은 틈에 에너지를 남긴다
        self.assertLess(dry["decay_sec"], wet["decay_sec"])
        p_dry, votes_dry = voice.score(dry)
        p_wet, votes_wet = voice.score(wet)
        self.assertGreater(votes_dry["gap_db"], 0.9)    # 틈 잡음 투표: 건조=TTS, 잔향·잡음=실제 음성
        self.assertLess(votes_wet["gap_db"], 0)
        self.assertGreater(p_dry, p_wet + 0.15)

    def test_lowpass_at_12khz_lowers_high_band(self):
        full, low = self.feats(), self.feats(lowpass=11000)
        self.assertLess(low["hf_db"], full["hf_db"] - 20)

    def test_stereo_decorrelated_is_live_evidence_but_mono_is_neutral(self):
        mono = self.feats()
        self.assertGreater(mono["lr_corr"], 0.99)
        _, votes = voice.score(mono)
        self.assertNotIn("lr_corr", votes)  # 모노는 TTS 증거로 세지 않는다
        st = self.feats(decorrelate=True)
        self.assertLess(st["lr_corr"], 0.9)
        _, votes = voice.score(st)
        self.assertLess(votes["lr_corr"], 0)

    def test_no_measurable_features_gives_half(self):
        p, votes = voice.score({k: None for k in voice.ANCHORS})
        self.assertEqual((p, votes), (0.5, {}))
        self.assertEqual(voice.label_of(0.5), "unknown")


class ClusterAssignTest(unittest.TestCase):
    def test_cluster_embeddings_separates_two_voices(self):
        base = RNG.standard_normal((2, 192))
        embs = []
        for k in (0, 1, 0, 1, 0):
            v = base[k] + RNG.standard_normal(192) * 0.15
            embs.append(v / np.linalg.norm(v))
        lab = voice.cluster_embeddings(embs)
        self.assertEqual(lab[0], lab[2])
        self.assertEqual(lab[0], lab[4])
        self.assertEqual(lab[1], lab[3])
        self.assertNotEqual(lab[0], lab[1])
        self.assertEqual(voice.cluster_embeddings([embs[0]]), [0])

    def test_assign_names_labels_and_voice_variations(self):
        w = words_of([(0.0, 1.0), (1.2, 2.0), (3.0, 4.0), (4.2, 5.0), (9.0, 10.0)])
        segs = [{"start": 0.0, "end": 2.0, "idx": [0, 1]}, {"start": 3.0, "end": 5.0, "idx": [2, 3]},
                {"start": 9.0, "end": 10.0, "idx": [4]}]
        tts = {"gap_db": -60.0, "decay_sec": 0.05, "hf_db": -60.0, "loud_std_db": 4.0, "lr_corr": 1.0, "f0_std_st": 2.0}
        live = {"gap_db": -3.0, "decay_sec": 0.4, "hf_db": -30.0, "loud_std_db": 8.0, "lr_corr": 0.3, "f0_std_st": 8.0}
        speaker, cinfo, sscores, variations = voice.assign(w, segs, [tts, tts, live], [0, 0, 1], 12.0)
        self.assertEqual(speaker, ["tts_1"] * 4 + ["live_1"])
        self.assertEqual(cinfo[0]["label"], "tts")
        self.assertEqual(cinfo[1]["label"], "live")
        self.assertEqual(len(variations), 2)  # 0~2초와 3~5초 사이 틈이 VOICE_SPAN_JOIN_SEC(1.0) 이상 → 두 구간
        v = variations[0]
        self.assertEqual((v["element"], v["start"], v["end"]), ("voice", 0.0, 2.0))
        self.assertRegex(v["description"], r"^TTS 내레이션 \(p=0\.\d\d, 자동 측정\)$")
        self.assertEqual(len(sscores), 3)

    def test_variations_split_when_gap_is_long(self):
        w = words_of([(0.0, 1.0), (6.0, 7.0)])
        segs = [{"start": 0.0, "end": 1.0, "idx": [0]}, {"start": 6.0, "end": 7.0, "idx": [1]}]
        tts = {"gap_db": -60.0, "decay_sec": 0.05, "hf_db": -60.0, "loud_std_db": 4.0, "lr_corr": 1.0, "f0_std_st": 2.0}
        _, _, _, variations = voice.assign(w, segs, [tts, tts], [0, 1], 8.0)
        self.assertEqual([(v["start"], v["end"]) for v in variations], [(0.0, 1.0), (6.0, 7.0)])


class RunTest(unittest.TestCase):
    def test_run_degraded_without_onnx_and_labels_by_acoustics(self):
        with tempfile.TemporaryDirectory() as tmp:
            spans = [(0.2, 0.9), (1.1, 1.8), (2.0, 2.7), (3.3, 4.0), (4.2, 4.9), (5.1, 5.8)]  # 틈 0.2 / 0.6
            wav = Path(tmp) / "vocals.wav"
            sf.write(str(wav), build(spans, 6.5), SR)
            r = voice.run(None, tmp, words=words_of(spans), vocals_stem=wav, onnx_path=str(Path(tmp) / "none.onnx"))
        self.assertEqual(r["report"]["status"], "degraded")
        self.assertIn("보정(calibrated)된 확률이 아니다", voice.__doc__)  # p의 한계를 모듈 설명에 남겨 뒀는지
        self.assertTrue(all(s and s.startswith("tts_") for s in r["speakers"]))
        self.assertEqual(len(r["variations"]), 1)
        self.assertIn("segment_scores", r["report"])

    def test_run_without_words_or_stem(self):
        self.assertEqual(voice.run(None, None, words=[])["speakers"], [])
        with self.assertRaises(Exception):
            voice.run(None, None, words=words_of([(0, 1)]), vocals_stem=None)


class MergeTest(unittest.TestCase):
    LOCAL = [{"element": "desaturate", "start": 5.0, "end": 6.0, "description": "채도 급감"},
             {"element": "voice", "start": 1.0, "end": 4.0, "description": "TTS 내레이션 (p=0.80, 자동 측정)"}]

    def merge(self, draft_vars):
        draft = {"variations": draft_vars}
        notes = []
        analysis, origin = pipeline.assemble({}, "gemini_web", {"variations": self.LOCAL}, draft, notes)
        return analysis, origin, notes

    def test_union_keeps_local_and_adds_other_draft_elements(self):
        a, origin, notes = self.merge([{"element": "meme_audio", "start": 2.0, "end": 2.5, "description": "밈"}])
        self.assertEqual([v["element"] for v in a["variations"]], ["voice", "meme_audio", "desaturate"])
        self.assertEqual(origin["variations"], "draft")
        self.assertEqual(notes, [])

    def test_same_element_overlap_uses_local_and_notes_conflict(self):
        a, _, notes = self.merge([{"element": "voice", "start": 0.5, "end": 4.5, "description": "Gemini: 내레이션"},
                                  {"element": "voice", "start": 9.0, "end": 10.0, "description": "Gemini: 추가 구간"}])
        voices = [v for v in a["variations"] if v["element"] == "voice"]
        self.assertEqual([v["start"] for v in voices], [1.0, 9.0])
        self.assertIn("TTS", voices[0]["description"])
        self.assertEqual(len(notes), 1)
        self.assertIn("variations[voice]", notes[0])

    def test_empty_draft_does_not_drop_local(self):
        a, _, _ = self.merge([])
        self.assertEqual(len(a["variations"]), 2)

    def test_apply_voice_writes_speakers_and_variations(self):
        measured = {"transcript": {"language": "ko", "words": words_of([(0, 1), (2, 3)])},
                    "variations": [dict(self.LOCAL[0])]}
        vr = {"speakers": ["tts_1", "live_1"], "variations": [dict(self.LOCAL[1])],
              "report": {"status": "degraded", "segments": 2}}
        tool = {"status": "ran", "detail": "x"}
        pipeline._apply_voice(measured, vr, tool)
        self.assertEqual([w["speaker"] for w in measured["transcript"]["words"]], ["tts_1", "live_1"])
        self.assertEqual(measured["transcript"]["speakers"], ["live_1", "tts_1"])
        self.assertEqual([v["element"] for v in measured["variations"]], ["voice", "desaturate"])
        self.assertEqual((tool["status"], tool["segments"]), ("degraded", 2))


if __name__ == "__main__":
    unittest.main()
