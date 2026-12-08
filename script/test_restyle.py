"""스타일 바꾸기 새 브리프 검사 (T-11, #46). 실제 Claude는 부르지 않는다(가짜 호출자).

실행: 저장소 루트에서 `python -m unittest script/test_restyle.py`
"""
import io
import json
import shutil
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from script import engine as E
from script import knowledge as K
from script import prompt as P
from script import restyle as RS
from script import store as S
from script import test_engine as TE  # 모듈로만 가져온다(테스트 클래스가 두 번 돌지 않게)
from script import test_writer as TW

JOB, HOOK = TE.JOB, TW.HOOK
PAST, OTHER = "soldout-item-2026-12-01", "discovery-shop-2026-12-01"
REASONS = ["첫 문장이 너무 길다", "질문형보다 단정형이 낫다", "숫자를 앞에 두지 마라"]
BRIEF = {"direction": "단정형 짧은 훅, 숫자는 뒤로", "avoid": ["긴 첫 문장", "질문형", "숫자 앞"],
         "keep": ["품절 키워드"], "references_used": ["ref_01"]}
NEW_HOOKS = ["편의점 디저트, 진짜 승자는 따로 있다", "품절 디저트의 정체가 밝혀졌다", "이 크림빵이 1등일 줄은 몰랐다"]


def hook_reply(texts=None, pick=3):
    texts = texts if texts is not None else [HOOK, "안녕하세요 디저트 순위"] + NEW_HOOKS
    return {"brief": BRIEF, "candidates": [{"text": t, "trigger_ids": [], "reason": "새 방향"} for t in texts],
            "pick": {"index": pick, "reason": "단정형이 반려 사유를 피함"}}


def body(call):
    return json.loads(call["user"].split("\n\n", 1)[1])


class Base(TW.Base):
    def past_pick(self, job_id, element, cid, label, text=None):
        """다른 job에서 요소 하나를 선택 완료로(채널 과거 선택)."""
        channel, day = S.split_job_id(job_id)
        S.jobs.create_job(channel, day, index=self.index)
        if text:
            S.write_candidates(job_id, element, {cid: {"text": text}}, self.index)
        S.jobs.candidates_ready(job_id, element, agent_pick={"id": cid, "label": label}, index=self.index)
        S.jobs.select(job_id, element, {"id": cid, "label": label}, index=self.index)

    def reject_rounds(self, element, regen):
        for i, reason in enumerate(REASONS):
            S.jobs.reject_all(JOB, element, reason, index=self.index)
            if i < len(REASONS) - 1:
                regen()
        self.assertEqual((self.element(element)["state"], self.element(element)["round"]), (S.jobs.RESTYLE, 2))

    def hook_to_restyle(self):
        self.make_plan()
        self.reject_rounds("훅", lambda: E.plan(JOB, material_text=TE.MATERIAL, fmt="ranking",
                                                call=TE.Fake(TE.good()), index=self.index))

    def add_analysis(self, job_id=JOB):
        data = json.loads((S.ROOT / "schemas" / "samples" / "analysis.sample.json").read_text(encoding="utf-8"))
        data["source"]["job_id"] = job_id
        path = S.media_root(self.index) / job_id / "analysis" / "analysis.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def restyle(self, element, *responses, **kw):
        fake = TE.Fake(*responses)
        return RS.restyle(JOB, element, call=fake, index=self.index, **kw), fake


class TextRestyleTest(Base):
    def test_two_regenerations_then_new_brief_and_round_zero(self):
        self.hook_to_restyle()
        self.past_pick(PAST, "훅", "p1", "품절 전에 사야 할 디저트", text="품절 전에 사야 할 디저트 TOP3")
        self.past_pick(OTHER, "훅", "p9", "다른 채널 훅")
        self.add_analysis()
        brief, fake = self.restyle("훅", hook_reply())
        call = fake.calls[0]
        self.assertEqual(call["role"], "neon")
        sent = body(call)
        self.assertEqual(sent["rejections"], REASONS)  # 모든 라운드의 반려 사유
        self.assertIn(HOOK, sent["rejected"])
        self.assertEqual([p["job_id"] for p in sent["channel_picks"]], [PAST])  # 같은 채널만
        self.assertEqual(sent["channel_picks"][0]["text"], "품절 전에 사야 할 디저트 TOP3")
        self.assertEqual(sent["channel_picks"][0]["action"], S.jobs.ACCEPT)
        ana = sent["references"]["analyses"][0]
        self.assertEqual((ana["scope"], ana["title"]), ("job", "BMW 가습기"))
        self.assertIn("reference_cases", sent["references"])  # 소재와 닮은 지식 사례(이 소재는 없음)
        el = self.element("훅")
        self.assertEqual((el["state"], el["round"], el["rejections"]), (S.jobs.READY, 0, REASONS))
        self.assertEqual(el["preselection"]["agent_pick"], {"id": "rh2", "label": NEW_HOOKS[1]})
        self.assertEqual([ev["action"] for ev in el["preselection"]["history"]], [S.jobs.REJECT] * 3)
        folder = S.jobs.candidates_dir(JOB, "훅", self.index)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["rh1.json", "rh2.json", "rh3.json"])
        texts = [json.loads((folder / f"rh{i}.json").read_text(encoding="utf-8"))["text"] for i in (1, 2, 3)]
        self.assertEqual(texts, NEW_HOOKS)
        saved = json.loads(RS.brief_path(JOB, "훅", self.index).read_text(encoding="utf-8"))
        self.assertEqual(saved["inputs"]["rejections"], REASONS)
        self.assertEqual(saved["inputs"]["channel_picks"][0]["job_id"], PAST)
        self.assertEqual(saved["brief"], BRIEF)
        self.assertTrue(any("반려된 후보와 같음" in d for d in saved["dropped"]))
        self.assertTrue(any("상투적 인사" in d for d in saved["dropped"]))
        plan = S.read_plan(JOB, self.index)
        self.assertEqual([c["id"] for c in plan["elements"]["hook"]["candidates"]], ["rh1", "rh2", "rh3"])
        self.assertEqual(S.resolve_picks(plan, self.index)["hook"]["text"], NEW_HOOKS[1])
        self.assertEqual(brief["agent_pick"]["id"], "rh2")

    def test_rejected_repeats_are_reasked_then_fail_without_state_change(self):
        self.hook_to_restyle()
        same = hook_reply([HOOK, HOOK + "!", "이 디저트 1위 아무도 몰랐다"], pick=0)
        with self.assertRaises(S.EngineError) as cm:
            self.restyle("훅", same, same)
        self.assertIn("두 번 물었지만", str(cm.exception))
        self.assertEqual(self.element("훅")["state"], S.jobs.RESTYLE)
        self.assertFalse(RS.brief_path(JOB, "훅", self.index).exists())
        _, fake = self.restyle("훅", same, hook_reply())
        self.assertIn("반려된 후보와 같음", body(fake.calls[1])["problems_last_time"][1])

    def test_only_restyle_state(self):
        self.make_plan()
        fake = TE.Fake(hook_reply())
        with self.assertRaises(S.EngineError) as cm:
            RS.restyle(JOB, "훅", call=fake, index=self.index)
        self.assertIn("스타일 바꾸기", str(cm.exception))
        self.assertEqual(fake.calls, [])

    def test_title_restyle(self):
        self.make_plan()
        self.reject_rounds("제목", lambda: S.jobs.candidates_ready(
            JOB, "제목", agent_pick={"id": "t1", "label": TE.T17}, index=self.index))
        titles = [TE.T17, "편의점 크림빵이 1등인 진짜 이유 공개", "품절대란 편의점 디저트 직접 비교해봄"]
        reply = {"brief": BRIEF, "candidates": [{"text": t, "keyword": "디저트", "hook_word": "진짜", "reason": "r"}
                                                for t in titles], "pick": {"index": 1, "reason": "r"}}
        self.restyle("제목", reply, n=2)
        self.assertEqual(sorted(p.stem for p in S.jobs.candidates_dir(JOB, "제목", self.index).iterdir()), ["rt1", "rt2"])
        cands = S.read_plan(JOB, self.index)["elements"]["title"]["candidates"]
        self.assertNotIn(TE.T17, [c["text"] for c in cands])  # 반려된 제목은 다시 내지 않는다

    def test_script_restyle(self):
        self.make_plan()
        self.draft()
        self.reject_rounds("대본", lambda: self.draft())
        brief, fake = self.restyle("대본", dict(TW.reply(), brief=BRIEF))
        call = fake.calls[0]
        self.assertEqual(call["role"], "neon")
        self.assertIn(P.SCRIPT_SYSTEM, call["system"])
        self.assertIn("brief", call["schema"]["required"])
        for r in REASONS:
            self.assertIn(r, call["user"])
        el = self.element("대본")
        self.assertEqual((el["state"], el["round"]), (S.jobs.READY, 0))
        folder = S.jobs.candidates_dir(JOB, "대본", self.index)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["rs1.json", "rs1.tts.json", "rs2.json", "rs2.tts.json", "rs3.json", "rs3.tts.json"])
        cand = json.loads((folder / "rs2.json").read_text(encoding="utf-8"))
        S.check_schema(S.SCRIPT_SCHEMA, cand, "대본 후보")
        self.assertEqual(cand["lines"][0]["text"], HOOK)  # 대본 규칙(훅 첫 줄)도 그대로
        self.assertEqual(brief["kind"], "text")


class DirectionRestyleTest(Base):
    def reject_direction(self, name, picks):
        for i, (pid, reason) in enumerate(zip(picks, REASONS)):
            S.jobs.candidates_ready(JOB, name, agent_pick={"id": pid, "label": pid}, index=self.index)
            S.jobs.reject_all(JOB, name, reason, index=self.index)
        self.assertEqual(self.element(name)["state"], S.jobs.RESTYLE)

    def test_reoffer_excluding_rejected(self):
        S.jobs.create_job("soldout-item", "2026-12-08", index=self.index)
        rejected = ["mood_comic", "mood_urgent", "mood_premium"]
        self.reject_direction("BGM", rejected)
        self.past_pick(PAST, "BGM", "mood_swell", "벅참")
        reply = {"brief": BRIEF, "options": [{"id": "mood_regional", "reason": "지역 정서로 긴박감 반려를 피함"},
                                             {"id": "mood_flutter", "reason": "설렘"}],
                 "pick": {"id": "mood_regional", "reason": "반려 사유와 가장 멀다"}}
        brief, fake = self.restyle("BGM", reply)
        call = fake.calls[0]
        self.assertEqual(call["role"], "neon")
        remaining = ["mood_flutter", "mood_regional", "mood_swell"]
        self.assertEqual(call["schema"]["properties"]["pick"]["properties"]["id"]["enum"], remaining)
        sent = body(call)
        self.assertEqual([o["id"] for o in sent["rejected_options"]], rejected)
        self.assertEqual(sent["channel_picks"][0]["id"], "mood_swell")
        folder = S.jobs.candidates_dir(JOB, "BGM", self.index)
        self.assertEqual(sorted(p.stem for p in folder.iterdir()), remaining)
        files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.iterdir()}
        self.assertEqual(files["mood_regional"]["restyle_reason"], "지역 정서로 긴박감 반려를 피함")
        self.assertTrue(files["mood_regional"]["agent_pick"])
        self.assertTrue(files["mood_swell"]["restyle_reason"])  # Claude가 빠뜨린 option도 이유와 함께 낸다
        el = self.element("BGM")
        self.assertEqual((el["state"], el["round"]), (S.jobs.READY, 0))
        self.assertEqual(el["preselection"]["agent_pick"]["id"], "mood_regional")
        self.assertIn("mood_comic, mood_urgent, mood_premium 제외", el["preselection"]["reason"])
        self.assertEqual(brief["excluded"], rejected)

    def test_pick_outside_remaining_falls_back_to_channel_favorite(self):
        S.jobs.create_job("soldout-item", "2026-12-08", index=self.index)
        self.reject_direction("BGM", ["mood_comic", "mood_urgent", "mood_premium"])
        self.past_pick(PAST, "BGM", "mood_swell", "벅참")
        reply = {"brief": BRIEF, "options": [], "pick": {"id": "mood_comic", "reason": "x"}}
        self.restyle("BGM", reply)
        self.assertEqual(self.element("BGM")["preselection"]["agent_pick"]["id"], "mood_swell")

    def test_all_options_rejected_asks_for_new_option(self):
        kdir = self.tmp / "knowledge"
        shutil.copytree(K.KNOWLEDGE, kdir)
        path = kdir / "style_preferences.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"].append({"id": "cut_transition", "name": "컷 전환", "first_choice": "hard_cut",
                              "options": [{"id": "hard_cut", "name": "하드 컷"}, {"id": "whip_pan", "name": "휩 팬"}]})
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        S.jobs.create_job("soldout-item", "2026-12-08", index=self.index)
        S.jobs.add_element(JOB, "컷 전환", index=self.index)
        self.reject_direction("컷 전환", ["hard_cut", "whip_pan", "hard_cut"])
        reply = {"brief": BRIEF, "new_options": [
            {"id": "hard_cut", "name": "하드 컷", "description": "", "reason": "중복"},
            {"id": "zoom_blur", "name": "줌 블러 전환", "description": "흐려지며 다음 장면", "reason": "부드럽게"},
            {"id": "bad id!", "name": "x", "description": "", "reason": ""}], "pick": {"index": 0, "reason": "새 방향"}}
        brief, fake = self.restyle("컷 전환", reply, knowledge_dir=kdir)
        self.assertIn("new_options", fake.calls[0]["schema"]["properties"])
        folder = S.jobs.candidates_dir(JOB, "컷 전환", self.index)
        self.assertEqual([p.stem for p in folder.iterdir()], ["zoom_blur"])
        cand = json.loads((folder / "zoom_blur.json").read_text(encoding="utf-8"))
        self.assertTrue(cand[RS.NEW_OPTION])
        self.assertIn("확장 규칙", cand["extension_rule"])
        el = self.element("컷 전환")
        self.assertEqual((el["state"], el["preselection"]["agent_pick"]["id"]), (S.jobs.READY, "zoom_blur"))
        self.assertIn("새 option 제안", el["preselection"]["reason"])
        self.assertTrue(brief["new_options"])
        self.assertEqual(len(brief["dropped"]), 2)
        prefs = json.loads(path.read_text(encoding="utf-8"))  # 지식 파일은 고치지 않는다
        self.assertEqual(prefs, data)


class CliTest(Base):
    def test_queue_and_brief(self):
        self.hook_to_restyle()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(RS, "default_call", TE.Fake(hook_reply())), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(RS.main(["queue", "--index", str(self.index)]), 0)
            self.assertEqual(RS.main(["brief", JOB, "음성", "--index", str(self.index)]), 1)
            self.assertEqual(RS.main(["brief", JOB, "훅", "--index", str(self.index)]), 0, err.getvalue())
        self.assertIn(f"{JOB} 훅: " + " / ".join(REASONS), out.getvalue())
        self.assertIn("round 0", out.getvalue())
        self.assertIn("← 1순위", out.getvalue())
        self.assertIn("[실패]", err.getvalue())


if __name__ == "__main__":
    import unittest

    unittest.main()
