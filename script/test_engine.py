"""포맷별 전개 엔진 검사 (T-09, #44). 실제 Claude는 부르지 않는다(가짜 호출자).

실행: 저장소 루트에서 `python -m unittest script/test_engine.py`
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

from script import engine as E
from script import knowledge as K
from script import rules as R
from script import store as S

JOB = "soldout-item-2026-12-08"
MATERIAL = "편의점 디저트 신상 5종 순위"
T16, T17 = "품절대란 디저트 순위 이건 진짜 사야 함", "편의점 디저트 순위 TOP5 직접 먹어봄"
T15, T18 = "편의점 디저트 순위 TOP5 먹어봄", "편의점 디저트 순위 TOP5 직접 먹어봄요"


def good(structure="ranking"):
    """규칙을 통과하는 응답. 랭킹이면 Build beat와 어긋난 시간을 일부러 넣는다."""
    if structure == "ranking":
        beats = [{"id": "hook", "name": "훅", "start_s": 0, "end_s": 2.4, "summary": "1위는 의외"},
                 {"id": "build", "name": "Build 빌드업", "start_s": 2.4, "end_s": 6, "summary": "배경 설명"},
                 {"id": "countdown", "name": "카운트다운", "start_s": 6, "end_s": 28, "summary": "5위→1위"},
                 {"id": "criterion_line", "name": "기준", "start_s": 1, "end_s": 4, "summary": "가격 대비 맛"}]
    else:
        beats = [{"id": b["id"], "name": b["name"], "start_s": i * 5, "end_s": i * 5 + 5, "summary": "내용"}
                 for i, b in enumerate(K.structures(K.load())[structure]["beats"])]
    return {
        "structure_id": structure, "structure_reason": "순위 소재", "beats": beats,
        "persona_bundle": {"topic": "편의점 디저트", "voice_timbre": "밝은 20대", "prosody": "끝 올림",
                           "voice_mode": "single", "reason": ""},
        "hooks": [{"text": "안녕하세요 여러분 오늘은 디저트", "trigger_ids": [], "reason": "인사"},
                  {"text": "이 디저트 1위, 아무도 몰랐다", "trigger_ids": ["curiosity_gap"], "reason": "공백"},
                  {"text": "5천 원 넘는 편의점 디저트", "trigger_ids": [], "reason": "가격"},
                  {"text": "아니 이게 편의점 거라고?", "trigger_ids": ["colloquial_opener"], "reason": "구어체"}],
        "titles": [{"text": t, "keyword": "디저트", "hook_word": "순위", "reason": "r"}
                   for t in (T16, T17, "짧은 제목", T18, T15)],
        "top_captions": [
            {"text": "편의점 디저트 순위", "variation_basis": "none", "variation_ref": "", "variation_reason": ""},
            {"text": "1위 진짜 의외", "variation_basis": "none", "variation_ref": "", "variation_reason": ""},
            {"text": "품절대란 디저트 순위 공개", "variation_basis": "keyword", "variation_ref": "품절대란",
             "variation_reason": "채널 핵심 키워드 품절대란을 앞에 둔다"},
            {"text": "디저트 순위", "variation_basis": "none", "variation_ref": "", "variation_reason": ""}],
        "picks": {"hook": {"index": 1, "reason": "호기심 공백"}, "title": {"index": 0, "reason": "후킹"},
                  "top_caption": {"index": 0, "reason": "기본 3단어"}},
    }


def bad():
    """모든 훅이 인사로 시작 → 훅 후보 0개."""
    r = good()
    r["hooks"] = [{"text": t, "trigger_ids": [], "reason": ""} for t in ("안녕하세요!", "여러분, 이거", "반갑습니다")]
    return r


class Fake:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def __call__(self, **kw):
        self.calls.append(kw)
        return copy.deepcopy(self.responses[min(len(self.calls), len(self.responses)) - 1])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"
        self.kb = K.load()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_plan(self, fake, fmt="ranking", n=3, **kw):
        kw.setdefault("material_text", MATERIAL)
        return E.plan(JOB, fmt=fmt, n=n, call=fake, index=self.index, **kw)

    def element(self, name):
        return S.jobs.get_job(JOB, index=self.index)["elements"][name]


class KnowledgeTest(Base):
    def test_candidates_come_from_knowledge(self):
        ids = set(K.structures(self.kb))
        rank = K.candidate_structures(self.kb, MATERIAL, "ranking")
        self.assertEqual([c["structure"]["id"] for c in rank], ["ranking"])
        story = K.candidate_structures(self.kb, "비싼 우동 단일 상품 가격", "story")
        sids = [c["structure"]["id"] for c in story]
        self.assertEqual(sids[0], "story_shopping")
        self.assertNotIn("ranking", sids)
        self.assertTrue(set(sids) <= ids)
        self.assertEqual(len(K.candidate_structures(self.kb, MATERIAL, "auto")), len(ids))
        # 소재가 닮은 레퍼런스(#4 비싼 생생우동)와 출처가 같은 구조가 힌트를 받는다
        para = next(c for c in story if c["structure"]["id"] == "paradox_resolution")
        self.assertTrue(any("ref_04" in r for r in para["hint_reasons"]), para["hint_reasons"])

    def test_structure_not_in_knowledge_is_reasked(self):
        wrong = good()
        wrong["structure_id"] = "made_up"
        fake = Fake(wrong, good())
        data = self.run_plan(fake)
        self.assertEqual(data["rules"]["attempts"], 2)
        self.assertIn("made_up", fake.calls[1]["user"])
        self.assertEqual(fake.calls[0]["schema"]["properties"]["structure_id"]["enum"], ["ranking"])
        self.assertTrue(all(c["role"] == "carbon" for c in fake.calls))

    def test_time_hints(self):
        self.assertEqual(K.parse_time_hint("0~2s"), {"start": 0.0, "end": 2.0})
        self.assertEqual(K.parse_time_hint("3s부터"), {"start": 3.0})
        self.assertEqual(K.parse_time_hint("1s"), {"duration": 1.0})
        self.assertEqual(K.parse_time_hint("2s TTS"), {})


class RankingTest(Base):
    def test_ranking_rules_enforced_despite_build_beat(self):
        data = self.run_plan(Fake(good()))
        beats = {b["id"]: b for b in data["beats"]}
        self.assertEqual([b["id"] for b in data["beats"]], ["hook", "countdown", "criterion_line"])
        self.assertNotIn("build", beats)
        self.assertTrue(data["structure"]["ranking"])
        self.assertEqual((beats["hook"]["start_s"], beats["hook"]["end_s"]), (0.0, 2.0))
        self.assertEqual(beats["countdown"]["start_s"], 3.0)
        self.assertEqual(beats["countdown"]["end_s"], 28)
        crit = beats["criterion_line"]
        self.assertEqual(crit["within"], "countdown")
        self.assertAlmostEqual(crit["end_s"] - crit["start_s"], 1.0)
        self.assertGreaterEqual(crit["start_s"], 3.0)
        self.assertLessEqual(crit["end_s"], 28)
        self.assertTrue(any("build" in line for line in data["rules"]["log"]))

    def test_ranking_missing_criterion_reasks(self):
        r = good()
        r["beats"] = [b for b in r["beats"] if b["id"] != "criterion_line"]
        fake = Fake(r, r)
        with self.assertRaises(S.EngineError) as cm:
            self.run_plan(fake)
        self.assertIn("criterion_line", str(cm.exception))
        self.assertEqual(len(fake.calls), 2)

    def test_non_ranking_keeps_model_times(self):
        data = self.run_plan(Fake(good("story_shopping")), fmt="story")
        self.assertFalse(data["structure"]["ranking"])
        self.assertEqual([b["id"] for b in data["beats"]], ["intro", "tension", "resolution", "soft_bridge"])
        self.assertEqual(data["beats"][1]["start_s"], 5)


class TitleCaptionHookTest(Base):
    def test_title_length_and_odd_first(self):
        kept, dropped = R.clean_titles(good()["titles"], [])
        self.assertEqual([t["text"] for t in kept], [T17, T15, T16, T18])
        self.assertEqual([t["chars"] for t in kept], [17, 15, 16, 18])
        self.assertEqual(len(dropped), 1)
        data = self.run_plan(Fake(good()))
        titles = data["elements"]["title"]["candidates"]
        self.assertEqual([t["text"] for t in titles], [T17, T15, T16])
        self.assertTrue(all(15 <= t["chars"] <= 30 for t in titles))
        self.assertEqual(data["elements"]["title"]["agent_pick"]["label"], T16)  # 모델 1순위 유지

    def test_title_avoid_words(self):
        kept, dropped = R.clean_titles([{"text": T17}, {"text": T15}], ["TOP5 먹어봄"])
        self.assertEqual([t["text"] for t in kept], [T17])
        self.assertIn("금지어", dropped[0])

    def test_caption_default_three_words_and_variation_reason(self):
        caps = good()["top_captions"] + [
            {"text": "진짜 미친 디저트 순위", "variation_basis": "none", "variation_ref": "", "variation_reason": ""},
            {"text": "요즘 편의점 미친 디저트", "variation_basis": "reference", "variation_ref": "ref_99",
             "variation_reason": "스태킹"},
            {"text": "요즘 편의점 미친듯이 팔리는 디저트", "variation_basis": "reference", "variation_ref": "ref_09",
             "variation_reason": "레퍼런스 9 단어 스태킹"}]
        kept, dropped = R.clean_captions(caps, [r["id"] for r in self.kb["reference_cases"]], [])
        by = {c["text"]: c for c in kept}
        self.assertIsNone(by["편의점 디저트 순위"]["variation_reason"])
        self.assertEqual(by["품절대란 디저트 순위 공개"]["variation_basis"], "keyword")
        self.assertTrue(by["품절대란 디저트 순위 공개"]["variation_reason"])
        self.assertEqual(by["요즘 편의점 미친듯이 팔리는 디저트"]["variation_ref"], "ref_09")
        for text in ("디저트 순위", "진짜 미친 디저트 순위", "요즘 편의점 미친 디저트"):
            self.assertNotIn(text, by)
        self.assertEqual(len(dropped), 3)
        data = self.run_plan(Fake(good()))
        block = data["elements"]["top_caption"]
        self.assertEqual([c["words"] for c in block["candidates"]], [3, 3, 4])
        self.assertEqual(block["candidates"][2]["variation_reason"], "채널 핵심 키워드 품절대란을 앞에 둔다")
        self.assertEqual(block["agent_pick"]["label"], "편의점 디저트 순위")

    def test_greeting_hook_rejected(self):
        patterns, source = R.greeting_patterns(self.kb)
        self.assertIn("rules.py", source)  # avoid_sources에 generic_greeting이 아직 없다
        for t in ("안녕하세요 여러분", "  \"여러분, 이거", "Hello guys", "오늘은 디저트"):
            self.assertTrue(R.is_greeting(t, patterns), t)
        self.assertFalse(R.is_greeting("아니 이게 편의점 거라고?", patterns))
        data = self.run_plan(Fake(good()))
        hooks = [h["text"] for h in data["elements"]["hook"]["candidates"]]
        self.assertEqual(len(hooks), 3)
        self.assertNotIn("안녕하세요 여러분 오늘은 디저트", hooks)
        self.assertEqual(data["elements"]["hook"]["agent_pick"]["label"], "이 디저트 1위, 아무도 몰랐다")
        self.assertTrue(any("상투적 인사" in d for d in data["rules"]["dropped"]))

    def test_reask_once_then_fail(self):
        fake = Fake(bad(), bad())
        with self.assertRaises(S.EngineError) as cm:
            self.run_plan(fake)
        self.assertEqual(len(fake.calls), 2)
        self.assertNotIn("problems_last_time", fake.calls[0]["user"])
        self.assertIn("problems_last_time", fake.calls[1]["user"])
        self.assertIn("상투적 인사", fake.calls[1]["user"])
        self.assertIn("훅 후보가 규칙 통과 후 0개", str(cm.exception))
        self.assertFalse(S.plan_path(JOB, self.index).exists())
        self.assertEqual(self.element("훅")["state"], S.jobs.GENERATING)

    def test_reask_success(self):
        fake = Fake(bad(), good())
        data = self.run_plan(fake)
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(data["rules"]["attempts"], 2)


class StoreTest(Base):
    def test_candidates_stored_and_ready_with_agent_pick(self):
        data = self.run_plan(Fake(good()))
        for key, name in S.ELEMENTS.items():
            el = self.element(name)
            block = data["elements"][key]
            self.assertEqual(el["state"], S.jobs.READY)
            self.assertEqual(el["preselection"]["agent_pick"],
                             {"id": block["agent_pick"]["id"], "label": block["agent_pick"]["label"]})
            self.assertEqual(el["preselection"]["reason"], block["agent_pick"]["reason"])
            folder = S.jobs.candidates_dir(JOB, name, self.index)
            self.assertEqual(sorted(p.name for p in folder.iterdir()),
                             sorted(f"{c['id']}.json" for c in block["candidates"]))
            first = json.loads((folder / f"{block['agent_pick']['id']}.json").read_text(encoding="utf-8"))
            self.assertTrue(first["agent_pick"])
        index = json.loads(self.index.read_text(encoding="utf-8"))
        self.assertEqual(list(S.jobs.validator("job").iter_errors(index)), [])
        # 선택하면 selected.json만 남는다(studio 규칙 그대로)
        pick = data["elements"]["hook"]["agent_pick"]
        S.jobs.select(JOB, "훅", {"id": pick["id"], "label": pick["label"]}, index=self.index)
        self.assertTrue((S.jobs.element_dir(JOB, "훅", self.index) / "selected.json").exists())

    def test_plan_json_validates(self):
        self.run_plan(Fake(good()))
        path = S.plan_path(JOB, self.index)
        self.assertEqual(path, self.tmp / "media" / JOB / "plan.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        S.validate_plan(data)
        self.assertEqual(data["persona_bundle"]["structure_id"], "ranking")
        self.assertEqual(data["material"]["kind"], "text")
        self.assertEqual(list(path.parent.glob(".plan.json.*")), [])  # 임시 파일 없음
        broken = copy.deepcopy(data)
        broken["elements"]["title"]["agent_pick"]["id"] = "zz"
        with self.assertRaises(S.EngineError):
            S.validate_plan(broken)
        broken = copy.deepcopy(data)
        broken["elements"]["top_caption"]["candidates"][0]["variation_reason"] = "x"  # 3단어인데 사유
        with self.assertRaises(S.EngineError):
            S.validate_plan(broken)

    def test_selected_element_is_left_alone(self):
        self.run_plan(Fake(good()))
        S.jobs.select(JOB, "훅", {"id": "h1", "label": "고른 훅"}, index=self.index)
        S.jobs.reject_all(JOB, "제목", "더 짧게", index=self.index)
        S.jobs.reject_all(JOB, "상단 캡션", "단정형으로", index=self.index)
        fake = Fake(good())
        data = self.run_plan(fake)
        self.assertFalse(data["elements"]["hook"]["stored"])
        self.assertTrue(data["elements"]["title"]["stored"])
        self.assertEqual(self.element("훅")["state"], S.jobs.SELECTED)
        self.assertEqual(self.element("제목")["state"], S.jobs.READY)
        self.assertEqual(self.element("제목")["round"], 1)
        self.assertIn("더 짧게", fake.calls[0]["user"])  # 반려 사유를 Claude에 넘긴다

    def test_nothing_writable_fails_before_calling(self):
        self.run_plan(Fake(good()))
        fake = Fake(good())
        with self.assertRaises(S.EngineError):
            self.run_plan(fake)
        self.assertEqual(fake.calls, [])

    def test_inbox_material(self):
        inbox = self.tmp / "media" / "inbox.json"
        inbox.parent.mkdir(parents=True, exist_ok=True)
        item = {"id": "abc123", "source": "manual", "title": MATERIAL, "url": "", "keywords": ["디저트"],
                "collected_at": "2026-12-08T10:00:00+09:00", "raw": {}}
        inbox.write_text(json.dumps({"version": 1, "items": [item]}, ensure_ascii=False), encoding="utf-8")
        data = E.plan(JOB, inbox_id="abc123", fmt="ranking", call=Fake(good()), index=self.index, inbox_path=inbox)
        self.assertEqual(data["material"]["id"], "abc123")
        self.assertEqual(data["material"]["kind"], "inbox")
        with self.assertRaises(S.EngineError):
            E.plan(JOB, inbox_id="nope", call=Fake(good()), index=self.index, inbox_path=inbox)

    def test_bad_inputs(self):
        with self.assertRaises(S.EngineError):
            E.plan("nochannel-2026-12-08", material_text=MATERIAL, call=Fake(good()), index=self.index)
        with self.assertRaises(S.EngineError):
            E.plan(JOB, call=Fake(good()), index=self.index)  # 소재 없음

    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(E, "default_call", Fake(good())), redirect_stdout(out), redirect_stderr(err):
            code = E.main(["plan", JOB, "--material", MATERIAL, "--format", "ranking", "--n", "2",
                           "--index", str(self.index)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn("구조: ranking", out.getvalue())
        self.assertEqual(len(json.loads(S.plan_path(JOB, self.index).read_text(encoding="utf-8"))
                             ["elements"]["hook"]["candidates"]), 2)
        with mock.patch.object(E, "default_call", Fake(bad())), redirect_stdout(out), redirect_stderr(err):
            code = E.main(["plan", "soldout-item-2026-12-09", "--material", MATERIAL, "--index", str(self.index)])
        self.assertEqual(code, 1)
        self.assertIn("두 번 물었지만", err.getvalue())


if __name__ == "__main__":
    unittest.main()
