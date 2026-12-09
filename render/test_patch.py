"""3지선다 패치 엔진·백엔드 테스트 (T-17, #92).

실행: 저장소 루트에서 `python -m unittest render.test_patch`
- 실제 실행: studio/jobs·timeline(임시 media 폴더), 스키마 검증.
- 모의(mock): OpenChatCut MCP 엔드포인트(urlopen). 네트워크는 쓰지 않는다.
"""

import contextlib
import copy
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from render import patch as P
from render import patch_backends as B
from render.patch_ops import NOT_EDITS, OPS, PatchError, resolve_term

JOB = "discovery-shop-2026-12-08"
SAMPLE = B.ROOT / "schemas" / "samples" / "timeline.sample.json"
PUNCH = {"term": "펀치인", "start": 5.0, "target": "sc_02", "params": {"scale_pct": 20}}


def initial_timeline():
    tl = json.loads(SAMPLE.read_text(encoding="utf-8"))
    tl.update(job_id=JOB, revision=0, patches=[])
    tl["edits"] = [{k: v for k, v in e.items() if k != "patch"} for e in tl["edits"]]
    return tl


def content(tl):
    return {k: v for k, v in tl.items() if k not in P.studio_timeline.HISTORY}


class EngineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="patch-test-")
        self.addCleanup(self._tmp.cleanup)
        self.index = Path(self._tmp.name) / "media" / "index.json"
        P.studio_timeline.jobs.create_job("discovery-shop", "2026-12-08", index=self.index)
        self.tl0 = initial_timeline()
        P.studio_timeline.init_timeline(JOB, self.tl0, self.index)
        self.snaps = P.studio_timeline.timeline_dir(JOB, self.index) / "snapshots"

    def tl(self):
        return P.studio_timeline.get_timeline(JOB, self.index)

    def snap_bytes(self):
        return {p.name: p.read_bytes() for p in self.snaps.iterdir()}

    def propose(self, ops=None, instruction="5초에 20% 펀치인"):
        return P.propose(JOB, instruction, ops or [PUNCH], index=self.index)

    def punches(self):
        return [e for e in self.tl()["edits"] if e["op"] == "punch_in" and e.get("patch")]

    def test_propose_approve_writes_new_revision_and_snapshot(self):
        before = self.snap_bytes()
        rec = self.propose()
        self.assertEqual((rec["status"], rec["base_revision"], rec["result_revision"], rec["ops"]),
                         ("대기", 0, 1, ["punch_in"]))
        self.assertTrue((self.snaps / "1.json").is_file())
        done = P.approve(JOB, index=self.index)
        self.assertEqual(done["status"], "승인")
        tl = self.tl()
        self.assertEqual(tl["revision"], 1)
        new = self.punches()
        self.assertEqual(len(new), 1)
        self.assertEqual((new[0]["id"], new[0]["end"], new[0]["params"], new[0]["patch"]),
                         ("ed_06", 5.6, {"scale_pct": 20}, "pt_01"))
        self.assertEqual(self.snap_bytes()["0.json"], before["0.json"])  # 이전 스냅샷은 그대로
        self.assertEqual(content(json.loads((self.snaps / "1.json").read_text(encoding="utf-8"))), content(tl))

    def test_propose_reject_keeps_current_and_never_reuses_revision(self):
        self.propose()
        r = P.reject(JOB, index=self.index)
        self.assertEqual((r["action"], r["patch"], r["from_revision"], r["revision"]), ("revoke", "pt_01", 1, 0))
        tl = self.tl()
        self.assertEqual(content(tl), content(self.tl0))
        self.assertEqual(tl["patches"][0]["status"], "거부")
        snap1 = (self.snaps / "1.json").read_bytes()
        rec = self.propose()
        self.assertEqual(rec["result_revision"], 2)  # 1번은 다시 쓰지 않는다
        self.assertEqual((self.snaps / "1.json").read_bytes(), snap1)

    def test_approve_then_reject_rolls_back_to_previous_revision(self):
        self.propose()
        P.approve(JOB, index=self.index)
        rev1 = content(self.tl())
        self.propose([{"term": "휴지 삽입", "start": 9.9, "target": "ln_02"}], "정답 직전 휴지")
        P.approve(JOB, index=self.index)
        self.assertEqual(self.tl()["revision"], 2)
        before = self.snap_bytes()
        r = P.reject(JOB, index=self.index)
        self.assertEqual((r["action"], r["patch"], r["from_revision"], r["revision"]), ("rollback", "pt_02", 2, 1))
        tl = self.tl()
        self.assertEqual(content(tl), rev1)
        self.assertEqual(tl["rollbacks"][-1]["to_revision"], 1)
        self.assertEqual(self.snap_bytes(), before)
        # 한 번 더 거부하면 0판까지
        self.assertEqual(P.reject(JOB, index=self.index)["revision"], 0)
        self.assertEqual(content(self.tl()), content(self.tl0))

    def test_revise_repatches_from_same_base(self):
        self.propose()
        rec = P.revise(JOB, "25%로 다시", [dict(PUNCH, params={"scale_pct": 25})], index=self.index)
        self.assertEqual((rec["id"], rec["status"], rec["base_revision"], rec["result_revision"]),
                         ("pt_02", "대기", 0, 2))
        tl = self.tl()
        self.assertEqual(tl["patches"][0]["status"], "수정")
        self.assertEqual(tl["patches"][0]["revise_instruction"], "25%로 다시")
        new = self.punches()
        self.assertEqual([(e["params"]["scale_pct"], e["patch"]) for e in new], [(25, "pt_02")])
        P.approve(JOB, index=self.index)
        self.assertEqual(self.tl()["revision"], 2)

    def test_revise_with_bad_ops_changes_nothing(self):
        self.propose()
        before = self.tl()
        with self.assertRaisesRegex(PatchError, "범위"):
            P.revise(JOB, "40%", [dict(PUNCH, params={"scale_pct": 40})], index=self.index)
        self.assertEqual(self.tl(), before)

    def test_invalid_patch_is_blocked(self):
        with self.assertRaisesRegex(PatchError, "범위 15~25"):
            self.propose([dict(PUNCH, params={"scale_pct": 40})])
        with self.assertRaisesRegex(PatchError, "모르는 params"):
            self.propose([dict(PUNCH, params={"zoom": 2})])
        with self.assertRaisesRegex(PatchError, "target"):
            self.propose([dict(PUNCH, target="sc_99")])
        with self.assertRaisesRegex(PatchError, "영상 길이"):
            self.propose([dict(PUNCH, start=99.0)])
        self.assertEqual(sorted(self.snap_bytes()), ["0.json"])
        self.assertEqual(self.tl()["patches"], [])

    def test_schema_violation_blocks_approval(self):
        self.propose()
        path = P.studio_timeline.timeline_dir(JOB, self.index) / "timeline.json"
        bad = json.loads(path.read_text(encoding="utf-8"))
        bad["edits"][0]["op"] = "not_an_op"
        path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(PatchError, "pt_01 승인 불가 — timeline 스키마 위반"):
            P.approve(JOB, index=self.index)
        self.assertEqual(self.tl()["patches"][0]["status"], "대기")

    def test_schema_rule_voice_switch_needs_dual(self):
        tl = copy.deepcopy(self.tl0)
        tl["voice"] = {"mode": "single", "voices": {"A": tl["voice"]["voices"]["A"]}}
        tl["lines"] = [dict(ln, voice="A") for ln in tl["lines"]]
        tl["edits"] = [e for e in tl["edits"] if e["op"] != "voice_switch"]
        with self.assertRaisesRegex(PatchError, "스키마 위반"):
            B.apply_ops(tl, [{"term": "보이스 변주", "start": 18.2, "end": 22.0, "target": "ln_03"}])

    def test_update_and_remove(self):
        self.propose([{"action": "update", "edit": "ed_02", "params": {"scale_pct": 25}},
                      {"action": "remove", "edit": "ed_05"}], "펀치인 25%로, 휴지 빼줘")
        tl = self.tl()
        self.assertNotIn("ops", tl["patches"][0])  # edit id만 준 update·remove
        eds = {e["id"]: e for e in tl["edits"]}
        self.assertEqual(eds["ed_02"]["params"], {"scale_pct": 25})
        self.assertNotIn("ed_05", eds)
        with self.assertRaisesRegex(PatchError, "바꿀 수 없음"):
            B.apply_ops(tl, [{"action": "update", "edit": "ed_02", "term": "줌아웃"}])
        P.reject(JOB, index=self.index)
        with self.assertRaisesRegex(PatchError, "바뀐 내용 없음"):
            P.propose(JOB, "같은 값", [{"action": "update", "edit": "ed_02", "params": {"scale_pct": 20}}],
                      index=self.index)

    def test_cli_flow(self):
        out = io.StringIO()
        idx = ["--index", str(self.index)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(P.main(["propose", JOB, "-i", "5초 펀치인", "--term", "펀치인", "--start", "5",
                                     "--target", "sc_02", "--param", "scale_pct=22"] + idx), 0)
            self.assertEqual(P.main(["approve", JOB] + idx), 0)
            self.assertEqual(P.main(["status", JOB] + idx), 0)
            self.assertEqual(P.main(["reject", JOB] + idx), 0)
            self.assertEqual(P.main(["approve", JOB] + idx), 1)  # 대기 패치 없음
            self.assertEqual(P.main(["propose", JOB, "-i", "x", "--ops", json.dumps([{"term": "B버전"}])] + idx), 1)
            self.assertEqual(P.main(["terms"]), 0)
        text = out.getvalue()
        self.assertIn("승인: pt_01", text)
        self.assertIn("Rollback: pt_01 판 1 → 0", text)
        self.assertIn("B버전 생성은 타임라인 패치가 아님", text)
        self.assertEqual(self.tl()["revision"], 0)


class TermsTest(unittest.TestCase):
    def test_every_schema_op_is_covered(self):
        import job_store  # studio/ (render.patch_backends가 경로를 넣는다)
        ops = job_store.validator("timeline").schema["$defs"]["op"]["oneOf"]
        self.assertEqual({o["const"] for o in ops}, set(OPS) | set(NOT_EDITS))
        for o in ops:  # 스키마 title(= docs/04 표준 용어)로 찾으면 같은 op
            if o["const"] in OPS:
                self.assertEqual(resolve_term(o["title"]), o["const"])
                self.assertEqual(resolve_term(o["const"]), o["const"])

    def test_aliases_and_rejections(self):
        self.assertEqual(resolve_term("줌 인"), "punch_in")
        self.assertEqual(resolve_term("ducking"), "ducking")
        with self.assertRaisesRegex(PatchError, "모르는 표준 용어"):
            resolve_term("크로마키")
        with self.assertRaisesRegex(PatchError, "approve\\|revise\\|reject"):
            resolve_term("승인 / 수정 / 거부")

    def test_param_defaults_filled(self):
        tl = initial_timeline()
        out = B.apply_ops(tl, [{"term": "사회적 증거 배지", "start": 20, "params": {"text": "리뷰 4.8"}}])
        e = out["edits"][-1]
        self.assertEqual((e["op"], e["end"], e["params"]),
                         ("social_proof_badge", 22, {"badge_type": "review_rating", "text": "리뷰 4.8",
                                                 "duration_sec": 2.0, "position": "top_right"}))
        self.assertEqual(tl["edits"], initial_timeline()["edits"])  # 원본은 그대로


class OpenChatCutTest(unittest.TestCase):
    def test_unavailable_gives_clear_error(self):
        be = B.get_backend("openchatcut")
        with mock.patch.object(B.urllib.request, "urlopen", side_effect=urllib.error.URLError("refused")):
            d = be.doctor()
            self.assertFalse(d["available"])
            self.assertIn("T-27", d["detail"])
            with self.assertRaisesRegex(PatchError, "설치되지 않음\\(T-27\\)"):
                be.apply(initial_timeline(), [PUNCH])

    def test_reachable_is_still_stub(self):
        be = B.OpenChatCutBackend(url="http://localhost:5199/api/external-mcp/mcp")
        err = urllib.error.HTTPError(be.url, 405, "Method Not Allowed", None, None)
        with mock.patch.object(B.urllib.request, "urlopen", side_effect=err):
            self.assertTrue(be.doctor()["available"])
            with self.assertRaisesRegex(PatchError, "스텁"):
                be.apply(initial_timeline(), [PUNCH])

    def test_default_backend_and_unknown(self):
        self.assertTrue(B.get_backend().doctor()["available"])
        with self.assertRaisesRegex(PatchError, "모르는 패치 백엔드"):
            B.get_backend("otio")


if __name__ == "__main__":
    unittest.main()
