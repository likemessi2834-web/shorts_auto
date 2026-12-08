"""config/routing.json 폴백 검사: python -m unittest scripts/test_llm_routing.py (API 호출 없음)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402


def _cfg(status: str) -> Path:
    cfg = json.loads(llm.ROUTING.read_text(encoding="utf-8"))
    cfg["antigravity"]["status"] = status
    f = Path(tempfile.mkdtemp()) / "routing.json"
    f.write_text(json.dumps(cfg), encoding="utf-8")
    return f


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.pop("LLM_MODEL", None)

    def tearDown(self):
        if self._env is not None:
            os.environ["LLM_MODEL"] = self._env

    def test_exhausted_uses_claude_fallback(self):
        f = _cfg("exhausted")
        for role in ("neon", "carbon", "hydrogen", "gemini"):
            self.assertEqual(llm.model_for(role, f), json.loads(f.read_text())["roles"][role]["fallback"])
            self.assertTrue(llm.model_for(role, f).startswith("claude-"))

    def test_available_uses_primary(self):
        f = _cfg("available")
        self.assertEqual(llm.model_for("neon", f), "claude-fable-5-2")
        self.assertEqual(llm.model_for("hydrogen", f), "claude-sonnet-5-5")

    def test_non_api_primary_falls_back(self):
        self.assertTrue(llm.model_for("gemini", _cfg("available")).startswith("claude-"))

    def test_env_override(self):
        os.environ["LLM_MODEL"] = "claude-test"
        try:
            self.assertEqual(llm.model_for("neon"), "claude-test")
        finally:
            del os.environ["LLM_MODEL"]

    def test_repo_config_loads(self):
        for role in ("neon", "carbon", "hydrogen", "gemini"):
            self.assertTrue(llm.model_for(role).startswith("claude-"))


class ImageContentTest(unittest.TestCase):
    def test_text_only_and_images(self):
        self.assertEqual(llm.user_content("hi"), "hi")
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / "cap.PNG"
            img.write_bytes(b"\x89PNG")
            blocks = llm.user_content("읽어", [img])
        self.assertEqual(blocks[0]["source"]["media_type"], "image/png")
        self.assertEqual(blocks[-1], {"type": "text", "text": "읽어"})

    def test_unsupported_type(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.bmp"
            f.write_bytes(b"x")
            with self.assertRaises(llm.LLMError):
                llm.user_content("x", [f])


if __name__ == "__main__":
    unittest.main()
