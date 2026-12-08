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
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import yt_api
from db import get_connection, init_db
# 예전 이름을 collector에서 그대로 쓸 수 있게 다시 내보낸다(yt_outlier_scout.py, CLIPY가 `import collector`로 사용).
from yt_api import (DAILY_UNIT_LIMIT, ENV_PATH, KST, ROOT_DIR, QuotaStop, _USE, _flush_usage, _load_usage_base,  # noqa: F401
                    extract_urls, hangul_ratio, kst_now, load_env, parse_iso8601_duration, parse_utc, say,
                    units_today, yt_api_get)
from channel_scan import (C05_WORDS, HIGH_VIEWS_ONLY_MIN, RULES_PATH, SAMPLES_DIR, SHORT_MAX_SEC, STATS,  # noqa: F401
                          STORE_MIN_VIEWS, STORE_OUTLIER_RATIO, STORE_OUTLIER_VIEWS, _avg, _evidence, add_channel,
                          classify_c05, fetch_recent_videos, fetch_top_comment, learned_ids, load_rules,
                          resolve_channel_id, scan_channel_via_api)

KEYWORDS_PATH = ROOT_DIR / "download" / "data" / "discover_keywords.json"
LOG_DIR = ROOT_DIR / "download" / "data" / "logs"

# ---- 상한·기준 (AG-20, T-055) ----
DAILY_SEARCH_LIMIT = 30         # 하루 검색 횟수 상한 (1회 = 100유닛 -> 3,000유닛)
JOIN_MIN_MAX_VIEWS_30D = 500_000  # 편입: 최근 30일 안에 50만+ 영상 1개 이상
JOIN_MIN_AVG_VIEWS = 50_000       # 또는 평균 조회수 5만+ (같은 종류 영상 3개 이상 기준)
MAX_NEW_WEEKDAY, MAX_NEW_MONDAY = 3, 5   # 한 번에 편입하는 새 채널 상한
MAX_EVAL_CANDIDATES = 80        # 검색에서 나온 새 채널 중 평가할 최대 수
WEEKDAY_KEYWORDS = 6            # 월요일 아닌 날 쓰는 키워드 수(날짜로 순환)

DEFAULT_KEYWORDS = [
    "쿠팡 꿀템", "신기한 제품", "품절 대란 템", "다이소 꿀템", "자취 꿀템", "발명품",
    "생활용품 추천", "살림템 추천", "주방 꿀템", "인테리어 꿀템", "알리 꿀템", "이거 모르면 손해",
]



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
    init_db()
    api_key = load_env().get("YOUTUBE_API_KEY", "")
    if not api_key:
        raise RuntimeError("YOUTUBE_API_KEY is missing in .env")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    yt_api._LOGFILE = LOG_DIR / f"collect_{kst_now().strftime('%Y%m%d')}.log"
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
    yt_api._LOGFILE = LOG_DIR / f"collect_{kst_now().strftime('%Y%m%d')}.log"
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

