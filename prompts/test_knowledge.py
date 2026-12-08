"""prompts/knowledge/ 지식 DB 검증. 실행: python -m unittest prompts/test_knowledge.py"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KNOWLEDGE = ROOT / "knowledge"
BRIEF = ROOT / "briefs" / "video-analysis.md"
META_KEYS = {"id", "version", "updated", "owner", "source", "note"}
ITEM_KEYS = ("id", "name", "description", "source", "status")
FILES = [
    "narrative_structures", "hook_triggers", "sensory_sfx", "vocabulary_pool",
    "material_psychology_matrix", "reference_cases", "avoid_sources",
    "cultural_norms_pool", "target_reward_rituals", "bgm_mood_taxonomy",
    "reaction_memes", "style_preferences",
]
ELEMENTS = ["subtitle_style", "subtitle_effect", "sfx", "bgm", "background_style", "screen_effect"]


def load(name):
    with open(KNOWLEDGE / f"{name}.json", encoding="utf-8") as f:
        return json.load(f)


class KnowledgeTest(unittest.TestCase):
    def test_all_files_present_no_extra(self):
        found = sorted(p.stem for p in KNOWLEDGE.glob("*.json"))
        self.assertEqual(found, sorted(FILES))

    def test_structure(self):
        for name in FILES:
            with self.subTest(file=name):
                data = load(name)
                meta = data["_meta"]
                self.assertTrue(META_KEYS <= set(meta), meta.keys())
                self.assertEqual(meta["id"], name)
                self.assertIsInstance(data["items"], list)
                self.assertTrue(data["items"])
                ids = []
                for item in data["items"]:
                    for k in ITEM_KEYS:
                        self.assertTrue(item.get(k), f"{name}: {k} missing in {item}")
                    ids.append(item["id"])
                self.assertEqual(len(ids), len(set(ids)), f"duplicate ids in {name}")

    def test_avoid_sources_allows_watermark_and_credit(self):
        allowed = {i["id"] for i in load("avoid_sources")["items"] if i.get("allowed") is True}
        self.assertIn("allow_source_watermark", allowed)
        self.assertIn("allow_bottom_source_credit", allowed)

    def test_style_preferences_elements(self):
        data = load("style_preferences")
        for el in ELEMENTS:
            with self.subTest(element=el):
                e = next(i for i in data["items"] if i["id"] == el)
                option_ids = [o["id"] for o in e["options"]]
                self.assertTrue(option_ids)
                self.assertIn(e["first_choice"], option_ids)
                self.assertIsInstance(e["history"], list)
        self.assertNotIn("elements", data)  # 정본은 items 하나
        self.assertNotIn("channels", data)  # 채널 정본은 config/channels.json

    def test_brief_length_and_header(self):
        text = BRIEF.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 60)
        self.assertRegex(text, r"\A---\nid: video-analysis\nversion: \d+\nupdated: \d{4}-\d{2}-\d{2}\nowner: prompts\n---")
        # 스키마 필드명 그대로 (예시 JSON의 스키마 검증은 analyze/test_pipeline.py)
        for field in ("subject_area_ratio", "sfx_timeline", "bgm_mood", "caption_style_hierarchy", "variations"):
            self.assertIn(field, text)


if __name__ == "__main__":
    unittest.main()
