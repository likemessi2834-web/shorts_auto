"""일반 작업용 Claude API 창구(2026-11-26 사용자 지시: '일반 작업도 API로').

사용:
  .venv/bin/python scripts/ask.py "질문/지시" [--file 경로 ...] [--effort low|medium|high|xhigh] [--web] [--out 결과.md]
  git diff main | .venv/bin/python scripts/ask.py "이 변경을 검토해" --stdin

- 지정한 파일 내용(또는 표준입력)을 붙여 한 번 묻고, 답을 화면(과 --out 파일)에 쓴다.
- --web: 웹 검색 서버 도구를 켠다(사실 확인·자료 조사).
- 키는 .env의 ANTHROPIC_API_KEY(출력하지 않음). 모델은 llm.model_for(role)(config/routing.json).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm as L  # noqa: E402

SYSTEM = ("너는 shorts_auto 프로젝트(유튜브 쇼츠 자동화)의 작업 보조다. 한국어로 답한다. "
          "확인하지 않은 사실을 지어내지 않는다(모르면 '확인 안 됨'). 결론 먼저, 근거는 파일·줄·출처로 짧게.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt")
    ap.add_argument("--file", nargs="*", default=[])
    ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--web", action="store_true")
    ap.add_argument("--role", default="carbon", choices=["neon", "carbon", "hydrogen", "gemini"],
                    help="config/routing.json의 역할(모델 선택)")
    ap.add_argument("--out")
    ap.add_argument("--max-tokens", type=int, default=16000, help="긴 문서 작성 시 늘린다(스트리밍으로 받음)")
    a = ap.parse_args()
    parts = [a.prompt]
    for f in a.file:
        parts.append(f"===== {f} =====\n{Path(f).read_text(encoding='utf-8')}")
    if a.stdin:
        parts.append("===== stdin =====\n" + sys.stdin.read())
    user = "\n\n".join(parts)
    if a.web:
        text = L.call_research(SYSTEM, user, effort=a.effort, role=a.role)
    else:
        with L.client().beta.messages.stream(
                model=L.model_for(a.role), max_tokens=a.max_tokens, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                system=SYSTEM, messages=[{"role": "user", "content": user}], output_config={"effort": a.effort}) as st:
            resp = st.get_final_message()
        L._check(resp)
        text = L._texts(resp)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
