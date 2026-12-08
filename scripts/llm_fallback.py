"""Claude API → Claude Code(구독) 전환 창구(#42). llm.py가 부른다.

- API 오류를 분류해 키 없음·인증(401)·결제/권한(402·403)·한도(429)·크레딧/결제 문구가 든 400이면 전환한다.
  그 밖의 400, 거절(refusal), max_tokens 잘림은 전환하지 않는다.
- 한 번 전환하면 그 프로세스가 끝날 때까지 API를 다시 부르지 않는다(stderr에 한국어 안내 1회).
- Claude Code는 `claude -p --output-format json`으로 부른다. 프롬프트는 stdin, 시스템 프롬프트는 임시 파일,
  작업 폴더는 빈 임시 폴더(프로젝트 CLAUDE.md를 읽지 않게). ANTHROPIC_API_KEY·ANTHROPIC_AUTH_TOKEN은
  하위 프로세스 환경에서 지운다(남아 있으면 Claude Code가 구독 대신 소진된 키를 쓴다).
- 설정: config/routing.json의 claude_code_fallback(enabled·binary·timeout_sec·max_turns).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class LLMError(RuntimeError):
    pass


class ApiUnavailable(LLMError):
    """Claude API를 부를 수 없음(anthropic 패키지 없음, 키 없음). 전환 대상."""


DEFAULTS: Dict[str, Any] = {"enabled": True, "binary": "claude", "timeout_sec": 900, "max_turns": 6}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DROP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
            "CLAUDECODE")  # CLAUDECODE: Claude Code 세션 안에서 실행해도 중첩 실행 차단에 걸리지 않게

_state: Dict[str, Optional[str]] = {"exhausted": None}  # 전환 사유(None이면 API 사용 중)


def load_config(routing: Path) -> Dict[str, Any]:
    try:
        cfg = json.loads(Path(routing).read_text(encoding="utf-8")).get("claude_code_fallback") or {}
    except (OSError, ValueError):
        cfg = {}
    return {**DEFAULTS, **cfg}


def api_exhausted() -> Optional[str]:
    return _state["exhausted"]


def mark_exhausted(reason: str) -> None:
    if _state["exhausted"] is None:
        print(f"[llm] Claude API 한도 소진 → Claude Code(구독)로 전환 (사유: {reason})", file=sys.stderr, flush=True)
    _state["exhausted"] = reason


def reset() -> None:
    _state["exhausted"] = None


# ---------- API 오류 분류 ----------

_BILLING_400 = re.compile(r"credit balance|billing|usage limit|spend(ing)? limit|purchase credits|quota", re.I)


def _status(e: BaseException) -> Optional[int]:
    for obj in (e, getattr(e, "response", None)):
        s = getattr(obj, "status_code", None)
        if isinstance(s, int):
            return s
    return None


def _sdk_is(e: BaseException, name: str) -> bool:
    cls = getattr(sys.modules.get("anthropic"), name, None)
    return isinstance(cls, type) and isinstance(e, cls)


def fallback_reason(e: BaseException) -> Optional[str]:
    """API 오류가 Claude Code로 넘길 대상이면 사유(한국어), 아니면 None."""
    if isinstance(e, ApiUnavailable):
        return str(e)
    if isinstance(e, ImportError) and (getattr(e, "name", "") or "").split(".")[0] == "anthropic":
        return "anthropic 패키지 없음"
    if isinstance(e, LLMError):  # 거절·max_tokens 잘림 등
        return None
    if isinstance(e, TypeError) and "authentication method" in str(e):  # SDK: 키·토큰 미설정
        return "API 키 없음"
    status = _status(e)
    if _sdk_is(e, "AuthenticationError") or status == 401:
        return "API 키 인증 실패(401)"
    if _sdk_is(e, "PermissionDeniedError") or status in (402, 403):
        return f"결제·권한 거부({status})"
    if _sdk_is(e, "RateLimitError") or status == 429:
        return "사용량·속도 한도(429)"
    if _sdk_is(e, "BadRequestError") or status == 400:
        text = f"{e} {getattr(e, 'message', '')} {getattr(e, 'body', '')}"
        return "크레딧·결제 한도(400)" if _BILLING_400.search(text) else None
    return None


def with_fallback(api_fn: Callable[[], Any], cli_fn: Callable[[], Any], cfg: Dict[str, Any]) -> Any:
    """API를 먼저 부르고, 전환 대상 오류면(설정이 켜져 있을 때) Claude Code로 같은 요청을 보낸다."""
    if not (cfg.get("enabled") and api_exhausted()):
        try:
            return api_fn()
        except Exception as e:  # noqa: BLE001 — 분류 후 전환 대상이 아니면 그대로 다시 던진다
            reason = fallback_reason(e)
            if reason is None or not cfg.get("enabled"):
                raise
            mark_exhausted(reason)
    return cli_fn()


# ---------- Claude Code 실행 ----------

MSG_LOGIN = "Claude Code 로그인 필요: PC에서 claude 실행 후 /login"
MSG_USAGE = "Claude 구독 사용량도 소진: 한도가 풀릴 때까지 기다리세요"
MSG_MISSING = ("Claude Code가 설치되어 있지 않음: PATH에서 '{bin}'을(를) 찾지 못함. "
               "설치 후 claude 실행해 /login 하거나, config/routing.json의 claude_code_fallback.binary에 경로를 적으세요")
_LOGIN = re.compile(r"not logged in|please run /login|authentication required|login expired|"
                    r"login reached its time limit|invalid api key|oauth token", re.I)
_USAGE = re.compile(r"session limit|weekly limit|opus limit|sonnet limit|usage limit reached|"
                    r"credit balance is too low|request rejected \(429\)", re.I)


def classify_cli_failure(text: str) -> str:
    if _LOGIN.search(text):
        return MSG_LOGIN
    if _USAGE.search(text):
        return MSG_USAGE
    return ""


def _cmd_safe_json(schema: Dict[str, Any]) -> str:
    """argv에 넣을 스키마 JSON. Windows claude.cmd(cmd.exe)를 거쳐도 깨지지 않게 한글·특수문자·공백을 \\u 이스케이프한다.
    이 문자들은 JSON 문자열 안에서만 나오므로 의미는 같다."""
    s = json.dumps(schema, ensure_ascii=True, separators=(",", ":"))
    for ch in "%&|<>^! ":
        s = s.replace(ch, "\\u%04x" % ord(ch))
    return s


BLOCKED_TOOLS = "Bash,Edit,Write,NotebookEdit,Task,WebFetch,WebSearch"


def build_command(exe: str, *, model: str, system_file: str, max_turns: int, tools: str,
                  add_dirs: List[str], schema: Optional[Dict[str, Any]] = None) -> List[str]:
    cmd = [exe, "-p", "--output-format", "json", "--model", model, "--system-prompt-file", system_file,
           "--max-turns", str(max_turns), "--strict-mcp-config", "--no-session-persistence",
           "--disable-slash-commands", "--permission-mode", "dontAsk"]
    if schema is None:
        cmd += ["--tools", tools]  # 글로만 답할 때는 도구 목록 자체를 좁힌다
    else:
        # 구조화 출력이 내부 도구로 동작할 수 있어 --tools로 좁히지 않는다(검증 전 안전책).
        # 대신 쓰기·실행 도구를 이름으로 막고, dontAsk가 승인이 필요한 나머지를 거부한다.
        cmd += ["--disallowedTools", BLOCKED_TOOLS]
    if tools:
        cmd += ["--allowedTools", tools]
    for d in add_dirs:
        cmd += ["--add-dir", d]
    if schema is not None:
        cmd += ["--json-schema", _cmd_safe_json(schema)]
    return cmd


def child_env() -> Dict[str, str]:
    env = dict(os.environ)
    for k in DROP_ENV:
        env.pop(k, None)
    return env


def image_prompt(user: str, images: Optional[List[Path]]) -> tuple:
    """(프롬프트, --add-dir 폴더들). 이미지는 절대 경로를 적고 Read 도구로 열게 한다."""
    if not images:
        return user, []
    paths, dirs = [], []
    for img in images:
        p = Path(img).resolve()
        if p.suffix.lower() not in IMAGE_EXTS:
            raise LLMError(f"지원하지 않는 이미지 형식: {p.name} (png·jpg·webp·gif)")
        if not p.is_file():
            raise LLMError(f"이미지 파일 없음: {p}")
        paths.append(str(p))
        if str(p.parent) not in dirs:
            dirs.append(str(p.parent))
    head = "아래 이미지 파일을 Read 도구로 열어 보고 답하라:\n" + "\n".join(f"- {p}" for p in paths)
    return f"{head}\n\n{user}", dirs


def parse_output(stdout: str, stderr: str, returncode: int, structured: bool) -> Any:
    """claude -p --output-format json 출력 → structured_output(dict) 또는 result(str). 실패면 LLMError."""
    try:
        data = json.loads(stdout)
    except ValueError:
        data = None
    if isinstance(data, list):  # 이벤트 배열로 오는 경우: 마지막 result 이벤트
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), None)
    if not isinstance(data, dict):
        tail = (stdout.strip() or stderr.strip())[-300:]
        raise LLMError(classify_cli_failure(f"{stdout}\n{stderr}")
                       or f"Claude Code 출력이 JSON이 아님(종료 코드 {returncode}): {tail}")
    result = data.get("result")
    subtype = data.get("subtype")
    failed = returncode != 0 or data.get("is_error") or (subtype not in (None, "success"))
    if failed:
        detail = (str(result or "").strip() or stderr.strip())[-300:]
        known = classify_cli_failure(f"{result or ''}\n{stderr}")
        if known:
            raise LLMError(f"{known} ({detail})")
        if subtype == "error_max_turns":
            raise LLMError("Claude Code 턴 한도 초과(config/routing.json의 claude_code_fallback.max_turns)")
        if subtype == "error_max_structured_output_retries":
            raise LLMError("Claude Code가 JSON 스키마에 맞는 출력을 만들지 못함")
        raise LLMError(f"Claude Code 실행 실패(종료 코드 {returncode}, {subtype}): {detail}")
    if structured:
        out = data.get("structured_output")
        if not isinstance(out, dict):
            raise LLMError("Claude Code 응답에 structured_output이 없음(스키마 출력 실패)")
        return out
    if not isinstance(result, str):
        raise LLMError("Claude Code 응답에 result가 없음")
    return result


def run(system: str, user: str, model: str, cfg: Dict[str, Any], *, schema: Optional[Dict[str, Any]] = None,
        images: Optional[List[Path]] = None, web_searches: int = 0, runner: Callable = subprocess.run) -> Any:
    """Claude Code(구독 로그인)로 한 번 부른다. schema가 있으면 dict, 없으면 글."""
    binary = str(cfg.get("binary") or "claude")
    exe = shutil.which(binary)
    if not exe:
        raise LLMError(MSG_MISSING.format(bin=binary))
    prompt, dirs = image_prompt(user, images)
    turns = int(cfg.get("max_turns") or 6)
    if images:
        tools, turns = "Read", max(turns, len(images) + 3)
    elif web_searches:
        tools, turns = "WebSearch,WebFetch", max(turns, 2 * web_searches + 2)
    else:
        tools = ""
    timeout = int(cfg.get("timeout_sec") or 900)
    with tempfile.TemporaryDirectory(prefix="llm_cc_") as work:
        sys_file = Path(work) / "system.md"
        sys_file.write_text(system, encoding="utf-8")
        cwd = Path(work) / "cwd"
        cwd.mkdir()
        cmd = build_command(exe, model=model, system_file=str(sys_file), max_turns=turns, tools=tools,
                            add_dirs=dirs, schema=schema)
        try:
            proc = runner(cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout,
                          cwd=str(cwd), env=child_env())
        except subprocess.TimeoutExpired:
            raise LLMError(f"Claude Code 응답 시간 초과({timeout}초, claude_code_fallback.timeout_sec)") from None
        except FileNotFoundError:
            raise LLMError(MSG_MISSING.format(bin=binary)) from None
    dec = lambda b: b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "")  # noqa: E731
    return parse_output(dec(proc.stdout), dec(proc.stderr), proc.returncode, structured=schema is not None)
