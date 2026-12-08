"""뉴스 RSS 소스: Google News KR / 네이버 뉴스 RSS URL을 받아 후보와 제목 패턴을 만든다."""
import xml.etree.ElementTree as ET
from typing import List, Optional

from .common import Fetcher, Result, http_fetch, load_env, make_candidate, title_patterns

SOURCE = "news_rss"
DEFAULT_URLS = ["https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko"]  # NEWS_RSS_URLS(쉼표 구분)로 바꾼다.


def parse_rss(xml_text: str) -> List[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title:
            continue
        media = (item.findtext("source") or "").strip()
        # Google News는 제목 끝에 " - 매체명"을 붙인다.
        if media and title.endswith(" - " + media):
            title = title[: -len(media) - 3].rstrip()
        out.append(make_candidate(SOURCE, title, link, raw={
            "publisher": media, "pubDate": (item.findtext("pubDate") or "").strip(),
            "title_patterns": title_patterns(title)}))
    return out


def collect(urls: Optional[List[str]] = None, fetch: Optional[Fetcher] = None, **_) -> Result:
    if urls is None:
        env = load_env().get("NEWS_RSS_URLS", "")
        urls = [u.strip() for u in env.split(",") if u.strip()] or DEFAULT_URLS
    fetch = fetch or http_fetch
    cands: List[dict] = []
    errors = []
    for u in urls:
        try:
            cands += parse_rss(fetch(u))
        except Exception as e:  # 한 피드가 실패해도 나머지는 계속
            errors.append(f"{u}: {type(e).__name__}")
    if not cands and errors:
        return [], "RSS 수집 실패 (" + "; ".join(errors) + ")"
    return cands, None
