"""공동 분석 CLI 테스트 (T-08, #35). 네트워크 없음: 가짜 Claude 호출, 임시 media 폴더, 임시 SQLite.

실행: 저장소 루트에서 `python -m unittest analyze/test_co_analysis.py`
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from analyze import co_analysis, co_context, co_patch
from analyze.common import ROOT
from analyze.pipeline import validate

SAMPLE = json.loads((ROOT / "schemas" / "samples" / "analysis.sample.json").read_text(encoding="utf-8"))
REF = "AbC_123-xyz"

ANALYZE_OUT = {
    "findings": [{"point": "언베일링 의례가 0초 훅", "evidence": ["visual_notes[0] 0~3.2초"],
                  "theory": "타겟 로망 의례 보상", "confidence": "high"}],
    "summary": {"archetype": "초단기 언베일링 가젯형", "audio_tts_strategy": "TTS + ASMR",
                "retention_devices": ["언베일링"], "shopping_strategy": "무대사 쇼핑 스티커"},
    "questions_for_user": ["와이프 몰래 밈의 기여도는?"],
}
REVIEW_OUT = {"points": [{"user_point": "밈이 더 크다", "stance": "rebut", "basis": "performance",
                          "reason": "views_vs_channel_avg 근거", "proposed_rule": None}],
              "overall": "부분적으로 반박"}
PATCH_OUT = {"entries": [
    {"file": "target_reward_rituals.json", "op": "add", "reason": "결정 반영",
     "item_json": json.dumps({"id": "humidifier_fuel", "name": "가습기 주유", "description": "물 붓기=주유",
                              "status": "seed", "source": "x", "rituals": ["주유구"]}, ensure_ascii=False)},
    {"file": "hook_triggers", "op": "update", "reason": "설명 보강",
     "item_json": json.dumps({"id": "mirror_neuron", "name": "거울 뉴런", "description": "보강된 설명"},
                             ensure_ascii=False)},
    {"file": "nope.json", "op": "add", "reason": "", "item_json": '{"id": "a", "name": "a", "description": "a"}'},
    {"file": "hook_triggers.json", "op": "add", "reason": "",
     "item_json": '{"id": "mirror_neuron", "name": "dup", "description": "dup"}'},
    {"file": "target_reward_rituals.json", "op": "add", "reason": "",
     "item_json": '{"id": "humidifier_fuel", "name": "dup2", "description": "dup2"}'},
    {"file": "vocabulary_pool.json", "op": "update", "reason": "",
     "item_json": '{"id": "no_such_id", "name": "x", "description": "x"}'},
    {"file": "vocabulary_pool.json", "op": "add", "reason": "", "item_json": '{"id": "v_new", "name": "x"}'},
    {"file": "vocabulary_pool.json", "op": "add", "reason": "", "item_json": "not json"},
]}


class FakeClaude:
    def __init__(self):
        self.calls = []

    def __call__(self, system, user, schema, role):
        self.calls.append({"system": system, "user": user, "schema": schema, "role": role})
        if schema is co_context.ANALYZE_SCHEMA:
            return json.loads(json.dumps(ANALYZE_OUT))
        if schema is co_context.REVIEW_SCHEMA:
            return json.loads(json.dumps(REVIEW_OUT))
        return json.loads(json.dumps(PATCH_OUT))


def tree_hash(base):
    h = hashlib.sha256()
    for p in sorted(Path(base).rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(p.relative_to(base).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


class CoAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="co_analysis_test_"))
        self.media = self.tmp / "media"
        doc = json.loads(json.dumps(SAMPLE))
        del doc["co_analysis"]
        del doc["source"]["job_id"]
        self.apath = self.media / REF / "analysis" / "analysis.json"
        self.apath.parent.mkdir(parents=True)
        self.apath.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        self.db = self.tmp / "db.sqlite"
        conn = sqlite3.connect(self.db)
        conn.executescript(
            "CREATE TABLE channels (channel_id TEXT PRIMARY KEY, title TEXT, subscriber_count INTEGER, avg_views INTEGER);"
            "CREATE TABLE reference_shorts (video_id TEXT PRIMARY KEY, channel_id TEXT, title TEXT, view_count INTEGER,"
            " like_count INTEGER, comment_count INTEGER, duration_sec REAL, published_at TEXT, category_type TEXT,"
            " outlier_ratio REAL);"
            "CREATE TABLE daily_stats (video_id TEXT, date_kst TEXT, views INTEGER, likes INTEGER, comments INTEGER,"
            " PRIMARY KEY (video_id, date_kst));")
        conn.execute("INSERT INTO channels VALUES ('UC1', '테스트채널', 19300, 500000)")
        conn.execute(f"INSERT INTO reference_shorts VALUES ('{REF}', 'UC1', 'BMW 가습기', 1500000, 30000, 1200,"
                     " 14.5, '2026-11-01', 'SHOP', 3.0)")
        conn.execute(f"INSERT INTO daily_stats VALUES ('{REF}', '2026-12-07', 1400000, 29000, 1100)")
        conn.commit()
        conn.close()
        self.fake = FakeClaude()
        env = mock.patch.dict(os.environ, {"SHORTS_DEV_MODE": "1"})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv, ref=REF):
        out, err = io.StringIO(), io.StringIO()
        args = [argv[0], ref, *argv[1:]]
        code = co_analysis.main(args, media_root=self.media, db_path=self.db, call=self.fake, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def analysis(self):
        return json.loads(self.apath.read_text(encoding="utf-8"))

    def co_file(self, name):
        return json.loads((self.media / REF / "co_analysis" / name).read_text(encoding="utf-8"))

    def full_run(self):
        self.assertEqual(self.run_cli("analyze")[0], 0)
        self.assertEqual(self.run_cli("opinion", "와이프 몰래 밈이 더 크다")[0], 0)
        self.assertEqual(self.run_cli("review")[0], 0)
        self.assertEqual(self.run_cli("decide", "target_reward_rituals에 적립")[0], 0)

    # --- 개발 모드 게이트 ---
    def test_dev_gate(self):
        for value in (None, "0", "true"):
            env = {k: v for k, v in os.environ.items() if k != "SHORTS_DEV_MODE"}
            if value is not None:
                env["SHORTS_DEV_MODE"] = value
            with mock.patch.dict(os.environ, env, clear=True):
                for cmd in ("analyze", "status", "patch"):
                    code, out, err = self.run_cli(cmd)
                    self.assertEqual(code, 3)
                    self.assertIn("개발 단계 전용", err)
        self.assertEqual(self.fake.calls, [])
        self.assertNotIn("co_analysis", self.analysis())

    def test_help_exits_zero(self):
        for argv in (["--help"], ["decide", "--help"]):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                co_analysis.main(argv)
            self.assertEqual(cm.exception.code, 0)

    # --- 4단계 정상 흐름 ---
    def test_full_happy_path(self):
        prompts_before = tree_hash(ROOT / "prompts")
        self.full_run()
        doc = self.analysis()
        self.assertEqual(validate(doc), [])
        co = doc["co_analysis"]
        self.assertEqual(list(co), ["agent_analysis", "user_opinion", "agent_review", "user_decision"])
        for step in co.values():
            self.assertRegex(step["at"], r"\+09:00$")
        self.assertEqual(co["user_opinion"]["text"], "와이프 몰래 밈이 더 크다")
        self.assertEqual(co["user_decision"]["text"], "target_reward_rituals에 적립")
        self.assertIn("언베일링 의례가 0초 훅", co["agent_analysis"]["text"])
        self.assertIn("[반박] 밈이 더 크다", co["agent_review"]["text"])
        self.assertEqual(doc["summary"], ANALYZE_OUT["summary"])  # 없었으므로 채움
        self.assertEqual([c["role"] for c in self.fake.calls], ["neon", "neon", "carbon"])
        self.assertIn("와이프 몰래 밈이 더 크다", self.fake.calls[1]["user"])
        self.assertIn("target_reward_rituals에 적립", self.fake.calls[2]["user"])
        for c in self.fake.calls:
            self.assertIn("지어내지 않는다", c["system"])
            self.assertIn("아키타입 매트릭스", c["user"])
        self.assertIn("반박", self.fake.calls[1]["system"])
        self.assertEqual(self.co_file("analyze.json")["output"], ANALYZE_OUT)
        self.assertEqual(self.co_file("review.json")["output"], REVIEW_OUT)
        code, out, _ = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("4단계 완료", out)
        self.assertIn("knowledge_patch.json", out)
        self.assertEqual(tree_hash(ROOT / "prompts"), prompts_before)
        self.assertEqual(sorted(p.name for p in (self.media / REF / "co_analysis").iterdir()),
                         ["analyze.json", "knowledge_patch.json", "review.json"])

    def test_existing_summary_kept(self):
        doc = self.analysis()
        doc["summary"] = {"archetype": "사람이 쓴 요약"}
        self.apath.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.run_cli("analyze")[0], 0)
        self.assertEqual(self.analysis()["summary"], {"archetype": "사람이 쓴 요약"})

    def test_opinion_from_file(self):
        self.run_cli("analyze")
        f = self.tmp / "op.txt"
        f.write_text("파일 의견\n둘째 줄", encoding="utf-8")
        self.assertEqual(self.run_cli("opinion", "--file", str(f))[0], 0)
        self.assertEqual(self.analysis()["co_analysis"]["user_opinion"]["text"], "파일 의견\n둘째 줄")
        self.assertEqual(self.run_cli("opinion", "   ", "--redo")[0], 1)

    # --- 순서·재실행·--redo ---
    def test_order_enforced(self):
        for cmd, extra in (("opinion", ["의견"]), ("review", []), ("decide", ["결정"])):
            code, _, err = self.run_cli(cmd, *extra)
            self.assertEqual(code, 1, cmd)
            self.assertIn("순서 오류", err)
        self.run_cli("analyze")
        code, _, err = self.run_cli("review")
        self.assertEqual(code, 1)
        self.assertIn("'opinion'", err)
        self.assertEqual(len(self.fake.calls), 1)

    def test_missing_analysis_json(self):
        code, _, err = self.run_cli("analyze", ref="other_ref")
        self.assertEqual(code, 1)
        self.assertIn("analysis.json 없음", err)
        self.assertEqual(self.run_cli("status", ref="../evil")[0], 1)

    def test_rerun_blocked(self):
        self.run_cli("analyze")
        self.run_cli("opinion", "첫 의견")
        code, _, err = self.run_cli("opinion", "둘째 의견")
        self.assertEqual(code, 1)
        self.assertIn("--redo", err)
        self.assertEqual(self.analysis()["co_analysis"]["user_opinion"]["text"], "첫 의견")
        self.assertEqual(self.run_cli("analyze")[0], 1)
        self.assertEqual(len(self.fake.calls), 1)

    def test_redo_clears_later_steps(self):
        self.full_run()
        code, out, _ = self.run_cli("opinion", "새 의견", "--redo")
        self.assertEqual(code, 0)
        self.assertIn("co_analysis.agent_review", out)
        self.assertIn("knowledge_patch.json", out)
        doc = self.analysis()
        self.assertEqual(list(doc["co_analysis"]), ["agent_analysis", "user_opinion"])
        self.assertEqual(doc["co_analysis"]["user_opinion"]["text"], "새 의견")
        self.assertEqual(validate(doc), [])
        co_dir = self.media / REF / "co_analysis"
        self.assertEqual(sorted(p.name for p in co_dir.iterdir()), ["analyze.json"])
        self.assertEqual(self.run_cli("patch")[0], 1)
        # 1차 분석부터 다시: co_analysis 전체가 새로 시작하고 지난번이 채운 summary도 다시 채운다
        code, out, _ = self.run_cli("analyze", "--redo")
        self.assertEqual(code, 0)
        doc = self.analysis()
        self.assertEqual(list(doc["co_analysis"]), ["agent_analysis"])
        self.assertEqual(doc["summary"], ANALYZE_OUT["summary"])

    def test_claude_failure_writes_nothing(self):
        before = self.apath.read_bytes()

        def boom(**kw):
            raise RuntimeError("no key")
        out, err = io.StringIO(), io.StringIO()
        code = co_analysis.main(["analyze", REF], media_root=self.media, db_path=self.db, call=boom, out=out, err=err)
        self.assertEqual(code, 1)
        self.assertIn("Claude 호출 실패", err.getvalue())
        self.assertEqual(self.apath.read_bytes(), before)
        self.assertFalse((self.media / REF / "co_analysis").exists())

    # --- 성과 맥락 (DB) ---
    def test_performance_context_included(self):
        self.run_cli("analyze")
        user = self.fake.calls[0]["user"]
        self.assertIn('"views_vs_channel_avg": 3.0', user)
        self.assertIn('"subscriber_count": 19300', user)
        self.assertIn('"outlier_ratio": 3.0', user)
        self.assertIn("2026-12-07", user)
        self.assertEqual(self.co_file("analyze.json")["performance"]["view_count"], 1500000)

    def test_performance_context_omitted(self):
        other = self.media / "not_in_db" / "analysis"
        other.mkdir(parents=True)
        shutil.copy(self.apath, other / "analysis.json")
        self.assertEqual(self.run_cli("analyze", ref="not_in_db")[0], 0)
        user = self.fake.calls[0]["user"]
        self.assertIn("성과를 추측하지 말 것", user)
        self.assertNotIn("views_vs_channel_avg", user)
        self.assertIsNone(co_context.performance(REF, self.tmp / "missing.sqlite"))

    def test_real_db_read_only(self):
        db = ROOT / "download" / "data" / "shorts_db.sqlite"
        if not db.is_file():
            self.skipTest("레퍼런스 DB 없음")
        before = db.stat().st_mtime_ns
        self.assertIsNone(co_context.performance("definitely-not-a-video", db))
        self.assertEqual(db.stat().st_mtime_ns, before)

    # --- 지식 패치 검증·diff ---
    def test_knowledge_patch_validation(self):
        self.full_run()
        patch = self.co_file("knowledge_patch.json")
        self.assertFalse(patch["applied"])
        got = [(e["file"], e["op"], e["item"]["id"]) for e in patch["entries"]]
        self.assertEqual(got, [("target_reward_rituals.json", "add", "humidifier_fuel"),
                               ("hook_triggers.json", "update", "mirror_neuron")])
        for e in patch["entries"]:
            self.assertEqual(e["item"]["status"], "co_analysis")
            self.assertEqual(e["item"]["source"], f"co-analysis {REF}")
        reasons = "\n".join(d["reason"] for d in patch["dropped"])
        self.assertEqual(len(patch["dropped"]), 6)
        for frag in ("없는 지식 파일", "add인데 이미 있는 id: hook_triggers.json mirror_neuron",
                     "add인데 이미 있는 id: target_reward_rituals.json humidifier_fuel",
                     "update인데 없는 id", "필수 키 누락", "JSON이 아님"):
            self.assertIn(frag, reasons)

    def test_validate_entries_rejects_path_names(self):
        files = co_context.knowledge_files()
        valid, dropped = co_patch.validate_entries(
            [{"file": "../knowledge/hook_triggers.json", "op": "add", "item_json": "{}"},
             {"file": "hook_triggers.json", "op": "delete", "item_json": "{}"},
             {"file": "hook_triggers.json", "op": "add", "item_json": '{"id": "Bad Id", "name": "n", "description": "d"}'}],
            files, REF)
        self.assertEqual(valid, [])
        self.assertEqual(len(dropped), 3)

    def test_patch_diff_output(self):
        prompts_before = tree_hash(ROOT / "prompts")
        self.full_run()
        code, out, _ = self.run_cli("patch")
        self.assertEqual(code, 0)
        self.assertIn("적용 안 됨", out)
        self.assertIn("[1] add target_reward_rituals.json :: humidifier_fuel", out)
        self.assertIn("--- before/(없음)", out)
        self.assertIn('+  "name": "가습기 주유",', out)
        self.assertIn("[2] update hook_triggers.json :: mirror_neuron", out)
        self.assertIn('-  "status": "seed"', out)
        self.assertIn('+  "description": "보강된 설명",', out)
        self.assertIn("(버림) 없는 지식 파일", out)
        self.assertEqual(tree_hash(ROOT / "prompts"), prompts_before)


if __name__ == "__main__":
    unittest.main()
