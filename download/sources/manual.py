"""수동 투입(FR-02 서브): 롱폼 URL / 기사 URL / 자유 명령 한 줄 -> 후보."""
import re
from urllib.parse import urlparse

from .common import make_candidate

SOURCE = "manual"
_YT = ("youtube.com", "youtu.be", "www.youtube.com", "m.youtube.com")


def from_input(text: str) -> dict:
    text = text.strip()
    if not text:
        raise ValueError("빈 입력")
    if re.match(r"^https?://\S+$", text):
        host = urlparse(text).netloc.lower()
        kind = "video_url" if host in _YT else "article_url"
        # 제목은 나중에 채운다(기사 본문/yt-dlp 정보 확인 후). 지금은 URL을 임시 제목으로 쓴다.
        return make_candidate(SOURCE, text, text, keywords=[], raw={"kind": kind, "needs_title": True})
    return make_candidate(SOURCE, text, "", raw={"kind": "command"})
