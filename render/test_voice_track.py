"""job 음성 합성·정렬·싱크 검사 테스트 (T-13, #56).

실행: 저장소 루트에서 `python -m unittest render/test_voice_track.py`
- 실제 실행: FFmpeg(줄 이어 붙이기·휴지), studio/jobs·timeline(임시 media 폴더), 스키마 검증.
- 모의(mock): TTS 엔진(render/test_tts.py의 가짜 엔진), WhisperX(voice_align.whisperx_words·transcribe.available).
  torch·whisperx·CosyVoice는 설치하지 않는다.
"""

import contextlib
import copy
import io
import json
import unittest
from unittest import mock

from analyze.common import atomic_write_json
from render import test_tts as TT  # 모듈로만 가져온다(테스트 클래스가 두 번 돌지 않게)
from render import tts, voice_align, voice_track as VT
from render.common import wav_info

JOB = "discovery-shop-2026-12-08"
TEXTS = ["이 디저트 1위 아무도 몰랐다", "5위는 바닐라 푸딩입니다", "기준은 가격 대비 맛입니다",
         "3위는 진하고 꾸덕한 초코 케이크", "정리하면 1위는 크림빵입니다"]


def script_json(mode="single"):
    lines = [{"id": f"ln_{i:02d}", "beat_id": "hook" if i == 1 else "countdown",
              "voice": "B" if mode == "dual" and i % 2 == 0 else "A", "text": t, "speed": 1.0,
              "pause_after_s": 0.4 if i == 3 else 0} for i, t in enumerate(TEXTS, 1)]
    return {"voice_mode": mode, "lines": lines}


def timeline_json(mode="single", duration=12.0):
    voices = {"A": {"role": "main", "profile": "auto:main"}}
    if mode == "dual":
        voices["B"] = {"role": "narration", "profile": "auto:narration"}
    lines = [{"id": f"ln_{i:02d}", "scene": f"sc_{(i + 1) // 2:02d}", "start": round(2.0 * (i - 1), 2),
              "end": round(2.0 * i - 0.3, 2), "text": t, "voice": "B" if mode == "dual" and i % 2 == 0 else "A"}
             for i, t in enumerate(TEXTS, 1)]
    return {"job_id": JOB, "variant": "A", "revision": 0, "aspect_ratio": "9:16", "duration_sec": duration,
            "voice": {"mode": mode, "voices": voices},
            "scenes": [{"id": "sc_01", "start": 0, "end": 4.0}, {"id": "sc_02", "start": 4.0, "end": 8.0},
                       {"id": "sc_03", "start": 8.0, "end": duration}],
            "lines": lines,
            "captions": [{"id": f"cap_{i:02d}", "start": ln["start"], "end": ln["end"], "text": ln["text"],
                          "line": ln["id"]} for i, ln in enumerate(lines, 1)],
            "edits": [{"id": "ed_01", "op": "top_caption", "start": 0, "end": duration, "params": {"text": "TOP"}},
                      {"id": "ed_02", "op": "pause_insert", "start": lines[2]["end"], "target": "ln_03",
                       "params": {"duration_sec": 0.4}}],
            "patches": []}


class Base(TT.Base):
    def setUp(self):
        super().setUp()
        self.index = self.tmp / "media" / "index.json"
        VT.jobs.create_job("discovery-shop", "2026-12-08", index=self.index)
        self.make_voice("host", role="main")
        self.make_voice("sidekick", role="narration")

    def put_script(self, mode="single"):
        d = VT.jobs.element_dir(JOB, VT.SCRIPT, self.index)
        d.mkdir(parents=True, exist_ok=True)
        atomic_write_json(d / "selected.json", script_json(mode))

    def put_timeline(self, mode="single", duration=12.0):
        VT.studio_timeline.init_timeline(JOB, timeline_json(mode, duration), self.index)

    def synth(self, **kw):
        with mock.patch.dict("os.environ", {"TTS_ENGINE": "fake"}):
            return VT.synth(JOB, index=self.index, log=lambda *_: None, **kw)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.dict("os.environ", {"TTS_ENGINE": "fake"}):
            rc = VT.main([argv[0], JOB, "--index", str(self.index), *argv[1:]])
        return rc, out.getvalue(), err.getvalue()

    def element(self):
        return VT.jobs.get_job(JOB, self.index)["elements"][VT.VOICE]


class PausePerLineTest(Base):
    def test_pause_after_widens_gap_and_is_optional(self):
        lines = self.tmp / "lines.json"
        atomic_write_json(lines, [{"voice": "A", "text": "가나다", "pause_after": 0.5, "id": "ln_01"},
                                  {"voice": "A", "text": "라마바"}])
        m = tts.say_dual(lines, self.tmp / "d.wav", "fake", voice_a="host", log=lambda *_: None)
        first, second = m["lines"]
        self.assertEqual(first["id"], "ln_01")
        self.assertAlmostEqual(second["start"] - first["end"], 0.25 + 0.5, delta=0.02)
        self.assertNotIn("pause_after", second)
        self.assertAlmostEqual(wav_info(self.tmp / "d.wav")["duration_sec"], m["duration_sec"], delta=0.03)

    def test_trailing_pause_counts_in_duration(self):
        lines = self.tmp / "lines.json"
        atomic_write_json(lines, [{"voice": "A", "text": "가나다", "pause_after": 0.4}])
        m = tts.say_dual(lines, self.tmp / "d.wav", "fake", voice_a="host", log=lambda *_: None)
        self.assertAlmostEqual(m["duration_sec"], m["lines"][0]["end"] + 0.4, delta=0.01)
        self.assertAlmostEqual(wav_info(self.tmp / "d.wav")["duration_sec"], m["duration_sec"], delta=0.03)


class SynthTest(Base):
    def test_single_synth_registers_candidate(self):
        self.put_script()
        self.put_timeline()
        m = self.synth()
        cand = VT.jobs.candidates_dir(JOB, VT.VOICE, self.index)
        self.assertTrue((cand / "take1.wav").is_file() and (cand / "take1.json").is_file())
        self.assertEqual([ln["id"] for ln in m["lines"]], [f"ln_{i:02d}" for i in range(1, 6)])
        self.assertEqual({ln["voice"] for ln in m["lines"]}, {"A"})
        self.assertEqual(m["lines"][2]["pause_after"], 0.4)
        self.assertEqual(self.element()["state"], VT.jobs.READY)
        self.assertEqual(self.element()["preselection"]["agent_pick"]["id"], "take1")
        self.assertEqual({c["voice"] for c in FakeCalls()}, {"host"}, "auto:main은 역할 main 보이스")
        VT.jobs.select(JOB, VT.VOICE, {"id": "take1", "label": "x"}, self.index)
        root = VT.voice_dir(JOB, self.index)
        self.assertTrue((root / "selected.wav").is_file() and (root / "selected.json").is_file())

    def test_dual_uses_roles_and_timeline_overrides(self):
        self.put_script("dual")
        self.put_timeline("dual")  # 타임라인 pause_insert(ln_03 0.4)가 대본 값과 같아도 편집이 우선
        tl = VT.read_timeline(JOB, self.index)
        tl["edits"].append({"id": "ed_03", "op": "speed_adjust", "start": 2, "end": 3, "target": "ln_01",
                            "params": {"speed": 1.1}})
        lines = VT.build_lines(script_json("dual"), tl)
        self.assertEqual(lines[0]["speed"], 1.1)
        self.assertEqual(lines[2]["pause_after"], 0.4)
        m = self.synth()
        self.assertEqual(m["voices"], {"A": "host", "B": "sidekick"})
        self.assertEqual([ln["voice"] for ln in m["lines"]], ["A", "B", "A", "B", "A"])

    def test_synth_works_without_timeline_and_refuses_when_not_generating(self):
        self.put_script()
        self.synth()
        with self.assertRaises(VT.ToolError):
            self.synth(take="take2")  # 이미 후보 준비

    def test_missing_script(self):
        rc, _, err = self.run_cli("synth")
        self.assertEqual(rc, 1)
        self.assertIn("selected.json", err)


def FakeCalls():
    return TT.FakeEngine.calls


def fake_whisperx(entries_offset=0.05, drop=()):
    """줄마다 단어 시각(manifest 시각 + 오프셋)을 돌려주는 가짜 whisperx_words."""
    def run(wav, entries, language="ko", device=None):
        out = []
        for i, e in enumerate(entries):
            if i in drop:
                out.append([])
                continue
            words = e["text"].split()
            step = (e["end"] - e["start"]) / len(words)
            out.append([{"text": w, "start": round(e["start"] + entries_offset + k * step, 3),
                         "end": round(e["start"] + entries_offset + (k + 1) * step, 3)}
                        for k, w in enumerate(words)])
        return out
    return run


class AlignTest(Base):
    def setUp(self):
        super().setUp()
        self.put_script()
        self.put_timeline()
        self.synth()

    def test_manifest_fallback_when_whisperx_missing(self):
        with mock.patch.object(VT.transcribe, "available", return_value=(False, "미설치")):
            out = VT.align(JOB, index=self.index, log=lambda *_: None)
        al = out["alignment"]
        self.assertEqual(al["source"], "manifest")
        self.assertTrue(all(r["source"] == "manifest" and r["words_estimated"] for r in al["lines"]))
        self.assertIn("미설치", al["notes"][0])
        saved = json.loads((VT.voice_dir(JOB, self.index) / "alignment.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["lines"][0]["id"], "ln_01")
        self.assertGreater(out["before"]["max_error_sec"], 0.15)  # 초기 2초 간격 추정치 ≠ 실제 합성
        self.assertTrue(out["after"]["ok"])

    def test_whisperx_alignment_retimes_timeline_with_snapshot(self):
        with mock.patch.object(VT.transcribe, "available", return_value=(True, "ok")), \
                mock.patch.object(voice_align, "whisperx_words", fake_whisperx(0.05, drop=(3,))):
            out = VT.align(JOB, index=self.index, log=lambda *_: None)
        al = out["alignment"]
        self.assertEqual(al["source"], "whisperx")
        self.assertEqual([r["source"] for r in al["lines"]], ["whisperx"] * 3 + ["manifest", "whisperx"])
        self.assertTrue(any("정렬 실패 1줄" in n and al["lines"][3]["id"] in n for n in al["notes"]))
        tl = VT.studio_timeline.get_timeline(JOB, self.index)  # get_timeline→ _save가 스키마 검증을 이미 통과
        VT.studio_timeline.validate("timeline", tl)
        manifest = json.loads((VT.jobs.candidates_dir(JOB, VT.VOICE, self.index) / "take1.json")
                              .read_text(encoding="utf-8"))
        self.assertAlmostEqual(tl["lines"][0]["start"], 0.05, places=2)
        self.assertEqual([c["start"] for c in tl["captions"]], [r["start"] for r in al["lines"]])
        self.assertAlmostEqual(tl["duration_sec"], manifest["duration_sec"], delta=0.06)
        self.assertEqual(tl["scenes"][0]["start"], 0)
        self.assertEqual(tl["scenes"][-1]["end"], tl["duration_sec"])
        self.assertEqual(tl["edits"][0]["end"], tl["duration_sec"], "전체 구간 편집은 새 길이를 따른다")
        pause = next(e for e in tl["edits"] if e["op"] == "pause_insert")
        self.assertEqual(pause["start"], tl["lines"][2]["end"])
        self.assertEqual((tl["revision"], tl["patches"][-1]["status"]), (1, "승인"))
        self.assertTrue(VT.studio_timeline.get_snapshot(JOB, 0, self.index)["lines"][0]["start"] == 0)
        self.assertTrue(out["after"]["ok"] and out["after"]["max_error_sec"] <= 0.15)
        # 롤백하면 원래 타임라인
        back = VT.studio_timeline.rollback(JOB, 0, self.index)
        self.assertEqual(back["lines"][0]["end"], 1.7)

    def test_rerun_is_idempotent(self):
        with mock.patch.object(VT.transcribe, "available", return_value=(False, "x")):
            VT.align(JOB, index=self.index, log=lambda *_: None)
            again = VT.align(JOB, index=self.index, log=lambda *_: None)
        self.assertIsNone(again["patch"])
        self.assertEqual(VT.studio_timeline.get_timeline(JOB, self.index)["revision"], 1)

    def test_whisperx_error_falls_back(self):
        with mock.patch.object(VT.transcribe, "available", return_value=(True, "ok")), \
                mock.patch.object(voice_align, "whisperx_words", side_effect=RuntimeError("모델 없음")):
            out = VT.align(JOB, index=self.index, log=lambda *_: None)
        self.assertEqual(out["alignment"]["source"], "manifest")
        self.assertIn("모델 없음", out["alignment"]["notes"][0])

    def test_uses_selected_track_and_cli(self):
        VT.jobs.select(JOB, VT.VOICE, {"id": "take1", "label": "x"}, self.index)
        rc, out, err = self.run_cli("align", "--no-whisperx", "--check")
        self.assertEqual(rc, 0, err)
        self.assertIn("selected.wav", json.dumps(json.loads(
            (VT.voice_dir(JOB, self.index) / "alignment.json").read_text(encoding="utf-8"))))
        self.assertIn("합격", out)
        self.assertEqual(self.run_cli("check")[0], 0)

    def test_no_apply_leaves_timeline(self):
        out = VT.align(JOB, use_whisperx=False, apply=False, index=self.index, log=lambda *_: None)
        self.assertIsNone(out["patch"])
        self.assertEqual(VT.studio_timeline.get_timeline(JOB, self.index)["revision"], 0)

    def test_align_without_timeline_writes_alignment_only(self):
        d = VT.studio_timeline.timeline_dir(JOB, self.index)
        for p in sorted(d.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        out = VT.align(JOB, use_whisperx=False, index=self.index, log=lambda *_: None)
        self.assertIsNone(out["before"])
        self.assertTrue((VT.voice_dir(JOB, self.index) / "alignment.json").is_file())


def long_case(shift=0.0, bad_index=None, bad_shift=0.3, n=14, total=50.0):
    """50초 대본 14줄: 정렬 시각 vs 자막 시각을 직접 만든다(오디오·엔진 없음)."""
    step = total / n
    lines = [{"id": f"ln_{i:02d}", "scene": "sc_01", "start": round(i * step, 2), "end": round((i + 1) * step - 0.3, 2),
              "text": f"{i + 1}번째 줄", "voice": "A"} for i in range(n)]
    tl = {"job_id": JOB, "variant": "A", "revision": 0, "aspect_ratio": "9:16", "duration_sec": total,
          "voice": {"mode": "single", "voices": {"A": {"role": "main", "profile": "auto:main"}}},
          "scenes": [{"id": "sc_01", "start": 0, "end": total}], "lines": lines,
          "captions": [{"id": f"cap_{i + 1:02d}", "start": ln["start"], "end": ln["end"], "text": ln["text"],
                        "line": ln["id"]} for i, ln in enumerate(lines)],
          "edits": [], "patches": []}
    al_lines = []
    for i, ln in enumerate(lines):
        d = shift + (bad_shift if i == bad_index else 0.0)
        s = round(ln["start"] + d, 2)
        al_lines.append({"id": ln["id"], "voice": "A", "text": ln["text"], "start": s, "end": round(ln["end"] + d, 2),
                         "source": "whisperx", "words": []})
    return tl, {"job_id": JOB, "source": "whisperx", "audio": "x.wav", "duration_sec": total, "lines": al_lines}


class SyncCheckTest(Base):
    def test_50s_script_within_tolerance(self):
        tl, al = long_case(shift=0.1)
        r = voice_align.sync_error(tl, al)
        self.assertTrue(r["ok"])
        self.assertEqual((r["max_error_sec"], r["checked"]), (0.1, 14))

    def test_over_tolerance_fails_and_names_worst(self):
        tl, al = long_case(shift=0.05, bad_index=9)
        r = voice_align.sync_error(tl, al)
        self.assertFalse(r["ok"])
        self.assertEqual(r["worst"]["line"], "ln_09")
        self.assertAlmostEqual(r["max_error_sec"], 0.35, places=2)

    def test_retime_fixes_failing_case(self):
        tl, al = long_case(shift=0.05, bad_index=9)
        fixed = voice_align.sync_error(voice_align.retime(tl, al), al)
        self.assertTrue(fixed["ok"] and fixed["max_error_sec"] == 0)

    def test_nothing_to_compare_is_not_ok(self):
        tl, al = long_case()
        tl["captions"] = []
        self.assertFalse(voice_align.sync_error(tl, al)["ok"])

    def test_check_cli_exit_codes(self):
        tl, al = long_case(shift=0.05, bad_index=2)
        short = copy.deepcopy(tl)
        short["job_id"] = JOB
        VT.studio_timeline.init_timeline(JOB, short, self.index)
        atomic_write_json(VT.voice_dir(JOB, self.index) / "alignment.json", al)
        rc, out, _ = self.run_cli("check")
        self.assertEqual(rc, 1)
        self.assertIn("불합격", out)
        self.assertEqual(self.run_cli("check", "--tolerance", "0.4")[0], 0)


if __name__ == "__main__":
    unittest.main()
