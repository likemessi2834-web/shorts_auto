"""상시 A/B 테스트 B버전 검사 (T-11, #46). 실제 Claude는 부르지 않는다(가짜 호출자).

실행: 저장소 루트에서 `python -m unittest script/test_abtest.py`
"""
import copy
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from script import abtest as AB
from script import store as S
from script import test_engine as TE  # 모듈로만 가져온다(테스트 클래스가 두 번 돌지 않게)
from script import test_writer as TW
from script import writer as W

JOB, HOOK = TE.JOB, TW.HOOK
H2 = "5천 원 넘는 편의점 디저트"  # TE.good() 훅 후보 h2(다음 순위)
CRIT = next(b for b in TW.BODY if b[0] == "criterion_line")
BODY_CRIT_FIRST = [CRIT] + [b for b in TW.BODY if b[0] != "criterion_line"]  # 기준 선공개 순서
CRITERION_FIRST = TW.script(body=BODY_CRIT_FIRST)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Base(TW.Base):
    def approved(self, mode="single", hook=None):
        self.make_plan(mode)
        if hook:
            self.select("훅", hook)
        if hook:
            self.draft(TW.reply(*(TW.script(hook=self.hook_text(hook)),) * 4))
        else:
            self.draft()
        self.select("대본", "s1")
        W.build_timeline(JOB, index=self.index)
        return S.studio_timeline.get_timeline(JOB, self.index)

    def hook_text(self, cid):
        return next(c["text"] for c in S.read_plan(JOB, self.index)["elements"]["hook"]["candidates"] if c["id"] == cid)

    def check_outputs(self, out, kind):
        d = AB.ab_dir(JOB, kind, self.index)
        self.assertEqual(out["dir"], d)
        rec = read(d / "ab_test.json")
        S.jobs.validate("ab_test", rec)
        self.assertEqual((rec["source_job"], rec["variant"], rec["variation"]["type"], rec["status"]),
                         (JOB, "B", kind, "진행"))
        self.assertEqual(rec["timeline"], f"media/{JOB}/ab/{kind}/timeline/timeline.json")
        tl = read(d / "timeline" / "timeline.json")
        S.jobs.validate("timeline", tl)
        self.assertEqual((tl["job_id"], tl["variant"], tl["revision"], tl["patches"]), (JOB, "B", 0, []))
        self.assertEqual(read(d / "timeline" / "snapshots" / "0.json"), tl)
        script = read(d / "script.json")
        S.check_schema(S.SCRIPT_SCHEMA, script, "B 대본")
        self.assertEqual([ln["text"] for ln in read(d / "script.tts.json")], [ln["text"] for ln in script["lines"]])
        self.assertEqual([ln["text"] for ln in tl["lines"]], [ln["text"] for ln in script["lines"]])
        self.assertLessEqual(script["est_duration_s"], script["plan_end_s"])  # 길이 예산
        return rec, tl, script


class ProposeTest(Base):
    def test_requires_approved_timeline(self):
        self.make_plan()
        self.draft()
        self.select("대본", "s1")
        with self.assertRaises(S.EngineError) as cm:
            AB.propose(JOB, self.index)
        self.assertIn("타임라인", str(cm.exception))
        W.build_timeline(JOB, index=self.index)
        tl = S.studio_timeline.get_timeline(JOB, self.index)
        patched = copy.deepcopy(tl)
        patched["edits"].append({"id": "ed_99", "op": "keyword_popup", "start": 5.0, "params": {"text": "1위"}})
        pt = S.studio_timeline.propose_patch(JOB, "1위 키워드 팝업", patched, index=self.index)
        with self.assertRaises(S.EngineError) as cm:
            AB.propose(JOB, self.index)
        self.assertIn("대기 중인 패치", str(cm.exception))
        S.studio_timeline.approve(JOB, pt["id"], index=self.index)
        out = AB.propose(JOB, self.index)
        self.assertEqual(out["a_revision"], 1)
        rec, tl_b, _ = self.check_outputs(AB.create(JOB, AB.RANKING, index=self.index), AB.RANKING)
        self.assertIn("리비전 0 이후 편집은 옮기지 않고", rec["variation"]["description"])
        self.assertNotIn("keyword_popup", [e["op"] for e in tl_b["edits"]])

    def test_three_kinds_after_approval(self):
        self.approved()
        out = AB.propose(JOB, self.index)
        self.assertEqual(out["question"], "다른 버전(B)을 생성해 성과 테스트를 해볼까요?")
        self.assertEqual([v["type"] for v in out["variants"]], ["ranking_order", "narrative_structure", "hook_swap"])
        self.assertTrue(all(v["available"] and not v["exists"] for v in out["variants"]), out["variants"])
        self.assertIn(H2, out["variants"][2]["description"])
        AB.create(JOB, AB.HOOK, index=self.index)
        self.assertTrue(AB.propose(JOB, self.index)["variants"][2]["exists"])


class CreateTest(Base):
    def test_ranking_order_reverses_countdown(self):
        tl_a = self.approved()
        a = S.read_selected(JOB, "대본", self.index)
        out = AB.create(JOB, AB.RANKING, index=self.index)
        rec, tl, script = self.check_outputs(out, AB.RANKING)
        a_texts, b_texts = [ln["text"] for ln in a["lines"]], [ln["text"] for ln in script["lines"]]
        self.assertNotEqual(a_texts, b_texts)
        self.assertEqual(b_texts[0], HOOK)  # 훅은 첫 줄 그대로
        self.assertEqual(b_texts[2], a_texts[2])  # 선정 기준 줄(within beat)은 제자리
        a_rank = [t for ln, t in zip(a["lines"], a_texts) if ln["beat_id"] == "countdown"]
        b_rank = [t for ln, t in zip(script["lines"], b_texts) if ln["beat_id"] == "countdown"]
        self.assertEqual(b_rank, a_rank[::-1])
        self.assertTrue(all(x["end_s"] <= y["start_s"] for x, y in zip(script["lines"], script["lines"][1:])))
        card = next(e for e in tl["edits"] if e["op"] == "motion_card")
        self.assertEqual((card["params"]["from"], card["params"]["to"]), (1, 5))
        self.assertEqual(sorted(e["op"] for e in tl["edits"]), sorted(e["op"] for e in tl_a["edits"]))  # 새 편집 없음
        self.assertEqual((tl["preset"], tl["voice"]), (tl_a["preset"], tl_a["voice"]))
        self.assertIn("모션 카드", rec["variation"]["description"])
        self.assertEqual(S.studio_timeline.get_timeline(JOB, self.index), tl_a)  # A는 그대로
        with self.assertRaises(S.EngineError) as cm:
            AB.create(JOB, AB.RANKING, index=self.index)
        self.assertIn("이미 있음", str(cm.exception))

    def test_hook_swap_uses_next_hook(self):
        self.approved()
        rec, tl, script = self.check_outputs(AB.create(JOB, AB.HOOK, index=self.index), AB.HOOK)
        self.assertEqual(script["lines"][0]["text"], H2)
        self.assertEqual(script["inputs"]["hook"]["id"], "h2")
        a = S.read_selected(JOB, "대본", self.index)
        self.assertEqual([ln["text"] for ln in script["lines"][1:]], [ln["text"] for ln in a["lines"][1:]])
        self.assertIn(H2, rec["variation"]["description"])
        self.assertEqual(tl["lines"][0]["text"], H2)

    def test_hook_swap_after_user_picked_other_hook(self):
        self.approved(hook="h2")
        _, _, script = self.check_outputs(AB.create(JOB, AB.HOOK, index=self.index), AB.HOOK)
        self.assertEqual((script["inputs"]["hook"]["id"], script["lines"][0]["text"]), ("h1", HOOK))  # 1순위가 다음 순위

    def test_narrative_structure_rewritten_in_new_order(self):
        self.approved()
        fake = TE.Fake(TW.reply(CRITERION_FIRST, CRITERION_FIRST, pick=0))
        rec, tl, script = self.check_outputs(AB.create(JOB, AB.STRUCTURE, call=fake, index=self.index), AB.STRUCTURE)
        call = fake.calls[0]
        self.assertEqual(call["role"], "carbon")
        self.assertIn("B버전(A/B 테스트) 지시", call["user"])
        sent = json.loads(call["user"].split("\n\n", 1)[1].split("\n\nB버전", 1)[0])
        self.assertEqual([b["id"] for b in sent["beats"]], ["hook", "criterion_line", "countdown"])
        self.assertNotIn("within", sent["beats"][1])
        self.assertEqual([ln["beat_id"] for ln in script["lines"][:3]], ["hook", "criterion_line", "countdown"])
        self.assertEqual(len(tl["scenes"]), 3)
        self.assertIn("기준 선공개", rec["variation"]["description"])

    def test_b_script_keeps_rules(self):
        self.approved()
        greeting = TW.script(hook="안녕하세요 여러분, " + HOOK, body=BODY_CRIT_FIRST)
        fake = TE.Fake(TW.reply(greeting, greeting))
        with self.assertRaises(S.EngineError) as cm:
            AB.create(JOB, AB.STRUCTURE, call=fake, index=self.index)
        self.assertIn("상투적 인사", str(cm.exception))
        self.assertEqual(len(fake.calls), 2)
        self.assertFalse(AB.ab_dir(JOB, AB.STRUCTURE, self.index).exists())

    def test_unavailable_variants(self):
        plan = {"structure": {"id": "story_shopping", "ranking": False},
                "beats": [{"id": "hook", "name": "훅", "start_s": 0, "end_s": 2},
                          {"id": "a", "name": "문제", "start_s": 2, "end_s": 10},
                          {"id": "b", "name": "해결", "start_s": 10, "end_s": 20},
                          {"id": "c", "name": "결과", "start_s": 20, "end_s": 30}]}
        lines, why = AB.ranking_reorder(plan, {"lines": []})
        self.assertIsNone(lines)
        self.assertIn("랭킹 구조가 아님", why)
        beats, desc = AB.structure_order(plan)
        self.assertEqual([(b["id"], b["start_s"], b["end_s"]) for b in beats],
                         [("hook", 0, 2), ("c", 2, 12), ("a", 12, 20), ("b", 20, 30)])
        self.assertIn("결론 선공개", desc)
        beats, why = AB.structure_order({"beats": plan["beats"][:2]})
        self.assertIsNone(beats)
        with self.assertRaises(S.EngineError):
            AB.create(JOB, "made_up", index=self.index)


class CliTest(Base):
    def test_propose_and_create(self):
        self.approved()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(AB, "default_call", TE.Fake(TW.reply(CRITERION_FIRST, CRITERION_FIRST))), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(AB.main(["propose", JOB, "--index", str(self.index)]), 0, err.getvalue())
            for kind in AB.KINDS:
                self.assertEqual(AB.main(["create", JOB, "--variant", kind, "--index", str(self.index)]), 0,
                                 err.getvalue())
            self.assertEqual(AB.main(["create", JOB, "--variant", AB.HOOK, "--index", str(self.index)]), 1)
        self.assertIn("다른 버전(B)을 생성해 성과 테스트를 해볼까요?", out.getvalue())
        self.assertEqual(out.getvalue().count("[완료]"), 3)
        self.assertIn("이미 있음", err.getvalue())


if __name__ == "__main__":
    import unittest

    unittest.main()
