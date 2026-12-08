"""`comment` (post + pin) and `collect` (Studio metrics into performance_metrics) commands."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

from browser import (KST, ROOT, Log, NeedsUser, clear_overlays, js_click, pin_mark, type_lines,
                     video_meta)


def comment_one(page, out_dir: Path, log: Log, handle: str = ""):
    v = video_meta(out_dir)
    vid = v["meta"].get("youtube", {}).get("video_id")
    if not vid:
        raise SystemExit(f"{out_dir.name}: meta.json에 youtube.video_id가 없습니다(먼저 publish).")
    mark = pin_mark(v["pinned"])
    page.goto(f"https://www.youtube.com/shorts/{vid}")
    page.wait_for_timeout(8000)
    page.keyboard.press("k")  # pause; never scroll on a Shorts page (jumps to the next video)
    clear_overlays(page)
    js_click(page.locator("ytd-reel-video-renderer[is-active] button[aria-label*='댓글'], button[aria-label*='댓글']:visible").first)
    page.wait_for_timeout(6000)
    mine = page.locator("ytd-comment-view-model").filter(has_text=mark)
    if handle:  # only our comment from the owner channel counts (ch1/ch2 share a Google account)
        mine = mine.filter(has_text=handle)
    if not mine.count():
        page.locator("#simplebox-placeholder:visible").first.click()
        page.wait_for_timeout(1500)
        page.locator("#contenteditable-root:visible").first.click()
        type_lines(page, v["pinned"])
        page.wait_for_timeout(1000)
        page.locator("#submit-button:visible").first.click()
        page.wait_for_timeout(6000)
        log("comment posted", video_id=vid)
    for _ in range(5):
        if mine.count():
            break
        page.wait_for_timeout(3000)
    c = mine.first
    if "고정" in c.inner_text()[:80]:
        log("already pinned", video_id=vid)
        return
    clear_overlays(page)
    c.hover()
    page.wait_for_timeout(800)
    js_click(c.locator("button[aria-label*='작업'], #action-menu button").first)
    page.wait_for_timeout(1500)
    js_click(page.locator("ytd-menu-service-item-renderer:visible, tp-yt-paper-item:visible, "
                          "yt-list-item-view-model:visible").filter(has_text="고정").first)
    page.wait_for_timeout(2000)
    if page.get_by_text("고급 기능 이용하기").count():
        page.get_by_role("button", name="취소").last.click()
        raise NeedsUser("댓글 고정에는 YouTube Studio '고급 기능'(3단계)이 필요합니다. 휴대폰 인증은 '중급 기능'까지만 "
                        "열어 줍니다(2026-11-23 확인). Studio > 설정 > 채널 > 기능 사용 자격 요건 > 3. 고급 기능에서 "
                        "사용 설정(동영상 인증 또는 신분증)을 한 뒤 comment를 다시 실행하세요.")
    cf = page.locator("#confirm-button:visible").first
    if cf.count():
        cf.click()
    page.wait_for_timeout(4000)
    log("comment pinned", video_id=vid)


# ---------------------------------------------------------------- collect
WINDOWS = [("24h", 24), ("72h", 72), ("7d", 168)]
WINDOW_LATE_H = {"24h": 12, "72h": 24, "7d": 48}  # how late a window may still be recorded (T-097)


def ensure_metric_columns(con):
    # T-097 K-48: the original CHECK allowed only '24h','7d','manual', so inserting '72h' failed and rolled back
    # the whole collect transaction (7d values too) — performance_metrics stayed empty. Rebuild the table once
    # with '72h' allowed, keeping every column and row (idempotent: skipped when '72h' is already allowed).
    sql = (con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='performance_metrics'").fetchone() or [""])[0]
    if sql and "'72h'" not in sql and "'24h', '7d'" in sql:
        with con:
            con.execute("ALTER TABLE performance_metrics RENAME TO performance_metrics_old")
            con.execute(sql.replace("'24h', '7d'", "'24h', '72h', '7d'"))
            con.execute("INSERT INTO performance_metrics SELECT * FROM performance_metrics_old")
            con.execute("DROP TABLE performance_metrics_old")
    have = {r[1] for r in con.execute("PRAGMA table_info(performance_metrics)")}
    for col, typ in (("viewed_pct", "REAL"), ("subs_gained", "INTEGER"), ("source", "TEXT"), ("raw", "TEXT"),
                     ("watch_hours", "REAL"), ("views_48h", "INTEGER"), ("age_h", "REAL")):
        if col not in have:
            con.execute(f"ALTER TABLE performance_metrics ADD COLUMN {col} {typ}")


def num(text: str, label: str):
    import re
    i = text.find(label)
    if i < 0:
        return None
    m = re.search(r"([\d,.]+)\s*(%|천|만)?", text[i + len(label): i + len(label) + 40])
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * {"천": 1e3, "만": 1e4}.get(m.group(2), 1)


def parse_studio_overview(t: str) -> dict:
    """T-097: read the Shorts analytics overview by its line layout (the old `num(t, "조회수")` grabbed the
    first "조회수" on the page — inside a notice banner — and returned None for every video).
    Layout (2026-11): ... 더보기 / 조회수 / <value> ... 시청 시간(단위: 시간) / <h> / 구독자 수 / <n> /
    48시간 조회수 / <n> ... <p>% / 계속 시청함 ... 좋아요 / 게시 이후 / <n>."""
    import re
    L = [x.strip().strip("\u200e\u2068\u2069") for x in t.splitlines() if x.strip()]

    def val(s):
        m = re.fullmatch(r"([\d,.]+)\s*(천|만)?(%)?", s)
        if not m:
            return None
        v = float(m.group(1).replace(",", ""))
        return v * {"천": 1e3, "만": 1e4}.get(m.group(2), 1)

    def after(label, start=0, skip=("게시 이후", "7일", "28일", "48시간")):
        for i in range(start, len(L)):
            if L[i] == label:
                for x in L[i + 1:i + 4]:
                    if x in skip:
                        continue
                    return val(x)
                return None
        return None

    k = L.index("주요 측정항목") if "주요 측정항목" in L else 0
    stayed = None
    if "계속 시청함" in L:
        stayed = val(L[L.index("계속 시청함") - 1])
    return {"views": after("조회수", k), "watch_hours": after("시청 시간(단위: 시간)", k),
            "subs_gained": after("구독자 수", k), "views_48h": after("48시간 조회수", k),
            "viewed_pct": stayed, "avg_view_duration_pct": None, "likes": after("좋아요", k)}


def studio_metrics(page, vid: str) -> dict:
    page.goto(f"https://studio.youtube.com/video/{vid}/analytics/tab-overview/period-default")
    page.wait_for_timeout(10000)
    t = page.locator("body").inner_text()
    return {**parse_studio_overview(t), "raw": t[:4000]}


def cmd_collect(acc: dict, page, args, log: Log):
    yt = acc["youtube"]
    if yt.get("metrics_source") == "api":
        log("metrics_source=api 는 아직 연결 전 -> Studio 화면으로 수집(T-070)")
    # output/ = new videos, WORST_REFERENCE/ = the 82 videos uploaded before the 2026-12-08 reset (kept for comparison)
    bases = [ROOT / top / acc["account_code"] for top in ("output", "WORST_REFERENCE")]
    dirs = [Path(args.dir)] if args.dir else sorted(
        p for b in bases if b.is_dir() for p in b.iterdir() if (p / "meta.json").is_file())
    con = sqlite3.connect(ROOT / "download/data/shorts_db.sqlite")
    ensure_metric_columns(con)
    now = dt.datetime.now(KST)
    for d in dirs:
        m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        y = m.get("youtube") or {}
        if not y.get("video_id") or not y.get("publish_at"):
            continue
        age_h = (now - dt.datetime.fromisoformat(y["publish_at"])).total_seconds() / 3600
        if age_h < 0:  # scheduled, not public yet
            continue
        # T-097: a window is filled only when collected near it (late runs used to copy today's numbers into
        # 24h/72h/7d). Every run also refreshes one 'manual' row = latest snapshot, with age_h.
        due = [w for w, h in WINDOWS if h <= age_h <= h + WINDOW_LATE_H.get(w, 24) and not con.execute(
            "SELECT 1 FROM performance_metrics WHERE prod_id=? AND check_window=?", (d.name, w)).fetchone()] + ["manual"]
        if not due:
            continue
        r = studio_metrics(page, y["video_id"])
        with con:  # one transaction, upsert-like: delete then insert for this window (idempotent)
            for w in due:
                con.execute("DELETE FROM performance_metrics WHERE prod_id=? AND check_window=?", (d.name, w))
                con.execute("INSERT INTO performance_metrics (prod_id, check_window, views, likes, avg_view_duration_pct,"
                            " viewed_pct, subs_gained, watch_hours, views_48h, age_h, source, raw, checked_at)"
                            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (d.name, w, r["views"], r["likes"], r["avg_view_duration_pct"], r["viewed_pct"],
                             r["subs_gained"], r["watch_hours"], r["views_48h"], round(age_h, 1), "studio", r["raw"],
                             now.isoformat(timespec="seconds")))
        log("metrics saved", dir=d.name, windows=due, views=r["views"], viewed_pct=r["viewed_pct"])
    con.close()
