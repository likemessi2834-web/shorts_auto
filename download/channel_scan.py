"""채널 수집: 쇼핑 판정(C-05, 정본), 채널 규칙, 최근 영상 수집, 채널 스캔, 채널 직접 추가.

CLIPY도 classify_c05를 collector(re-export)를 통해 가져다 쓴다.
"""

import json
import re
import urllib.parse
from typing import Dict, List, Optional, Tuple

from db import get_connection
from yt_api import (ROOT_DIR, extract_urls, kst_now, parse_iso8601_duration, say, yt_api_get)

SAMPLES_DIR = ROOT_DIR / "learning" / "samples"
RULES_PATH = ROOT_DIR / "download" / "data" / "channel_rules.json"   # 채널 제외 목록 + 조회수 상한 필터 채널 (T-055b)

SHORT_MAX_SEC = 180             # 쇼츠 = 180초 이하, 그 위는 롱폼
STORE_MIN_VIEWS = 500_000       # 이 이상이면 저장
STORE_OUTLIER_VIEWS, STORE_OUTLIER_RATIO = 100_000, 2.0   # 또는 10만+ 이면서 채널 평균의 2배+
HIGH_VIEWS_ONLY_MIN = 1_000_000   # high_views_only 채널은 이 조회수 이상만 저장 (T-055b)



# ---------------------------------------------------------------- 쇼핑 판정 (C-05, 정본)
# 설명란 또는 고정댓글 칸에 쇼핑 링크·구매 안내·수수료 고지 문구가 있으면 SHOP. learning/samples/_measure 40개와 40/40 일치.
# 2026-11-20 보정(T-084 테크 카드, 사용자 승인): "스티커"는 구매 안내 꼴일 때만("스티커 클릭", "노란 스티커", "영상 속 스티커에 있어요" 등),
# "구독" 줄의 주소(예: 구독 단축 링크 goo.gl)는 쇼핑 링크로 세지 않는다. _measure 67개 판정 그대로, DB 34편이 SHOP → GENERAL.
C05_WORDS = ["링크", "쿠팡", "제휴", "수수료", "파트너스", "좌측이미지", "이미지 클릭", "이미지클릭",
             "구매 가능", "구매가능", "구매하", "구매 링크"]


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

