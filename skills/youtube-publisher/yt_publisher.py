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
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # run as a script: sibling modules must import

from browser import NeedsUser, ROOT, Log, ensure_channel, keep_awake, load_account, open_browser  # noqa: E402
from comment_metrics import cmd_collect, comment_one  # noqa: E402
from publish import cmd_publish  # noqa: E402
from setup_channel import cmd_setup  # noqa: E402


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

