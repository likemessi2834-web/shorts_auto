"""autoclip 롱폼 Peak-End 추출기 테스트 (T-15, #58).

실행: 저장소 루트에서 `python -m unittest render/test_autoclip.py`
- 실제 실행: FFmpeg(합성 롱폼 생성·디코딩·렌더), PySceneDetect(컷), OpenCV(얼굴 탐지 시도), studio/jobs(임시 media 폴더).
- 합성 롱폼: 10분, 160x90 @5fps. 조용한 440Hz 톤 + 정지 화면, 가운데(290~300초)에 큰 잡음 + 오른쪽 절반만 움직이는
  버스트, 끝부분(555~570초)에 다른 톤·컬러바 구간. Claude는 가짜 caller로만 부른다(실제 API·claude 실행 없음).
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

from analyze.common import run_cmd
from render import autoclip, autoclip_reframe as R, autoclip_select as SEL, autoclip_signals as S

DURATION, BURST, FINALE = 600, (290, 300), (555, 570)
JOB = "discovery-shop-2026-12-08"


def make_long(path, duration=DURATION, burst=BURST, finale=FINALE, size="160x90", fps=5):
    """정지 톤 구간 사이에 버스트(큰 잡음 + 오른쪽 절반 모션)와 끝부분 구간(다른 톤·컬러바)을 이어 붙인다."""
    parts = [("still", 0, burst[0]), ("burst", *burst), ("still", burst[1], finale[0]), ("finale", *finale),
             ("still", finale[1], duration)]
    w, h = (int(v) for v in size.split("x"))
    args, chains, n = ["ffmpeg", "-nostdin", "-y", "-v", "error"], [], 0
    for k, (kind, a, b) in enumerate(parts):
        d = b - a
        if kind == "burst":
            args += ["-f", "lavfi", "-i", f"color=c=0x404040:s={size}:r={fps}:d={d}",
                     "-f", "lavfi", "-i", f"testsrc2=s={w // 2}x{h}:r={fps}:d={d}",
                     "-f", "lavfi", "-i", f"anoisesrc=r=16000:a=0.8:d={d}"]
            chains.append(f"[{n + 1}:v]noise=alls=80:allf=t[m{k}];[{n}:v][m{k}]overlay=x={w // 2}[v{k}];"
                          f"[{n + 2}:a]anull[a{k}]")
            n += 3
            continue
        src = f"smptebars=s={size}:r={fps}:d={d}" if kind == "finale" else f"color=c=0x404040:s={size}:r={fps}:d={d}"
        tone = f"sine=f=660:r=16000:d={d}" if kind == "finale" else f"sine=f=440:r=16000:d={d}"
        vol = "0.6" if kind == "finale" else "0.02"
        args += ["-f", "lavfi", "-i", src, "-f", "lavfi", "-i", tone]
        chains.append(f"[{n}:v]null[v{k}];[{n + 1}:a]volume={vol}[a{k}]")
        n += 2
    graph = ";".join(chains) + ";" + "".join(f"[v{k}][a{k}]" for k in range(len(parts)))
    graph += f"concat=n={len(parts)}:v=1:a=1[v][a]"
    run_cmd(args + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", fps * 10, "-c:a", "aac", "-b:a", "48k", path])
    return Path(path)


def streams(path):
    out = json.loads(run_cmd(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                              "-show_format", path]))
    v = next(s for s in out["streams"] if s["codec_type"] == "video")
    a = next(s for s in out["streams"] if s["codec_type"] == "audio")
    return v, a, float(out["format"]["duration"])


def quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*a, **kw)


class LongForm(unittest.TestCase):
    """10분 합성 롱폼 하나로 scan·extract·job을 검사한다(생성·측정은 한 번만)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="autoclip-test-"))
        cls.video = make_long(cls.tmp / "long.mp4")
        cls.res = autoclip.scan(cls.video, use_llm=False, use_whisperx=False, log=lambda m: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_peak_lands_on_burst_at_zero(self):
        p = self.res["peak"]
        self.assertGreaterEqual(p["start"], BURST[0] - 3)
        self.assertLessEqual(p["start"], BURST[0] + 1)  # 0초 Peak 선행 배치: 버스트가 클립 맨 앞
        self.assertGreaterEqual(p["end"], BURST[1])
        self.assertTrue(BURST[0] <= p["climax"] <= BURST[1])
        self.assertTrue(15 <= p["duration"] <= 30)
        self.assertTrue(any("음량" in r for r in p["reasons"]), p["reasons"])
        self.assertTrue(any("모션" in r for r in p["reasons"]), p["reasons"])
        self.assertEqual(self.res["candidates"][0]["id"], "p01")
        self.assertEqual(self.res["rank_source"], "signals")
        self.assertIn(self.res["scene_backend"], ("pyscenedetect", "ffmpeg"))

    def test_end_near_end_and_no_overlap(self):
        p, e = self.res["peak"], self.res["end"]
        self.assertGreaterEqual(e["start"], DURATION - 120)
        self.assertTrue(e["start"] < FINALE[1] and FINALE[0] < e["end"], e)  # 끝부분 구간을 잡는다
        self.assertFalse(SEL.overlaps(p, e))
        self.assertTrue(10 <= e["duration"] <= 30)
        self.assertEqual(len(self.res["score_series"]), DURATION)
        json.dumps(self.res)  # 전부 JSON으로 쓸 수 있어야 한다

    def test_fill_crop_follows_motion(self):
        box = R.plan(str(self.video), self.res["probe"], BURST[0], 10, "fill", self.res["settings"])
        self.assertEqual(box["subject"], "motion")
        self.assertGreater(box["center_x"], 0.6)  # 움직임은 오른쪽 절반
        self.assertGreater(box["x"], (160 - box["w"]) / 2)
        self.assertEqual(round(box["w"] / box["h"], 2), round(9 / 16, 2))

    def test_extract_and_job_registration(self):
        out = self.tmp / "out"
        man = quiet(autoclip.extract, self.video, out, scan_result=self.res)
        for kind in ("peak", "end"):
            v, a, dur = streams(out / f"{kind}.mp4")
            seg = self.res[kind]
            self.assertEqual((v["codec_name"], a["codec_name"]), ("h264", "aac"))
            self.assertEqual((v["width"], v["height"]), (1080, 1920))
            self.assertAlmostEqual(dur, seg["duration"], delta=0.3)
            clip = json.loads((out / f"{kind}.json").read_text(encoding="utf-8"))
            self.assertEqual((clip["start"], clip["end"]), (seg["start"], seg["end"]))
            self.assertEqual(clip["crop"]["mode"], "safe")
            self.assertLessEqual(clip["crop"]["zoom"], self.res["settings"]["zoom_cap"])
            self.assertEqual(clip["output"]["width"], 1080)
            self.assertTrue(clip["reasons"])
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["clips"]["peak"]["start"], man["clips"]["peak"]["start"])
        self.assertIn("candidates", manifest)
        self.assertIn("settings", manifest)

        index = self.tmp / "media" / "index.json"
        autoclip.jobs.create_job("discovery-shop", "2026-12-08", index=index)
        quiet(autoclip.run_job, JOB, self.video, index=index, scan_result=self.res, reframe_mode="fill")
        cand = autoclip.jobs.candidates_dir(JOB, "영상 소스", index)
        self.assertEqual(sorted(p.name for p in cand.iterdir()), ["end.json", "end.mp4", "peak.json", "peak.mp4"])
        self.assertTrue((cand.parent / "autoclip.json").is_file())
        v, _, _ = streams(cand / "peak.mp4")
        self.assertEqual((v["width"], v["height"]), (1080, 1920))
        el = autoclip.jobs.get_job(JOB, index)["elements"]["영상 소스"]
        self.assertEqual(el["state"], "후보 준비")
        self.assertEqual(el["preselection"]["agent_pick"]["id"], "peak")
        self.assertIn("0초 선행 배치", el["preselection"]["agent_pick"]["label"])
        with self.assertRaises(autoclip.ToolError):  # 후보 준비 상태에서는 다시 만들지 않는다
            quiet(autoclip.run_job, JOB, self.video, index=index, scan_result=self.res)
        autoclip.jobs.select(JOB, "영상 소스", el["preselection"]["agent_pick"], index=index)
        self.assertTrue((cand.parent / "selected.mp4").is_file())

    def test_scan_with_transcript_and_fake_claude(self):
        words = [{"text": "오늘은", "start": 100.0, "end": 100.4}, {"text": "시작합니다.", "start": 100.5, "end": 101.0},
                 {"text": "ㅋㅋㅋ", "start": 400.0, "end": 400.5}, {"text": "대박!", "start": 401.0, "end": 401.5},
                 {"text": "결론은", "start": 560.0, "end": 560.5}, {"text": "이겁니다.", "start": 560.6, "end": 561.2},
                 {"text": "구독", "start": 592.0, "end": 592.4}, {"text": "좋아요", "start": 592.5, "end": 593.0}]
        tr = self.tmp / "tr.json"
        tr.write_text(json.dumps({"transcript": {"language": "ko", "words": words}}, ensure_ascii=False), encoding="utf-8")
        seen = {}

        def fake(**kw):
            seen.update(kw)
            data = json.loads(kw["user"])
            pick = next(c for c in data["peak_candidates"] if "대박" in c["excerpt"])
            return {"peak_id": pick["id"], "end_id": data["end_candidates"][0]["id"],
                    "peak_reason": "웃음 터지는 순간", "end_reason": "결론"}

        with mock.patch.object(autoclip.select, "choose", wraps=SEL.choose) as spy:
            res = autoclip.scan(self.video, transcript=tr, call=fake, use_whisperx=False, log=lambda m: None)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual((seen["role"], seen["schema"]), ("carbon", SEL.LLM_SCHEMA))
        self.assertEqual(res["rank_source"], "llm")
        self.assertTrue(res["peak"]["start"] <= 401 <= res["peak"]["end"], res["peak"])
        self.assertEqual(res["peak"]["llm_reason"], "웃음 터지는 순간")
        self.assertFalse(SEL.overlaps(res["peak"], res["end"]))
        self.assertTrue(res["end"]["start"] <= 560 < res["end"]["end"], res["end"])
        self.assertTrue(res["transcript"].endswith("tr.json"))


def fake_sig(n=300, loud_at=(), motion_at=(), cuts=(), text=None):
    loud, mot = np.full(n, -30.0), np.zeros(n)
    for a, b in loud_at:
        loud[a:b] = -5.0
    for a, b in motion_at:
        mot[a:b] = 40.0
    sig = {"n": n, "step_s": 1.0, "duration_sec": float(n), "notes": [], "loud": loud, "motion": mot,
           "cut_times": list(cuts), "cuts": S.window_count(cuts, n, 1.0, 10.0), "speech": None, "text": None,
           "sentence_starts": [], "sentence_ends": [], "scene_backend": "fake"}
    if text is not None:
        tr = {"words": [{"text": t, "start": s, "end": s + 0.5} for s, t in text]}
        sig.update(S.speech_signals(tr, n, S.config(), ()))
        sig["sentence_starts"], sig["sentence_ends"] = S.boundaries(tr, 0.6)
    return sig


class Selection(unittest.TestCase):
    """측정 없이 신호 배열만으로 고르는 규칙."""

    def test_snap_to_scene_cut_and_lengths(self):
        cfg = S.config()
        res = SEL.choose(fake_sig(loud_at=[(100, 110)], motion_at=[(100, 110)], cuts=[99.0, 131.0]), cfg)
        self.assertEqual(res["peak"]["start"], 99.0)
        self.assertEqual(res["peak"]["snapped"]["start"], "cut")
        self.assertTrue(cfg["min_len_s"] <= res["peak"]["duration"] <= cfg["max_len_s"])

    def test_outro_is_not_end(self):
        text = [(285.0, "구독"), (286.0, "좋아요"), (288.0, "알림 설정"), (262.0, "결론은")]
        res = SEL.choose(fake_sig(loud_at=[(50, 60)], text=text), S.config())
        self.assertLess(res["end"]["start"], 285)
        self.assertTrue(res["end"]["start"] <= 262 < res["end"]["end"], res["end"])

    def test_end_avoids_peak_in_tail(self):
        res = SEL.choose(fake_sig(loud_at=[(270, 285)], motion_at=[(270, 285)]), S.config())
        self.assertFalse(SEL.overlaps(res["peak"], res["end"]))

    def test_claude_failure_falls_back(self):
        def boom(**kw):
            raise RuntimeError("한도 소진")
        res = SEL.choose(fake_sig(loud_at=[(100, 110)], text=[(105.0, "대박!")]), S.config(), call=boom)
        self.assertEqual(res["rank_source"], "signals")
        self.assertTrue(any("재순위 실패" in n for n in res["notes"]))

    def test_too_short(self):
        with self.assertRaises(ValueError):
            SEL.choose(fake_sig(n=20), S.config())

    def test_crop_box(self):
        cfg = S.config()
        safe = R.crop_box(1920, 1080, 0.5, "safe", cfg)
        self.assertEqual((safe["w"], safe["h"], safe["zoom"], safe["zoom_over_cap"]), (1200, 1080, 1.6, False))
        fill = R.crop_box(1920, 1080, 1.0, "fill", cfg)
        self.assertEqual((fill["w"], fill["h"], fill["x"] + fill["w"]), (606, 1080, 1920))
        self.assertTrue(fill["zoom_over_cap"])
        self.assertEqual(R.crop_box(1080, 1920, 0.5, "safe", cfg)["mode"], "fill")  # 세로 원본

    def test_srt_and_config(self):
        tr = S.parse_srt("1\n00:00:01,000 --> 00:00:03,000\n안녕 하세요!\n\n2\n00:01:00,500 --> 00:01:01,500\n<i>끝</i>\n")
        self.assertEqual([w["text"] for w in tr["words"]], ["안녕", "하세요!", "끝"])
        self.assertEqual(tr["words"][1]["start"], 2.0)
        self.assertEqual(S.config({"weights": {"loud": 1.0}})["weights"]["motion"], 0.25)
        with self.assertRaises(ValueError):
            S.config({"nope": 1})


class Cli(unittest.TestCase):
    def test_scan_cli_writes_json(self):
        with tempfile.TemporaryDirectory(prefix="autoclip-cli-") as tmp:
            video = make_long(Path(tmp) / "v.mp4", duration=90, burst=(30, 36), finale=(75, 82))
            (Path(tmp) / "v.ko.srt").write_text("1\n00:00:31,000 --> 00:00:33,000\n대박!\n", encoding="utf-8")
            out = Path(tmp) / "scan.json"
            code = quiet(autoclip.main, ["scan", str(video), "--no-llm", "--no-whisperx", "--peak-len", "12",
                                         "--end-len", "8", "--out", str(out)])
            self.assertEqual(code, 0)
            res = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(res["peak"]["start"] <= 31 and res["peak"]["end"] >= 36, res["peak"])
            self.assertGreaterEqual(res["end"]["start"], 60)
            self.assertEqual(res["settings"]["peak_len_s"], 12.0)
            self.assertTrue(res["transcript"].endswith("v.ko.srt"))  # 영상 옆 yt-dlp 자막을 자동으로 쓴다
            self.assertTrue(any("감탄" in r for r in res["peak"]["reasons"]), res["peak"]["reasons"])
            self.assertEqual(quiet(autoclip.main, ["scan", str(Path(tmp) / "missing.mp4"), "--no-llm"]), 1)


if __name__ == "__main__":
    unittest.main()
