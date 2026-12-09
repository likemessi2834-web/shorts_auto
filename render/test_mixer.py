"""BGM 덕킹·효과음 믹서 테스트 (T-14, #57).

실행: 저장소 루트에서 `python -m unittest render/test_mixer.py`
- 실제 실행: numpy 신호 처리, FFmpeg(BGM 디코딩·loudnorm), studio/jobs·timeline(임시 media 폴더), 스키마 검증.
- 생성 신호: 음성 = 1kHz 사인(알려진 구간), BGM = 200Hz 상수 사인. 대역별 FFT로 BGM 레벨만 잰다.
- catalog.json의 실제 곡은 쓰지 않고(길이·내용이 일정치 않음) 임시 catalog로 바꿔 끼운다. 실제 catalog 정합성은 따로 검사한다.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from render import mixer, sfx, sfx_cues, voice_align
from render.audio_io import read_wav, rms_db, write_wav
from render.common import ROOT, atomic_write_json
from render.test_voice_track import JOB, TEXTS, timeline_json

SR = 48000
VOICE_F, BGM_F = 1000.0, 200.0


def sine(freq, sec, amp=0.3):
    return amp * np.sin(2 * np.pi * freq * np.arange(int(sec * SR)) / SR)


def band_db(x, freq, sr=SR):
    """freq Hz 성분의 진폭(dBFS, 사인 진폭 기준) — 다른 대역(음성·효과음)을 걸러 BGM만 잰다."""
    x = np.asarray(x, dtype=np.float64).reshape(len(x), -1).mean(axis=1)
    t = np.arange(len(x)) / sr
    c = 2 * abs(np.sum(x * np.exp(-2j * np.pi * freq * t))) / len(x)
    return 20 * np.log10(max(c, 1e-9))


def alignment(duration=12.0):
    entries = [{"id": f"ln_{i:02d}", "voice": "A", "text": t, "start": 2.0 * (i - 1), "end": 2.0 * i - 0.3}
               for i, t in enumerate(TEXTS, 1)]
    return voice_align.build_alignment(JOB, entries, None, "selected.wav", duration, "manifest")


def voice_signal(spans, total):
    v = np.zeros(int(total * SR))
    for s, e in spans:
        v[int(s * SR):int(e * SR)] = sine(VOICE_F, e - s)
    return v


class DuckLevelTest(unittest.TestCase):
    """합성 신호: BGM 레벨이 음성 구간에서 정확히 14dB 낮은지."""

    def test_envelope_is_exact_inside_and_unity_outside(self):
        n = 10 * SR
        env = mixer.gain_envelope(n, SR, [(3.0, 5.0)], -14.0)
        self.assertAlmostEqual(20 * np.log10(env[int(4 * SR)]), -14.0, places=6)
        self.assertAlmostEqual(20 * np.log10(env[int(3.0 * SR)]), -14.0, places=2)
        self.assertEqual(env[int(1 * SR)], 1.0)
        self.assertEqual(env[int(9 * SR)], 1.0)
        # attack: 음성 시작 전에 이미 내려가고, release: 끝난 뒤 서서히 올라온다
        self.assertLess(env[int(2.95 * SR)], 1.0)
        self.assertLess(env[int(5.1 * SR)], 1.0)

    def test_bgm_14db_lower_under_voice(self):
        spans = [(2.0, 4.0), (6.0, 8.0)]
        total = 10.0
        voice, bgm = voice_signal(spans, total), np.stack([sine(BGM_F, total)] * 2, axis=1)
        parts = mixer.mix_audio(voice, bgm, SR, spans, [], {}, duck_db=-14.0, bgm_gain_db=0.0)
        mix = parts["mix"]
        inside = band_db(mix[int(2.2 * SR):int(3.8 * SR)], BGM_F)
        outside = band_db(mix[int(4.8 * SR):int(5.8 * SR)], BGM_F)   # 릴리스 이후
        self.assertAlmostEqual(outside - inside, 14.0, delta=1.0)
        # 믹스 속 음성은 그대로(덕킹은 BGM에만)
        self.assertAlmostEqual(band_db(mix[int(2.2 * SR):int(3.8 * SR)], VOICE_F), 20 * np.log10(0.3), delta=0.5)

    def test_duck_db_is_configurable(self):
        env = mixer.gain_envelope(4 * SR, SR, [(1.0, 3.0)], -8.0)
        self.assertAlmostEqual(20 * np.log10(env[2 * SR]), -8.0, places=6)

    def test_regions_merge_short_gaps(self):
        al = alignment()  # 줄 사이 틈 0.3초
        self.assertEqual(mixer.duck_regions(al), [(0.0, 9.7)])                       # 기본 병합 한계 0.35초
        self.assertEqual(mixer.duck_regions(al, merge_gap=0.25),
                         [(0.0, 1.7), (2.0, 3.7), (4.0, 5.7), (6.0, 7.7), (8.0, 9.7)])

    def test_sound_cut_drop_silences_bgm_before_cue(self):
        drops = [(5.0 - 0.5, 5.0)]
        env = mixer.gain_envelope(8 * SR, SR, [], -14.0, drops=drops)
        self.assertLess(20 * np.log10(env[int(4.75 * SR)]), -50)
        self.assertEqual(env[int(2 * SR)], 1.0)

    def test_loop_and_fades(self):
        short = np.stack([sine(300, 1.0)] * 2, axis=1)
        out = mixer.loop_to(short, 3 * SR, SR)
        self.assertEqual(out.shape, (3 * SR, 2))
        f = mixer.fades(3 * SR, SR)
        self.assertEqual(f[0], 0.0)
        self.assertAlmostEqual(float(f[int(1.5 * SR)]), 1.0)
        self.assertLess(float(f[-2]), 0.01)


class SfxTest(unittest.TestCase):
    def test_every_sensory_sfx_id_has_a_generator(self):
        ids = [i["id"] for i in sfx.knowledge_items()]
        self.assertGreaterEqual(len(ids), 10)
        for sid in ids:
            y = sfx.generate(sid, SR)
            self.assertGreater(len(y), 0, sid)
            self.assertAlmostEqual(float(np.max(np.abs(y))), sfx.PEAK, places=2)
            self.assertTrue(np.all(np.isfinite(y)), sid)

    def test_generators_are_deterministic_and_cached(self):
        with tempfile.TemporaryDirectory() as d:
            a = sfx.load("whoosh", d, SR)
            self.assertTrue(sfx.cache_path(d, "whoosh", SR).is_file())
            b = sfx.load("whoosh", d, SR)
            np.testing.assert_allclose(a, b)
            np.testing.assert_allclose(sfx.generate("crunch", SR), sfx.generate("crunch", SR))
            np.testing.assert_allclose(a, sfx.generate("whoosh", SR), atol=1e-3)

    def test_option_ids_all_have_profiles(self):
        prefs = json.loads(mixer.STYLE_PREFS.read_text(encoding="utf-8"))["items"]
        for item in prefs:
            if item["id"] == "sfx":
                self.assertEqual({o["id"] for o in item["options"]}, set(sfx_cues.PROFILES))
        for profile in sfx_cues.PROFILES.values():
            for key, sid in profile.items():
                if key != "keyword":
                    self.assertIn(sid, sfx.GENERATORS)
        for sid in list(sfx_cues.KEYWORD_SFX.values()) + list(sfx_cues.BGM_DROP_S):
            self.assertIn(sid, sfx.GENERATORS)


class CueTest(unittest.TestCase):
    def setUp(self):
        self.tl = timeline_json()
        self.tl["edits"].append({"id": "ed_03", "op": "motion_card", "start": 4.0, "end": 8.0, "target": "sc_02",
                                 "params": {"kind": "rank_countdown"}})
        self.al = alignment()
        self.items = sfx.knowledge_items()

    def cues(self, option, **kw):
        return sfx_cues.derive_cues(self.tl, self.al, option, 12.0, self.items, **kw)

    def test_whoosh_pop_places_hook_scene_and_rank_cues_with_reasons(self):
        cues, _ = self.cues("whoosh_pop")
        self.assertEqual(cues[0]["sfx"], "pop")
        self.assertEqual((cues[0]["at"], cues[0]["kind"]), (0.0, "hook"))
        self.assertTrue(any(c["sfx"] == "whoosh" and c["kind"] == "scene" for c in cues))
        for c in cues:
            self.assertTrue(c["reason"])
            self.assertIn("gain_db", c)
        self.assertEqual([c["at"] for c in cues], sorted(c["at"] for c in cues))

    def test_density_is_modest(self):
        cues, notes = self.cues("whoosh_pop")
        self.assertLessEqual(len(cues), sfx_cues.cue_limit(12.0))
        for a, b in zip(cues, cues[1:]):
            self.assertGreaterEqual(b["at"] - a["at"], sfx_cues.MIN_GAP_S - 1e-9)
        self.assertTrue(notes)  # 후보가 더 있었으나 제외한 이유가 남는다

    def test_sound_cut_reveal_drops_bgm_at_rank_one(self):
        cues, _ = self.cues("sound_cut")
        self.assertEqual(len(cues), 1)
        c = cues[0]
        self.assertEqual((c["sfx"], c["kind"], c["at"]), ("sound_cut_music_drop", "reveal", 8.0))  # ln_05 = 1위 공개
        self.assertEqual(c["bgm_drop"], [7.5, 8.0])

    def test_explosion_option_uses_reveal(self):
        cues, _ = self.cues("explosion_red")
        self.assertIn("explosion_red_caption", [c["sfx"] for c in cues])

    def keyword_cues(self, word, items):
        self.al["lines"][2]["words"] = [{"text": word, "start": 4.95, "end": 5.3}]
        return [c for c in sfx_cues.derive_cues(self.tl, self.al, "whoosh_pop", 30.0, items)[0]  # 30초면 상한 6개
                if c["kind"] == "keyword"]

    def test_keyword_words_map_to_sfx(self):
        kw = self.keyword_cues("탄산이", self.items)
        self.assertEqual([(c["sfx"], c["at"]) for c in kw], [("carbonation_sound", 4.95)])
        self.assertIn("탄산", kw[0]["reason"])

    def test_triggers_field_in_knowledge_extends_keywords(self):
        self.assertEqual(self.keyword_cues("푸딩이", self.items), [])
        items = [dict(i, triggers=["푸딩"]) if i["id"] == "crunch" else i for i in self.items]
        self.assertEqual([c["sfx"] for c in self.keyword_cues("푸딩이", items)], ["crunch"])

    def test_unknown_option_falls_back_with_note(self):
        cues, notes = self.cues("nope")
        self.assertTrue(cues)
        self.assertTrue(any("nope" in n for n in notes))

    def test_works_without_timeline(self):
        cues, _ = sfx_cues.derive_cues(None, self.al, "whoosh_pop", 12.0, self.items)
        self.assertEqual(cues[0]["kind"], "hook")


class CatalogTest(unittest.TestCase):
    def test_mood_tracks_exist_in_catalog_and_taxonomy(self):
        catalog = mixer.load_catalog()
        moods = {i["id"] for i in json.loads((ROOT / "prompts/knowledge/bgm_mood_taxonomy.json").read_text("utf-8"))["items"]}
        prefs = json.loads(mixer.STYLE_PREFS.read_text(encoding="utf-8"))["items"]
        options = {o["id"] for it in prefs if it["id"] == "bgm" for o in it["options"]}
        self.assertEqual(options - set(mixer.MOOD_TRACKS), set())
        self.assertTrue(set(mixer.MOOD_TRACKS) <= moods)
        for tracks in mixer.MOOD_TRACKS.values():
            for t in tracks:
                self.assertIn(t, catalog)
                self.assertTrue((mixer.BGM_BASE / catalog[t]["file"]).is_file(), t)
        self.assertIn(mixer.DEFAULT_TRACK, catalog)

    def test_pick_track(self):
        self.assertEqual(mixer.pick_track("mood_urgent")[0], "cut_and_run")
        track, note = mixer.pick_track("season_winter")
        self.assertEqual(track, mixer.DEFAULT_TRACK)
        self.assertIn("season_winter", note)


class JobMixTest(unittest.TestCase):
    """임시 media 폴더의 job: 음성 + 정렬 + 타임라인 + 선택된 BGM·효과음 요소 → mix.wav·mix.json."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="mixer-test-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.index = self.tmp / "media" / "index.json"
        mixer.jobs.create_job("discovery-shop", "2026-12-08", index=self.index)
        # 임시 BGM 곡(200Hz 상수 사인, 5초 → 12초로 루프) + 임시 catalog
        bgm_dir = self.tmp / "bgm"
        write_wav(bgm_dir / "tone.wav", np.stack([sine(BGM_F, 5.0)] * 2, axis=1), SR)
        atomic_write_json(bgm_dir / "catalog.json", {"tracks": {"carefree": {
            "file": "bgm/tone.wav", "title": "Tone", "mood": "test", "credit": "Test credit"}}})
        patches = [mock.patch.object(mixer, "BGM_DIR", bgm_dir), mock.patch.object(mixer, "BGM_BASE", self.tmp),
                   mock.patch.dict(mixer.MOOD_TRACKS, {"mood_comic": ["carefree"]})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        vdir = mixer.voice_track.voice_dir(JOB, self.index)
        vdir.mkdir(parents=True)
        self.al = alignment()
        write_wav(vdir / "selected.wav", voice_signal(mixer.duck_regions(self.al), 12.0), SR)
        atomic_write_json(vdir / "alignment.json", self.al)
        mixer.studio_timeline.init_timeline(JOB, timeline_json(), self.index)

    def choose(self, element, option_id, label):
        mixer.jobs.candidates_ready(JOB, element, agent_pick={"id": option_id, "label": label}, index=self.index)
        mixer.jobs.select(JOB, element, {"id": option_id, "label": label}, index=self.index)

    def mix(self, **kw):
        return mixer.build_mix(JOB, index=self.index, log=lambda *_: None, **kw)

    def test_mix_wav_and_manifest(self):
        self.choose("BGM", "mood_comic", "코믹")
        self.choose("효과음", "whoosh_pop", "후쉬/팝")
        man = self.mix()
        out = self.tmp / "media" / JOB / "믹스"
        wav, sr = read_wav(out / "mix.wav")
        self.assertEqual((sr, wav.shape[1], len(wav)), (48000, 2, 12 * SR))
        self.assertEqual(json.loads((out / "mix.json").read_text("utf-8")), man)
        self.assertEqual((man["bgm"]["track"], man["bgm"]["element_option"], man["bgm"]["option_source"]),
                         ("carefree", "mood_comic", "선택 완료"))
        self.assertEqual(man["bgm"]["credit"], "Test credit")
        self.assertEqual(man["duck"]["db"], -14.0)
        self.assertEqual(man["duck"]["regions"], [list(r) for r in mixer.duck_regions(self.al)])
        self.assertEqual(man["sfx"]["element_option"], "whoosh_pop")
        self.assertTrue(man["sfx"]["cues"])
        self.assertTrue(all(c["reason"] for c in man["sfx"]["cues"]))
        self.assertTrue((self.tmp / "media" / "sfx_cache" / "pop_48000.wav").is_file())

    def test_bgm_is_14db_down_under_voice_in_real_file(self):
        self.choose("BGM", "mood_comic", "코믹")
        self.choose("효과음", "sound_cut", "사운드 컷")  # 효과음은 8.0초 한 곳뿐 — 측정 구간을 피한다
        self.mix()
        wav, _ = read_wav(self.tmp / "media" / JOB / "믹스" / "mix.wav")
        inside = band_db(wav[int(2.3 * SR):int(3.5 * SR)], BGM_F)    # ln_02 (2.0~3.7)
        gap = band_db(wav[int(3.75 * SR):int(3.95 * SR)], BGM_F)      # 줄 사이 0.3초 틈: 합쳐져 덕킹 유지
        outside_tail = band_db(wav[int(10.4 * SR):int(10.9 * SR)], BGM_F)  # 마지막 줄 뒤 릴리스 이후
        self.assertAlmostEqual(outside_tail - inside, 14.0, delta=1.0)
        self.assertAlmostEqual(gap, inside, delta=0.5)

    def test_not_yet_selected_uses_agent_pick_and_default(self):
        man = self.mix()  # 요소는 '생성 중' → first_choice
        self.assertIn("first_choice", man["bgm"]["option_source"])
        mixer.jobs.candidates_ready(JOB, "BGM", agent_pick={"id": "mood_comic", "label": "코믹"}, index=self.index)
        man = self.mix()
        self.assertIn("에이전트 1순위", man["bgm"]["option_source"])

    def test_duck_db_override_and_bgm_override(self):
        man = self.mix(duck_db=-8.0, bgm_override="carefree")
        self.assertEqual(man["duck"]["db"], -8.0)
        self.assertEqual(man["bgm"]["track_source"], "--bgm 지정")
        with self.assertRaises(mixer.ToolError):
            self.mix(bgm_override="nope")

    def test_missing_alignment_is_reported(self):
        (mixer.voice_track.voice_dir(JOB, self.index) / "alignment.json").unlink()
        with self.assertRaises(mixer.ToolError):
            self.mix()

    def test_loudnorm_is_optional_and_recorded(self):
        man = self.mix(do_loudnorm=True)
        self.assertTrue(man["loudnorm"]["applied"])
        wav, sr = read_wav(self.tmp / "media" / JOB / "믹스" / "mix.wav")
        self.assertEqual((sr, wav.shape[1]), (48000, 2))

    def test_record_to_timeline_patch_is_valid_and_idempotent(self):
        man = self.mix()
        patch = mixer.record_to_timeline(JOB, man, self.index)
        self.assertEqual(patch["status"], "승인")
        tl = mixer.studio_timeline.get_timeline(JOB, self.index)
        self.assertEqual(tl["audio"]["bgm"], {"ref": "carefree", "gain_db": -6.0})
        self.assertEqual(len(tl["audio"]["sfx"]), len(man["sfx"]["cues"]))
        self.assertEqual([e["params"] for e in tl["edits"] if e["op"] == "ducking"], [{"gain_db": -14.0}])
        man2 = self.mix()  # 타임라인 audio.bgm이 이제 곡·이득을 정한다
        self.assertEqual(man2["bgm"]["track_source"], "타임라인 audio.bgm.ref")
        self.assertIsNone(mixer.record_to_timeline(JOB, man2, self.index))

    def test_cli_mix_and_sfx_preview(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = mixer.main(["mix", JOB, "--index", str(self.index), "--duck-db", "-10", "--record"])
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("믹스 완료", out.getvalue())
        self.assertIn("타임라인 패치 승인", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = mixer.main(["mix", "nope-2026-12-08", "--index", str(self.index)])
        self.assertEqual(rc, 1)
        prev = self.tmp / "preview"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mixer.main(["sfx-preview", "--out", str(prev)]), 0)
        self.assertEqual(len(list(prev.glob("*.wav"))), len(sfx.GENERATORS))


class RmsHelperTest(unittest.TestCase):
    def test_rms_db(self):
        self.assertAlmostEqual(rms_db(sine(440, 1.0, 1.0)), -3.01, places=1)
        self.assertEqual(rms_db(np.zeros(10)), -120.0)


if __name__ == "__main__":
    unittest.main()
