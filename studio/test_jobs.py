"""job 상태 머신·타임라인 패치 검사 (T-05, #32).

실행: 저장소 루트에서 `python -m unittest studio/test_jobs.py`
"""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_store  # noqa: E402
import jobs  # noqa: E402
import timeline as T  # noqa: E402
from job_store import JobError  # noqa: E402

DAY = "2026-12-08"
JOB = "discovery-shop-2026-12-08"
C1, C2, C3, C4 = ({"id": f"c{i}", "label": f"후보 {i}"} for i in range(1, 5))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.index = self.tmp / "media" / "index.json"
        jobs.create_job("discovery-shop", DAY, index=self.index)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def call(self, fn, *args, **kw):
        return fn(*args, index=self.index, **kw)

    def el(self, name, job=JOB):
        return self.call(jobs.get_job, job)["elements"][name]

    def write_candidates(self, element, *names):
        d = self.call(jobs.candidates_dir, JOB, element)
        d.mkdir(parents=True, exist_ok=True)
        for n in names:
            (d / n).write_text(n, encoding="utf-8")
        return d

    def assert_valid_index(self):
        data = json.loads(self.index.read_text(encoding="utf-8"))
        self.assertEqual(list(job_store.validator("job").iter_errors(data)), [])
        return data


class TestJobs(Base):
    def test_create_job_defaults_and_idempotent(self):
        again = jobs.create_job("discovery-shop", DAY, index=self.index)
        data = self.assert_valid_index()
        self.assertEqual(list(data), [JOB])
        self.assertEqual(again["channel"], "discovery-shop")
        self.assertEqual(again["status"], "진행")
        self.assertEqual(list(again["elements"]), jobs.DEFAULT_ELEMENTS)
        self.assertEqual(len(jobs.DEFAULT_ELEMENTS), 10)
        for el in again["elements"].values():
            self.assertEqual(el, {"state": "생성 중", "round": 0, "rejections": []})

    def test_unknown_channel_and_bad_date(self):
        with self.assertRaisesRegex(JobError, "없는 채널"):
            jobs.create_job("no-such-channel", DAY, index=self.index)
        with self.assertRaisesRegex(JobError, "YYYY-MM-DD"):
            jobs.create_job("discovery-shop", "2026/12/08", index=self.index)
        self.assertEqual(list(self.assert_valid_index()), [JOB])

    def test_channel_must_match_id_prefix(self):
        data = self.assert_valid_index()
        data[JOB]["channel"] = "soldout-item"
        with self.assertRaisesRegex(JobError, "접두"):
            jobs._commit(data, self.index)

    def test_happy_path_select_keeps_only_selected(self):
        self.call(jobs.candidates_ready, JOB, "훅")
        d = self.write_candidates("훅", "c1.txt", "c2.txt", "c2.json", "c3.txt")
        el = self.call(jobs.select, JOB, "훅", C2)
        self.assertEqual((el["state"], el["selected"]), ("선택 완료", C2))
        self.assertNotIn("preselection", el)
        el_dir = d.parent
        self.assertEqual(sorted(p.name for p in el_dir.glob("selected.*")), ["selected.json", "selected.txt"])
        self.assertEqual((el_dir / "selected.txt").read_text(encoding="utf-8"), "c2.txt")
        self.assertEqual(list(d.iterdir()), [])
        # 같은 선택을 다시 보내면 그대로, 다른 선택은 잘못된 전이
        self.assertEqual(self.call(jobs.select, JOB, "훅", C2), el)
        with self.assertRaisesRegex(JobError, "잘못된 전이"):
            self.call(jobs.select, JOB, "훅", C1)
        self.assert_valid_index()

    def test_two_rejections_regenerate_then_third_restyle(self):
        for n, reason in enumerate(["첫 문장이 너무 길다", "질문형보다 단정형이 낫다"], start=1):
            self.call(jobs.candidates_ready, JOB, "훅")
            el = self.call(jobs.reject_all, JOB, "훅", reason)
            self.assertEqual((el["state"], el["round"]), ("재생성", n))
        self.call(jobs.candidates_ready, JOB, "훅")
        el = self.call(jobs.reject_all, JOB, "훅", "톤이 채널과 다르다")
        self.assertEqual((el["state"], el["round"]), ("스타일 바꾸기", 2))
        self.assertEqual(len(el["rejections"]), 3)
        self.assertEqual(self.call(jobs.restyle_queue),
                         [{"job_id": JOB, "element": "훅", "rejections": el["rejections"]}])
        with self.assertRaisesRegex(JobError, "잘못된 전이"):
            self.call(jobs.candidates_ready, JOB, "훅")
        self.assert_valid_index()

    def test_new_brief_resets_round_and_keeps_rejections(self):
        for reason in ("a", "b", "c"):
            self.call(jobs.candidates_ready, JOB, "대본")
            self.call(jobs.reject_all, JOB, "대본", reason)
        el = self.call(jobs.new_brief, JOB, "대본")
        self.assertEqual((el["state"], el["round"], el["rejections"]), ("생성 중", 0, ["a", "b", "c"]))
        self.call(jobs.candidates_ready, JOB, "대본")
        el = self.call(jobs.reject_all, JOB, "대본", "d")
        self.assertEqual((el["state"], el["round"]), ("재생성", 1))
        self.assertEqual(self.call(jobs.restyle_queue), [])

    def test_reject_clears_candidates_and_duplicate_reject_is_noop(self):
        self.call(jobs.candidates_ready, JOB, "음성")
        d = self.write_candidates("음성", "c1.wav", "c2.wav")
        self.call(jobs.reject_all, JOB, "음성", "너무 빠르다")
        self.assertEqual(list(d.iterdir()), [])
        el = self.call(jobs.reject_all, JOB, "음성", "너무 빠르다")
        self.assertEqual((el["round"], el["rejections"]), (1, ["너무 빠르다"]))

    def test_illegal_transitions(self):
        cases = [(jobs.select, ("영상 소스", C1)), (jobs.reject_all, ("영상 소스", "별로")),
                 (jobs.new_brief, ("영상 소스",))]
        for fn, args in cases:
            with self.subTest(fn=fn.__name__), self.assertRaisesRegex(JobError, "잘못된 전이.*생성 중"):
                self.call(fn, JOB, *args)
        with self.assertRaisesRegex(JobError, "반려 사유"):
            self.call(jobs.reject_all, JOB, "훅", "  ")
        with self.assertRaisesRegex(JobError, "요소 없음"):
            self.call(jobs.candidates_ready, JOB, "없는 요소")
        with self.assertRaisesRegex(JobError, "job 없음"):
            self.call(jobs.candidates_ready, "discovery-shop-2026-12-01", "훅")
        with self.assertRaisesRegex(JobError, "agent_pick"):
            self.call(jobs.candidates_ready, JOB, "BGM")
        with self.assertRaisesRegex(JobError, "id"):
            self.call(jobs.candidates_ready, JOB, "BGM", agent_pick={"id": "../x", "label": "x"})
        self.assertEqual(self.el("BGM")["state"], "생성 중")

    def test_preselection_accept_and_replace_history(self):
        self.call(jobs.candidates_ready, JOB, "BGM", agent_pick=C1, reason="레퍼런스 4편과 유사")
        el = self.call(jobs.select, JOB, "BGM", C1)
        (ev,) = el["preselection"]["history"]
        self.assertEqual((ev["round"], ev["agent_pick"], ev["action"]), (0, C1, "수락"))
        self.assertNotIn("chosen", ev)

        self.call(jobs.candidates_ready, JOB, "자막 스타일", agent_pick=C1)
        self.call(jobs.reject_all, JOB, "자막 스타일", "너무 화려하다")
        self.call(jobs.candidates_ready, JOB, "자막 스타일", agent_pick=C3)
        el = self.call(jobs.select, JOB, "자막 스타일", C4)
        self.assertEqual(el["preselection"]["agent_pick"], C3)
        rejected, ev = el["preselection"]["history"]
        self.assertEqual((rejected["round"], rejected["agent_pick"], rejected["action"]), (0, C1, "반려"))
        self.assertNotIn("chosen", rejected)
        self.assertEqual((ev["round"], ev["agent_pick"], ev["action"], ev["chosen"]), (1, C3, "교체", C4))
        self.assert_valid_index()

    def test_reject_all_records_agent_pick_rejection(self):
        for n, pick in enumerate([C1, C2, C3]):
            self.call(jobs.candidates_ready, JOB, "BGM", agent_pick=pick)
            self.call(jobs.reject_all, JOB, "BGM", f"사유 {n}")
        self.call(jobs.reject_all, JOB, "BGM", "사유 2")  # 같은 반려 재전송은 이력도 늘리지 않는다
        el = self.el("BGM")
        self.assertEqual(el["state"], "스타일 바꾸기")
        hist = el["preselection"]["history"]
        self.assertEqual([(e["round"], e["agent_pick"], e["action"]) for e in hist],
                         [(0, C1, "반려"), (1, C2, "반려"), (2, C3, "반려")])
        # 1순위가 없는 기본 요소는 선제안 이력을 만들지 않는다
        self.call(jobs.candidates_ready, JOB, "훅")
        self.assertNotIn("preselection", self.call(jobs.reject_all, JOB, "훅", "길다"))
        self.assert_valid_index()

    def test_new_direction_element_joins_preselect_loop(self):
        self.call(jobs.add_element, JOB, "컷 전환 트랜지션")
        self.call(jobs.add_element, JOB, "컷 전환 트랜지션")
        self.assertEqual(list(self.call(jobs.get_job, JOB)["elements"]).count("컷 전환 트랜지션"), 1)
        with self.assertRaisesRegex(JobError, "agent_pick"):
            self.call(jobs.candidates_ready, JOB, "컷 전환 트랜지션")
        self.call(jobs.candidates_ready, JOB, "컷 전환 트랜지션", agent_pick=C2)
        el = self.call(jobs.select, JOB, "컷 전환 트랜지션", C1)
        self.assertEqual(el["preselection"]["history"][0]["action"], "교체")
        with self.assertRaisesRegex(JobError, "이름"):
            self.call(jobs.add_element, JOB, "../밖")
        self.assert_valid_index()

    def test_unfinished_jobs_and_complete(self):
        jobs.create_job("pro-secret-item", "2026-12-06", index=self.index)
        jobs.create_job("soldout-item", "2026-12-07", index=self.index)
        self.assertEqual(self.call(jobs.unfinished_jobs, DAY),
                         ["pro-secret-item-2026-12-06", "soldout-item-2026-12-07"])
        self.call(jobs.complete, "pro-secret-item-2026-12-06")
        self.call(jobs.complete, "pro-secret-item-2026-12-06")
        self.assertEqual(self.call(jobs.unfinished_jobs, DAY), ["soldout-item-2026-12-07"])
        self.assertEqual(self.call(jobs.unfinished_jobs, "2026-12-09"), ["soldout-item-2026-12-07", JOB])
        self.assertEqual(self.call(jobs.get_job, "pro-secret-item-2026-12-06")["status"], "완료")
        with self.assertRaisesRegex(JobError, "완료된 job"):
            self.call(jobs.candidates_ready, "pro-secret-item-2026-12-06", "훅")
        self.assert_valid_index()


class TestAtomicWrite(Base):
    def test_no_temp_files_after_writes(self):
        self.call(jobs.candidates_ready, JOB, "훅")
        self.call(jobs.reject_all, JOB, "훅", "길다")
        leftovers = [p.name for p in self.index.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_failed_replace_keeps_old_file_and_removes_temp(self):
        before = self.index.read_text(encoding="utf-8")
        with mock.patch.object(job_store.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.call(jobs.candidates_ready, JOB, "훅")
        self.assertEqual(self.index.read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.index.parent.iterdir()], ["index.json"])

    def test_invalid_index_is_not_written(self):
        before = self.index.read_text(encoding="utf-8")
        data = json.loads(before)
        data[JOB]["elements"]["훅"]["round"] = 3
        with self.assertRaisesRegex(JobError, "job 스키마 위반"):
            job_store.save_index(data, self.index)
        self.assertEqual(self.index.read_text(encoding="utf-8"), before)


def initial_timeline():
    path = job_store.SCHEMAS / "samples" / "timeline.sample.json"
    tl = json.loads(path.read_text(encoding="utf-8"))
    tl.update(job_id=JOB, revision=0, patches=[])
    tl["edits"] = [{k: v for k, v in e.items() if k != "patch"} for e in tl["edits"]]
    return tl


def patched(tl, edit_id, op="pause_insert", start=5.0):
    out = copy.deepcopy(tl)
    out["edits"].append({"id": edit_id, "op": op, "start": start})
    return out


class TestTimeline(Base):
    def setUp(self):
        super().setUp()
        self.tl0 = initial_timeline()
        self.call(T.init_timeline, JOB, self.tl0)

    def current(self):
        return self.call(T.get_timeline, JOB)

    def edit_ids(self):
        return [e["id"] for e in self.current()["edits"]]

    def assert_valid_timeline(self):
        tl = self.current()
        self.assertEqual(list(job_store.validator("timeline").iter_errors(tl)), [])
        return tl

    def test_init_is_idempotent_and_guarded(self):
        self.assertEqual(self.call(T.init_timeline, JOB, self.tl0)["revision"], 0)
        with self.assertRaisesRegex(JobError, "이미 다른"):
            self.call(T.init_timeline, JOB, patched(self.tl0, "ed_09"))
        snaps = self.call(T.timeline_dir, JOB) / "snapshots"
        self.assertEqual([p.name for p in snaps.iterdir()], ["0.json"])

    def test_patch_approve_records_revisions_and_tags_edits(self):
        rec = self.call(T.propose_patch, JOB, "5초에 휴지 넣어줘", patched(self.tl0, "ed_06"),
                        ops=["pause_insert"])
        self.assertEqual((rec["id"], rec["base_revision"], rec["result_revision"], rec["status"]),
                         ("pt_01", 0, 1, "대기"))
        again = self.call(T.propose_patch, JOB, "5초에 휴지 넣어줘", patched(self.tl0, "ed_06"),
                          ops=["pause_insert"])
        self.assertEqual(again, rec)
        with self.assertRaisesRegex(JobError, "대기 중인 패치"):
            self.call(T.propose_patch, JOB, "다른 지시", patched(self.tl0, "ed_07"))
        done = self.call(T.approve, JOB, "pt_01")
        self.assertEqual(done["status"], "승인")
        self.assertIn("decided_at", done)
        self.assertEqual(self.call(T.approve, JOB, "pt_01"), done)
        with self.assertRaisesRegex(JobError, "이미 '승인'"):
            self.call(T.reject, JOB, "pt_01")
        tl = self.assert_valid_timeline()
        self.assertEqual(tl["revision"], 1)
        self.assertEqual(tl["edits"][-1]["patch"], "pt_01")
        self.assertEqual(len(tl["patches"]), 1)

    def test_reject_revokes_to_base_revision(self):
        self.call(T.propose_patch, JOB, "a", patched(self.tl0, "ed_06"))
        self.call(T.approve, JOB, "pt_01")
        rev1 = self.current()
        self.call(T.propose_patch, JOB, "b", patched(rev1, "ed_07"))
        self.assertIn("ed_07", self.edit_ids())
        self.call(T.reject, JOB, "pt_02")
        tl = self.assert_valid_timeline()
        self.assertEqual(tl["revision"], 1)
        self.assertNotIn("ed_07", self.edit_ids())
        self.assertEqual([p["status"] for p in tl["patches"]], ["승인", "거부"])
        # 리비전 번호는 다시 쓰지 않는다
        rec = self.call(T.propose_patch, JOB, "c", patched(rev1, "ed_08"))
        self.assertEqual((rec["base_revision"], rec["result_revision"]), (1, 3))

    def test_revise_records_instruction_and_returns_to_base(self):
        self.call(T.propose_patch, JOB, "펀치인 30%", patched(self.tl0, "ed_06", "punch_in", 1.0))
        p = self.call(T.revise, JOB, "pt_01", "20%로 줄여줘")
        self.assertEqual((p["status"], p["revise_instruction"]), ("수정", "20%로 줄여줘"))
        self.assertEqual(self.call(T.revise, JOB, "pt_01", "20%로 줄여줘"), p)
        tl = self.assert_valid_timeline()
        self.assertEqual(tl["revision"], 0)
        self.assertNotIn("ed_06", self.edit_ids())
        rec = self.call(T.propose_patch, JOB, "20%로 줄여줘", patched(self.tl0, "ed_06", "punch_in", 1.0))
        self.assertEqual((rec["id"], rec["base_revision"], rec["result_revision"]), ("pt_02", 0, 2))

    def test_rollback_to_earlier_revision(self):
        self.call(T.propose_patch, JOB, "a", patched(self.tl0, "ed_06"))
        self.call(T.approve, JOB, "pt_01")
        self.call(T.propose_patch, JOB, "b", patched(self.current(), "ed_07"))
        self.call(T.approve, JOB, "pt_02")
        self.call(T.propose_patch, JOB, "c", patched(self.current(), "ed_08"))
        tl = self.call(T.rollback, JOB, 0)
        self.assertEqual(tl["revision"], 0)
        self.assertEqual(_strip(tl), _strip(self.tl0))
        last = tl["patches"][-1]
        self.assertEqual((last["status"], last["rollback_to_revision"]), ("거부", 0))
        self.assertEqual(self.call(T.rollback, JOB, 0), tl)
        with self.assertRaisesRegex(JobError, "이전 지점이 아님"):
            self.call(T.rollback, JOB, 2)
        snaps = sorted(p.name for p in (self.call(T.timeline_dir, JOB) / "snapshots").iterdir())
        self.assertEqual(snaps, ["0.json", "1.json", "2.json", "3.json"])
        self.assertEqual(self.call(T.get_snapshot, JOB, 2)["revision"], 2)
        self.assert_valid_timeline()

    def test_rollback_without_pending_and_to_base_has_no_rollback_field(self):
        self.call(T.propose_patch, JOB, "a", patched(self.tl0, "ed_06"))
        self.call(T.approve, JOB, "pt_01")
        self.assertEqual(self.call(T.rollback, JOB, 0)["revision"], 0)
        self.call(T.propose_patch, JOB, "b", patched(self.tl0, "ed_07"))
        tl = self.call(T.rollback, JOB, 0)
        self.assertEqual(tl["patches"][-1]["status"], "거부")
        self.assertNotIn("rollback_to_revision", tl["patches"][-1])
        self.assertEqual(len(tl["rollbacks"]), 1)  # 대기 패치를 닫은 Rollback은 패치 기록에만
        self.assert_valid_timeline()

    def test_rollback_without_pending_is_logged_and_kept(self):
        self.call(T.propose_patch, JOB, "a", patched(self.tl0, "ed_06"))
        self.call(T.approve, JOB, "pt_01")
        tl = self.call(T.rollback, JOB, 0)
        (rb,) = tl["rollbacks"]
        self.assertEqual((rb["from_revision"], rb["to_revision"]), (1, 0))
        self.assertIn("at", rb)
        self.assertEqual(self.call(T.rollback, JOB, 0)["rollbacks"], [rb])  # 같은 리비전이면 기록 없음
        # 다음 패치·거부를 거쳐도 rollbacks 이력은 이어진다(스냅샷으로 되돌리지 않는다)
        self.call(T.propose_patch, JOB, "b", patched(self.tl0, "ed_07"))
        self.assertEqual(self.current()["rollbacks"], [rb])
        self.call(T.reject, JOB, "pt_02")
        self.assertEqual(self.assert_valid_timeline()["rollbacks"], [rb])
        self.assertNotIn("rollbacks", self.call(T.get_snapshot, JOB, 0))

    def test_completed_job_timeline_is_frozen(self):
        self.call(jobs.complete, JOB)
        with self.assertRaisesRegex(JobError, "완료된 job"):
            self.call(T.propose_patch, JOB, "a", patched(self.tl0, "ed_06"))
        leftovers = [p for p in self.tmp.rglob("*.tmp")]
        self.assertEqual(leftovers, [])


class TestTimelineVariant(TestTimeline):
    """B버전 타임라인(media/<job>/ab/<variant>/timeline/)과 최종 승인 (#55). A 시나리오도 그대로 다시 돈다."""
    V = "ranking_order"

    def setUp(self):
        super().setUp()
        self.tlb = copy.deepcopy(self.tl0)
        self.tlb["variant"] = "B"
        self.call(T.init_timeline, JOB, self.tlb, variant=self.V)

    def b(self):
        return self.call(T.get_timeline, JOB, variant=self.V)

    def assert_a_untouched(self):
        a = self.current()
        self.assertEqual((a["revision"], a["patches"], a["variant"]), (0, [], "A"))
        self.assertEqual(T.content(a), T.content(self.tl0))

    def test_paths_and_variant_field(self):
        d = self.call(T.timeline_dir, JOB, variant=self.V)
        self.assertEqual(d, self.tmp / "media" / JOB / "ab" / self.V / "timeline")
        self.assertTrue((d / "snapshots" / "0.json").exists())
        self.assertEqual(self.call(T.init_timeline, JOB, self.tlb, variant=self.V)["revision"], 0)  # 같은 내용 재등록
        with self.assertRaisesRegex(JobError, "'B'"):
            self.call(T.init_timeline, JOB, self.tl0, variant="hook_swap")  # variant 필드 A

    def test_bad_variant_names_rejected(self):
        for bad in ("..", "../x", "a/b", "a\\b", "", "B 버전", "x" * 65, ".hidden", 3):
            with self.subTest(bad=bad), self.assertRaisesRegex(JobError, "variant"):
                self.call(T.get_timeline, JOB, variant=bad)
        with self.assertRaisesRegex(JobError, "variant"):
            self.call(T.init_timeline, JOB, self.tlb, variant="../timeline")
        self.assertEqual([p.name for p in (self.tmp / "media" / JOB / "ab").iterdir()], [self.V])  # 새 폴더 없음

    def test_b_approve_isolated_from_a(self):
        rec = self.call(T.propose_patch, JOB, "B 팝업", patched(self.tlb, "ed_06"), variant=self.V)
        self.assertEqual((rec["id"], rec["result_revision"]), ("pt_01", 1))
        self.call(T.approve, JOB, "pt_01", variant=self.V)
        b = self.b()
        self.assertEqual((b["revision"], b["patches"][0]["status"], b["variant"]), (1, "승인", "B"))
        self.assertEqual(list(job_store.validator("timeline").iter_errors(b)), [])
        self.assert_a_untouched()
        # A의 패치 번호·리비전은 B와 별개
        self.assertEqual(self.call(T.propose_patch, JOB, "A 쉼", patched(self.tl0, "ed_07"))["id"], "pt_01")
        self.assertEqual(self.b()["revision"], 1)

    def test_b_reject_and_revise_isolated_from_a(self):
        self.call(T.propose_patch, JOB, "B 팝업", patched(self.tlb, "ed_06"), variant=self.V)
        with self.assertRaisesRegex(JobError, "패치 없음"):
            self.call(T.reject, JOB, "pt_01")  # A에는 그 패치가 없다
        self.call(T.reject, JOB, "pt_01", variant=self.V)
        b = self.b()
        self.assertEqual((b["revision"], b["patches"][0]["status"]), (0, "거부"))
        self.assertEqual(T.content(b), T.content(self.tlb))
        self.call(T.propose_patch, JOB, "B 쉼", patched(self.tlb, "ed_07"), variant=self.V)
        self.call(T.revise, JOB, "pt_02", "0.3초로", variant=self.V)
        self.assertEqual(self.b()["patches"][1]["status"], "수정")
        self.assert_a_untouched()

    def test_b_rollback_isolated_from_a(self):
        self.call(T.propose_patch, JOB, "a", patched(self.tlb, "ed_06"), variant=self.V)
        self.call(T.approve, JOB, "pt_01", variant=self.V)
        self.call(T.propose_patch, JOB, "b", patched(self.b(), "ed_07", start=6.0), variant=self.V)
        self.call(T.approve, JOB, "pt_02", variant=self.V)
        self.assertEqual(T.lineage(self.b()), [2, 1, 0])
        with self.assertRaisesRegex(JobError, "이전 지점"):
            self.call(T.rollback, JOB, 1)  # A에는 리비전 1이 없다
        tl = self.call(T.rollback, JOB, 0, variant=self.V)
        self.assertEqual(tl["revision"], 0)
        self.assertEqual(tl["rollbacks"][0]["from_revision"], 2)
        self.assertEqual(T.content(tl), T.content(self.tlb))
        self.assert_a_untouched()

    def test_final_approve_records_and_refuses_pending(self):
        self.call(T.propose_patch, JOB, "a", patched(self.tlb, "ed_06"), variant=self.V)
        with self.assertRaisesRegex(JobError, "pt_01.*최종 승인"):
            self.call(T.final_approve, JOB, variant=self.V)
        self.assertNotIn("approved_revision", self.b())
        self.call(T.approve, JOB, "pt_01", variant=self.V)
        tl = self.call(T.final_approve, JOB, variant=self.V)
        self.assertEqual(tl["approved_revision"], 1)
        self.assertTrue(tl["approved_at"].endswith("+00:00"))
        self.assertEqual(self.b(), tl)
        self.assertEqual(list(job_store.validator("timeline").iter_errors(tl)), [])
        self.assertEqual(self.call(T.final_approve, JOB, variant=self.V), tl)  # 같은 리비전이면 그대로
        self.assertNotIn("approved_revision", self.current())  # A는 별개
        # 이력 필드라 내용 비교·스냅샷 되돌리기에 섞이지 않고, Rollback 뒤에도 남는다
        self.assertEqual(T.content(tl), T.content(self.call(T.get_snapshot, JOB, 1, variant=self.V)))
        back = self.call(T.rollback, JOB, 0, variant=self.V)
        self.assertEqual((back["revision"], back["approved_revision"]), (0, 1))
        again = self.call(T.final_approve, JOB, variant=self.V)
        self.assertEqual(again["approved_revision"], 0)

    def test_final_approve_default_a_and_completed_job(self):
        tl = self.call(T.final_approve, JOB)
        self.assertEqual(tl["approved_revision"], 0)
        self.call(T.propose_patch, JOB, "a", patched(self.tl0, "ed_06"))
        self.assertEqual(self.current()["approved_revision"], 0)  # 새 패치에도 기록은 이어진다
        self.call(T.approve, JOB, "pt_01")
        self.call(jobs.complete, JOB)
        with self.assertRaisesRegex(JobError, "완료된 job"):
            self.call(T.final_approve, JOB)


def _strip(tl):
    return {k: v for k, v in tl.items() if k not in ("revision", "patches")}


if __name__ == "__main__":
    unittest.main()
