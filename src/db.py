"""
Database Schema & Initialization for YouTube Shorts Automation (Step 1)
Follows Karpathy Guidelines: Simple, atomic SQLite storage with full traceability.
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "shorts_db.sqlite"


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_connection()
    cur = conn.cursor()

    # 1. 수집 대상 채널 테이블 (6개 시드 채널 + 연관 확장 채널)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS channels (
        channel_id TEXT PRIMARY KEY,
        title TEXT,
        handle TEXT,
        subscriber_count INTEGER DEFAULT 0,
        avg_views INTEGER DEFAULT 0,
        is_seed INTEGER DEFAULT 0,
        discovered_from_channel_id TEXT,
        last_scanned_at TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 2. 고조회수(50만+ 또는 아웃라이어) 쇼츠 영상 테이블 (SHOP / GENERAL 분류)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS reference_shorts (
        video_id TEXT PRIMARY KEY,
        channel_id TEXT,
        title TEXT,
        description TEXT,
        pinned_comment TEXT,
        view_count INTEGER DEFAULT 0,
        like_count INTEGER DEFAULT 0,
        comment_count INTEGER DEFAULT 0,
        duration_sec REAL DEFAULT 0.0,
        published_at TEXT,
        category_type TEXT CHECK(category_type IN ('SHOP', 'GENERAL')),
        affiliate_links_json TEXT,
        detected_product_name TEXT,
        outlier_ratio REAL DEFAULT 1.0,
        is_analyzed_top30 INTEGER DEFAULT 0,
        analysis_json TEXT,
        source_type TEXT DEFAULT 'auto_scan',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(channel_id) REFERENCES channels(channel_id)
    )
    """)

    # 3. 제작 이력 및 다각도 재해석(Multi-Angle) 추적 테이블
    cur.execute("""
    CREATE TABLE IF NOT EXISTS production_history (
        prod_id TEXT PRIMARY KEY,
        account_code TEXT,
        ref_video_id TEXT,
        category_type TEXT CHECK(category_type IN ('SHOP', 'GENERAL')),
        product_keyword TEXT,
        hook_title TEXT,
        angle_summary TEXT,
        angle_diff_note TEXT,
        layout_template_id TEXT,
        applied_rule_ids_json TEXT,
        affiliate_partner TEXT,
        affiliate_url TEXT,
        output_dir TEXT,
        status TEXT DEFAULT 'draft',
        uploaded_video_url TEXT,
        uploaded_at TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 4. 업로드 후 24시간 / 7일 성과 역추적 테이블
    cur.execute("""
    CREATE TABLE IF NOT EXISTS performance_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        prod_id TEXT,
        check_window TEXT CHECK(check_window IN ('24h', '7d', 'manual')),
        views INTEGER DEFAULT 0,
        likes INTEGER DEFAULT 0,
        comments INTEGER DEFAULT 0,
        avg_view_duration_pct REAL DEFAULT 0.0,
        estimated_revenue_krw INTEGER DEFAULT 0,
        checked_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(prod_id) REFERENCES production_history(prod_id)
    )
    """)

    # 5. 일일 스냅숏 (T-052c): 하루 1행, 같은 날 재실행하면 덮어씀. 기존 테이블 값은 건드리지 않는다.
    cur.execute("""
    CREATE TABLE IF NOT EXISTS daily_stats (
        video_id TEXT NOT NULL,
        date_kst TEXT NOT NULL,
        views INTEGER,
        likes INTEGER,
        comments INTEGER,
        collected_at TEXT,
        PRIMARY KEY (video_id, date_kst)
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS channel_daily (
        channel_id TEXT NOT NULL,
        date_kst TEXT NOT NULL,
        subscribers INTEGER,
        collected_at TEXT,
        PRIMARY KEY (channel_id, date_kst)
    )
    """)

    # 6. 하루 API 사용량 (T-055): 같은 날 여러 번 실행해도 상한을 넘지 않게 합산
    cur.execute("""
    CREATE TABLE IF NOT EXISTS api_usage (
        date_kst TEXT PRIMARY KEY,
        units INTEGER DEFAULT 0,
        searches INTEGER DEFAULT 0
    )
    """)

    # 7. 컬럼 추가(T-055): 기존 DB도 안전하게 확장. 기존 값은 건드리지 않고 빈 칸만 채운다.
    _add_columns(cur, "channels", {
        "added_via": "TEXT",          # seed | link | keyword:<검색어> | unknown(T-055 이전 자동 확장)
        "added_at": "TEXT",
        "country": "TEXT",
        "avg_views_short": "INTEGER",
        "avg_views_long": "INTEGER",
    })
    _add_columns(cur, "reference_shorts", {"video_kind": "TEXT"})  # SHORT(180초 이하) | LONG
    cur.execute("UPDATE channels SET added_via = CASE WHEN is_seed=1 THEN 'seed' ELSE 'unknown' END WHERE added_via IS NULL")
    cur.execute("UPDATE channels SET added_at = created_at WHERE added_at IS NULL")
    cur.execute("UPDATE reference_shorts SET video_kind = CASE WHEN duration_sec <= 180 THEN 'SHORT' ELSE 'LONG' END WHERE video_kind IS NULL")

    conn.commit()
    conn.close()


def _add_columns(cur: sqlite3.Cursor, table: str, cols: dict) -> None:
    have = {r[1] for r in cur.execute(f"PRAGMA table_info({table})")}
    for name, typ in cols.items():
        if name not in have:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")


if __name__ == "__main__":
    init_db()
    print(f"[OK] SQLite Database initialized at: {DB_PATH}")
