"""`setup` command: channel profile, settings dialog, upload defaults."""
from __future__ import annotations

from browser import ROOT, Log, set_box, toast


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
