"""연출 요소 재생성 검사 (#134). 규칙 기반이라 Claude는 부르지 않고, 임시 index만 쓴다(진짜 media/ 건드리지 않음).

실행: 저장소 루트에서 `python -m unittest script.test_direction`
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from script import direction as D
from script import knowledge as K
from script import store as S

JOB = "soldout-item-2026-12-08"
ITEMS = K.style_elements()
SFX_ONLY = [{"id": "sfx", "name": "효과음", "first_choice": "whoosh_pop", "options": [
    {"id": "whoosh_pop", "name": "후쉬"}, {"id": "sound_cut", "name": "사운드 컷"},
    {"id": "explosion_red", "name": "폭발"}]}]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"
        S.jobs.create_job("soldout-item", "2026-12-08", index=self.index)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def el(self, name):
        return S.jobs.get_job(JOB, self.index)["elements"][name]

    def preselect(self, items=None):
        return D.preselect(JOB, items or ITEMS, {}, self.index)

    def reject(self, name, reason):
        S.jobs.reject_all(JOB, name, reason, index=self.index)

    def regen(self, name, items=None, **kw):
        return D.regenerate(JOB, name, items, index=self.index, **kw)

    def cand_ids(self, name):
        return sorted(p.stem for p in S.jobs.candidates_dir(JOB, name, self.index).iterdir())


class RegenerateTest(Base):
    def test_excludes_rejected_pick_and_family_and_records_ready(self):
        self.preselect()
        self.assertEqual(self.el("BGM")["preselection"]["agent_pick"]["id"], "mood_comic")
        self.reject("BGM", "분위기가 안 맞는다")
        self.assertEqual(self.el("BGM")["state"], S.jobs.REGENERATE)
        out = self.regen("BGM")
        el = self.el("BGM")
        self.assertEqual((el["state"], el["round"]), (S.jobs.READY, 1))
        self.assertNotIn("mood_comic", out["candidates"])
        self.assertNotIn("mood_flutter", out["candidates"])  # 같은 계열(light)
        self.assertEqual(self.cand_ids("BGM"), sorted(out["candidates"]))
        self.assertLessEqual(len(out["candidates"]), D.MAX_REGEN_CANDIDATES)
        self.assertIn(out["pick"]["id"], out["candidates"])
        self.assertEqual(el["preselection"]["agent_pick"], out["pick"])
        self.assertEqual(el["preselection"]["reason"], out["why"])
        self.assertIn("mood_comic", out["why"])
        self.assertTrue(el["preselection"]["agent_pick"]["id"])

    def test_agent_pick_flag_in_candidate_files(self):
        self.preselect()
        self.reject("BGM", "별로")
        out = self.regen("BGM")
        folder = S.jobs.candidates_dir(JOB, "BGM", self.index)
        files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.iterdir()}
        self.assertEqual([k for k, v in files.items() if v["agent_pick"]], [out["pick"]["id"]])
        self.assertTrue(all(v["regen_round"] == 1 and v["job_id"] == JOB for v in files.values()))

    def test_reason_steers_pick(self):
        self.preselect()
        self.reject("BGM", "너무 시끄럽고 정신없다")
        calm = self.regen("BGM")
        self.assertNotIn(calm["pick"]["id"], ("mood_urgent", "mood_swell"))
        self.assertIn("덜 튀는 쪽", calm["why"])

        self.tearDown()
        self.setUp()
        self.preselect()
        self.reject("BGM", "너무 밋밋하고 임팩트가 없다")
        loud = self.regen("BGM")
        self.assertIn(loud["pick"]["id"], ("mood_urgent", "mood_swell"))
        self.assertIn("더 강한 쪽", loud["why"])

    def test_injected_rules_override_keyword_table(self):
        self.preselect()
        self.reject("BGM", "ZZZ")
        rules = [("x", r"ZZZ", {"epic"}, set(), "웅장한 쪽")]
        out = self.regen("BGM", rules=rules)
        self.assertEqual(out["pick"]["id"], "mood_swell")
        self.assertIn("웅장한 쪽", out["why"])

    def test_unmatched_reason_still_picks_and_says_so(self):
        self.preselect()
        self.reject("BGM", "그냥 싫음")
        out = self.regen("BGM")
        self.assertIn("규칙 키워드 없음", out["why"])
        self.assertTrue(out["pick"]["id"])

    def test_history_and_rejections_preserved(self):
        self.preselect()
        self.reject("BGM", "첫 반려")
        first = self.regen("BGM")
        self.reject("BGM", "둘째 반려")
        el = self.el("BGM")
        self.assertEqual(el["rejections"], ["첫 반려", "둘째 반려"])
        second = self.regen("BGM")
        self.assertEqual(self.el("BGM")["round"], 2)
        self.assertFalse(set(first["candidates"]) & set(second["candidates"]))  # 이전 라운드 후보 전부 제외
        hist = self.el("BGM")["preselection"]["history"]
        self.assertEqual([h["action"] for h in hist], [S.jobs.REJECT, S.jobs.REJECT])
        self.assertEqual([h["agent_pick"]["id"] for h in hist], ["mood_comic", first["pick"]["id"]])
        log = D.read_regen_log(JOB, "BGM", self.index)
        self.assertEqual([r["round"] for r in log["rounds"]], [1, 2])
        self.assertEqual(log["rounds"][1]["rejection"], "둘째 반려")
        self.assertTrue(set(first["candidates"]) <= set(log["rounds"][1]["excluded"]))

    def test_selecting_after_regen_records_accept_or_replace(self):
        self.preselect()
        self.reject("BGM", "별로")
        out = self.regen("BGM")
        other = next(i for i in out["candidates"] if i != out["pick"]["id"])
        S.jobs.select(JOB, "BGM", {"id": other, "label": other}, index=self.index)
        hist = self.el("BGM")["preselection"]["history"]
        self.assertEqual([h["action"] for h in hist], [S.jobs.REJECT, S.jobs.REPLACE])

    def test_exhaustion_raises_korean_error_and_keeps_state(self):
        self.preselect(SFX_ONLY)
        self.reject("효과음", "싫음")
        self.regen("효과음", SFX_ONLY)  # whoosh_pop(light_sfx) 반려 → sound_cut은 같은 계열, explosion_red만 새 계열
        self.reject("효과음", "또 싫음")
        with self.assertRaises(D.DirectionExhausted) as cm:
            self.regen("효과음", SFX_ONLY)
        msg = str(cm.exception)
        self.assertIn("새로 낼 후보가 없음", msg)
        self.assertIn("스타일 바꾸기", msg)
        self.assertIsInstance(cm.exception, S.JobError)
        self.assertEqual(self.el("효과음")["state"], S.jobs.REGENERATE)
        self.assertEqual(self.el("효과음")["round"], 2)

    def test_same_family_filler_never_becomes_pick(self):
        self.preselect(SFX_ONLY)
        self.reject("효과음", "싫음")
        out = self.regen("효과음", SFX_ONLY)
        self.assertEqual(out["pick"]["id"], "explosion_red")
        self.assertEqual(out["candidates"], ["explosion_red"] + ["sound_cut"])  # 새 계열 먼저, 부족분은 같은 계열 보충
        files = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                 for p in S.jobs.candidates_dir(JOB, "효과음", self.index).iterdir()}
        self.assertTrue(files["sound_cut"]["same_family_filler"])
        self.assertFalse(files["sound_cut"]["agent_pick"])

    def test_wrong_state_and_unknown_element(self):
        with self.assertRaises(S.JobError) as cm:
            self.regen("BGM")  # 생성 중
        self.assertIn("재생성 불가", str(cm.exception))
        self.preselect()
        with self.assertRaises(S.JobError):
            self.regen("BGM")  # 후보 준비
        with self.assertRaises(S.JobError):
            self.regen("없는 요소")

    def test_all_six_elements_regenerate(self):
        self.preselect()
        for item in ITEMS:
            self.reject(item["name"], "마음에 안 듦")
            out = self.regen(item["name"])
            self.assertNotEqual(out["pick"]["id"], item["first_choice"], item["name"])
            self.assertEqual(self.el(item["name"])["state"], S.jobs.READY)


if __name__ == "__main__":
    unittest.main()
