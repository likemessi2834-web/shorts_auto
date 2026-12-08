"""모든 소스가 쓰는 인박스 후보 형식과 공통 도구 (정본: docs/02 §3.2 소재 인박스).

후보 형식:
  {"id", "source", "title", "url", "keywords": [], "collected_at", "raw": {...}}
"""
import hashlib
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"
KST = timezone(timedelta(hours=9))

# (후보 목록, 건너뛴 이유). 건너뛰면 목록은 비고 이유가 문자열이다.
Result = Tuple[List[dict], Optional[str]]
Fetcher = Callable[..., str]

_STOP = {"그리고", "하지만", "있다", "없다", "위해", "대한", "통해", "이번", "오늘", "최근", "관련", "에서", "으로"}


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def make_id(source: str, key: str) -> str:
    return hashlib.sha1(f"{source}|{key.strip()}".encode("utf-8")).hexdigest()[:12]


def extract_keywords(text: str, limit: int = 5) -> List[str]:
    """제목에서 간단히 키워드를 뽑는다(2자 이상 한글·영문·숫자 토큰, 중복 제거)."""
    out: List[str] = []
    for tok in re.findall(r"[0-9A-Za-z가-힣]{2,}", text):
        if tok not in _STOP and tok not in out:
            out.append(tok)
    return out[:limit]


def make_candidate(source: str, title: str, url: str = "", keywords: Optional[List[str]] = None,
                   raw: Optional[dict] = None, key: Optional[str] = None) -> dict:
    title = re.sub(r"\s+", " ", title).strip()
    return {
        "id": make_id(source, key or url or title),
        "source": source,
        "title": title,
        "url": url,
        "keywords": keywords if keywords is not None else extract_keywords(title),
        "collected_at": now_iso(),
        "raw": raw or {},
    }


def title_patterns(title: str) -> dict:
    """제목 패턴(훅·제목 설계 참고): 공백 제외 글자 수, 끝 부호, 숫자, 따옴표."""
    n = len(re.sub(r"\s", "", title))
    return {
        "length_no_space": n,
        "in_range_15_30": 15 <= n <= 30,
        "odd_length": n % 2 == 1,
        "ends_question": title.rstrip().endswith("?"),
        "ends_exclaim": title.rstrip().endswith("!"),
        "has_number": bool(re.search(r"\d", title)),
        "has_quote": bool(re.search(r"[\"'“”‘’「」『』]", title)),
    }


def load_env(path: Optional[Path] = None) -> Dict[str, str]:
    """.env와 환경 변수를 합친다(환경 변수 우선). 값은 출력하지 않는다."""
    env: Dict[str, str] = {}
    p = path or ENV_PATH
    if p.exists():
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("\"'")
    env.update({k: v for k, v in os.environ.items() if k.startswith("NAVER_") or k == "NEWS_RSS_URLS"})
    return env


def http_fetch(url: str, headers: Optional[dict] = None, data: Optional[bytes] = None, timeout: int = 20) -> str:
    req = urllib.request.Request(url, data=data, headers=headers or {"User-Agent": "shorts-auto/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")
