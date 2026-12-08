"""Shared browser/config/log helpers for the YouTube publisher (T-070, DEC-049).

ROOT is the repo root (this file lives in skills/youtube-publisher/).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import platform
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
