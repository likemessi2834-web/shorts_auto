"""
레퍼런스 수집기 (T-055). YouTube Data API v3 + SQLite(download/data/shorts_db.sqlite).

한 줄 실행(손으로, 예약 수집은 2026-12-08 중단):  python download/collector.py --run-all
  = 채널 발굴(--discover) -> 채널별 수집(쇼츠 180초 이하 + 롱폼) -> 일일 스냅숏(--daily) -> 요약 로그

명령
  --run-all                 발굴 -> 수집 -> 스냅숏 -> data/logs/collect_YYYYMMDD.log 요약
  --discover [--max-new N]  키워드 검색으로 새 채널 발굴·편입(월요일은 키워드 전부, 다른 날은 일부 순환)
  --add-channel <URL|@핸들> [--seed]   채널을 바로 편입하고 수집
  --daily                   등록된 영상·채널의 오늘 수치를 daily_stats / channel_daily에 저장

원칙
- 같은 날 다시 실행해도 안전: 영상·채널은 중복 없이, 일일 수치는 그날 1행을 덮어쓴다.
- 학습한 영상(learning/samples/*.md)의 view_count·outlier_ratio는 덮어쓰지 않는다. 새 수치는 daily_stats에 쌓인다.
- 쇼핑/일반 분류는 C-05(설명란·고정댓글 칸) 하나만 쓴다(classify_c05). CLIPY도 이 함수를 가져다 쓴다.
- API 키는 .env의 YOUTUBE_API_KEY. 출력·기록하지 않는다.
"""

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from db import get_connection, init_db

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"
SAMPLES_DIR = ROOT_DIR / "learning" / "samples"
KEYWORDS_PATH = ROOT_DIR / "download" / "data" / "discover_keywords.json"
RULES_PATH = ROOT_DIR / "download" / "data" / "channel_rules.json"   # 채널 제외 목록 + 조회수 상한 필터 채널 (T-055b)
LOG_DIR = ROOT_DIR / "download" / "data" / "logs"

# ---- 상한·기준 (AG-20, T-055) ----
DAILY_UNIT_LIMIT = 8_000        # 하루 전체 API 유닛 상한 (같은 날 여러 번 실행해도 합산)
DAILY_SEARCH_LIMIT = 30         # 하루 검색 횟수 상한 (1회 = 100유닛 -> 3,000유닛)
SHORT_MAX_SEC = 180             # 쇼츠 = 180초 이하, 그 위는 롱폼
STORE_MIN_VIEWS = 500_000       # 이 이상이면 저장
STORE_OUTLIER_VIEWS, STORE_OUTLIER_RATIO = 100_000, 2.0   # 또는 10만+ 이면서 채널 평균의 2배+
JOIN_MIN_MAX_VIEWS_30D = 500_000  # 편입: 최근 30일 안에 50만+ 영상 1개 이상
JOIN_MIN_AVG_VIEWS = 50_000       # 또는 평균 조회수 5만+ (같은 종류 영상 3개 이상 기준)
HIGH_VIEWS_ONLY_MIN = 1_000_000   # high_views_only 채널은 이 조회수 이상만 저장 (T-055b)
MAX_NEW_WEEKDAY, MAX_NEW_MONDAY = 3, 5   # 한 번에 편입하는 새 채널 상한
MAX_EVAL_CANDIDATES = 80        # 검색에서 나온 새 채널 중 평가할 최대 수
WEEKDAY_KEYWORDS = 6            # 월요일 아닌 날 쓰는 키워드 수(날짜로 순환)

DEFAULT_KEYWORDS = [
    "쿠팡 꿀템", "신기한 제품", "품절 대란 템", "다이소 꿀템", "자취 꿀템", "발명품",
    "생활용품 추천", "살림템 추천", "주방 꿀템", "인테리어 꿀템", "알리 꿀템", "이거 모르면 손해",
]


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


# ---------------------------------------------------------------- 쇼핑 판정 (C-05, 정본)
# 설명란 또는 고정댓글 칸에 쇼핑 링크·구매 안내·수수료 고지 문구가 있으면 SHOP. learning/samples/_measure 40개와 40/40 일치.
# 2026-11-20 보정(T-084 테크 카드, 사용자 승인): "스티커"는 구매 안내 꼴일 때만("스티커 클릭", "노란 스티커", "영상 속 스티커에 있어요" 등),
# "구독" 줄의 주소(예: 구독 단축 링크 goo.gl)는 쇼핑 링크로 세지 않는다. _measure 67개 판정 그대로, DB 34편이 SHOP → GENERAL.
C05_WORDS = ["링크", "쿠팡", "제휴", "수수료", "파트너스", "좌측이미지", "이미지 클릭", "이미지클릭",
             "구매 가능", "구매가능", "구매하", "구매 링크"]
SOCIAL = ["youtube.com", "youtu.be", "instagram.com", "tiktok.com", "facebook.com", "twitter.com", "x.com",
          "threads.net", "discord.gg", "chzzk", "soop", "twitch", "cafe.naver.com"]
_URL_RE = r"https?://[^\s)\]>\"']+"


def extract_urls(text: str) -> List[str]:
    """SNS·멤버십 링크를 뺀 주소 목록."""
    return [u for u in re.findall(_URL_RE, text or "") if not any(s in u.lower() for s in SOCIAL)]


_STICKER_RE = re.compile(r"스티커.{0,15}(클릭|누르|눌러|터치|확인)|(노란|쇼핑|상품|왼쪽|좌측|하단|화면|영상).{0,8}스티커|스티커에\s*있")


def _evidence(text: str) -> List[str]:
    hits = [w for w in C05_WORDS if w in text]
    if _STICKER_RE.search(text or ""):
        hits.append("스티커(구매 안내)")
    if [u for line in (text or "").split("\n") if "구독" not in line for u in extract_urls(line)]:
        hits.append("쇼핑 링크 주소")
    return hits


def classify_c05(desc: str, pinned: str) -> Tuple[str, str]:
    """(SHOP/GENERAL, 근거 문장). 고정댓글 칸에는 일반 상위 댓글이 섞여 있을 수 있다(OQ-10)."""
    d, p = _evidence(desc or ""), _evidence(pinned or "")
    if not d and not p:
        return "GENERAL", "설명란·고정댓글 칸에 링크·구매 안내 문구 없음"
    parts = []
    if d:
        parts.append("설명란: " + ", ".join(d))
    if p:
        parts.append("고정댓글 칸: " + ", ".join(p) + " (일반 댓글 섞임 가능)")
    return "SHOP", " / ".join(parts)


def fetch_top_comment(video_id: str, api_key: str) -> str:
    """상위 댓글 3개(1유닛). 고정댓글 후보 — 유튜브 API는 고정 여부를 알려주지 않는다(OQ-10)."""
    data = yt_api_get("commentThreads", {"part": "snippet", "videoId": video_id, "maxResults": "3",
                                         "order": "relevance", "textFormat": "plainText"}, api_key)
    if not data or "items" not in data:
        return ""
    out = []
    for item in data.get("items", []):
        txt = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {}).get("textDisplay", "")
        if txt:
            out.append(txt)
    return "\n---\n".join(out)


def learned_ids() -> set:
    return {p.stem for p in SAMPLES_DIR.glob("*.md")} if SAMPLES_DIR.exists() else set()


# ---------------------------------------------------------------- 채널 규칙 (T-055b)
def load_rules() -> Dict[str, Dict]:
    """download/data/channel_rules.json: {"excluded": {채널ID: 사유}, "high_views_only": {채널ID: 사유}}. 없으면 빈 규칙."""
    try:
        d = json.loads(RULES_PATH.read_text(encoding="utf-8-sig"))
    except Exception:
        d = {}
    return {"excluded": dict(d.get("excluded") or {}), "high_views_only": dict(d.get("high_views_only") or {})}


# ---------------------------------------------------------------- 채널 수집
def fetch_recent_videos(uploads_playlist_id: str, api_key: str, max_pages: int) -> List[Dict]:
    """업로드 목록 최근순 max_pages*50개의 상세(조회수·길이·설명). 비용: 페이지당 playlistItems 1 + videos 1유닛."""
    video_ids, token = [], None
    for _ in range(max_pages):
        params = {"part": "contentDetails", "playlistId": uploads_playlist_id, "maxResults": "50"}
        if token:
            params["pageToken"] = token
        pl = yt_api_get("playlistItems", params, api_key)
        if not pl or "items" not in pl:
            break
        video_ids += [it["contentDetails"]["videoId"] for it in pl["items"] if it.get("contentDetails", {}).get("videoId")]
        token = pl.get("nextPageToken")
        if not token:
            break
    out = []
    for i in range(0, len(video_ids), 50):
        v_data = yt_api_get("videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(video_ids[i:i + 50])}, api_key)
        if not v_data or "items" not in v_data:
            continue
        for v in v_data["items"]:
            dur = parse_iso8601_duration(v.get("contentDetails", {}).get("duration", ""))
            if dur <= 0:  # 예약·라이브 대기
                continue
            st = v.get("statistics", {})
            out.append({
                "video_id": v["id"], "title": v["snippet"]["title"],
                "description": v["snippet"].get("description", ""),
                "published_at": v["snippet"].get("publishedAt", ""),
                "duration_sec": dur, "kind": "SHORT" if dur <= SHORT_MAX_SEC else "LONG",
                "view_count": int(st.get("viewCount", 0)), "like_count": int(st.get("likeCount", 0)),
                "comment_count": int(st.get("commentCount", 0)),
            })
    return out


def _avg(vals: List[int]) -> int:
    return int(sum(vals) / len(vals)) if vals else 0


STATS = {"new_videos": 0, "new_channels": 0}


def scan_channel_via_api(channel_id: str, api_key: str, is_seed: bool = True, max_pages: int = 2,
                         added_via: Optional[str] = None) -> int:
    """
    채널 하나를 수집한다(쇼츠 + 롱폼). 저장 기준: 조회수 50만+ 또는 (10만+ 이면서 같은 종류 채널 평균의 2배+).
    돌려주는 값 = 저장·갱신한 영상 수. 새로 넣은 영상 수는 STATS["new_videos"]에 쌓인다.
    - 학습한 영상의 view_count·outlier_ratio는 덮어쓰지 않는다.
    - 저장된 영상의 오늘 수치는 daily_stats에 넣는다(같은 날 재실행 시 덮어씀).
    """
    ch_data = yt_api_get("channels", {"part": "snippet,contentDetails,statistics", "id": channel_id}, api_key)
    if not ch_data or not ch_data.get("items"):
        say(f"[SKIP] 채널을 찾을 수 없음: {channel_id}")
        return 0
    ch = ch_data["items"][0]
    rules = load_rules()
    if channel_id in rules["excluded"]:
        say(f"[SKIP] 제외 목록 채널: {ch['snippet']['title']} ({channel_id}) - {rules['excluded'][channel_id]}")
        return 0
    hv_only = channel_id in rules["high_views_only"]
    title = ch["snippet"]["title"]
    handle = ch["snippet"].get("customUrl", "")
    country = ch["snippet"].get("country", "")
    subs = int(ch["statistics"].get("subscriberCount", 0))
    videos = fetch_recent_videos(ch["contentDetails"]["relatedPlaylists"]["uploads"], api_key, max_pages)

    avg_short = _avg([v["view_count"] for v in videos if v["kind"] == "SHORT"])
    avg_long = _avg([v["view_count"] for v in videos if v["kind"] == "LONG"])
    avg_first = avg_short or avg_long
    now_iso, today = kst_now().isoformat(timespec="seconds"), kst_now().strftime("%Y-%m-%d")

    conn = get_connection()
    is_new_channel = conn.execute("SELECT 1 FROM channels WHERE channel_id=?", (channel_id,)).fetchone() is None
    # avg_views(C-06 배수 기준)는 처음 넣을 때만 정한다. 이후 값은 avg_views_short/long에 갱신.
    conn.execute(
        """
        INSERT INTO channels (channel_id, title, handle, subscriber_count, avg_views, is_seed, last_scanned_at,
                              added_via, added_at, country, avg_views_short, avg_views_long)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(channel_id) DO UPDATE SET
            title=excluded.title, handle=excluded.handle, subscriber_count=excluded.subscriber_count,
            last_scanned_at=excluded.last_scanned_at, country=excluded.country,
            avg_views_short=excluded.avg_views_short, avg_views_long=excluded.avg_views_long
        """,
        (channel_id, title, handle, subs, avg_first, 1 if is_seed else 0, now_iso,
         added_via or ("seed" if is_seed else "unknown"), now_iso, country, avg_short, avg_long),
    )
    if is_new_channel:
        STATS["new_channels"] += 1
    existing = {r["video_id"] for r in conn.execute("SELECT video_id FROM reference_shorts WHERE channel_id=?", (channel_id,))}
    learned = learned_ids()

    saved = new_cnt = 0
    for v in videos:
        avg = avg_short if v["kind"] == "SHORT" else avg_long
        ratio = round(v["view_count"] / max(avg, 1), 2)
        vid = v["video_id"]
        if vid in existing:
            if vid not in learned:
                conn.execute("UPDATE reference_shorts SET view_count=?, like_count=?, comment_count=?, outlier_ratio=?, video_kind=? WHERE video_id=?",
                             (v["view_count"], v["like_count"], v["comment_count"], ratio, v["kind"], vid))
            saved += 1
        elif (v["view_count"] >= HIGH_VIEWS_ONLY_MIN if hv_only else
              v["view_count"] >= STORE_MIN_VIEWS or (v["view_count"] >= STORE_OUTLIER_VIEWS and ratio >= STORE_OUTLIER_RATIO)):
            pinned = ""
            cat, _ = classify_c05(v["description"], "")
            if cat == "GENERAL" and v["comment_count"] > 0:
                pinned = fetch_top_comment(vid, api_key)
                cat, _ = classify_c05(v["description"], pinned)
            links = (extract_urls(f"{v['description']}\n{pinned}") + _evidence(f"{v['description']}\n{pinned}"))[:10]
            conn.execute(
                """
                INSERT INTO reference_shorts (video_id, channel_id, title, description, pinned_comment, view_count, like_count,
                    comment_count, duration_sec, published_at, category_type, affiliate_links_json, outlier_ratio, video_kind)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (vid, channel_id, v["title"], v["description"], pinned, v["view_count"], v["like_count"], v["comment_count"],
                 v["duration_sec"], v["published_at"], cat, json.dumps(links, ensure_ascii=False), ratio, v["kind"]),
            )
            saved += 1
            new_cnt += 1
        else:
            continue
        conn.execute("INSERT OR REPLACE INTO daily_stats (video_id, date_kst, views, likes, comments, collected_at) VALUES (?,?,?,?,?,?)",
                     (vid, today, v["view_count"], v["like_count"], v["comment_count"], now_iso))
    conn.commit()
    conn.close()
    STATS["new_videos"] += new_cnt
    n_s, n_l = sum(v["kind"] == "SHORT" for v in videos), sum(v["kind"] == "LONG" for v in videos)
    say(f"[SCAN] {title} ({handle}) 구독자 {subs:,} | 최근 {len(videos)}개(쇼츠 {n_s}·롱폼 {n_l}) 평균 {avg_short:,}/{avg_long:,} | 새 영상 {new_cnt}, 저장·갱신 {saved}")
    return saved


# ---------------------------------------------------------------- 채널 직접 추가
def resolve_channel_id(ref: str, api_key: str) -> Optional[str]:
    """URL(/channel/UC…, /@핸들) 또는 @핸들 또는 UC… 채널 ID -> 채널 ID."""
    ref = urllib.parse.unquote(ref.strip())
    m = re.search(r"(UC[\w-]{22})", ref)
    if m and ("/channel/" in ref or ref.startswith("UC")):
        return m.group(1)
    m = re.search(r"@([^/?#\s]+)", ref)
    handle = m.group(1) if m else ref.lstrip("@")
    data = yt_api_get("channels", {"part": "id", "forHandle": "@" + handle}, api_key)
    items = (data or {}).get("items") or []
    return items[0]["id"] if items else None


def add_channel(ref: str, api_key: str, seed: bool = False) -> Optional[str]:
    cid = resolve_channel_id(ref, api_key)
    if not cid:
        say(f"[ADD] 채널을 찾지 못함: {ref}")
        return None
    if cid in load_rules()["excluded"]:
        say(f"[ADD] 제외 목록 채널이라 편입하지 않음: {cid} - {load_rules()['excluded'][cid]}")
        return None
    conn = get_connection()
    exists = conn.execute("SELECT title FROM channels WHERE channel_id=?", (cid,)).fetchone()
    conn.close()
    if exists:
        say(f"[ADD] 이미 있는 채널: {exists['title']} ({cid})")
        return cid
    scan_channel_via_api(cid, api_key, is_seed=seed, max_pages=4, added_via="seed" if seed else "link")
    return cid


# ---------------------------------------------------------------- 채널 발굴
def load_keywords() -> List[str]:
    if not KEYWORDS_PATH.exists():
        KEYWORDS_PATH.parent.mkdir(parents=True, exist_ok=True)
        KEYWORDS_PATH.write_text(json.dumps({"keywords": DEFAULT_KEYWORDS}, ensure_ascii=False, indent=2), encoding="utf-8")
    return json.loads(KEYWORDS_PATH.read_text(encoding="utf-8"))["keywords"]


def is_korean_channel(snippet: Dict, extra_titles: List[str]) -> Tuple[bool, str]:
    """한국어 채널 판정: 국가 KR + 한글 비율 10%+, 또는 국가 표시 없음 + 한글 비율 30%+ (채널 제목·설명·검색에 걸린 영상 제목 기준)."""
    text = f"{snippet.get('title', '')} {snippet.get('description', '')} " + " ".join(extra_titles)
    r, country = hangul_ratio(text), snippet.get("country", "")
    if country == "KR" and r >= 0.1:
        return True, f"국가 KR·한글 {r:.0%}"
    if not country and r >= 0.3:
        return True, f"국가 표시 없음·한글 {r:.0%}"
    return False, f"국가 {country or '없음'}·한글 {r:.0%}"


def find_candidates(api_key: str, keywords: List[str]) -> List[Dict]:
    """키워드 검색(최근 30일·쇼츠·조회수순) -> 새 채널 -> 한국어 판정 -> 업로드 50개로 편입 기준 판정. 편입은 하지 않는다."""
    conn = get_connection()
    existing = {r["channel_id"] for r in conn.execute("SELECT channel_id FROM channels")}
    conn.close()
    existing |= set(load_rules()["excluded"])   # 제외 채널은 후보에서 뺀다
    after = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    found: Dict[str, Dict] = {}
    for kw in keywords:
        if _USE["base_searches"] + _USE["searches"] >= DAILY_SEARCH_LIMIT:
            say(f"[DISCOVER] 하루 검색 상한 {DAILY_SEARCH_LIMIT}회에 닿아 검색 중단")
            break
        s = yt_api_get("search", {"part": "snippet", "q": kw, "type": "video", "videoDuration": "short", "order": "viewCount",
                                  "publishedAfter": after, "regionCode": "KR", "relevanceLanguage": "ko", "maxResults": "50"}, api_key)
        n = 0
        for it in (s or {}).get("items", []):
            cid = it.get("snippet", {}).get("channelId")
            if cid and cid not in existing:
                d = found.setdefault(cid, {"kw": kw, "titles": [], "hits": 0})
                d["hits"] += 1
                d["titles"].append(it["snippet"].get("title", ""))
                n += 1
        say(f"[DISCOVER] 검색 '{kw}' -> 새 채널 후보 영상 {n}개")
    say(f"[DISCOVER] 새 채널 후보 {len(found)}개")
    order = sorted(found, key=lambda c: -found[c]["hits"])[:MAX_EVAL_CANDIDATES]

    cands = []
    kr_ok = []
    for i in range(0, len(order), 50):
        data = yt_api_get("channels", {"part": "snippet,statistics,contentDetails", "id": ",".join(order[i:i + 50])}, api_key)
        for ch in (data or {}).get("items", []):
            ok, why = is_korean_channel(ch["snippet"], found[ch["id"]]["titles"])
            if ok:
                kr_ok.append((ch, why))
    say(f"[DISCOVER] 한국어 채널 판정 통과 {len(kr_ok)}/{len(order)}")
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    for ch, why in kr_ok:
        vids = fetch_recent_videos(ch["contentDetails"]["relatedPlaylists"]["uploads"], api_key, 1)
        recent = [v for v in vids if (parse_utc(v["published_at"]) or cutoff) >= cutoff]
        max30 = max([v["view_count"] for v in recent], default=0)
        sh = [v["view_count"] for v in vids if v["kind"] == "SHORT"]
        lo = [v["view_count"] for v in vids if v["kind"] == "LONG"]
        avg_s, avg_l = (_avg(sh) if len(sh) >= 3 else 0), (_avg(lo) if len(lo) >= 3 else 0)
        reasons = []
        if max30 >= JOIN_MIN_MAX_VIEWS_30D:
            reasons.append(f"30일 내 {max30:,}회 영상")
        if max(avg_s, avg_l) >= JOIN_MIN_AVG_VIEWS:
            reasons.append(f"평균 {max(avg_s, avg_l):,}회")
        if reasons:
            cands.append({"channel_id": ch["id"], "title": ch["snippet"]["title"], "handle": ch["snippet"].get("customUrl", ""),
                          "subscriber_count": int(ch["statistics"].get("subscriberCount", 0)), "avg_views": max(avg_s, avg_l),
                          "max_views_30d": max30, "country_check": why, "keyword": found[ch["id"]]["kw"],
                          "reason": " + ".join(reasons)})
    cands.sort(key=lambda c: (-c["max_views_30d"], -c["avg_views"]))
    say(f"[DISCOVER] 편입 기준 통과 {len(cands)}개")
    return cands


def discover_channels(api_key: str, max_new: Optional[int] = None) -> List[Dict]:
    """월요일: 키워드 전부·최대 5개, 그 외: 날짜로 순환한 6개 키워드·최대 3개. 후보가 없으면 로그만 남긴다."""
    monday = kst_now().weekday() == 0
    kws = load_keywords()
    if not monday and len(kws) > WEEKDAY_KEYWORDS:
        start = (kst_now().timetuple().tm_yday * WEEKDAY_KEYWORDS) % len(kws)
        kws = [kws[(start + i) % len(kws)] for i in range(WEEKDAY_KEYWORDS)]
    cap = max_new if max_new is not None else (MAX_NEW_MONDAY if monday else MAX_NEW_WEEKDAY)
    say(f"[DISCOVER] {'월요일' if monday else '평일'} 모드 · 키워드 {len(kws)}개 · 최대 {cap}개 편입")
    added = []
    for c in find_candidates(api_key, kws)[:cap]:
        scan_channel_via_api(c["channel_id"], api_key, is_seed=False, max_pages=4, added_via=f"keyword:{c['keyword']}")
        added.append(c)
        say(f"[DISCOVER] 편입: {c['title']} ({c['handle']}) 구독자 {c['subscriber_count']:,} | {c['reason']} | 한국어: {c['country_check']} | 검색어: {c['keyword']}")
    if not added:
        say("[DISCOVER] 편입할 채널 없음")
    return added


# ---------------------------------------------------------------- 일일 스냅숏
def run_daily_snapshot() -> Dict[str, int]:
    """
    등록된 영상·채널의 현재 수치를 daily_stats / channel_daily에 하루 1행으로 쌓는다(같은 날 재실행하면 덮어씀).
    비용: channels.list 50개당 1유닛 + videos.list 50개당 1유닛. reference_shorts / channels의 기존 값은 갱신하지 않는다.
    """
    init_db()
    api_key = load_env().get("YOUTUBE_API_KEY", "")
    if not api_key:
        raise RuntimeError("YOUTUBE_API_KEY is missing in .env")
    date_kst, stamp = kst_now().strftime("%Y-%m-%d"), kst_now().isoformat(timespec="seconds")
    u0, errors = units_today(), 0
    conn = get_connection()
    ch_ids = [r["channel_id"] for r in conn.execute("SELECT channel_id FROM channels")]
    vid_ids = [r["video_id"] for r in conn.execute("SELECT video_id FROM reference_shorts")]
    ch_saved = v_saved = 0
    for i in range(0, len(ch_ids), 50):
        data = yt_api_get("channels", {"part": "statistics", "id": ",".join(ch_ids[i:i + 50])}, api_key)
        if not data:
            errors += 1
            continue
        for it in data.get("items", []):
            st = it.get("statistics", {})
            subs = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0))
            conn.execute("INSERT OR REPLACE INTO channel_daily (channel_id, date_kst, subscribers, collected_at) VALUES (?,?,?,?)",
                         (it["id"], date_kst, subs, stamp))
            ch_saved += 1
    for i in range(0, len(vid_ids), 50):
        data = yt_api_get("videos", {"part": "statistics", "id": ",".join(vid_ids[i:i + 50])}, api_key)
        if not data:
            errors += 1
            continue
        for it in data.get("items", []):
            st = it.get("statistics", {})
            conn.execute("INSERT OR REPLACE INTO daily_stats (video_id, date_kst, views, likes, comments, collected_at) VALUES (?,?,?,?,?,?)",
                         (it["id"], date_kst, int(st.get("viewCount", 0)),
                          int(st["likeCount"]) if "likeCount" in st else None,
                          int(st["commentCount"]) if "commentCount" in st else None, stamp))
            v_saved += 1
    conn.commit()
    conn.close()
    units = units_today() - u0
    say(f"[DAILY {date_kst}] 영상 {v_saved}/{len(vid_ids)} · 채널 {ch_saved}/{len(ch_ids)} 저장 | "
        f"응답 없음(삭제·비공개 가능) 영상 {len(vid_ids) - v_saved}, 채널 {len(ch_ids) - ch_saved} | 오류 {errors} | API {units}유닛")
    return {"videos": v_saved, "channels": ch_saved, "units": units, "errors": errors,
            "missing_videos": len(vid_ids) - v_saved, "missing_channels": len(ch_ids) - ch_saved}


# ---------------------------------------------------------------- 한 줄 실행
def run_all(max_new: Optional[int] = None) -> None:
    global _LOGFILE
    init_db()
    api_key = load_env().get("YOUTUBE_API_KEY", "")
    if not api_key:
        raise RuntimeError("YOUTUBE_API_KEY is missing in .env")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _LOGFILE = LOG_DIR / f"collect_{kst_now().strftime('%Y%m%d')}.log"
    t0 = time.time()
    _load_usage_base()
    say(f"=== 수집 시작 {kst_now().strftime('%Y-%m-%d %H:%M')} (KST) · 오늘 이미 쓴 API {_USE['base_units']:,}유닛 ===")
    stopped = ""
    try:
        try:
            discover_channels(api_key, max_new)
            conn = get_connection()
            rows = conn.execute("SELECT channel_id FROM channels ORDER BY added_at").fetchall()
            conn.close()
            scanned_today = set()  # 방금 편입한 채널은 이미 수집했으므로 건너뛴다
            conn = get_connection()
            for r in conn.execute("SELECT channel_id FROM channels WHERE last_scanned_at >= ?", (kst_now().strftime("%Y-%m-%dT00:00:00"),)):
                scanned_today.add(r["channel_id"])
            conn.close()
            for r in rows:
                if r["channel_id"] not in scanned_today:
                    scan_channel_via_api(r["channel_id"], api_key, is_seed=False, max_pages=2)
        except QuotaStop as e:
            stopped = str(e)
            say(f"[STOP] {stopped}")
        run_daily_snapshot()
    except QuotaStop as e:
        stopped = stopped or str(e)
        say(f"[STOP] {e}")
    finally:
        used = _USE["units"]
        _flush_usage()
        conn = get_connection()
        n_ch = conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
        n_v = conn.execute("SELECT COUNT(*) FROM reference_shorts").fetchone()[0]
        conn.close()
        say(f"=== 요약 | 새 채널 {STATS['new_channels']} · 새 영상 {STATS['new_videos']} | 이번 실행 API {used:,}유닛 "
            f"(오늘 합계 {_USE['base_units']:,}/{DAILY_UNIT_LIMIT:,}, 검색 {_USE['base_searches']}/{DAILY_SEARCH_LIMIT}) | "
            f"걸린 시간 {time.time() - t0:.0f}초 | 전체 채널 {n_ch} · 영상 {n_v}" + (f" | 중단: {stopped}" if stopped else "") + " ===")


def _arg(flag: str) -> Optional[str]:
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv and sys.argv.index(flag) + 1 < len(sys.argv) else None


def main() -> None:
    global _LOGFILE
    args = sys.argv[1:]
    if "--run-all" in args:
        mn = _arg("--max-new")
        run_all(int(mn) if mn else None)
        return
    init_db()
    api_key = load_env().get("YOUTUBE_API_KEY", "")
    if not api_key:
        raise RuntimeError("YOUTUBE_API_KEY is missing in .env")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _LOGFILE = LOG_DIR / f"collect_{kst_now().strftime('%Y%m%d')}.log"
    t0 = time.time()
    _load_usage_base()
    try:
        if "--add-channel" in args:
            add_channel(_arg("--add-channel") or "", api_key, seed="--seed" in args)
        elif "--discover" in args:
            mn = _arg("--max-new")
            discover_channels(api_key, int(mn) if mn else None)
        elif "--daily" in args:
            run_daily_snapshot()
        else:
            print(__doc__)
            return
    except QuotaStop as e:
        say(f"[STOP] {e}")
    finally:
        used = _USE["units"]
        _flush_usage()
        say(f"=== 끝 | 새 채널 {STATS['new_channels']} · 새 영상 {STATS['new_videos']} | API {used:,}유닛 "
            f"(오늘 합계 {_USE['base_units']:,}/{DAILY_UNIT_LIMIT:,}) | {time.time() - t0:.0f}초 ===")


if __name__ == "__main__":
    main()
