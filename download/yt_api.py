"""YouTube Data API 공용 도구: .env, KST 시간, 로그(say), API 사용량·하루 상한, API 호출, 파싱 도우미.

collector.py(수집기)와 channel_scan.py(채널 수집)가 같이 쓴다. 공유 상태(_USE, _LOGFILE)는 이 모듈에만 둔다.
_LOGFILE은 다시 대입되므로 바깥에서는 `yt_api._LOGFILE = ...`로만 바꾼다(from import 금지).
_USE는 dict를 제자리에서만 바꾸므로(update·증감) from import로 가져가도 같은 객체다.
"""

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from db import get_connection

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"

DAILY_UNIT_LIMIT = 8_000        # 하루 전체 API 유닛 상한 (같은 날 여러 번 실행해도 합산)


class QuotaStop(Exception):
    """하루 API 상한에 닿았다."""


# ---------------------------------------------------------------- 공용 도구
def load_env() -> Dict[str, str]:
    env = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    # 클라우드 예약(DEC-040)에는 .env가 없으므로 환경 변수로 받은 키를 쓴다.
    import os
    for k in ("YOUTUBE_API_KEY",):
        if not env.get(k) and os.environ.get(k):
            env[k] = os.environ[k]
    return env


KST = timezone(timedelta(hours=9))


def kst_now() -> datetime:
    return datetime.now(KST)


_LOGFILE: Optional[Path] = None


def say(msg: str) -> None:
    print(msg, flush=True)
    if _LOGFILE:
        with _LOGFILE.open("a", encoding="utf-8") as f:
            f.write(f"{kst_now().strftime('%H:%M:%S')} {msg}\n")


# API 사용량: 이번 실행 몫(units, searches) + 오늘 이미 쓴 몫(base_*)
_USE = {"units": 0, "searches": 0, "base_units": 0, "base_searches": 0}


def _load_usage_base() -> None:
    conn = get_connection()
    row = conn.execute("SELECT units, searches FROM api_usage WHERE date_kst=?", (kst_now().strftime("%Y-%m-%d"),)).fetchone()
    conn.close()
    _USE.update(units=0, searches=0, base_units=row["units"] if row else 0, base_searches=row["searches"] if row else 0)


def _flush_usage() -> None:
    if not (_USE["units"] or _USE["searches"]):
        return
    conn = get_connection()
    conn.execute(
        "INSERT INTO api_usage (date_kst, units, searches) VALUES (?,?,?) "
        "ON CONFLICT(date_kst) DO UPDATE SET units=units+excluded.units, searches=searches+excluded.searches",
        (kst_now().strftime("%Y-%m-%d"), _USE["units"], _USE["searches"]),
    )
    conn.commit()
    conn.close()
    _USE["base_units"] += _USE["units"]
    _USE["base_searches"] += _USE["searches"]
    _USE["units"] = _USE["searches"] = 0


def units_today() -> int:
    return _USE["base_units"] + _USE["units"]


def yt_api_get(endpoint: str, params: Dict[str, str], api_key: str) -> Optional[Dict]:
    cost = 100 if endpoint == "search" else 1
    if units_today() + cost > DAILY_UNIT_LIMIT:
        raise QuotaStop(f"하루 API 상한 {DAILY_UNIT_LIMIT:,}유닛에 닿아 멈춤")
    _USE["units"] += cost
    if endpoint == "search":
        _USE["searches"] += 1
    params = dict(params, key=api_key)
    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{urllib.parse.urlencode(params)}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        # 오류 문구에 키가 섞이지 않게 URL은 찍지 않는다
        say(f"[WARN] YouTube API 오류 {endpoint}: {type(e).__name__} {str(e)[:80]}")
        return None


def parse_iso8601_duration(duration_str: str) -> float:
    if not duration_str:
        return 0.0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$", duration_str)
    if not m:
        return 0.0
    return float(m.group(1) or 0) * 3600 + float(m.group(2) or 0) * 60 + float(m.group(3) or 0)


def parse_utc(s: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def hangul_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "가" <= c <= "힣") / len(letters)


# ---------------------------------------------------------------- 링크 추출
SOCIAL = ["youtube.com", "youtu.be", "instagram.com", "tiktok.com", "facebook.com", "twitter.com", "x.com",
          "threads.net", "discord.gg", "chzzk", "soop", "twitch", "cafe.naver.com"]
_URL_RE = r"https?://[^\s)\]>\"']+"


def extract_urls(text: str) -> List[str]:
    """SNS·멤버십 링크를 뺀 주소 목록."""
    return [u for u in re.findall(_URL_RE, text or "") if not any(s in u.lower() for s in SOCIAL)]

