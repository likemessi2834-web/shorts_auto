"""Claude API → Claude Code 전환 검사(#42): python -m unittest scripts/test_llm_fallback.py
가짜 anthropic 모듈·가짜 클라이언트·가짜 subprocess만 쓴다(실제 API·claude 실행 없음)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ask  # noqa: E402
import llm  # noqa: E402
import llm_fallback as fb  # noqa: E402


# ---------- 가짜 anthropic SDK ----------
class APIStatusError(Exception):
    def __init__(self, message, status_code, body=None):
        super().__init__(message)
        self.message, self.status_code, self.body = message, status_code, body


class BadRequestError(APIStatusError): pass  # noqa: E701
class AuthenticationError(APIStatusError): pass  # noqa: E701
class PermissionDeniedError(APIStatusError): pass  # noqa: E701
class RateLimitError(APIStatusError): pass  # noqa: E701


FAKE_SDK = types.SimpleNamespace(APIStatusError=APIStatusError, BadRequestError=BadRequestError,
                                 AuthenticationError=AuthenticationError,
                                 PermissionDeniedError=PermissionDeniedError, RateLimitError=RateLimitError,
                                 Anthropic=lambda: "real-client")
CREDIT = "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing."


class FakeClient:
    """beta.messages.stream/create가 error를 던지거나 resp를 돌려준다."""

    def __init__(self, error=None, resp=None):
        self.calls, self.error, self.resp = 0, error, resp
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=self._stream, create=self._create))

    def _create(self, **kw):
        self.calls += 1
        if self.error:
            raise self.error
        return self.resp

    @contextlib.contextmanager
    def _stream(self, **kw):
        resp = self._create(**kw)
        yield types.SimpleNamespace(get_final_message=lambda: resp)


def text_resp(text, stop="end_turn"):
    return types.SimpleNamespace(stop_reason=stop, content=[types.SimpleNamespace(type="text", text=text)])


class FakeRunner:
    """subprocess.run 대역. 호출 시점의 시스템 프롬프트 파일·cwd 상태를 기록한다."""

    def __init__(self, out=None, rc=0, stderr=b"", raise_exc=None):
        self.out, self.rc, self.stderr, self.raise_exc, self.seen = out, rc, stderr, raise_exc, None

    def __call__(self, cmd, **kw):
        sf = cmd[cmd.index("--system-prompt-file") + 1]
        self.seen = {"cmd": cmd, "kw": kw, "sys_file": sf, "sys_exists": Path(sf).is_file(),
                     "sys_text": Path(sf).read_text(encoding="utf-8") if Path(sf).is_file() else None,
                     "cwd_files": os.listdir(kw["cwd"])}
        if self.raise_exc:
            raise self.raise_exc
        out = self.out if isinstance(self.out, (bytes, str)) else json.dumps(self.out)
        return subprocess.CompletedProcess(cmd, self.rc, out.encode("utf-8") if isinstance(out, str) else out,
                                           self.stderr)


def ok(structured=None, result="답"):
    d = {"type": "result", "subtype": "success", "is_error": False, "result": result, "session_id": "s"}
    if structured is not None:
        d["structured_output"] = structured
    return d


def fail(result, subtype="success"):
    return {"type": "result", "subtype": subtype, "is_error": True, "result": result}


SCHEMA = {"type": "object", "properties": {"k": {"type": "string", "description": "증감률(%) & <순위>"}}}


class Base(unittest.TestCase):
    def setUp(self):
        fb.reset()
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.dict(sys.modules, {"anthropic": FAKE_SDK}))
        self.stack.enter_context(mock.patch.object(fb.shutil, "which", lambda b: "/opt/bin/claude"))
        self.stack.enter_context(mock.patch.dict(os.environ, {}, clear=False))
        os.environ.pop("LLM_MODEL", None)
        self.err = self.stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.runner = FakeRunner(ok({"k": "v"}))
        orig = fb.run
        self.stack.enter_context(mock.patch.object(fb, "run", lambda *a, **k: orig(*a, runner=self.runner, **k)))
        self.addCleanup(self.stack.close)
        self.addCleanup(fb.reset)

    def use_client(self, fake):
        self.stack.enter_context(mock.patch.object(llm, "client", lambda: fake))
        return fake


class ClassifyTest(Base):
    def test_fallback_errors(self):
        for e in (AuthenticationError("bad key", 401), PermissionDeniedError("no", 403),
                  APIStatusError("payment required", 402), RateLimitError("slow down", 429),
                  BadRequestError(f"Error code: 400 - {CREDIT}", 400),
                  BadRequestError("x", 400, body={"error": {"message": "You have reached your specified API usage limits."}}),
                  fb.ApiUnavailable("키 없음"), TypeError("Could not resolve authentication method. Expected ...")):
            self.assertIsNotNone(fb.fallback_reason(e), repr(e))

    def test_no_fallback_errors(self):
        for e in (BadRequestError("messages: field required", 400), APIStatusError("overloaded", 529),
                  APIStatusError("server", 500), llm.LLMError("모델이 요청을 거절함(refusal)"),
                  llm.LLMError("응답이 max_tokens에서 잘림"), ValueError("bad json"), TypeError("other")):
            self.assertIsNone(fb.fallback_reason(e), repr(e))

    def test_status_code_without_sdk(self):
        with mock.patch.dict(sys.modules, {"anthropic": None}):
            self.assertIsNotNone(fb.fallback_reason(APIStatusError("limit", 429)))
            self.assertIsNone(fb.fallback_reason(APIStatusError("bad", 400)))


class FlowTest(Base):
    def test_rate_limit_falls_back_and_flag_skips_api(self):
        fake = self.use_client(FakeClient(error=RateLimitError("rate", 429)))
        self.assertEqual(llm.call_json("시스템", "질문", SCHEMA, role="hydrogen"), {"k": "v"})
        self.assertEqual(llm.call_json("시스템", "질문2", SCHEMA), {"k": "v"})
        self.assertEqual(fake.calls, 1)  # 두 번째는 API를 건너뜀
        self.assertEqual(self.err.getvalue().count("Claude API 한도 소진 → Claude Code(구독)로 전환"), 1)
        self.assertIn(llm.model_for("carbon"), self.runner.seen["cmd"])

    def test_credit_400_falls_back(self):
        self.use_client(FakeClient(error=BadRequestError(CREDIT, 400)))
        self.runner.out = ok(result="텍스트 답")
        self.assertEqual(llm.call_text("s", "u"), "텍스트 답")

    def test_other_400_and_refusal_surface(self):
        self.use_client(FakeClient(error=BadRequestError("invalid schema", 400)))
        with self.assertRaises(BadRequestError):
            llm.call_json("s", "u", SCHEMA)
        self.use_client(FakeClient(resp=text_resp("", stop="refusal")))
        with self.assertRaisesRegex(llm.LLMError, "거절"):
            llm.call_text("s", "u")
        self.use_client(FakeClient(resp=text_resp("{", stop="max_tokens")))
        with self.assertRaisesRegex(llm.LLMError, "max_tokens"):
            llm.call_json("s", "u", SCHEMA)
        self.assertIsNone(self.runner.seen)
        self.assertIsNone(fb.api_exhausted())

    def test_api_success_no_cli(self):
        self.use_client(FakeClient(resp=text_resp('{"k": "api"}')))
        self.assertEqual(llm.call_json("s", "u", SCHEMA), {"k": "api"})
        self.assertIsNone(self.runner.seen)

    def test_disabled_surfaces_original_error(self):
        cfg = json.loads(llm.ROUTING.read_text(encoding="utf-8"))
        cfg["claude_code_fallback"]["enabled"] = False
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "routing.json"
            f.write_text(json.dumps(cfg), encoding="utf-8")
            self.stack.enter_context(mock.patch.object(llm, "ROUTING", f))
            self.use_client(FakeClient(error=RateLimitError("rate", 429)))
            with self.assertRaises(RateLimitError):
                llm.call_json("s", "u", SCHEMA)
        self.assertIsNone(self.runner.seen)

    def _real_client(self, d):
        self.stack.enter_context(mock.patch.object(llm, "_client", None))
        self.stack.enter_context(mock.patch.object(llm, "ROOT", Path(d)))  # .env 없음
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            os.environ.pop(k, None)

    def test_missing_anthropic_package(self):
        with tempfile.TemporaryDirectory() as d:
            self._real_client(d)
            os.environ["ANTHROPIC_API_KEY"] = "sk-test"
            with mock.patch.dict(sys.modules, {"anthropic": None}):
                self.assertEqual(llm.call_json("s", "u", SCHEMA), {"k": "v"})
        self.assertIn("anthropic 패키지 없음", self.err.getvalue())

    def test_missing_key(self):
        with tempfile.TemporaryDirectory() as d:
            self._real_client(d)
            self.assertEqual(llm.call_json("s", "u", SCHEMA), {"k": "v"})
        self.assertIn("ANTHROPIC_API_KEY 없음", self.err.getvalue())


class CommandTest(Base):
    def setUp(self):
        super().setUp()
        self.use_client(FakeClient(error=AuthenticationError("invalid x-api-key", 401)))
        os.environ["ANTHROPIC_API_KEY"] = "sk-exhausted"
        os.environ["ANTHROPIC_AUTH_TOKEN"] = "tok"

    def test_json_with_image(self):
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / "캡처 1.PNG"
            img.write_bytes(b"\x89PNG")
            self.assertEqual(llm.call_json("시스템 지시", "읽어라", SCHEMA, role="hydrogen", images=[img]), {"k": "v"})
            s, cmd = self.runner.seen, self.runner.seen["cmd"]
            self.assertEqual(cmd[:4], ["/opt/bin/claude", "-p", "--output-format", "json"])
            self.assertEqual(cmd[cmd.index("--model") + 1], "claude-sonnet-5-5")
            self.assertNotIn("--tools", cmd)  # 구조화 출력은 도구 목록을 좁히지 않는다
            self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "Read")
            blocked = cmd[cmd.index("--disallowedTools") + 1].split(",")
            for tool in ("Bash", "Edit", "Write"):
                self.assertIn(tool, blocked)
            self.assertNotIn("Read", blocked)
            self.assertEqual(cmd[cmd.index("--add-dir") + 1], str(Path(d).resolve()))
            self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dontAsk")
            for flag in ("--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands", "--max-turns"):
                self.assertIn(flag, cmd)
            self.assertNotIn("--bare", cmd)
            raw = cmd[cmd.index("--json-schema") + 1]
            self.assertEqual(json.loads(raw), SCHEMA)
            self.assertFalse(set(raw) & set("%&|<>^! "), raw)
            self.assertTrue(raw.isascii())
            prompt = s["kw"]["input"].decode("utf-8")
            self.assertIn("Read 도구로", prompt)
            self.assertIn(str(img.resolve()), prompt)
            self.assertTrue(prompt.endswith("읽어라"))
            self.assertNotIn("읽어라", " ".join(cmd))  # 큰 글은 argv에 넣지 않는다
        self.assertTrue(s["sys_exists"])
        self.assertEqual(s["sys_text"], "시스템 지시")
        self.assertFalse(Path(s["sys_file"]).exists())  # 호출 후 삭제
        self.assertEqual(s["cwd_files"], [])
        env = s["kw"]["env"]
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)
        self.assertNotIn("CLAUDECODE", env)
        self.assertEqual(s["kw"]["timeout"], 900)
        self.assertNotIn("shell", s["kw"])

    def test_json_without_image_keeps_tools_open_but_blocks_writes(self):
        self.assertEqual(llm.call_json("s", "u", SCHEMA), {"k": "v"})
        cmd = self.runner.seen["cmd"]
        self.assertNotIn("--tools", cmd)
        self.assertNotIn("--allowedTools", cmd)
        self.assertIn("Bash", cmd[cmd.index("--disallowedTools") + 1].split(","))
        self.assertIn("--json-schema", cmd)

    def test_text_no_tools(self):
        self.runner.out = ok(result="결과")
        self.assertEqual(llm.call_text("s", "u"), "결과")
        cmd = self.runner.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertNotIn("--allowedTools", cmd)
        self.assertNotIn("--add-dir", cmd)
        self.assertNotIn("--json-schema", cmd)
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "6")

    def test_research_web_tools(self):
        self.runner.out = ok(result="조사")
        self.assertEqual(llm.call_research("s", "u", max_searches=8), "조사")
        cmd = self.runner.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "WebSearch,WebFetch")
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "WebSearch,WebFetch")
        self.assertNotIn("--json-schema", cmd)
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "18")


class FailureTest(Base):
    def setUp(self):
        super().setUp()
        self.use_client(FakeClient(error=RateLimitError("rate", 429)))

    def expect(self, pattern, **runner):
        self.runner = FakeRunner(**runner)
        with self.assertRaisesRegex(llm.LLMError, pattern):
            llm.call_json("s", "u", SCHEMA)

    def test_login(self):
        self.expect("로그인 필요", out=fail("Not logged in · Please run /login"), rc=1)
        self.expect("로그인 필요", out=fail("Login expired. Please run /login"), rc=1)

    def test_usage_limits(self):
        self.expect("구독 사용량도 소진", out=fail("You've hit your session limit · resets 3pm"), rc=1)
        self.expect("구독 사용량도 소진", out=fail("You've hit your weekly limit · resets Mon"), rc=1)
        self.expect("구독 사용량도 소진", out="", stderr=b"Request rejected (429)", rc=1)

    def test_not_installed(self):
        with mock.patch.object(fb.shutil, "which", lambda b: None):
            self.expect("설치되어 있지 않음", out=ok({"k": "v"}))
        self.expect("설치되어 있지 않음", raise_exc=FileNotFoundError("claude"))

    def test_timeout(self):
        self.expect("시간 초과", raise_exc=subprocess.TimeoutExpired(["claude"], 900))

    def test_bad_output(self):
        self.expect("JSON이 아님", out="Segmentation fault", rc=139)
        self.expect("structured_output이 없음", out=ok())
        self.expect("턴 한도", out={"subtype": "error_max_turns", "is_error": True}, rc=1)
        self.expect("실행 실패", out=fail("boom", subtype="error_during_execution"), rc=1)
        self.runner = FakeRunner(json.dumps([{"type": "system"}, ok(result="배열")]))
        self.assertEqual(llm.call_text("s", "u"), "배열")


FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok",
                  "structured_output": {"stdin": sys.stdin.buffer.read().decode("utf-8"), "cwd": os.listdir("."),
                                        "key": os.environ.get("ANTHROPIC_API_KEY"),
                                        "schema": json.loads(a[a.index("--json-schema") + 1])}}))
"""


@unittest.skipIf(os.name == "nt", "POSIX 가짜 실행 파일")
class RealSubprocessTest(unittest.TestCase):
    """가짜 claude 실행 파일로 실제 subprocess 경로(바이트 입출력·cwd·환경)를 확인한다."""

    def test_fake_binary(self):
        fb.reset()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-x"}), \
                contextlib.redirect_stderr(io.StringIO()):
            exe = Path(d) / "claude"
            exe.write_text(FAKE_CLAUDE, encoding="utf-8")
            exe.chmod(0o755)
            cfg = {**fb.DEFAULTS, "binary": str(exe)}
            out = fb.run("시스템", "한글 질문", "claude-opus-5-5", cfg, schema=SCHEMA)
        self.assertEqual(out, {"stdin": "한글 질문", "cwd": [], "key": None, "schema": SCHEMA})


class AskTest(unittest.TestCase):
    def test_ask_uses_call_text(self):
        seen = {}

        def fake(system, user, **kw):
            seen.update(kw, user=user)
            return "답변"

        with mock.patch.object(ask.L, "call_text", fake), mock.patch.object(
                sys, "argv", ["ask.py", "질문", "--effort", "low", "--max-tokens", "100"]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            ask.main()
        self.assertEqual(out.getvalue().strip(), "답변")
        self.assertEqual((seen["user"], seen["effort"], seen["max_tokens"]), ("질문", "low", 100))


if __name__ == "__main__":
    unittest.main()
