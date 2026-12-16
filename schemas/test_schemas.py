"""schemas/ 계약 검증 (T-03, #24).

실행: 저장소 루트에서 `python -m unittest schemas/test_schemas.py`
"""

import copy
import json
import re
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA_DIR = Path(__file__).resolve().parent
ROOT = SCHEMA_DIR.parent
NAMES = ["analysis", "timeline", "job", "ab_test"]


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


SCHEMAS = {n: load(SCHEMA_DIR / f"{n}.schema.json") for n in NAMES}
SAMPLES = {n: load(SCHEMA_DIR / "samples" / f"{n}.sample.json") for n in NAMES}


def validator(name):
    return Draft202012Validator(SCHEMAS[name], format_checker=FormatChecker())


def errors(name, instance):
    return list(validator(name).iter_errors(instance))


def sample(name):
    return copy.deepcopy(SAMPLES[name])


class SchemaBase(unittest.TestCase):
    name = None

    def assertValid(self, instance):
        errs = errors(self.name, instance)
        self.assertEqual(errs, [], [e.message for e in errs])

    def assertInvalid(self, instance):
        self.assertNotEqual(errors(self.name, instance), [])


class TestAllSchemas(unittest.TestCase):
    def test_schemas_are_valid_draft_2020_12(self):
        for name, schema in SCHEMAS.items():
            with self.subTest(schema=name):
                self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
                Draft202012Validator.check_schema(schema)

    def test_samples_validate(self):
        for name in NAMES:
            with self.subTest(sample=name):
                errs = errors(name, SAMPLES[name])
                self.assertEqual(errs, [], [e.message for e in errs])


class TestJob(SchemaBase):
    name = "job"
    JOB = "ch-life-psych-2026-12-08"

    def element(self, doc, key="훅"):
        return doc[self.JOB]["elements"][key]

    def test_production_md_example_validates(self):
        text = (ROOT / "docs" / "production.md").read_text(encoding="utf-8")
        block = re.search(r"```json\n(.*?)```", text, re.S).group(1)
        self.assertValid(json.loads(block))

    def test_core_direction_elements_are_documented(self):
        core = SCHEMAS["job"]["$defs"]["core_direction_elements"]["enum"]
        props = SCHEMAS["job"]["$defs"]["job"]["properties"]["elements"]["properties"]
        self.assertEqual(len(core), 6)
        for key in core:
            self.assertIn(key, props)

    def test_new_direction_element_is_accepted(self):
        doc = sample("job")
        doc[self.JOB]["elements"]["컬러 그레이딩"] = {
            "state": "후보 준비", "round": 0, "rejections": [],
            "preselection": {"agent_pick": {"id": "c1", "label": "웜톤 필터"}},
        }
        self.assertValid(doc)

    def test_bad_job_ids(self):
        for bad in ["Ch-Life-2026-12-08", "ch_life-2026-12-08", "ch-life-2026-13-01",
                    "ch-life-20261208", "-ch-2026-12-08", "ch-life-2026-12-08-b"]:
            with self.subTest(job_id=bad):
                doc = sample("job")
                doc[bad] = doc.pop(self.JOB)
                self.assertInvalid(doc)

    def test_bad_channel_name(self):
        doc = sample("job")
        doc[self.JOB]["channel"] = "Ch Life"
        self.assertInvalid(doc)

    def test_round_out_of_range(self):
        for r in [3, -1]:
            doc = sample("job")
            self.element(doc)["round"] = r
            self.assertInvalid(doc)

    def test_unknown_element_state(self):
        doc = sample("job")
        self.element(doc)["state"] = "neon 재검토"
        self.assertInvalid(doc)

    def test_unknown_job_status(self):
        doc = sample("job")
        doc[self.JOB]["status"] = "보류"
        self.assertInvalid(doc)

    def test_rejections_required(self):
        doc = sample("job")
        del self.element(doc)["rejections"]
        self.assertInvalid(doc)

    def test_style_change_requires_round_2(self):
        doc = sample("job")
        self.element(doc).update(state="스타일 바꾸기", round=1)
        self.assertInvalid(doc)
        self.element(doc)["round"] = 2
        self.assertValid(doc)

    def test_replace_requires_chosen(self):
        doc = sample("job")
        event = self.element(doc, "BGM")["preselection"]["history"][-1]
        del event["chosen"]
        self.assertInvalid(doc)
        event["action"] = "보류"
        self.assertInvalid(doc)

    def test_reject_event_has_no_chosen(self):
        doc = sample("job")
        event = self.element(doc, "BGM")["preselection"]["history"][0]
        self.assertEqual(event["action"], "반려")
        event["chosen"] = {"id": "c2", "label": "x"}
        self.assertInvalid(doc)

    def test_sample_history_follows_state_machine(self):
        """수락·교체는 선택 완료로 끝나므로 마지막에만, 그 앞은 반려(라운드 +1)만 올 수 있다."""
        for job in SAMPLES["job"].values():
            for name, el in job["elements"].items():
                hist = el.get("preselection", {}).get("history", [])
                with self.subTest(element=name):
                    for k, ev in enumerate(hist):
                        if k < len(hist) - 1:
                            self.assertEqual(ev["action"], "반려")
                            self.assertEqual(hist[k + 1]["round"], ev["round"] + 1)
                    if hist and hist[-1]["action"] != "반려":
                        self.assertEqual(el["state"], "선택 완료")
                        self.assertEqual(el["round"], hist[-1]["round"])


class TestTimeline(SchemaBase):
    name = "timeline"

    def test_ops_match_glossary_one_to_one(self):
        text = (ROOT / "docs" / "04_non_expert_editing_glossary_and_manual.md").read_text(encoding="utf-8")
        section = text.split("## 1.", 1)[1].split("## 2.", 1)[0]
        terms = re.findall(r"^\| \*\*(.+?)\*\* \|", section, re.M)
        ops = SCHEMAS["timeline"]["$defs"]["op"]["oneOf"]
        ids = [o["const"] for o in ops]
        titles = [o["title"] for o in ops]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(sorted(titles), sorted(terms))
        for op_id in ids:
            self.assertRegex(op_id, r"^[a-z][a-z0-9_]*$")

    def test_unknown_op(self):
        doc = sample("timeline")
        doc["edits"][0]["op"] = "zoom_in_fast"
        self.assertInvalid(doc)

    def test_single_voice_rejects_voice_b_lines(self):
        doc = sample("timeline")
        doc["voice"] = {"mode": "single", "voices": {"A": doc["voice"]["voices"]["A"]}}
        doc["edits"] = [e for e in doc["edits"] if e["op"] != "voice_switch"]
        self.assertInvalid(doc)  # ln_03 still tagged B
        for line in doc["lines"]:
            line["voice"] = "A"
        self.assertValid(doc)

    def test_voice_switch_requires_dual(self):
        doc = sample("timeline")
        doc["voice"] = {"mode": "single", "voices": {"A": doc["voice"]["voices"]["A"]}}
        for line in doc["lines"]:
            line["voice"] = "A"
        self.assertInvalid(doc)

    def test_dual_requires_voice_b_and_roles(self):
        doc = sample("timeline")
        del doc["voice"]["voices"]["B"]
        self.assertInvalid(doc)
        doc = sample("timeline")
        doc["voice"]["voices"]["B"]["role"] = "main"
        self.assertInvalid(doc)

    def test_patch_status_flow(self):
        doc = sample("timeline")
        doc["patches"][2]["status"] = "보류"
        self.assertInvalid(doc)
        doc = sample("timeline")
        doc["patches"][2]["status"] = "수정"
        self.assertInvalid(doc)  # revise_instruction missing
        doc["patches"][2]["revise_instruction"] = "0.3초로 줄여줘"
        self.assertValid(doc)

    def test_final_approval_fields(self):  # #55
        doc = sample("timeline")
        doc.update(approved_revision=doc["revision"], approved_at="2026-12-16T03:00:00+00:00")
        self.assertValid(doc)
        for drop in ("approved_revision", "approved_at"):
            bad = copy.deepcopy(doc)
            del bad[drop]
            self.assertInvalid(bad)  # 둘은 함께 있어야 함
        bad = copy.deepcopy(doc)
        bad["approved_revision"] = -1
        self.assertInvalid(bad)
        doc = sample("timeline")
        doc["patches"][1]["rollback_to_revision"] = 0
        self.assertInvalid(doc)  # rollback only on 거부
        doc["patches"][1]["status"] = "거부"
        self.assertValid(doc)

    def test_sample_revisions_replay(self):
        """패치 이력을 차례로 재생하면 base_revision·result_revision·revision이 맞아야 한다."""
        doc = SAMPLES["timeline"]
        rev, top = 0, 0
        for p in doc["patches"]:
            with self.subTest(patch=p["id"]):
                self.assertEqual(p["base_revision"], rev)
                self.assertEqual(p["result_revision"], top + 1)  # 번호는 다시 쓰지 않는다
                top = p["result_revision"]
                rev = top if p["status"] in ("승인", "대기") else p.get("rollback_to_revision", p["base_revision"])
        self.assertEqual(doc["revision"], rev)

    def test_rollbacks_log(self):
        doc = sample("timeline")
        doc["rollbacks"] = [{"from_revision": 3, "to_revision": 0, "at": "2026-12-08T10:10:00+09:00"}]
        self.assertValid(doc)
        del doc["rollbacks"][0]["at"]
        self.assertInvalid(doc)
        doc["rollbacks"] = [{"from_revision": 3, "to_revision": -1, "at": "2026-12-08T10:10:00+09:00"}]
        self.assertInvalid(doc)

    def test_aspect_ratio_fixed(self):
        doc = sample("timeline")
        doc["aspect_ratio"] = "16:9"
        self.assertInvalid(doc)


class TestAnalysis(SchemaBase):
    name = "analysis"
    MANDATORY = ["subject_area_ratio", "sfx_timeline", "bgm_mood", "caption_style_hierarchy", "variations"]

    def test_five_mandatory_fields(self):
        for field in self.MANDATORY:
            with self.subTest(field=field):
                doc = sample("analysis")
                del doc[field]
                self.assertInvalid(doc)

    def test_ratio_bounds(self):
        doc = sample("analysis")
        doc["subject_area_ratio"]["overall"] = 78
        self.assertInvalid(doc)

    def test_local_route_requires_tool_outputs(self):
        doc = sample("analysis")
        del doc["transcript"]
        self.assertInvalid(doc)
        doc["route"] = "gemini_web"
        self.assertValid(doc)

    def test_visual_notes_optional_on_local(self):
        doc = sample("analysis")
        del doc["visual_notes"]
        self.assertValid(doc)  # Qwen3-VL 없이 돌린 로컬 실행
        del doc["scenes"]
        self.assertInvalid(doc)

    def test_subject_area_ratio_null_requires_pending(self):
        doc = sample("analysis")
        doc["subject_area_ratio"] = None
        self.assertInvalid(doc)  # pending 없음
        doc["pending"] = ["caption_style_hierarchy"]
        self.assertInvalid(doc)  # pending에 이름 없음
        doc["pending"].append("subject_area_ratio")
        self.assertValid(doc)
        del doc["subject_area_ratio"]
        self.assertInvalid(doc)  # 키는 늘 있어야 한다

    def test_pending_names_five_fields_only(self):
        for bad in [["transcript"], ["variations", "variations"], "variations"]:
            with self.subTest(pending=bad):
                doc = sample("analysis")
                doc["pending"] = bad
                self.assertInvalid(doc)
        doc = sample("analysis")
        doc.update(sfx_timeline=[], pending=["sfx_timeline", "bgm_mood"])
        self.assertValid(doc)

    def test_unknown_sfx_kind(self):
        doc = sample("analysis")
        doc["sfx_timeline"][0]["kind"] = "explosion"
        self.assertInvalid(doc)

    def test_co_analysis_is_optional_and_ordered(self):
        doc = sample("analysis")
        del doc["co_analysis"]
        self.assertValid(doc)
        doc = sample("analysis")
        del doc["co_analysis"]["agent_review"]
        self.assertInvalid(doc)  # 최종 결정은 검토/반박 뒤에만


class TestAbTest(SchemaBase):
    name = "ab_test"

    def test_done_requires_both_results(self):
        doc = sample("ab_test")
        del doc["results"]["b"]
        self.assertInvalid(doc)
        doc["status"] = "진행"
        self.assertValid(doc)

    def test_pending_metrics_may_be_null(self):
        doc = sample("ab_test")
        doc["status"] = "진행"
        doc["results"] = {"a": {"retention_pct": None, "views": None, "swiped_away_pct": None}}
        self.assertValid(doc)

    def test_loop_retention_over_100_allowed(self):
        doc = sample("ab_test")
        doc["results"]["b"]["retention_pct"] = 152.0
        self.assertValid(doc)

    def test_metric_bounds(self):
        for field, value in [("swiped_away_pct", 120), ("views", -5), ("views", 1.5), ("retention_pct", -1)]:
            with self.subTest(field=field, value=value):
                doc = sample("ab_test")
                doc["results"]["a"][field] = value
                self.assertInvalid(doc)

    def test_variation_type_extensible_but_snake_case(self):
        doc = sample("ab_test")
        doc["variation"]["type"] = "bgm_swap"
        self.assertValid(doc)
        doc["variation"]["type"] = "랭킹 순서"
        self.assertInvalid(doc)

    def test_bad_source_job_and_variant(self):
        doc = sample("ab_test")
        doc["source_job"] = "ch-issue-myth"
        self.assertInvalid(doc)
        doc = sample("ab_test")
        doc["variant"] = "A"
        self.assertInvalid(doc)


if __name__ == "__main__":
    unittest.main()
