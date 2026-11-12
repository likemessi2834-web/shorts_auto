"""
Step 1: Seed & Expanded Channel Collector (YouTube API Quota-Saver + yt-dlp Hybrid)
- Scans the 6 seed channels and discovers related shopping/story channels.
- Uses 1-unit `playlistItems.list` and 50-video batched `videos.list` to save 99% of YouTube API quota.
- Classifies shorts into 'SHOP' (affiliate links/shopping pitch in description or pinned comment) vs 'GENERAL'.
- Stores 500k+ view shorts (and high outlier shorts) into SQLite DB (`data/shorts_db.sqlite`).
"""

import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from db import get_connection, init_db

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"
ACCOUNTS_PATH = ROOT_DIR / "config" / "accounts.json"


def load_env() -> Dict[str, str]:
    env = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


AFFILIATE_PATTERNS = [
    r"link\.coupang\.com",
    r"coupang\.com",
    r"coupa\.ng",
    r"ozip\.me",
    r"ohou\.se",
    r"s\.zigzag\.kr",
    r"zigzag\.kr",
    r"gsshop\.com",
    r"oliveyoung\.co\.kr",
    r"lotteimall\.com",
    r"bit\.ly",
    r"vo\.la",
    r"han\.gl",
    r"litt\.ly",
    r"inpock\.co\.kr",
    r"ctee\.kr",
    r"고정\s*댓글",
    r"고정댓글",
    r"프로필\s*링크",
    r"수수료를\s*제공",
    r"파트너스\s*활동",
    r"일정액의\s*수수료",
    r"제품\s*정보",
    r"구매\s*링크",
    r"상품\s*링크",
    r"제품\s*링크",
    r"하단\s*링크",
    r"링크로\s*확인",
    r"링크로\s*구매",
    r"링크로\s*구경",
    r"링크\s*걸어",
    r"링크에\s*있",
    r"클릭시\s*구매",
    r"클릭시\s*확인",
    r"클릭시\s*쿠팡",
    r"제휴사\s*버튼",
    r"좌측\s*이미지\s*클릭",
    r"제품\s*이미지\s*클릭",
    r"구매\s*가능",
    r"쿠팡",
    r"#셀럽템",
    r"#쿠팡꿀템",
    r"#살림템",
    r"#내돈내산",
]

NON_SHOP_SOCIAL_DOMAINS = [
    "youtube.com/channel/",
    "chzzk.naver.com",
    "instagram.com",
    "tiktok.com",
    "facebook.com",
    "twitter.com",
    "x.com",
    "threads.net",
    "afreecatv.com",
    "sooplive.co.kr",
    "twitch.tv",
    "cafe.naver.com",
    "discord.gg",
]


def parse_iso8601_duration(duration_str: str) -> float:
    """Converts ISO 8601 duration (e.g. PT28S, PT1M5S) to seconds."""
    if not duration_str:
        return 0.0
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$", duration_str)
    if not match:
        return 0.0
    hours = float(match.group(1) or 0)
    minutes = float(match.group(2) or 0)
    seconds = float(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def extract_urls(text: str) -> List[str]:
    if not text:
        return []
    raw_urls = re.findall(r"https?://[^\s)\]>\"']+", text)
    # Exclude pure creator social/membership links
    valid_urls = []
    for u in raw_urls:
        if not any(dom in u.lower() for dom in NON_SHOP_SOCIAL_DOMAINS):
            valid_urls.append(u)
    return valid_urls


def classify_short(title: str, description: str, pinned_comment: str) -> Tuple[str, List[str]]:
    """
    Returns ('SHOP' or 'GENERAL', list_of_affiliate_urls_or_signals).
    Based on master plan clarity rule #1:
    If description or pinned comment has affiliate links or YouTube Shopping sticker pitch -> SHOP, else GENERAL.
    """
    combined = f"{title or ''}\n{description or ''}\n{pinned_comment or ''}"
    urls = extract_urls(f"{description or ''}\n{pinned_comment or ''}")
    matched_signals = []

    for pat in AFFILIATE_PATTERNS:
        if re.search(pat, combined, re.IGNORECASE):
            matched_signals.append(pat)

    if matched_signals or urls:
        return "SHOP", (urls + matched_signals)[:10]
    return "GENERAL", []


def yt_api_get(endpoint: str, params: Dict[str, str], api_key: str) -> Optional[Dict]:
    params["key"] = api_key
    qs = urllib.parse.urlencode(params)
    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{qs}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[WARN] YouTube API error on {endpoint}: {e}")
        return None


def fetch_top_comment(video_id: str, api_key: str) -> str:
    """Fetches top/pinned comment (1 unit) to detect affiliate links in comments."""
    data = yt_api_get(
        "commentThreads",
        {
            "part": "snippet",
            "videoId": video_id,
            "maxResults": "3",
            "order": "relevance",
            "textFormat": "plainText",
        },
        api_key,
    )
    if not data or "items" not in data:
        return ""
    comments = []
    for item in data.get("items", []):
        top = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
        txt = top.get("textDisplay", "")
        if txt:
            comments.append(txt)
    return "\n---\n".join(comments)


def scan_channel_via_api(channel_id: str, api_key: str, is_seed: bool = True, max_pages: int = 5) -> int:
    """
    Scans a channel using 1-unit calls:
    1. channels.list (1 unit) -> get uploads playlist ID & subscriber count
    2. playlistItems.list (1 unit per 50 videos) -> get video IDs
    3. videos.list (1 unit per 50 videos) -> get viewCount, duration, description
    4. For videos >= 500,000 views (or top videos), fetch top comment (1 unit) to classify SHOP vs GENERAL.
    """
    ch_data = yt_api_get(
        "channels",
        {"part": "snippet,contentDetails,statistics", "id": channel_id},
        api_key,
    )
    if not ch_data or not ch_data.get("items"):
        print(f"[SKIP] Channel not found or inaccessible: {channel_id}")
        return 0

    ch_item = ch_data["items"][0]
    ch_title = ch_item["snippet"]["title"]
    ch_handle = ch_item["snippet"].get("customUrl", "")
    sub_count = int(ch_item["statistics"].get("subscriberCount", 0))
    uploads_playlist_id = ch_item["contentDetails"]["relatedPlaylists"]["uploads"]

    print(f"\n[SCAN] Channel: {ch_title} ({ch_handle} | {channel_id}) | Subs: {sub_count:,}")

    # Collect video IDs from uploads playlist (up to max_pages * 50 = 250 recent videos)
    video_ids = []
    next_page_token = None
    for _ in range(max_pages):
        pl_params = {
            "part": "contentDetails",
            "playlistId": uploads_playlist_id,
            "maxResults": "50",
        }
        if next_page_token:
            pl_params["pageToken"] = next_page_token
        pl_data = yt_api_get("playlistItems", pl_params, api_key)
        if not pl_data or "items" not in pl_data:
            break
        for it in pl_data["items"]:
            vid = it.get("contentDetails", {}).get("videoId")
            if vid:
                video_ids.append(vid)
        next_page_token = pl_data.get("nextPageToken")
        if not next_page_token:
            break

    if not video_ids:
        return 0

    # Batch query video details (50 at a time, 1 unit per batch)
    all_videos = []
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        v_data = yt_api_get(
            "videos",
            {
                "part": "snippet,contentDetails,statistics",
                "id": ",".join(batch),
            },
            api_key,
        )
        if not v_data or "items" not in v_data:
            continue
        for v in v_data["items"]:
            dur = parse_iso8601_duration(v.get("contentDetails", {}).get("duration", ""))
            # Keep Shorts (<= 180 seconds, typically <= 65 seconds)
            if 0 < dur <= 120:
                views = int(v.get("statistics", {}).get("viewCount", 0))
                likes = int(v.get("statistics", {}).get("likeCount", 0))
                comments = int(v.get("statistics", {}).get("commentCount", 0))
                all_videos.append(
                    {
                        "video_id": v["id"],
                        "title": v["snippet"]["title"],
                        "description": v["snippet"].get("description", ""),
                        "published_at": v["snippet"].get("publishedAt", ""),
                        "duration_sec": dur,
                        "view_count": views,
                        "like_count": likes,
                        "comment_count": comments,
                    }
                )

    if not all_videos:
        return 0

    avg_views = int(sum(v["view_count"] for v in all_videos) / max(len(all_videos), 1))

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO channels (channel_id, title, handle, subscriber_count, avg_views, is_seed, last_scanned_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            title=excluded.title,
            handle=excluded.handle,
            subscriber_count=excluded.subscriber_count,
            avg_views=excluded.avg_views,
            last_scanned_at=excluded.last_scanned_at
        """,
        (channel_id, ch_title, ch_handle, sub_count, avg_views, 1 if is_seed else 0, datetime.now().isoformat()),
    )

    saved_count = 0
    for v in all_videos:
        outlier_ratio = round(v["view_count"] / max(avg_views, 1), 2)
        # Store if views >= 500,000 OR strong outlier (>= 2.5x channel avg and >= 100,000 views)
        if v["view_count"] >= 500_000 or (v["view_count"] >= 100_000 and outlier_ratio >= 2.0):
            pinned_comment = ""
            # Only fetch comments if description doesn't already clearly show SHOP
            cat_from_desc, links = classify_short(v["title"], v["description"], "")
            if cat_from_desc == "GENERAL" and v["comment_count"] > 0:
                pinned_comment = fetch_top_comment(v["video_id"], api_key)
                cat_type, links = classify_short(v["title"], v["description"], pinned_comment)
            else:
                cat_type = cat_from_desc

            cur.execute(
                """
                INSERT INTO reference_shorts (
                    video_id, channel_id, title, description, pinned_comment,
                    view_count, like_count, comment_count, duration_sec,
                    published_at, category_type, affiliate_links_json, outlier_ratio
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    view_count=excluded.view_count,
                    like_count=excluded.like_count,
                    comment_count=excluded.comment_count,
                    pinned_comment=excluded.pinned_comment,
                    category_type=excluded.category_type,
                    affiliate_links_json=excluded.affiliate_links_json,
                    outlier_ratio=excluded.outlier_ratio
                """,
                (
                    v["video_id"],
                    channel_id,
                    v["title"],
                    v["description"],
                    pinned_comment,
                    v["view_count"],
                    v["like_count"],
                    v["comment_count"],
                    v["duration_sec"],
                    v["published_at"],
                    cat_type,
                    json.dumps(links, ensure_ascii=False),
                    outlier_ratio,
                ),
            )
            saved_count += 1

    conn.commit()
    conn.close()
    print(f"  -> Scanned {len(all_videos)} shorts | Avg views: {avg_views:,} | Saved high-performing shorts: {saved_count}")
    return saved_count


def expand_related_shopping_channels(api_key: str, max_new_channels: int = 8) -> List[str]:
    """
    Uses 1-2 targeted search queries to discover additional high-performing Korean shopping/story shorts channels
    so we easily exceed 30 SHOP and 30 GENERAL 500k+ shorts.
    """
    queries = [
        "#쿠팡꿀템 #살림템 쇼츠",
        "인테리어 업자 몰래 쓰는 꿀템 쇼츠",
        "발명품 비하인드 스토리 쇼츠",
    ]
    discovered_channel_ids = set()
    conn = get_connection()
    existing = {row["channel_id"] for row in conn.execute("SELECT channel_id FROM channels").fetchall()}
    conn.close()

    for q in queries:
        if len(discovered_channel_ids) >= max_new_channels:
            break
        s_data = yt_api_get(
            "search",
            {
                "part": "snippet",
                "q": q,
                "type": "video",
                "videoDuration": "short",
                "order": "viewCount",
                "regionCode": "KR",
                "relevanceLanguage": "ko",
                "maxResults": "25",
            },
            api_key,
        )
        if not s_data or "items" not in s_data:
            continue
        for item in s_data["items"]:
            ch_id = item.get("snippet", {}).get("channelId")
            if ch_id and ch_id not in existing and ch_id not in discovered_channel_ids:
                discovered_channel_ids.add(ch_id)
                if len(discovered_channel_ids) >= max_new_channels:
                    break

    return list(discovered_channel_ids)


def run_step1_collection():
    init_db()
    env = load_env()
    yt_key = env.get("YOUTUBE_API_KEY", "")
    if not yt_key:
        raise RuntimeError("YOUTUBE_API_KEY is missing in .env")

    accounts_cfg = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))
    seed_channels = accounts_cfg.get("seed_channels", [])

    print("=== [Step 1] Scanning 6 Seed Channels ===")
    total_saved = 0
    for sc in seed_channels:
        total_saved += scan_channel_via_api(sc["channel_id"], yt_key, is_seed=True, max_pages=6)

    # Check counts of SHOP vs GENERAL with >= 500k views
    conn = get_connection()
    stats = conn.execute(
        """
        SELECT category_type,
               COUNT(*) as total_cnt,
               SUM(CASE WHEN view_count >= 500000 THEN 1 ELSE 0 END) as over_500k_cnt
        FROM reference_shorts
        GROUP BY category_type
        """
    ).fetchall()
    conn.close()

    print("\n=== [Seed Scan Summary] ===")
    shop_cnt = 0
    gen_cnt = 0
    for row in stats:
        print(f"  Category: {row['category_type']} | Total Saved: {row['total_cnt']} | >=500k Views: {row['over_500k_cnt']}")
        if row["category_type"] == "SHOP":
            shop_cnt = row["total_cnt"]
        elif row["category_type"] == "GENERAL":
            gen_cnt = row["total_cnt"]

    # If either SHOP or GENERAL has fewer than 35 videos, expand via related channel discovery
    if shop_cnt < 35 or gen_cnt < 35:
        print("\n=== [Auto-Expansion] Discovering related high-view shopping/story channels ===")
        new_channels = expand_related_shopping_channels(yt_key, max_new_channels=6)
        for ch_id in new_channels:
            scan_channel_via_api(ch_id, yt_key, is_seed=False, max_pages=4)

    # Final DB report
    conn = get_connection()
    final_stats = conn.execute(
        """
        SELECT category_type,
               COUNT(*) as total_cnt,
               SUM(CASE WHEN view_count >= 500000 THEN 1 ELSE 0 END) as over_500k_cnt,
               MAX(view_count) as max_views
        FROM reference_shorts
        GROUP BY category_type
        """
    ).fetchall()
    conn.close()

    print("\n=== [Final Step 1 DB Summary] ===")
    for row in final_stats:
        print(
            f"  [{row['category_type']}] Total Saved: {row['total_cnt']} | >=500k Views: {row['over_500k_cnt']} | Max Views: {row['max_views']:,}"
        )


def run_daily_snapshot() -> Dict[str, int]:
    """
    T-052c: 등록된 채널·영상의 현재 수치를 daily_stats / channel_daily에 하루 1행으로 쌓는다.
    - 비용: channels.list 50개당 1유닛 + videos.list 50개당 1유닛 (검색 API 사용 안 함).
    - reference_shorts / channels의 기존 값(view_count, avg_views, outlier_ratio)은 갱신하지 않는다
      (학습 기록과 어긋나지 않게 고정). 현재값은 스냅숏 테이블에서 읽는다.
    - 같은 날 다시 실행하면 그 날 행을 덮어쓴다.
    """
    from datetime import timedelta, timezone

    init_db()
    api_key = load_env().get("YOUTUBE_API_KEY", "")
    if not api_key:
        raise RuntimeError("YOUTUBE_API_KEY is missing in .env")

    now_kst = datetime.now(timezone(timedelta(hours=9)))
    date_kst = now_kst.strftime("%Y-%m-%d")
    stamp = now_kst.isoformat(timespec="seconds")
    units = 0
    errors = 0

    conn = get_connection()
    ch_ids = [r["channel_id"] for r in conn.execute("SELECT channel_id FROM channels")]
    vid_ids = [r["video_id"] for r in conn.execute("SELECT video_id FROM reference_shorts")]

    ch_saved = 0
    for i in range(0, len(ch_ids), 50):
        batch = ch_ids[i : i + 50]
        data = yt_api_get("channels", {"part": "statistics", "id": ",".join(batch)}, api_key)
        units += 1
        if not data:
            errors += 1
            continue
        for it in data.get("items", []):
            st = it.get("statistics", {})
            subs = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0))
            conn.execute(
                "INSERT OR REPLACE INTO channel_daily (channel_id, date_kst, subscribers, collected_at) VALUES (?,?,?,?)",
                (it["id"], date_kst, subs, stamp),
            )
            ch_saved += 1

    v_saved = 0
    for i in range(0, len(vid_ids), 50):
        batch = vid_ids[i : i + 50]
        data = yt_api_get("videos", {"part": "statistics", "id": ",".join(batch)}, api_key)
        units += 1
        if not data:
            errors += 1
            continue
        for it in data.get("items", []):
            st = it.get("statistics", {})
            conn.execute(
                "INSERT OR REPLACE INTO daily_stats (video_id, date_kst, views, likes, comments, collected_at) VALUES (?,?,?,?,?,?)",
                (it["id"], date_kst, int(st.get("viewCount", 0)),
                 int(st["likeCount"]) if "likeCount" in st else None,
                 int(st["commentCount"]) if "commentCount" in st else None, stamp),
            )
            v_saved += 1
    conn.commit()
    conn.close()

    missing_v = len(vid_ids) - v_saved
    missing_c = len(ch_ids) - ch_saved
    print(f"[DAILY {date_kst}] 영상 {v_saved}/{len(vid_ids)} · 채널 {ch_saved}/{len(ch_ids)} 저장 | "
          f"응답 없음(삭제·비공개 가능) 영상 {missing_v}, 채널 {missing_c} | 오류 {errors} | API 사용 {units}유닛")
    return {"videos": v_saved, "channels": ch_saved, "units": units, "errors": errors,
            "missing_videos": missing_v, "missing_channels": missing_c}


if __name__ == "__main__":
    import sys

    if "--daily" in sys.argv:
        run_daily_snapshot()
    else:
        run_step1_collection()
