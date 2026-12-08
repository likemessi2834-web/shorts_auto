"""`publish` command: upload one Short, schedule it, read the schedule back, fix it."""
from __future__ import annotations

import datetime as dt
import platform
import time
from pathlib import Path

from browser import KST, Log, NeedsUser, set_box, video_meta, write_json_atomic
from comment_metrics import comment_one


def ampm(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return f"{'오전' if h < 12 else '오후'} {h % 12 or 12}:{m:02d}"


def kr_date(d: dt.date) -> str:
    return f"{d.year}. {d.month}. {d.day}."


def upload_one(page, ch: str, file: Path, v: dict, when: dt.datetime, log: Log) -> str:
    page.goto(f"https://studio.youtube.com/channel/{ch}/videos/upload?d=ud")
    page.wait_for_timeout(8000)
    page.locator("input[type=file]").first.set_input_files(str(file), timeout=240000)  # ~2s/MB over CDP
    root = page.locator("ytcp-uploads-dialog")
    link = root.locator("a[href*='youtube.com/shorts/'], a[href*='youtu.be/']").first
    try:
        link.wait_for(timeout=90000)
    except Exception:
        if page.get_by_text("일일 업로드 한도").count():  # T-077: 10 uploads/day until the one-time verification
            raise NeedsUser("일일 업로드 한도 도달(24시간 뒤 재시도 또는 일회성 인증)")
        raise
    href = link.get_attribute("href")
    vid = href.rstrip("/").split("/")[-1]
    log("uploaded", video_id=vid, is_short="/shorts/" in href)
    if "/shorts/" not in href:
        log("WARNING: not classified as a Short (needs vertical, <= 3 min)")
    set_box(page, root.locator("#title-textarea #textbox").first, v["title"])
    set_box(page, root.locator("#description-textarea #textbox").first, v["description"])
    kids = root.locator("tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']")
    if kids.count():
        kids.first.click()
    for _ in range(3):
        root.locator("#next-button").click()
        page.wait_for_timeout(2500)
    if when <= dt.datetime.now(KST) + dt.timedelta(minutes=5):
        root.locator("tp-yt-paper-radio-button[name='PUBLIC']").click()
    else:
        root.locator("#second-container-expand-button").click()
        page.wait_for_timeout(2000)
        set_schedule(page, when)
    page.wait_for_timeout(1500)
    root.locator("#done-button").click()
    page.wait_for_timeout(10000)
    close = page.locator("ytcp-video-share-dialog #close-button")
    if close.count() and close.first.is_visible():
        close.first.click()
    return vid


def set_schedule(page, when: dt.datetime):
    page.locator("#datepicker-trigger:visible").first.click(force=True)
    page.wait_for_timeout(1500)
    ins = page.locator("input:visible")
    date_in = [ins.nth(i) for i in range(ins.count()) if str(when.year) in (ins.nth(i).input_value() or "")]
    date_in[0].click()
    page.keyboard.press("Meta+A" if platform.system() == "Darwin" else "Control+A")
    page.keyboard.insert_text(kr_date(when.date()))
    page.keyboard.press("Enter")
    page.wait_for_timeout(1500)
    ti = page.locator("#time-of-day-container input:visible").first
    ti.click()
    page.keyboard.press("Meta+A" if platform.system() == "Darwin" else "Control+A")
    page.keyboard.insert_text(ampm(when.strftime("%H:%M")))
    page.keyboard.press("Enter")
    page.wait_for_timeout(1500)


def read_back_schedule(page, vid: str) -> str:
    page.goto(f"https://studio.youtube.com/video/{vid}/edit")
    for _ in range(10):  # wait up to 30s for the visibility widget to render
        page.wait_for_timeout(3000)
        if page.get_by_text("임시본 상태").count():  # T-077: unfinished upload, not scheduled
            return "draft"
        if page.locator("ytcp-video-metadata-visibility").count():
            break
    txt = page.locator("ytcp-video-metadata-visibility").first.inner_text()
    if "예약됨" not in txt:
        lines = [x.strip() for x in txt.splitlines() if x.strip()]
        if lines and lines[-1] == "공개":  # "공개 상태\n공개" (not 비공개 / 일부 공개)
            return "public"
        return "NOT_SCHEDULED: " + txt.replace("\n", " ")
    page.get_by_text("예약됨", exact=True).first.click()
    page.wait_for_timeout(3000)
    d = page.locator("#datepicker-trigger").first.inner_text().strip()
    t = [page.locator("#time-of-day-container input").nth(i).input_value()
         for i in range(page.locator("#time-of-day-container input").count())]
    page.keyboard.press("Escape")
    page.wait_for_timeout(1500)
    return f"{d} {' '.join(t)}".strip()


def finish_draft(page, vid: str, when: dt.datetime):
    """T-077: an upload left as '임시본' -> reopen via '초안 수정' and finish with the schedule."""
    page.goto(f"https://studio.youtube.com/video/{vid}/edit")
    page.wait_for_timeout(9000)
    page.get_by_role("button", name="초안 수정").first.click()
    page.wait_for_timeout(6000)
    root = page.locator("ytcp-uploads-dialog")
    kids = root.locator("tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']")
    if kids.count():
        kids.first.click()
    for _ in range(3):
        root.locator("#next-button").click()
        page.wait_for_timeout(2500)
    root.locator("#second-container-expand-button").click()
    page.wait_for_timeout(2000)
    set_schedule(page, when)
    page.wait_for_timeout(1500)
    root.locator("#done-button").click()
    page.wait_for_timeout(10000)
    close = page.locator("ytcp-video-share-dialog #close-button")
    if close.count() and close.first.is_visible():
        close.first.click()


def fix_schedule(page, vid: str, when: dt.datetime):
    page.goto(f"https://studio.youtube.com/video/{vid}/edit")
    page.wait_for_timeout(9000)
    page.get_by_text("예약됨", exact=True).first.click()
    page.wait_for_timeout(3000)
    set_schedule(page, when)
    page.get_by_role("button", name="완료").last.click()
    page.wait_for_timeout(2000)
    page.get_by_role("button", name="저장").first.click()
    page.wait_for_timeout(6000)


def cmd_publish(acc: dict, page, args, log: Log):
    yt, ch = acc["youtube"], acc["youtube"]["channel_id"]
    day = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(KST).date()
    t1 = (yt.get("publish_times") or ["19:00"])[0]  # RSI v1: 한 편만, 첫 시각
    if args.times:
        parts = [x.strip() for x in args.times.split(",")]
        if len(parts) not in (1, 2):
            raise SystemExit("--times는 HH:MM 하나(또는 예전 형식 HH:MM,HH:MM — 첫 값만 씀)여야 합니다.")
        for x in parts:
            hh, mm = map(int, x.split(":"))  # validates format
            if not (0 <= hh < 24 and 0 <= mm < 60):
                raise SystemExit(f"--times 값이 잘못됨: {x}")
        t1 = parts[0]
    # 2026-11-26 RSI v1 (patch_log v1.0.0): B버전 중복 업로드 영구 비활성화.
    # 같은 본문에 제목·첫 줄만 바꾼 _B 복제본을 두 번째 시각에 올리던 A/B 루프를 없앴다. 한 번에 한 편만 올린다.
    if args.b or args.file_b:
        raise SystemExit("B버전 중복 업로드는 비활성화됨(patch_log.md v1.0.0). --a 한 편만 지정하세요.")
    if not args.a:
        raise SystemExit("--a(올릴 영상 폴더)가 필요합니다.")
    dirs = [Path(args.a)]
    files = [Path(args.file_a) if args.file_a else dirs[0] / "final.mp4"]
    hh, mm = map(int, t1.split(":"))
    plan = [(0, dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=KST))]
    log("plan", day=str(day), time=t1, dir=dirs[0].name)
    for i, when in plan:
        d, f = dirs[i], files[i]
        if not f.is_file():
            raise SystemExit(f"영상 파일 없음: {f}")
        v = video_meta(d)
        if v["meta"].get("youtube", {}).get("video_id"):
            log("skip (already uploaded)", dir=d.name, video_id=v["meta"]["youtube"]["video_id"])
            continue
        vid = upload_one(page, ch, f, v, when, log)
        page.wait_for_timeout(15000)  # let Studio finish processing before reading back
        got = read_back_schedule(page, vid)
        want = f"{kr_date(when.date())} {ampm(when.strftime('%H:%M'))}"
        if got == "draft":
            log("left as draft -> finishing", video_id=vid)
            finish_draft(page, vid, when)
            got = read_back_schedule(page, vid)
            if got == "draft":
                got = "NOT_SCHEDULED: draft"
        expect_sched = when > dt.datetime.now(KST) + dt.timedelta(minutes=1)
        if got.startswith("NOT_SCHEDULED") or (got == "public" and expect_sched):
            log("WARNING: visibility is not 'scheduled' -> stopping (human check needed)",
                dir=d.name, video_id=vid, got=got, want=want)
            meta = v["meta"]  # record the id so a re-run skips this folder (no duplicate upload)
            meta["youtube"] = {"video_id": vid, "channel_id": ch, "publish_at": when.isoformat(),
                               "url": f"https://youtube.com/shorts/{vid}", "schedule_readback": got,
                               "needs_check": True}
            write_json_atomic(d / "meta.json", meta)
            raise SystemExit(f"{d.name}: 예약이어야 하는데 공개 상태가 다릅니다({got}). video_id={vid}. "
                             "Studio에서 확인하세요(meta.json에 needs_check로 기록, 재실행하면 이 폴더는 건너뜀).")
        if got != "public" and got != want:
            log("schedule mismatch -> fixing", got=got, want=want)
            fix_schedule(page, vid, when)
            got = read_back_schedule(page, vid)
        log("scheduled" if got != "public" else "published", dir=d.name, video_id=vid, schedule=got)
        meta = v["meta"]
        meta["youtube"] = {"video_id": vid, "channel_id": ch, "publish_at": when.isoformat(),
                           "url": f"https://youtube.com/shorts/{vid}"}
        meta["status"] = "uploaded"
        write_json_atomic(d / "meta.json", meta)
    if args.wait_comment:
        for i, when in sorted(plan, key=lambda x: x[1]):
            wait = (when + dt.timedelta(minutes=6) - dt.datetime.now(KST)).total_seconds()
            if wait > 0:
                log("waiting for publish to post comment", dir=dirs[i].name, minutes=round(wait / 60))
                time.sleep(wait)
            comment_one(page, dirs[i], log)
