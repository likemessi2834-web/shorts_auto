"""비전문가 수정 지시 40선으로 패치 엔진 검사 (T-17, #92).

원본: media/gemini/t17_patch_cases.md (2026-12-09 검수표, git 밖). 엔진이 결정적으로 처리할 수 있는 경우를 데이터로 옮겼다.
지시문 → op 매핑(자연어 해석·장면 찾기)은 엔진 밖(상위 모델)의 일이라, 여기서는 표의 '기대 op·시각·target·params'를
엔진 입력으로 주고 결과(새 edit / 되묻기 / 거부 / 승인·수정·거부 흐름)를 확인한다.
테스트 타임라인은 표의 시각(최대 37초)이 들어가도록 샘플을 40초로 늘렸다.

실행: 저장소 루트에서 `python -m unittest render.test_patch_cases`
"""

import copy
import tempfile
import unittest
from pathlib import Path

from render import patch as P
from render.patch_ops import PatchError
from render import test_patch as TP  # 모듈로만 가져온다(테스트 클래스가 두 번 돌지 않게)

JOB, content, initial_timeline = TP.JOB, TP.content, TP.initial_timeline

DUR = 40.0
T = P.studio_timeline


def base_timeline():
    tl = initial_timeline()
    tl["duration_sec"] = DUR
    tl["scenes"][-1]["end"] = DUR
    tl["lines"].append({"id": "ln_04", "scene": "sc_04", "start": 24.8, "end": 27.0,
                        "text": "그런데 반전이 있습니다", "voice": "A"})
    tl["captions"] += [{"id": "cap_03", "start": 18.2, "end": 22.0, "text": "국물 베이스", "line": "ln_03"},
                       {"id": "cap_04", "start": 24.8, "end": 27.0, "text": "반전", "line": "ln_04"}]
    tl["edits"] = [e for e in tl["edits"] if e["op"] != "voice_switch"]
    for e in tl["edits"]:
        if e["op"] in ("top_caption", "ducking"):
            e["end"] = DUR
    return tl


def single_voice(tl):
    tl = copy.deepcopy(tl)
    tl["voice"] = {"mode": "single", "voices": {"A": tl["voice"]["voices"]["A"]}}
    tl["lines"] = [dict(ln, voice="A") for ln in tl["lines"]]
    return tl


# 승인 흐름: (번호, 지시, 패치 op들, 기대 새 edit [(op, start, end, params 일부)])
APPROVE_CASES = [
    (1, "0.3초 넘게 비는 데 다 잘라줘", [{"op": "jump_cut", "params": {"min_silence_sec": 0.3}}],
     [("jump_cut", 0.0, DUR, {"min_silence_sec": 0.3})]),
    (2, "0~3초 0.8초씩 쪼개줘", [{"op": "fast_cut", "start": 0, "end": 3.0,
                              "params": {"cut_interval_sec": 0.8, "cut_count": 3}}],
     [("fast_cut", 0, 3.0, {"cut_interval_sec": 0.8, "cut_count": 3})]),
    (3, "12~22초 5초마다 줌이랑 효과음", [{"op": "pattern_interrupt", "start": 12.0, "end": 22.0,
                                    "params": {"interval_sec": 5.0, "count": 2, "mode": "zoom_sfx"}}],
     [("pattern_interrupt", 12.0, 22.0, {"mode": "zoom_sfx", "count": 2})]),
    (4, "면 들어 올리는 장면 → 그릇 장면 이어 붙여", [{"op": "match_cut", "start": 10.4, "target": "sc_02",
                                            "params": {"from_target": "sc_02", "to_target": "sc_03"}}],
     [("match_cut", 10.4, None, {"to_target": "sc_03"})]),
    (5, "30초 전후 위아래 반반", [{"op": "before_after_split", "start": 30.0, "params": {"layout": "top_bottom"}}],
     [("before_after_split", 30.0, None, {"layout": "top_bottom"})]),
    (6, "'무조건 손해' 20% 당기고 2번 강조 색",
     [{"op": "punch_in", "start": 2.3, "target": "ln_02", "params": {"scale_pct": 20}},
      {"op": "accent_color", "start": 2.3, "target": "ln_02", "params": {"text": "무조건 손해", "preset": "preset-2"}}],
     [("punch_in", 2.3, 2.9, {"scale_pct": 20}), ("accent_color", 2.3, None, {"preset": "preset-2"})]),
    (7, "18초 천천히 원래대로", [{"op": "zoom_out", "start": 18.0, "params": {"easing": "smooth"}}],
     [("zoom_out", 18.0, 18.4, {"easing": "smooth"})]),
    (8, "10~15초 우동 끓이는 자료 영상", [{"op": "b_roll", "start": 10.0, "end": 15.0,
                                   "params": {"clip_topic": "우동 조리"}}],
     [("b_roll", 10.0, 15.0, {"clip_topic": "우동 조리"})]),
    (9, "9,900원 파란 동그라미 화살표", [{"op": "callout", "start": 12.0, "target": "sc_03",
                                  "params": {"target_text": "9,900원", "shape": "circle_arrow", "color": "blue"}}],
     [("callout", 12.0, 13.5, {"shape": "circle_arrow"})]),
    (10, "20초 1~3위 비교표", [{"op": "motion_card", "start": 20.0, "params": {"kind": "comparison_table"}}],
     [("motion_card", 20.0, None, {"kind": "comparison_table"})]),
    (11, "자막 바뀔 때마다 톡톡", [{"term": "팝인", "params": {"trigger": "caption_change"}}],
     [("pop_in_bounce", 0.0, DUR, {"trigger": "caption_change"})]),
    (13, "25초 반전 자막 색 뒤집기", [{"op": "caption_invert", "start": 25.0, "target": "cap_04"}],
     [("caption_invert", 25.0, None, {})]),
    (14, "'4배 상승' 한가운데", [{"op": "keyword_popup", "start": 15.0, "params": {"text": "4배 상승",
                                                                           "position": "center"}}],
     [("keyword_popup", 15.0, 16.0, {"text": "4배 상승"})]),
    (15, "18초 정리 두 문장 해설 목소리", [{"op": "voice_switch", "start": 18.2, "end": 22.0, "target": "ln_03",
                                    "params": {"voice": "B"}}],
     [("voice_switch", 18.2, 22.0, {"voice": "B"})]),
    (16, "32초 직전 0.4초 멈추고 브금 0.5초 끄기",
     [{"op": "pause_insert", "start": 31.6, "params": {"duration_sec": 0.4}},
      {"op": "sound_cut", "start": 31.5, "params": {"duration_sec": 0.5}}],
     [("pause_insert", 31.6, None, {"duration_sec": 0.4}), ("sound_cut", 31.5, 32.0, {"duration_sec": 0.5})]),
    (19, "장면 바뀔 때 휙, 숫자에 톡", [{"op": "whoosh_pop", "start": 0, "end": DUR,
                                  "params": {"transition_sfx": "whoosh", "number_sfx": "pop"}}],
     [("whoosh_pop", 0, DUR, {"transition_sfx": "whoosh", "number_sfx": "pop"})]),
    (20, "앞 2초 2번 손실형으로", [{"op": "hook_swap", "params": {"candidate_index": 2, "hook_type": "loss"}}],
     [("hook_swap", 0.0, 2.0, {"candidate_index": 2})]),
    (21, "35초 일상 해결 말투로 연결", [{"op": "soft_bridge", "start": 35.0,
                                  "params": {"bridge_style": "daily_solution"}}],
     [("soft_bridge", 35.0, None, {"bridge_style": "daily_solution"})]),
    (22, "상품 등장 우측 상단 별점 배지 2초", [{"op": "social_proof_badge", "start": 35.0,
                                     "params": {"position": "top_right", "badge_type": "review_rating",
                                                "duration_sec": 2.0}}],
     [("social_proof_badge", 35.0, 37.0, {"badge_type": "review_rating"})]),
]

# 기존 edit 고치기(새 edit 없음): (번호, 지시, 패치 op, edit id, 기대 params 일부)
UPDATE_CASES = [
    (12, "맨 위 제목 '비싼 우동 정체'로", {"action": "update", "edit": "ed_01",
                                     "params": {"text": "비싼 우동 정체", "word_count": 3}}, "ed_01", {"word_count": 3}),
    (18, "말할 때 배경음 더 줄여", {"action": "update", "edit": "ed_03", "params": {"gain_db": -16}}, "ed_03",
     {"gain_db": -16}),
]

# 되묻기(추측 금지): (번호, 지시, 패치 op들). #17은 '늦춰'인데 1.05배속(더 빠름) — docs/04 예시 문구 모순.
ASK_CASES = [
    (17, "국물 설명 좀 빠른데 1.05배속으로 살짝만 늦춰줘",
     [{"op": "speed_adjust", "start": 18.2, "end": 22.0, "target": "ln_03", "params": {"speed": 1.05}}]),
    (24, "전체적으로 좀 더 신나고 텐션 있게", [{"op": ["fast_cut", "whoosh_pop", "pop_in_bounce"]}]),
    (25, "우동 먹는 데가 밋밋해", [{"op": ["pattern_interrupt", "b_roll"], "target": "sc_03"}]),
    (26, "가격 얘기 부분 확 살려줘", [{"op": ["punch_in", "keyword_popup"], "target": "sc_02"}]),
    (27, "앞부분이 늘어져, 빨리 넘어가게", [{"op": ["jump_cut", "speed_adjust"], "start": 0, "end": 10.0}]),
    (28, "상품 추천 믿음 가게", [{"op": ["social_proof_badge", "motion_card"]}]),
    (29, "맨 앞이 별로, 끌리게", [{"op": ["hook_swap", "top_caption"]}]),
    (30, "뒷부분 소리 정신없어", [{"op": ["ducking", "sound_cut"]}]),
    (29, "앞 2초 훅 교체(후보 미정)", [{"op": "hook_swap"}]),            # 필수 값 누락도 되묻기
    (25, "우동 먹는 데 자료영상(시작 초 미정)", [{"op": "b_roll", "params": {"clip_topic": "우동"}}]),
]


class CaseBase(unittest.TestCase):
    def start_job(self, tl=None):
        tmp = tempfile.TemporaryDirectory(prefix="patch-cases-")
        self.addCleanup(tmp.cleanup)
        self.index = Path(tmp.name) / "media" / "index.json"
        T.jobs.create_job("discovery-shop", "2026-12-08", index=self.index)
        T.init_timeline(JOB, tl or base_timeline(), self.index)

    def tl(self):
        return T.get_timeline(JOB, self.index)

    def propose(self, instruction, ops):
        return P.propose(JOB, instruction, ops, index=self.index)


class InstructionCasesTest(CaseBase):
    def test_approve_cases(self):
        for n, instruction, ops, expected in APPROVE_CASES:
            with self.subTest(case=n):
                self.start_job()
                rec = self.propose(instruction, ops)
                self.assertEqual((rec["status"], rec["result_revision"]), ("대기", 1))
                P.approve(JOB, index=self.index)
                new = [e for e in self.tl()["edits"] if e.get("patch") == rec["id"]]
                self.assertEqual(len(new), len(expected))
                for e, (op, start, end, params) in zip(new, expected):
                    self.assertEqual((e["op"], e["start"], e.get("end")), (op, start, end))
                    self.assertLessEqual(params.items(), (e.get("params") or {}).items())

    def test_update_cases(self):
        for n, instruction, op, eid, params in UPDATE_CASES:
            with self.subTest(case=n):
                self.start_job()
                before = len(self.tl()["edits"])
                self.propose(instruction, [op])
                P.approve(JOB, index=self.index)
                eds = {e["id"]: e for e in self.tl()["edits"]}
                self.assertEqual(len(eds), before)
                self.assertLessEqual(params.items(), eds[eid]["params"].items())

    def test_ask_back_cases_write_nothing(self):
        self.start_job()
        snap = self.tl()
        for n, instruction, ops in ASK_CASES:
            with self.subTest(case=n, instruction=instruction):
                r = self.propose(instruction, ops)
                self.assertEqual(r["status"], P.NEEDS)
                self.assertTrue(r["questions"])
                self.assertEqual(self.tl(), snap)
        r = self.propose("국물 설명 1.05배속으로 늦춰", ASK_CASES[0][2])
        self.assertIn("빠름", r["questions"][0])
        # 지금 배속이 1.1이면 1.05로 '늦춰'는 맞는 지시 → 패치
        self.propose("국물 1.1배속", [{"op": "speed_adjust", "start": 18.2, "end": 22.0, "target": "ln_03",
                                     "params": {"speed": 1.1}}])
        P.approve(JOB, index=self.index)
        self.assertEqual(self.propose("1.05배속으로 늦춰", ASK_CASES[0][2])["status"], "대기")

    def test_out_of_range_and_constraint_are_rejected(self):
        self.start_job()
        with self.assertRaisesRegex(PatchError, "범위 0.95~1.18"):  # #31 3배속
            self.propose("재료 써는 데 3배속", [{"op": "speed_adjust", "start": 10.4, "end": 18.0,
                                            "target": "sc_03", "params": {"speed": 3.0}}])
        with self.assertRaisesRegex(PatchError, "B버전 생성은 타임라인 패치가 아님"):  # #23
            self.propose("랭킹 거꾸로 B버전", [{"op": "ab_variant"}])
        self.assertEqual(self.tl()["patches"], [])
        self.start_job(single_voice(base_timeline()))
        with self.assertRaisesRegex(PatchError, "스키마 위반"):  # #32 단일 보이스에 보이스 변주
            self.propose("20초 요약 다른 성우", [{"op": "voice_switch", "start": 20.0, "target": "ln_03"}])
        self.assertEqual(self.tl()["patches"], [])


class DecisionCasesTest(CaseBase):
    """#33~40 승인/수정/거부(Revoke·Rollback)."""

    def setUp(self):
        self.start_job()
        self.v = {0: content(self.tl())}
        for i, start in enumerate((5.0, 12.0), 1):  # v1, v2 승인
            self.propose(f"펀치인 {start}", [{"op": "punch_in", "start": start}])
            P.approve(JOB, index=self.index)
            self.v[i] = content(self.tl())

    def pending(self, start=30.0):
        return self.propose("효과음", [{"op": "whoosh_pop", "start": start}])

    def test_33_35_cancel_pending_is_revoke(self):
        self.pending()
        r = P.reject(JOB, index=self.index)
        self.assertEqual((r["action"], r["revision"]), ("revoke", 2))
        self.assertEqual(content(self.tl()), self.v[2])
        self.assertNotIn("rollbacks", self.tl())

    def test_34_36_37_rollback_with_pending_records_on_patch(self):
        for to in (1, 0):
            self.setUp()
            rec = self.pending()
            r = P.reject(JOB, to_revision=to, index=self.index)
            tl = self.tl()
            self.assertEqual((r["action"], tl["revision"]), ("rollback", to))
            self.assertEqual(content(tl), self.v[to])
            p = next(x for x in tl["patches"] if x["id"] == rec["id"])
            self.assertEqual((p["status"], p["rollback_to_revision"]), ("거부", to))
            self.assertNotIn("rollbacks", tl)

    def test_34_rollback_without_pending_goes_to_rollbacks(self):
        r = P.reject(JOB, to_revision=1, index=self.index)
        tl = self.tl()
        self.assertEqual((r["action"], tl["revision"]), ("rollback", 1))
        self.assertEqual([(x["from_revision"], x["to_revision"]) for x in tl["rollbacks"]], [(2, 1)])
        self.assertEqual([p["status"] for p in tl["patches"]], ["승인", "승인"])

    def test_38_rollback_of_older_patch_asks_first(self):
        r = P.reject(JOB, patch_id="pt_01", index=self.index)
        self.assertEqual((r["status"], r["lost"]), (P.NEEDS, ["pt_02"]))
        self.assertEqual(self.tl()["revision"], 2)
        r = P.reject(JOB, patch_id="pt_01", confirm=True, index=self.index)
        self.assertEqual((r["action"], r["revision"]), ("rollback", 0))
        self.assertEqual(content(self.tl()), self.v[0])

    def test_39_revise_then_40_approve(self):
        self.propose("화면 당겨", [{"op": "punch_in", "start": 20.0, "params": {"scale_pct": 18}}])
        rec = P.revise(JOB, "펀치인 24%로 재수정", [{"op": "punch_in", "start": 20.0, "params": {"scale_pct": 24}}],
                       index=self.index)
        self.assertEqual((rec["base_revision"], rec["result_revision"]), (2, 4))
        P.approve(JOB, index=self.index)
        tl = self.tl()
        self.assertEqual(tl["revision"], 4)
        self.assertEqual([p["status"] for p in tl["patches"]], ["승인", "승인", "수정", "승인"])
        self.assertEqual([e["params"]["scale_pct"] for e in tl["edits"] if e.get("patch") == rec["id"]], [24])


if __name__ == "__main__":
    unittest.main()
