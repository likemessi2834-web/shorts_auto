"""Claude API 공통 창구(메인 오케스트레이터 = Claude).

- 키: 환경변수 ANTHROPIC_API_KEY, 없으면 프로젝트 루트 .env(git 제외)에서 읽는다. 키는 출력하지 않는다.
- 모델: config/routing.json의 역할(neon·carbon·hydrogen·gemini)별 모델. Antigravity 한도가 소진(exhausted)이면
  fallback(Claude 모델군)으로 자동 전환한다. LLM_MODEL 환경변수를 주면 그 모델로 고정한다.
- 매 호출은 새 대화(독립 컨텍스트)다.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
ROUTING = ROOT / "config" / "routing.json"


def model_for(role: str = "carbon", routing: Optional[Path] = None) -> str:
    """역할에 맞는 Claude 모델 이름. Antigravity가 available이면 primary, 아니면 fallback.
    primary가 Claude API로 부를 수 없는 모델(claude-로 시작하지 않음)이면 fallback을 쓴다."""
    if os.environ.get("LLM_MODEL"):
        return os.environ["LLM_MODEL"]
    cfg = json.loads((routing or ROUTING).read_text(encoding="utf-8"))
    r = cfg["roles"][role]
    available = cfg.get("antigravity", {}).get("status") == "available"
    m = r["primary"] if available else r["fallback"]
    return m if m.startswith("claude-") else r["fallback"]


def _load_env() -> None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    env = ROOT / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip().removeprefix("export ").lstrip("\ufeff")
            if line.startswith("ANTHROPIC_API_KEY="):
                os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip().strip("'\"")


_client = None


def client():
    global _client
    if _client is None:
        import anthropic  # .venv에 설치: pip install anthropic

        _load_env()
        _client = anthropic.Anthropic()
    return _client


def skill_text(skill: str, *rel: str) -> str:
    """스킬 폴더의 문서를 이어 붙인다(SKILL.md + 지정한 references). 파일 이름을 머리에 단다."""
    base = SKILLS / skill
    parts = []
    for r in ("SKILL.md",) + rel:
        p = base / r
        parts.append(f"===== {skill}/{r} =====\n{p.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


def _texts(resp) -> str:
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


def _check(resp) -> None:
    if resp.stop_reason == "refusal":
        cat = getattr(getattr(resp, "stop_details", None), "category", None)
        raise LLMError(f"모델이 요청을 거절함(refusal, category={cat})")
    if resp.stop_reason == "max_tokens":
        raise LLMError("응답이 max_tokens에서 잘림")


class LLMError(RuntimeError):
    pass


_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                ".gif": "image/gif"}


def user_content(user: str, images: Optional[List[Path]] = None) -> Any:
    """사용자 메시지 내용. 이미지(캡처본 등)가 있으면 이미지 블록들 뒤에 글을 붙인다."""
    if not images:
        return user
    import base64

    blocks: List[Dict[str, Any]] = []
    for img in images:
        img = Path(img)
        media = _IMAGE_TYPES.get(img.suffix.lower())
        if not media:
            raise LLMError(f"지원하지 않는 이미지 형식: {img.name} (png·jpg·webp·gif)")
        data = base64.standard_b64encode(img.read_bytes()).decode("ascii")
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
    blocks.append({"type": "text", "text": user})
    return blocks


def call_json(system: str, user: str, schema: Dict[str, Any], effort: str = "high",
              max_tokens: int = 16000, role: str = "carbon",
              images: Optional[List[Path]] = None) -> Dict[str, Any]:
    """구조화 출력(JSON 스키마 강제)으로 한 번 부른다. 거절 시 서버 측 대체 모델로 넘김(fallbacks=default)."""
    # 긴 출력(스토리보드 대본 4종 등)은 SDK가 스트리밍을 요구하므로 항상 스트리밍으로 받는다(결과는 같음).
    with client().beta.messages.stream(
        model=model_for(role),
        max_tokens=max_tokens,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=system,
        messages=[{"role": "user", "content": user_content(user, images)}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    ) as st:
        resp = st.get_final_message()
    _check(resp)
    return json.loads(_texts(resp))


def call_research(system: str, user: str, max_searches: int = 8, effort: str = "high",
                  max_tokens: int = 16000, role: str = "carbon") -> str:
    """웹 검색(서버 도구)으로 자료를 모아 글로 받는다. pause_turn이면 이어서 돌린다."""
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}]
    messages: List[Dict[str, Any]] = [{"role": "user", "content": user}]
    for _ in range(6):
        resp = client().beta.messages.create(
            model=model_for(role),
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=messages,
            tools=tools,
            output_config={"effort": effort},
        )
        _check(resp)
        if resp.stop_reason != "pause_turn":
            return _texts(resp)
        messages = messages + [{"role": "assistant", "content": resp.content}]
    raise LLMError("웹 검색 턴이 끝나지 않음(pause_turn 반복)")
