"""YouTube channel setup / publish / pinned comment / metrics for one account (T-070, DEC-049).

Runs on the PC that uploads (its own logged-in Chrome profile). Account values come only from
config/accounts.json -> accounts[].youtube (no channel ids or paths in code, AG-37).
One Chrome window, one tab, reused for every step; each command runs start to finish without asking.

  python skills/youtube-publisher/yt_publisher.py setup   --account ch4_mix
  python skills/youtube-publisher/yt_publisher.py publish --account ch4_mix --a <output dir> [--date 2026-11-14] [--times 14:00] [--file-a x.mp4]  (B버전 --b/--file-b는 비활성, patch_log v1.0.0) [--wait-comment]
  python skills/youtube-publisher/yt_publisher.py comment --account ch4_mix --dir <output dir>
  python skills/youtube-publisher/yt_publisher.py collect --account ch4_mix [--dir <output dir>]

Every run appends steps to <output dir>/upload_log.json (or temp/yt_publisher/<account>.json for setup).
Pitfalls handled (found 2026-11-13, T-069): schedule date defaults to tomorrow -> set and read back;
scrolling on a Shorts page jumps to the next video -> comments only through the comment panel;
a hidden window stops painting -> keep the display awake (macOS caffeinate); pinning needs the one-time
Studio "advanced features" verification -> stop and tell the user.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KST = dt.timezone(dt.timedelta(hours=9))
DEFAULT_CHROME = {
    "Darwin": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "Windows": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
}


class NeedsUser(Exception):
    """A step only the account owner can do (login, verification). Stop and tell them."""


# ---------------------------------------------------------------- config / logging
def load_account(code: str) -> dict:
    data = json.loads((ROOT / "config/accounts.json").read_text(encoding="utf-8"))
    for a in data["accounts"]:
        if a["account_code"] == code:
            yt = a.get("youtube")
            if not yt:
                sys.exit(f"config/accounts.json: {code}에 youtube 설정이 없습니다(T-070).")
            return {**a, "youtube": yt}
    sys.exit(f"config/accounts.json에 계정 {code}가 없습니다.")


class Log:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"runs": []}
        self.run = {"started": dt.datetime.now(KST).isoformat(timespec="seconds"), "steps": []}
        self.data["runs"].append(self.run)

    def __call__(self, msg: str, **kw):
        self.run["steps"].append({"t": dt.datetime.now(KST).strftime("%H:%M:%S"), "msg": msg, **kw})
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)  # atomic write (CLAUDE.md 3-1)
        print(msg, kw if kw else "", flush=True)


def write_json_atomic(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- browser
def keep_awake(minutes: int = 180):
    if platform.system() == "Darwin":
        subprocess.Popen(["caffeinate", "-dimsu", "-t", str(minutes * 60)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cdp_up(port: int) -> bool:
    import urllib.request
    for host in ("[::1]", "127.0.0.1"):
        try:
            urllib.request.urlopen(f"http://{host}:{port}/json/version", timeout=2)
            return True
        except Exception:
            pass
    return False


def open_browser(yt: dict):
    """Attach to the account's upload Chrome (start it if needed). Returns (playwright, page)."""
    from playwright.sync_api import sync_playwright
    port = int(yt.get("cdp_port", 9222))
    profile = Path(os.path.expanduser(yt["chrome_profile_dir"]))
    if not cdp_up(port):
        chrome = yt.get("chrome_path") or DEFAULT_CHROME.get(platform.system())
        profile.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([chrome, f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
                          "--no-first-run", "--no-default-browser-check", "https://studio.youtube.com"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            if cdp_up(port):
                break
            time.sleep(1)
    p = sync_playwright().start()
    host = "[::1]" if cdp_up(port) else "127.0.0.1"
    try:
        b = p.chromium.connect_over_cdp(f"http://{host}:{port}")
    except Exception:
        b = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    ctx = b.contexts[0]
    # one tab: reuse the first YouTube/Studio tab, never open more
    page = next((pg for pg in ctx.pages if "youtube.com" in pg.url), None) or ctx.new_page()
    page.set_default_timeout(30000)
    page.on("dialog", lambda d: d.accept())
    page.goto("https://studio.youtube.com")
    page.wait_for_timeout(6000)
    if "accounts.google.com" in page.url or "signin" in page.url:
        raise NeedsUser("업로드용 Chrome 창에서 이 계정으로 로그인해 주세요(로그인은 사용자가 직접).")
    return p, page


def type_lines(page, text: str):
    for i, line in enumerate(text.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def set_box(page, box, text: str):
    box.click()
    page.keyboard.press("Meta+A" if platform.system() == "Darwin" else "Control+A")
    page.keyboard.press("Backspace")
    type_lines(page, text)


def toast(page) -> list:
    return [t.strip() for t in page.locator("ytcp-toast, tp-yt-paper-toast").all_inner_texts() if t.strip()]


# ---------------------------------------------------------------- video metadata
def video_meta(out_dir: Path) -> dict:
    meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
    y = meta["osmu_captions"]["youtube_shorts"]
    return {"title": y["title"], "description": y["description"], "pinned": y["pinned_comment"], "meta": meta}


def pin_mark(pinned: str) -> str:
    """Plain-text fragment of the comment used to find it again (emoji are dropped by the page)."""
    first = pinned.split("\n")[0]
    return "".join(ch for ch in first if ord(ch) < 0x2000 or "\uac00" <= ch <= "\ud7a3").strip()[:24]


# ---------------------------------------------------------------- setup
def cmd_setup(acc: dict, page, log: Log):
    yt, ch = acc["youtube"], acc["youtube"]["channel_id"]
    s = yt.get("setup", {})
    # 1) profile tab: picture, banner, description, links
    page.goto(f"https://studio.youtube.com/channel/{ch}/editing/profile")
    page.wait_for_timeout(9000)
    inputs = page.locator("input[type=file]")  # order on this page: banner, picture, watermark
    changed = False
    for idx, k in ((1, "profile_image"), (0, "banner_image")):
        if s.get(k):
            inputs.nth(idx).set_input_files(str(ROOT / s[k]))
            done = page.get_by_role("button", name="완료")
            done.last.wait_for(state="visible", timeout=30000)
            page.wait_for_timeout(1500)
            done.last.evaluate("e => e.click()")  # T-072: on a new channel a backdrop intercepts a normal click
            page.wait_for_timeout(3000)
            changed = True
            log(f"{k} set")
    if s.get("description"):
        d = page.get_by_role("textbox").nth(2)
        if d.inner_text().strip() != s["description"].strip():
            set_box(page, d, s["description"])
            changed = True
            log("description set")
    links = s.get("links") or []
    for ln in links:
        if ln["url"] in page.locator("body").inner_text():
            continue
        page.get_by_role("button", name="링크 추가").first.click()
        page.wait_for_timeout(1500)
        boxes = page.locator("input:visible")
        boxes.nth(boxes.count() - 2).fill(ln["title"])
        boxes.nth(boxes.count() - 1).fill(ln["url"])
        changed = True
        log("link added", title=ln["title"])
    if changed:
        page.get_by_role("button", name="게시").first.click()
        page.wait_for_timeout(8000)
        log("profile published", toast=toast(page))
    # 2) settings dialog: country, keywords, audience, upload defaults
    page.goto(f"https://studio.youtube.com/channel/{ch}")
    page.wait_for_timeout(7000)
    page.locator("#settings-item").first.click()
    page.wait_for_timeout(5000)
    dlg = page.locator("ytcp-settings-dialog, ytcp-dialog").filter(has_text="업로드 기본 설정").first
    dlg.get_by_text("채널", exact=True).first.click()
    page.wait_for_timeout(3000)
    if s.get("country") and s["country"] not in dlg.inner_text():
        dlg.get_by_text("선택", exact=True).first.click()
        page.wait_for_timeout(1500)
        page.get_by_role("option", name=s["country"]).first.click()
        log("country set", country=s["country"])
    have = dlg.inner_text()
    kws = [k for k in s.get("keywords", []) if k not in have]
    if kws:
        dlg.get_by_role("textbox").first.click()
        for k in kws:
            page.keyboard.type(k)
            page.keyboard.press("Enter")
        log("keywords added", keywords=kws)
    dlg.get_by_text("고급 설정", exact=True).first.click()
    page.wait_for_timeout(3000)
    dlg.get_by_text("아니요, 이 채널을 아동용으로 설정하지 않겠습니다", exact=False).first.click()
    save = dlg.get_by_role("button", name="저장").last
    if save.is_enabled():
        save.click()
        page.wait_for_timeout(5000)
        log("channel settings saved", toast=toast(page))
    page.locator("#settings-item").first.click()
    page.wait_for_timeout(5000)
    dlg = page.locator("ytcp-settings-dialog, ytcp-dialog").filter(has_text="업로드 기본 설정").first
    dlg.get_by_text("업로드 기본 설정", exact=True).first.click()
    page.wait_for_timeout(2500)
    dlg.get_by_text("고급 설정", exact=True).first.click()
    page.wait_for_timeout(2500)
    trig = page.locator("ytcp-dropdown-trigger:visible")
    for label, val in (("카테고리", s.get("category")), ("동영상 언어", s.get("language")),
                       ("제목 및 설명 언어", s.get("language"))):
        if not val:
            continue
        t = trig.filter(has_text=label).first
        if val in t.inner_text():
            continue
        t.click()
        page.wait_for_timeout(1500)
        page.locator("tp-yt-paper-listbox:visible").get_by_text(val, exact=True).first.click()
        page.wait_for_timeout(1000)
    save = page.get_by_role("button", name="저장").last
    if save.is_enabled():
        save.click()
        page.wait_for_timeout(5000)
        log("upload defaults saved", toast=toast(page))
    else:
        page.get_by_role("button", name="닫기").last.click()
    log("setup done")


# ---------------------------------------------------------------- publish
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


# ---------------------------------------------------------------- comment
def clear_overlays(page):
    """2026-11-23: YouTube promo overlays (#yac-vip-reminder-host etc.) intercept clicks on Shorts pages."""
    page.evaluate("""() => { for (const s of ['#yac-vip-reminder-host', 'tp-yt-iron-overlay-backdrop', 'ytd-popup-container tp-yt-paper-dialog'])
        document.querySelectorAll(s).forEach(e => e.remove()); }""")


def js_click(loc):
    """Click without Playwright's scroll-into-view (scrolling a Shorts page jumps to the next video)."""
    loc.evaluate("e => e.click()")


def ensure_channel(page, handle: str, log: Log):
    """Comments are posted as the currently selected channel; ch1/ch2 share one Google account."""
    page.goto("https://www.youtube.com/channel_switcher")
    page.wait_for_timeout(6000)
    row = page.locator("ytd-account-item-renderer, ytd-channel-switcher-page-renderer a, [role=link]").filter(has_text=handle)
    try:
        row.first.wait_for(state="attached", timeout=20000)  # the list renders late after verification prompts
    except Exception:
        pass
    if not row.count():
        raise SystemExit(f"채널 전환 실패: {handle}이(가) 채널 목록에 없습니다.")
    js_click(row.first)
    page.wait_for_timeout(6000)
    log("channel selected", handle=handle)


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


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="YouTube setup/publish/comment/collect (T-070)")
    ap.add_argument("command", choices=["setup", "publish", "comment", "collect"])
    ap.add_argument("--account", required=True)
    ap.add_argument("--a")
    ap.add_argument("--b")
    ap.add_argument("--file-a")
    ap.add_argument("--file-b")
    ap.add_argument("--date")
    ap.add_argument("--times", help="HH:MM,HH:MM (publish only; overrides accounts.json publish_times for this run)")
    ap.add_argument("--dir")
    ap.add_argument("--wait-comment", action="store_true")
    args = ap.parse_args()
    acc = load_account(args.account)
    if args.command == "publish" and not args.a:
        sys.exit("publish에는 --a(올릴 영상 폴더)가 필요합니다(RSI v1: 한 편씩).")
    if args.command == "comment" and not args.dir:
        sys.exit("comment에는 --dir가 필요합니다.")
    log_path = (Path(args.dir or args.a) / "upload_log.json") if (args.dir or args.a) else \
        ROOT / "temp/yt_publisher" / f"{args.account}.json"
    log = Log(log_path)
    keep_awake()
    p = None
    try:
        p, page = open_browser(acc["youtube"])
        if args.command == "setup":
            if acc["youtube"].get("handle"):  # shared Google account: edit the owner channel
                ensure_channel(page, acc["youtube"]["handle"], log)
            cmd_setup(acc, page, log)
        elif args.command == "publish":
            if acc["youtube"].get("handle"):  # shared Google account: upload must go to the owner channel
                ensure_channel(page, acc["youtube"]["handle"], log)
            cmd_publish(acc, page, args, log)
        elif args.command == "comment":
            if acc["youtube"].get("handle"):
                ensure_channel(page, acc["youtube"]["handle"], log)
            comment_one(page, Path(args.dir), log, acc["youtube"].get("handle") or "")
        else:
            if acc["youtube"].get("handle"):  # ch1/ch2 share one Google account: Studio shows only the selected channel
                ensure_channel(page, acc["youtube"]["handle"], log)
            if acc["youtube"].get("channel_id"):  # Studio keeps its own selected channel; open it once
                page.goto(f"https://studio.youtube.com/channel/{acc['youtube']['channel_id']}")
                page.wait_for_timeout(8000)
            cmd_collect(acc, page, args, log)
        log("done")
    except NeedsUser as e:
        log("NEEDS USER", reason=str(e))
        sys.exit(2)
    except Exception as e:
        try:
            shot = log_path.parent / "yt_publisher_fail.png"
            page.screenshot(path=str(shot))
        except Exception:
            shot = None
        log("FAILED", error=str(e)[:500], shot=str(shot) if shot else None)
        sys.exit(1)
    finally:
        if p:
            p.stop()


if __name__ == "__main__":
    main()
