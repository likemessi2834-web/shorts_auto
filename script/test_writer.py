"""대본 후보·첫 timeline.json·연출 요소 선제안 검사 (T-10, #45). 실제 Claude는 부르지 않는다(가짜 호출자).

실행: 저장소 루트에서 `python -m unittest script/test_writer.py`
"""
import copy
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from render import tts as TTS
from script import engine as E
from script import knowledge as K
from script import store as S
from script import test_engine as TE  # 모듈로만 가져온다(테스트 클래스가 두 번 돌지 않게)
from script import writer as W

JOB = TE.JOB
HOOK = "이 디저트 1위, 아무도 몰랐다"  # TE.good()의 훅 1순위(h1)
BODY = [("countdown", "A", "5위는 바닐라 푸딩, 달기만 하고 금방 질립니다."),
        ("criterion_line", "B", "기준은 딱 하나, 가격 대비 맛입니다."),
        ("countdown", "A", "4위는 마카롱, 모양은 예쁜데 양이 아쉬워요."),
        ("countdown", "A", "3위는 초코 케이크, 진짜 진하고 꾸덕합니다."),
        ("countdown", "A", "2위는 티라미수, 이 가격에 이 맛이면 반칙입니다."),
        ("countdown", "B", "정리하면 1위는 크림빵, 품절 전에 꼭 드세요.")]


def script(hook=HOOK, body=BODY, first_voice="A"):
    lines = [{"beat_id": "hook", "voice": first_voice, "text": hook, "pause_after_s": 0, "speed": 1.0}]
    for bid, voice, text in body:
        lines.append({"beat_id": bid, "voice": voice, "text": text, "pause_after_s": 0, "speed": 1.0})
    if len(lines) > 4:
        lines[4].update(pause_after_s=0.4, speed=1.05)  # 3위 줄: 휴지·배속
    return {"lines": lines, "reason": "순위 전환마다 한 줄"}


def reply(*scripts, pick=1):
    scripts = scripts or (script(),) * 4
    return {"scripts": [copy.deepcopy(s) for s in scripts], "pick": {"index": pick, "reason": "리듬이 가장 좋음"}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def make_plan(self, mode="single"):
        r = TE.good()
        r["persona_bundle"].update(voice_mode=mode, reason="정리 줄만 차분한 해설" if mode == "dual" else "")
        return E.plan(JOB, material_text=TE.MATERIAL, fmt="ranking", call=TE.Fake(r), index=self.index)

    def draft(self, *responses, **kw):
        fake = TE.Fake(*(responses or (reply(),)))
        return W.draft(JOB, call=fake, index=self.index, **kw), fake

    def element(self, name):
        return S.jobs.get_job(JOB, index=self.index)["elements"][name]

    def select(self, element, cid):
        S.jobs.select(JOB, element, {"id": cid, "label": f"{element} {cid}"}, index=self.index)


class DraftTest(Base):
    def test_agent_picks_when_nothing_selected(self):
        plan = self.make_plan()
        out, fake = self.draft()
        self.assertEqual({k: v["source"] for k, v in out["picks"].items()},
                         {"hook": "agent_pick", "title": "agent_pick", "top_caption": "agent_pick"})
        self.assertEqual(out["picks"]["hook"]["text"], HOOK)
        self.assertEqual(out["picks"]["title"]["id"], plan["elements"]["title"]["agent_pick"]["id"])
        self.assertTrue(all(c["inputs"] == out["picks"] for c in out["candidates"]))
        call = fake.calls[0]
        self.assertEqual(call["role"], "carbon")
        self.assertEqual(call["schema"]["properties"]["scripts"]["items"]["properties"]["lines"]["items"]
                         ["properties"]["beat_id"]["enum"], ["hook", "countdown", "criterion_line"])
        self.assertEqual(json.loads(call["user"].split("\n\n", 1)[1])["picks"]["hook"], HOOK)

    def test_user_selected_picks_win(self):
        plan = self.make_plan()
        h2 = next(c for c in plan["elements"]["hook"]["candidates"] if c["id"] == "h2")
        self.select("훅", "h2")
        out, fake = self.draft(reply(*(script(hook=h2["text"]),) * 4))
        self.assertEqual(out["picks"]["hook"], {"id": "h2", "text": h2["text"], "source": "selected"})
        self.assertEqual(out["picks"]["title"]["source"], "agent_pick")
        self.assertIn(h2["text"], fake.calls[0]["user"])
        self.assertEqual(out["candidates"][0]["lines"][0]["text"], h2["text"])

    def test_single_mode_forces_voice_a(self):
        self.make_plan("single")
        out, _ = self.draft()
        for c in out["candidates"]:
            self.assertEqual({ln["voice"] for ln in c["lines"]}, {"A"})
            self.assertEqual(c["voice_mode"], "single")
            self.assertTrue(any("Voice B 줄 2개를 Voice A로" in m for m in c["log"]), c["log"])

    def test_dual_mode_keeps_b_and_hook_is_a(self):
        self.make_plan("dual")
        out, _ = self.draft(reply(script(first_voice="B"), script(), script(), script()))
        for c in out["candidates"]:
            voices = [ln["voice"] for ln in c["lines"]]
            self.assertEqual(voices[0], "A")
            self.assertEqual(voices.count("B"), 2)
            self.assertEqual(c["lines"][2]["voice"], "B")  # 선정 기준 해설 줄
        first = next(c for c in out["candidates"] if c["id"] == "s1")
        self.assertIn("이중 보이스: 첫 줄(훅)은 메인 Voice A로", first["log"])

    def test_dual_without_b_is_reasked(self):
        self.make_plan("dual")
        no_b = script(body=[(b, "A", t) for b, _, t in BODY])
        out, fake = self.draft(reply(*(no_b,) * 4), reply())
        self.assertEqual(out["attempts"], 2)
        self.assertIn("해설(Voice B) 줄이 없음", fake.calls[1]["user"])

    def test_beats_order_and_timing(self):
        self.make_plan()
        out, _ = self.draft()
        lines = out["candidates"][0]["lines"]
        self.assertEqual([ln["id"] for ln in lines], [f"ln_{i:02d}" for i in range(1, 8)])
        self.assertEqual(lines[0]["start_s"], 0.0)
        self.assertEqual(lines[1]["start_s"], 3.0)  # 카운트다운 beat는 3초부터
        self.assertTrue(all(a["end_s"] <= b["start_s"] for a, b in zip(lines, lines[1:])))
        self.assertLessEqual(out["candidates"][0]["est_duration_s"], 28.0)
        self.assertEqual(lines[4]["pause_after_s"], 0.4)
        self.assertEqual(lines[4]["speed"], 1.05)
        self.assertNotIn("speed", lines[1])

    def test_wrong_order_greeting_and_length_reask_then_fail(self):
        self.make_plan()
        swapped = script()
        swapped["lines"][1], swapped["lines"][0] = swapped["lines"][0], swapped["lines"][1]
        greeting = script(hook="안녕하세요 여러분, " + HOOK)
        long = script(body=BODY * 3)
        bad = reply(swapped, greeting, long, script(body=BODY[:2]))
        fake = TE.Fake(bad, bad)
        with self.assertRaises(S.EngineError) as cm:
            W.draft(JOB, call=fake, index=self.index)
        self.assertEqual(len(fake.calls), 2)
        self.assertNotIn("problems_last_time", fake.calls[0]["user"])
        again = fake.calls[1]["user"]
        for needle in ("beat 순서 어긋남", "상투적 인사", "플랜 끝 28.0s를 넘음", "60%보다 짧음"):
            self.assertIn(needle, again)
            self.assertIn(needle, str(cm.exception))
        self.assertIn("두 번 물었지만", str(cm.exception))
        self.assertEqual(self.element("대본")["state"], S.jobs.GENERATING)
        self.assertFalse(S.jobs.candidates_dir(JOB, "대본", self.index).exists())

    def test_reask_success(self):
        self.make_plan()
        missing_hook = script(hook="1위가 의외입니다")
        out, fake = self.draft(reply(*(missing_hook,) * 4), reply())
        self.assertEqual(out["attempts"], 2)
        self.assertIn("선택된 훅", fake.calls[1]["user"])

    def test_candidates_stored_with_tts_json(self):
        self.make_plan()
        out, _ = self.draft()
        el = self.element("대본")
        self.assertEqual(el["state"], S.jobs.READY)
        self.assertEqual(el["preselection"]["agent_pick"]["id"], "s2")  # 모델 1순위 index 1
        self.assertEqual(el["preselection"]["reason"], "리듬이 가장 좋음")
        folder = S.jobs.candidates_dir(JOB, "대본", self.index)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["s1.json", "s1.tts.json", "s2.json", "s2.tts.json", "s3.json", "s3.tts.json"])
        cand = json.loads((folder / "s2.json").read_text(encoding="utf-8"))
        S.check_schema(S.SCRIPT_SCHEMA, cand, "대본 후보")
        self.assertTrue(cand["agent_pick"])
        voices, lines = TTS.load_lines(folder / "s2.tts.json")  # render/tts.py --dual 입력 그대로
        self.assertEqual(voices, {})
        self.assertEqual([ln["text"] for ln in lines], [ln["text"] for ln in cand["lines"]])
        self.assertEqual(lines[4]["speed"], 1.05)
        self.assertNotIn("speed", lines[0])
        self.select("대본", "s2")
        el_dir = S.jobs.element_dir(JOB, "대본", self.index)
        self.assertEqual(sorted(p.name for p in el_dir.iterdir() if p.is_file()),
                         ["selected.json", "selected.tts.json"])

    def test_fails_clearly_without_plan_or_when_not_writable(self):
        with self.assertRaises(S.EngineError) as cm:
            self.draft()
        self.assertIn("plan.json", str(cm.exception))
        self.make_plan()
        self.draft()
        fake = TE.Fake(reply())
        with self.assertRaises(S.EngineError) as cm:
            W.draft(JOB, call=fake, index=self.index)
        self.assertIn("후보 준비", str(cm.exception))
        self.assertEqual(fake.calls, [])


class TimelineTest(Base):
    def ready(self, mode="single", pick="s1"):
        self.make_plan(mode)
        self.draft()
        self.select("대본", pick)

    def test_requires_selected_script(self):
        self.make_plan()
        self.draft()
        with self.assertRaises(S.EngineError) as cm:
            W.build_timeline(JOB, index=self.index)
        self.assertIn("selected.json 없음", str(cm.exception))
        self.assertFalse((S.studio_timeline.timeline_dir(JOB, self.index) / "timeline.json").exists())
        self.assertEqual(self.element("BGM")["state"], S.jobs.GENERATING)  # 선제안도 하지 않는다

    def test_timeline_valid_revision_zero(self):
        self.ready()
        out = W.build_timeline(JOB, index=self.index)
        tl = out["timeline"]
        S.jobs.validate("timeline", tl)
        self.assertEqual(tl, S.studio_timeline.get_timeline(JOB, self.index))
        self.assertEqual(tl, S.studio_timeline.get_snapshot(JOB, 0, self.index))
        self.assertEqual((tl["revision"], tl["patches"], tl["aspect_ratio"], tl["variant"]), (0, [], "9:16", "A"))
        self.assertEqual(tl["preset"], "dark-news-yellow")  # soldout-item 기본 프리셋
        self.assertEqual(tl["voice"], {"mode": "single", "voices": {"A": {"role": "main", "profile": "auto:main"}}})
        script = S.read_selected(JOB, "대본", self.index)
        self.assertEqual([(ln["id"], ln["text"], ln["voice"]) for ln in tl["lines"]],
                         [(ln["id"], ln["text"], ln["voice"]) for ln in script["lines"]])
        self.assertEqual(tl["duration_sec"], 28.0)
        scenes = {s["id"]: s for s in tl["scenes"]}
        self.assertEqual(len(scenes), 2)  # hook, countdown (선정 기준 줄은 countdown 안)
        for a, b in zip(tl["scenes"], tl["scenes"][1:]):
            self.assertEqual(a["end"], b["start"])
        for ln in tl["lines"]:
            self.assertTrue(scenes[ln["scene"]]["start"] <= ln["start"] < ln["end"] <= scenes[ln["scene"]]["end"])
        ops = [e["op"] for e in tl["edits"]]
        self.assertEqual(ops, ["top_caption", "punch_in", "motion_card", "speed_adjust", "pause_insert"])
        top = tl["edits"][0]
        self.assertEqual((top["start"], top["end"], top["params"]["text"]), (0, 28.0, "편의점 디저트 순위"))
        self.assertEqual(tl["edits"][2]["target"], "sc_02")
        self.assertNotIn("direction", tl)  # 아직 선택된 연출 요소 없음
        again = W.build_timeline(JOB, index=self.index)  # 같은 내용이면 다시 불러도 그대로
        self.assertEqual(again["timeline"], tl)

    def test_dual_timeline_and_selected_top_caption(self):
        plan = self.make_plan("dual")
        self.draft()
        self.select("대본", "s1")
        self.select("상단 캡션", "c2")
        c2 = next(c for c in plan["elements"]["top_caption"]["candidates"] if c["id"] == "c2")
        out = W.build_timeline(JOB, index=self.index)
        tl = out["timeline"]
        self.assertEqual(tl["voice"]["mode"], "dual")
        self.assertEqual(tl["voice"]["voices"]["B"], {"role": "narration", "profile": "auto:narration"})
        self.assertEqual([ln["voice"] for ln in tl["lines"]].count("B"), 2)
        self.assertEqual(out["picks"]["top_caption"]["source"], "selected")
        self.assertEqual(tl["edits"][0]["params"]["text"], c2["text"])

    def test_direction_elements_preselected(self):
        self.ready()
        out = W.build_timeline(JOB, index=self.index)
        items = K.style_elements()
        self.assertEqual(len(items), 6)
        for item in items:
            el = self.element(item["name"])
            self.assertEqual(el["state"], S.jobs.READY)
            self.assertEqual(el["preselection"]["agent_pick"]["id"], item["first_choice"])
            self.assertIn(f"{item['id']}.first_choice", el["preselection"]["reason"])
            folder = S.jobs.candidates_dir(JOB, item["name"], self.index)
            self.assertEqual(sorted(p.stem for p in folder.iterdir()), sorted(o["id"] for o in item["options"]))
        self.assertIn("dark-news-yellow", self.element("자막 스타일")["preselection"]["reason"])
        self.assertNotIn("프리셋", self.element("BGM")["preselection"]["reason"])
        self.assertTrue(all(r["action"] == "선제안" for r in out["direction"]))

    def test_extra_element_and_existing_choices_untouched(self):
        kdir = self.tmp / "knowledge"
        shutil.copytree(K.KNOWLEDGE, kdir)
        path = kdir / "style_preferences.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"].append({"id": "cut_transition", "name": "컷 전환", "first_choice": "whip_pan",
                              "options": [{"id": "hard_cut", "name": "하드 컷"}, {"id": "whip_pan", "name": "휩 팬"}]})
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.ready()
        S.jobs.candidates_ready(JOB, "BGM", agent_pick={"id": "mood_urgent", "label": "긴박"}, index=self.index)
        S.jobs.select(JOB, "BGM", {"id": "mood_premium", "label": "고급"}, index=self.index)
        S.jobs.candidates_ready(JOB, "자막 스타일", agent_pick={"id": "speaker_color_split", "label": "발화자별 색 분리"},
                                index=self.index)
        out = W.build_timeline(JOB, index=self.index, knowledge_dir=kdir)
        extra = self.element("컷 전환")
        self.assertEqual(extra["state"], S.jobs.READY)
        self.assertEqual(extra["preselection"]["agent_pick"], {"id": "whip_pan", "label": "휩 팬"})
        bgm = self.element("BGM")
        self.assertEqual((bgm["state"], bgm["selected"]["id"]), (S.jobs.SELECTED, "mood_premium"))
        self.assertEqual(self.element("자막 스타일")["preselection"]["agent_pick"]["id"], "speaker_color_split")
        self.assertEqual(out["timeline"]["direction"], {"BGM": "고급"})
        skipped = {r["element"] for r in out["direction"] if r["action"] == "건너뜀"}
        self.assertEqual(skipped, {"BGM", "자막 스타일"})


class CliTest(Base):
    def test_help(self):
        for argv, needle in ((["--help"], "timeline"), (["draft", "--help"], "--n"), (["timeline", "--help"], "--index")):
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                W.main(argv)
            self.assertEqual(cm.exception.code, 0)
            self.assertIn(needle, out.getvalue())

    def test_draft_then_timeline(self):
        self.make_plan()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(W, "default_call", TE.Fake(reply())), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(W.main(["draft", JOB, "--n", "2", "--index", str(self.index)]), 0, err.getvalue())
            self.assertEqual(W.main(["timeline", JOB, "--index", str(self.index)]), 1)
            self.select("대본", "s1")
            self.assertEqual(W.main(["timeline", JOB, "--index", str(self.index)]), 0, err.getvalue())
        self.assertIn("대본 후보 2개", out.getvalue())
        self.assertIn("에이전트 1순위", out.getvalue())
        self.assertIn("[실패]", err.getvalue())
        self.assertIn("revision 0", out.getvalue())
        self.assertIn("motion_card", out.getvalue())


if __name__ == "__main__":
    unittest.main()
