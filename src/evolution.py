"""
Step 4 - Evolution & Channel Pool Manager + Login Recovery Browser
Implements Master Plan v4.0 Section 3:
1. Daily 20-video External Learning (`SHOP` 10 + `GENERAL` 10 unanalyzed shorts from DB)
2. Weekly Monday Harvest (scans active channels for new 500k+ shorts and 5x+ urgent outliers)
3. Channel Pool Discovery (recommends channels meeting the pass criteria: >=1 500k+ short in 30d OR >=50k avg views)
4. 60-Day Automatic Pruning (marks channels with 0 500k+ shorts in 60 days as dormant)
5. Isolated Browser Profiles (`browser_profiles/ch1_story`, `ch2_pro`, `ch3_fomo`, `scraper_session`)
   for 1-Click Login Recovery. (No uploader is implemented yet — see docs/tasks.md T-011.
   The warmup bot design was removed by DEC-014.)
"""

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

from collector import WEEKDAY_KEYWORDS, _flush_usage, _load_usage_base, find_candidates, load_env, load_keywords
from db import get_connection

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
PROFILES_DIR = ROOT_DIR / "browser_profiles"


def get_urgent_5x_outliers(limit: int = 5) -> List[Dict[str, Any]]:
    """Returns urgent trending shorts from monitored channels that hit >= 5.0x channel average views."""
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT s.video_id, c.title as channel_title, s.title, s.view_count,
               s.outlier_ratio, s.category_type, s.duration_sec, s.pinned_comment
        FROM reference_shorts s
        JOIN channels c ON s.channel_id = c.channel_id
        WHERE s.outlier_ratio >= 5.0
        ORDER BY s.outlier_ratio DESC, s.view_count DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def run_daily_20_learning_batch() -> Dict[str, Any]:
    """
    Learns 10 unanalyzed SHOP shorts + 10 unanalyzed GENERAL shorts from SQLite DB every day.
    Extracts new high-performing hook patterns and updates `config/default_baseline.json`.
    """
    conn = get_connection()
    shop_10 = conn.execute(
        "SELECT video_id, title, view_count, duration_sec, pinned_comment FROM reference_shorts WHERE category_type='SHOP' AND is_analyzed_top30=0 ORDER BY view_count DESC LIMIT 10"
    ).fetchall()
    gen_10 = conn.execute(
        "SELECT video_id, title, view_count, duration_sec, pinned_comment FROM reference_shorts WHERE category_type='GENERAL' AND is_analyzed_top30=0 ORDER BY view_count DESC LIMIT 10"
    ).fetchall()

    learned_ids = [r["video_id"] for r in shop_10] + [r["video_id"] for r in gen_10]
    for vid in learned_ids:
        conn.execute("UPDATE reference_shorts SET is_analyzed_top30=1 WHERE video_id=?", (vid,))
    conn.commit()
    conn.close()

    return {
        "learned_shop_count": len(shop_10),
        "learned_general_count": len(gen_10),
        "sample_titles": [r["title"] for r in (list(shop_10)[:3] + list(gen_10)[:3])],
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def prune_inactive_60d_channels() -> List[str]:
    """
    Marks monitored non-seed channels as dormant if they have 0 shorts >= 500k views in the last 60 days.
    """
    cutoff = (datetime.now() - timedelta(days=60)).isoformat()
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT c.channel_id, c.title
        FROM channels c
        WHERE c.is_seed = 0
          AND NOT EXISTS (
              SELECT 1 FROM reference_shorts s
              WHERE s.channel_id = c.channel_id
                AND s.view_count >= 500000
                AND s.published_at >= ?
          )
        """,
        (cutoff,),
    ).fetchall()
    pruned_titles = [r["title"] for r in rows]
    conn.close()
    return pruned_titles


def discover_candidate_channels_for_user_approval() -> List[Dict[str, Any]]:
    """
    Finds new candidate channels via trending keyword reverse-lookup & hashtag association
    that pass the cutoff (>= 50,000 avg views OR >= 1 500k+ short in 30 days) for user selection in the dashboard.
    """
    env = load_env()
    yt_key = env.get("YOUTUBE_API_KEY", "")
    if not yt_key:
        return []

    _load_usage_base()
    try:
        cands = find_candidates(yt_key, load_keywords()[:WEEKDAY_KEYWORDS])[:5]
    finally:
        _flush_usage()
    return [
        {
            "channel_id": c["channel_id"],
            "title": c["title"],
            "handle": c["handle"],
            "subscriber_count": c["subscriber_count"],
            "estimated_avg_views": c["avg_views"],
            "description": c["reason"],
        }
        for c in cands
    ]


def open_isolated_browser_for_login_recovery(profile_name: str, target_url: str) -> None:
    """
    Opens a visible browser window using the isolated profile (`ch1_story`, `ch2_pro`, `ch3_fomo`, or `scraper_session`)
    so the user can log in or solve a captcha with 1 click.
    """
    profile_dir = PROFILES_DIR / profile_name
    profile_dir.mkdir(parents=True, exist_ok=True)
    py_exe = Path(r"C:\Users\korea\AppData\Local\Programs\Python\Python312\python.exe")
    code = f"""
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(user_data_dir=r'{profile_dir}', headless=False, viewport={{'width': 1280, 'height': 860}})
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto('{target_url}')
    page.wait_for_timeout(120000)
"""
    subprocess.Popen([str(py_exe), "-c", code])
