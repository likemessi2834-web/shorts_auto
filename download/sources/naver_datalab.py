"""네이버 데이터랩 검색어 트렌드(공식 API) 어댑터. 키는 NAVER_CLIENT_ID/NAVER_CLIENT_SECRET."""
import json
from datetime import datetime, timedelta
from typing import List, Optional

from .common import KST, Fetcher, Result, http_fetch, load_env, make_candidate

SOURCE = "naver_datalab"
API_URL = "https://openapi.naver.com/v1/datalab/search"
NO_KEY = "키 없음(사용자 결정: Claude·YouTube API만 사용)"


def build_body(keywords: List[str], days: int = 30, today: Optional[datetime] = None) -> dict:
    end = (today or datetime.now(KST)).date()
    start = end - timedelta(days=days)
    return {"startDate": start.isoformat(), "endDate": end.isoformat(), "timeUnit": "date",
            "keywordGroups": [{"groupName": k, "keywords": [k]} for k in keywords[:5]]}  # API 한도: 그룹 5개


def parse_response(text: str) -> List[dict]:
    out = []
    for r in json.loads(text).get("results", []):
        pts = r.get("data", [])
        if not pts:
            continue
        last, first = pts[-1]["ratio"], pts[0]["ratio"]
        out.append(make_candidate(SOURCE, r.get("title", ""), keywords=list(r.get("keywords", [])),
                                  key=r.get("title", ""), raw={
            "latest_ratio": last, "first_ratio": first, "change": round(last - first, 5),
            "period": [pts[0]["period"], pts[-1]["period"]]}))
    return sorted(out, key=lambda c: c["raw"]["change"], reverse=True)


def collect(keywords: Optional[List[str]] = None, fetch: Optional[Fetcher] = None, **_) -> Result:
    env = load_env()
    cid, sec = env.get("NAVER_CLIENT_ID"), env.get("NAVER_CLIENT_SECRET")
    if not cid or not sec:
        return [], NO_KEY
    if not keywords:
        return [], "조회할 키워드 없음 (--keywords 필요)"
    headers = {"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": sec, "Content-Type": "application/json"}
    body = json.dumps(build_body(keywords)).encode("utf-8")
    try:
        text = (fetch or http_fetch)(API_URL, headers=headers, data=body)
        return parse_response(text), None
    except Exception as e:
        return [], f"데이터랩 호출 실패 ({type(e).__name__})"  # 키·응답 본문은 출력하지 않는다
