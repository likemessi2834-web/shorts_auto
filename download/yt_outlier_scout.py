"""v1.2.0 Route 1·2·3-A: YouTube Data API v3로 이상치·급상승·키워드 후보를 모아 00_scout_candidates.json을 만든다.

사용:
  python download/yt_outlier_scout.py --mode channel  [--out <폴더>]            # Route 1 기본(상시)
  python download/yt_outlier_scout.py --mode trending [--out <폴더>]            # Route 1 보조(search 최대 3회)
  python download/yt_outlier_scout.py --mode keyword --keywords "키1,키2" [--out <폴더>]  # Route 2·3-A(키워드당 1회, 최대 5개)
  python download/yt_outlier_scout.py --bootstrap-longform                      # 롱폼 시드 채널 초기 등록(search 3회)

- 키: .env YOUTUBE_API_KEY(출력·기록 안 함). 쿼터는 collector의 하루 상한·사용량 기록(api_usage)을 같이 쓴다.
- 비용: channel = 채널당 playlistItems 1 + videos 1유닛, trending/keyword = search 100유닛/회 + videos 1유닛.
- 제외: DB production_history.ref_video_id, output/*/*/meta.json에 적힌 유튜브 ID, data/scout_excluded.json(DROP된 ID).
  DB는 읽기만 한다(사용량 기록 api_usage만 collector 방식대로 갱신, 09:00~09:30 KST에는 쓰지 않음).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "download"))
import collector as C  # noqa: E402

SEED_PATH = ROOT / "download" / "data" / "seed_channels.json"
EXCLUDED_PATH = ROOT / "download" / "data" / "scout_excluded.json"
DB = ROOT / "download" / "data" / "shorts_db.sqlite"
TOP_N = 5
MAX_TRENDING_SEARCH = 3
MAX_KEYWORDS = 5
RECENT_DAYS_CHANNEL = 30
TRENDING_DAYS = 14
KEYWORD_DAYS = 30
TRENDING_QUERIES = ["살림 꿀팁", "생활 꿀팁", "제품 리뷰"]
BOOTSTRAP_QUERIES = ["살림 꿀팁", "자취 요리", "생활용품 리뷰"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def excluded_ids() -> set:
    ids = set()
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        ids |= {r[0] for r in con.execute("SELECT ref_video_id FROM production_history WHERE ref_video_id IS NOT NULL")}
        con.close()
    except sqlite3.Error:
        pass
    for meta in [*(ROOT / "output").glob("*/*/meta.json"), *(ROOT / "WORST_REFERENCE").glob("*/*/meta.json")]:
        txt = meta.read_text(encoding="utf-8", errors="ignore")
        ids |= set(re.findall(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", txt))
    if EXCLUDED_PATH.exists():
        ids |= {e["video_id"] for e in json.loads(EXCLUDED_PATH.read_text(encoding="utf-8")) if e.get("video_id")}
    return ids


def add_excluded(video_id: str, reason: str) -> None:
    """DROP된 후보를 다음 실행에서 빼도록 기록(멱등: 같은 ID면 사유 갱신)."""
    rows = json.loads(EXCLUDED_PATH.read_text(encoding="utf-8")) if EXCLUDED_PATH.exists() else []
    rows = [r for r in rows if r.get("video_id") != video_id]
    rows.append({"video_id": video_id, "reason": reason[:300], "at": datetime.now(C.KST).isoformat(timespec="seconds")})
    tmp = EXCLUDED_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(EXCLUDED_PATH)


def _hours_since(iso: str) -> float:
    t = C.parse_utc(iso)
    return max((_now() - t).total_seconds() / 3600, 1.0) if t else 1.0


def _videos(ids: List[str], key: str) -> List[Dict]:
    out = []
    for i in range(0, len(ids), 50):
        d = C.yt_api_get("videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(ids[i:i + 50])}, key)
        for v in (d or {}).get("items", []):
            dur = C.parse_iso8601_duration(v.get("contentDetails", {}).get("duration", ""))
            if dur <= 0:
                continue
            st = v.get("statistics", {})
            out.append({"video_id": v["id"], "title": v["snippet"]["title"], "channel_id": v["snippet"]["channelId"],
                        "channel_title": v["snippet"].get("channelTitle", ""),
                        "published_at": v["snippet"].get("publishedAt", ""), "duration_sec": int(dur),
                        "kind": "SHORT" if dur <= C.SHORT_MAX_SEC else "LONG",
                        "view_count": int(st.get("viewCount", 0)), "like_count": int(st.get("likeCount", 0)),
                        "comment_count": int(st.get("commentCount", 0))})
    return out


def _finish(c: Dict, avg: float, route: str) -> Dict:
    h = _hours_since(c["published_at"])
    c.update(route=route, url=f"https://www.youtube.com/watch?v={c['video_id']}",
             channel_recent_avg_views=int(avg), outlier_score=round(c["view_count"] / avg, 2) if avg else None,
             views_per_hour=round(c["view_count"] / h, 1), age_hours=round(h, 1))
    return c


def mode_channel(key: str) -> List[Dict]:
    seeds = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    chans = seeds.get("reference", []) + seeds.get("longform", [])
    cut = _now() - timedelta(days=RECENT_DAYS_CHANNEL)
    out = []
    for ch in chans:
        vids = C.fetch_recent_videos("UU" + ch["channel_id"][2:], key, max_pages=1)
        if not vids:
            continue
        avg = sum(v["view_count"] for v in vids) / len(vids)  # 최근 업로드(최대 50편) 평균 = 채널 기준선
        for v in vids:
            t = C.parse_utc(v["published_at"])
            if t and t >= cut and _hours_since(v["published_at"]) >= 24:  # 하루 이상 지난 것만(초기 조회수 착시 방지)
                c = {k: v[k] for k in ("video_id", "title", "published_at", "view_count", "like_count", "comment_count")}
                c.update(duration_sec=int(v["duration_sec"]), kind=v["kind"], channel_id=ch["channel_id"],
                         channel_title=ch.get("title", ""), seed_group=ch.get("group", ""))
                out.append(_finish(c, avg, "route1_channel"))
    return out


def _search(q: str, days: int, key: str, extra: Dict[str, str]) -> List[str]:
    params = {"part": "id", "type": "video", "q": q, "order": "viewCount", "maxResults": "25",
              "regionCode": "KR", "relevanceLanguage": "ko",
              "publishedAfter": (_now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"), **extra}
    d = C.yt_api_get("search", params, key)
    return [it["id"]["videoId"] for it in (d or {}).get("items", []) if it.get("id", {}).get("videoId")]


def _with_channel_avg(cands: List[Dict], key: str, route: str) -> List[Dict]:
    """검색 결과는 채널 기준선이 없으니 채널별 최근 업로드 평균을 1페이지(2유닛)씩 구한다."""
    avgs: Dict[str, float] = {}
    for c in cands:
        if c["channel_id"] not in avgs:
            vids = C.fetch_recent_videos("UU" + c["channel_id"][2:], key, max_pages=1)
            avgs[c["channel_id"]] = (sum(v["view_count"] for v in vids) / len(vids)) if vids else 0
    return [_finish(c, avgs[c["channel_id"]], route) for c in cands]


def mode_trending(key: str) -> List[Dict]:
    ids = []
    for q in TRENDING_QUERIES[:MAX_TRENDING_SEARCH]:
        ids += _search(q, TRENDING_DAYS, key, {})
    vids = _videos(list(dict.fromkeys(ids)), key)
    vids = sorted(vids, key=lambda v: v["view_count"], reverse=True)[:15]
    return _with_channel_avg(vids, key, "route1_trending")


def mode_keyword(key: str, keywords: List[str]) -> List[Dict]:
    out = []
    for kw in keywords[:MAX_KEYWORDS]:
        vids = _videos(_search(kw, KEYWORD_DAYS, key, {}), key)
        # 롱폼 3~20분 또는 시연 쇼츠만
        vids = [v for v in vids if 180 <= v["duration_sec"] <= 1200 or v["kind"] == "SHORT"]
        for v in sorted(vids, key=lambda v: v["view_count"], reverse=True)[:3]:
            v["keyword"] = kw
            out.append(v)
    return _with_channel_avg(out, key, "route2_3a_keyword")


def bootstrap_longform(key: str) -> None:
    seeds = json.loads(SEED_PATH.read_text(encoding="utf-8")) if SEED_PATH.exists() else {}
    have = {c["channel_id"] for g in seeds.values() if isinstance(g, list) for c in g}
    found = []
    for q in BOOTSTRAP_QUERIES:
        d = C.yt_api_get("search", {"part": "snippet", "type": "channel", "q": q, "maxResults": "10",
                                    "regionCode": "KR", "relevanceLanguage": "ko"}, key)
        ids = [it["id"]["channelId"] for it in (d or {}).get("items", []) if it["id"].get("channelId")]
        cd = C.yt_api_get("channels", {"part": "snippet,statistics", "id": ",".join(ids)}, key) if ids else None
        rows = [(int(c["statistics"].get("subscriberCount", 0)), c) for c in (cd or {}).get("items", [])]
        for subs, c in sorted(rows, key=lambda r: r[0], reverse=True)[:3]:
            if c["id"] not in have and subs >= 50_000:
                found.append({"channel_id": c["id"], "title": c["snippet"]["title"], "group": f"longform:{q}",
                              "subscribers": subs, "added_by": "bootstrap search(type=channel) 2026-11-26"})
                have.add(c["id"])
    seeds.setdefault("longform", []).extend(found)
    tmp = SEED_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(seeds, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SEED_PATH)
    print(json.dumps({"added_longform": [(f["title"], f["subscribers"]) for f in found]}, ensure_ascii=False))


def rank(cands: List[Dict], excl: set) -> List[Dict]:
    seen, out = set(), []
    for c in cands:
        if c["video_id"] in excl or c["video_id"] in seen:
            continue
        seen.add(c["video_id"])
        out.append(c)
    return sorted(out, key=lambda c: ((c["outlier_score"] or 0), c["views_per_hour"]), reverse=True)[:TOP_N]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["channel", "trending", "keyword"])
    ap.add_argument("--keywords", default="")
    ap.add_argument("--out", default=str(ROOT / "temp" / "rsi"))
    ap.add_argument("--bootstrap-longform", action="store_true")
    a = ap.parse_args()
    kst = datetime.now(C.KST)
    if kst.hour == 9 and kst.minute < 30:
        print("09:00~09:30 KST는 클라우드 수집 시간이라 실행하지 않음(CLAUDE.md 3-1 ④)")
        return 4
    key = C.load_env().get("YOUTUBE_API_KEY", "")
    if not key:
        print("YOUTUBE_API_KEY 없음(.env)")
        return 2
    C._load_usage_base()
    try:
        if a.bootstrap_longform:
            bootstrap_longform(key)
            return 0
        if a.mode == "channel":
            cands = mode_channel(key)
        elif a.mode == "trending":
            cands = mode_trending(key)
        elif a.mode == "keyword":
            kws = [k.strip() for k in a.keywords.split(",") if k.strip()]
            if not kws:
                print("--keywords 필요")
                return 2
            cands = mode_keyword(key, kws)
        else:
            ap.error("--mode 또는 --bootstrap-longform 필요")
        top = rank(cands, excluded_ids())
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        res = {"generated_at": kst.isoformat(timespec="seconds"), "mode": a.mode, "pool": len(cands),
               "units_used_this_run": C._USE["units"], "candidates": top}
        tmp = out / "00_scout_candidates.json.tmp"
        tmp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(out / "00_scout_candidates.json")
        for i, c in enumerate(top, 1):
            print(f"{i}. [{c['kind']}] {c['title'][:50]} | {c['channel_title']} | 조회 {c['view_count']:,} | "
                  f"이상치 {c['outlier_score']} | 시간당 {c['views_per_hour']:,} | {c['url']}")
        print(f"후보 풀 {len(cands)}개, 이번 실행 {C._USE['units']}유닛")
        return 0 if top else 3
    finally:
        C._flush_usage()


if __name__ == "__main__":
    sys.exit(main())
