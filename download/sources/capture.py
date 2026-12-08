"""캡처본 가져오기: 네이버 데이터랩·크리에이터 어드바이저(네이버/유튜브) 화면 캡처 → 소재 후보.

사용자가 제작할 때 소재 추천 화면을 캡처해서 준다(2026-12-08 사용자 결정, API 키 없이 운영).
Claude(scripts/llm.py)가 이미지에서 보이는 키워드·순위·수치만 읽고, 보이지 않는 값은 지어내지 않는다.
"""
import sys
from pathlib import Path
from typing import Callable, List, Optional

from .common import ROOT_DIR, Result, make_candidate

KINDS = {
    "datalab": ("naver_datalab", "네이버 데이터랩"),
    "advisor": ("creator_advisor", "크리에이터 어드바이저(네이버 또는 YouTube Studio 리서치)"),
}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["period", "items"],
    "properties": {
        "period": {"type": ["string", "null"]},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["keyword", "rank", "metric", "note"],
                "properties": {
                    "keyword": {"type": "string"},
                    "rank": {"type": ["integer", "null"]},
                    "metric": {"type": ["string", "null"]},
                    "note": {"type": ["string", "null"]},
                },
            },
        },
    },
}

SYSTEM = ("너는 쇼츠 소재 수집 보조다. 첨부한 화면 캡처에서 보이는 키워드(또는 주제)만 읽어 JSON으로 낸다. "
          "순위·검색량·증감률 같은 수치는 화면에 보이는 그대로 metric에 적고, 보이지 않으면 null. "
          "화면에 없는 키워드나 수치를 지어내지 않는다. 메뉴·버튼·안내 문구는 키워드가 아니다. "
          "조회 기간이 보이면 period에 적는다.")

Caller = Callable[..., dict]


def _default_call() -> Caller:
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    import llm  # noqa: E402  (Claude API 창구, 키는 .env)

    return lambda **kw: llm.call_json(role="hydrogen", effort="medium", max_tokens=4000, **kw)


def import_captures(paths: List[Path], kind: str, call: Optional[Caller] = None) -> Result:
    """캡처 이미지들 → 후보. kind: datalab | advisor."""
    if kind not in KINDS:
        return [], f"알 수 없는 kind: {kind} (가능: {', '.join(KINDS)})"
    paths = [Path(p) for p in paths]
    missing = [p.name for p in paths if not p.exists()]
    if missing or not paths:
        return [], f"파일 없음: {', '.join(missing) or '(지정 안 함)'}"
    source, label = KINDS[kind]
    out = (call or _default_call())(system=SYSTEM, user=f"{label} 화면 캡처 {len(paths)}장이다. 보이는 키워드를 모두 읽어라.",
                                     schema=SCHEMA, images=paths)
    cands, seen = [], set()
    for it in out.get("items", []):
        kw = " ".join(str(it.get("keyword", "")).split())
        if not kw or kw in seen:
            continue
        seen.add(kw)
        cands.append(make_candidate(source, kw, keywords=[kw], key=kw, raw={
            "via": "capture", "rank": it.get("rank"), "metric": it.get("metric"), "note": it.get("note"),
            "period": out.get("period"), "files": [p.name for p in paths]}))
    return (cands, None) if cands else ([], "캡처에서 읽은 키워드가 없음")
