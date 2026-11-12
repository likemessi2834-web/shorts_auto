"""
로컬 CLIPY — 레퍼런스 영상·채널 탐색 화면 (T-052). 읽기 전용, 배포 안 함.
실행: $env:PYTHONPATH='src'; python -m streamlit run src/clipy.py --server.port 8502
DB(data/shorts_db.sqlite)는 읽기 전용으로만 연다. 새로 수집하는 기능은 없다.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "shorts_db.sqlite"
SAMPLES = ROOT / "learning" / "samples"
PAGE_SIZE = 24

st.set_page_config(page_title="로컬 CLIPY", page_icon="🔎", layout="wide")
st.markdown(
    """
    <style>
    .stApp { background:#F8FAFC; }
    .badge { display:inline-block; padding:2px 8px; border-radius:10px; font-weight:700; font-size:14px; color:#fff; background:#94A3B8; }
    .badge.hot { background:#F97316; }
    .badge.fire { background:#DC2626; }
    .badge.learn { background:#7C3AED; }
    .vtitle { font-weight:700; font-size:15px; line-height:1.3; margin:6px 0 2px 0; }
    .meta { color:#475569; font-size:13px; line-height:1.5; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=60)
def load_data():
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        ch = [dict(r) for r in conn.execute("SELECT * FROM channels")]
        vd = [dict(r) for r in conn.execute(
            "SELECT video_id, channel_id, title, view_count, like_count, comment_count, duration_sec, "
            "published_at, category_type, outlier_ratio, created_at FROM reference_shorts")]
    finally:
        conn.close()
    return ch, vd


def fmt_n(n):
    n = n or 0
    if n >= 10000:
        return f"{n / 10000:.1f}만"
    if n >= 1000:
        return f"{n / 1000:.1f}천"
    return str(n)


def parse_dt(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    except Exception:
        return None


if not DB_PATH.exists():
    st.error("데이터 파일(data/shorts_db.sqlite)이 없습니다.")
    st.stop()

channels, videos = load_data()
ch_by_id = {c["channel_id"]: c for c in channels}
learned = {p.stem for p in SAMPLES.glob("*.md")} if SAMPLES.exists() else set()
for v in videos:
    v["dt"] = parse_dt(v["published_at"])
    c = ch_by_id.get(v["channel_id"], {})
    v["ch_title"] = c.get("title", "?")
    v["subs"] = c.get("subscriber_count") or 0
now = datetime.utcnow()

last_collect = max([parse_dt(v["created_at"]) for v in videos if v["created_at"]] or [None], default=None)
st.title("🔎 로컬 CLIPY")
st.caption(
    f"레퍼런스 영상 {len(videos)}개 · 채널 {len(channels)}개 · 마지막 수집일 "
    f"{(last_collect + timedelta(hours=9)).strftime('%Y-%m-%d') if last_collect else '확인 안 됨'} (이 화면은 수집하지 않고 저장된 데이터만 보여 줍니다)"
)

tab_v, tab_c = st.tabs(["🎞️ 영상 보기", "📺 채널 보기"])

# ---------------------------------------------------------------- 영상 보기
with tab_v:
    top = st.columns([1, 1, 1, 1])
    kind = top[0].radio("종류", ["전체", "쇼핑", "일반"], horizontal=True)
    view_rng = top[1].selectbox("조회수", ["전체", "~10만", "10~50만", "50~100만", "100만+"])
    mut_opt = top[2].selectbox("돌연변이 배수(채널 평균 대비)", ["전체", "2x 이상", "3x 이상", "5x 이상", "10x 이상", "직접 입력"])
    sort = top[3].selectbox("정렬", ["조회수 높은 순", "배수 높은 순", "최신순"])
    row2 = st.columns([1, 1, 1, 1])
    mut_min, mut_max = 0.0, 9999.0
    if mut_opt == "직접 입력":
        mut_min = row2[0].number_input("최소 배수", 0.0, 9999.0, 1.0, 0.5)
        mut_max = row2[0].number_input("최대 배수", 0.0, 9999.0, 9999.0, 0.5)
    elif mut_opt != "전체":
        mut_min = float(mut_opt.split("x")[0])
    length = row2[1].selectbox("영상 길이", ["전체", "숏폼 (60초 이하)", "롱폼 (60초 초과)"])
    sub_opts = {"전체": (0, 10**12), "1만 미만": (0, 10000), "1~5만": (10000, 50000), "5~10만": (50000, 100000),
                "10~50만": (100000, 500000), "50~100만": (500000, 1000000), "100만+": (1000000, 10**12)}
    sub_sel = row2[2].multiselect("채널 구독자 구간(중복 선택)", list(sub_opts)[1:])
    period = row2[3].selectbox("업로드 기간", ["전체", "최근 7일", "최근 30일", "최근 90일", "최근 1년"])
    q = st.text_input("제목·채널명 검색", "")

    view_map = {"전체": (0, 10**12), "~10만": (0, 100000), "10~50만": (100000, 500000),
                "50~100만": (500000, 1000000), "100만+": (1000000, 10**12)}
    days = {"전체": None, "최근 7일": 7, "최근 30일": 30, "최근 90일": 90, "최근 1년": 365}[period]

    def keep(v):
        if kind == "쇼핑" and v["category_type"] != "SHOP":
            return False
        if kind == "일반" and v["category_type"] != "GENERAL":
            return False
        lo, hi = view_map[view_rng]
        if not (lo <= (v["view_count"] or 0) < hi):
            return False
        r = v["outlier_ratio"] or 0
        if not (mut_min <= r <= mut_max):
            return False
        d = v["duration_sec"] or 0
        if length.startswith("숏폼") and d > 60:
            return False
        if length.startswith("롱폼") and d <= 60:
            return False
        if sub_sel and not any(sub_opts[s][0] <= v["subs"] < sub_opts[s][1] for s in sub_sel):
            return False
        if days and (not v["dt"] or v["dt"] < now - timedelta(days=days)):
            return False
        if q and q.lower() not in (v["title"] or "").lower() + v["ch_title"].lower():
            return False
        return True

    res = [v for v in videos if keep(v)]
    key = {"조회수 높은 순": lambda v: -(v["view_count"] or 0),
           "배수 높은 순": lambda v: -(v["outlier_ratio"] or 0),
           "최신순": lambda v: -(v["dt"].timestamp() if v["dt"] else 0)}[sort]
    res.sort(key=key)

    pages = max(1, -(-len(res) // PAGE_SIZE))
    st.write(f"**{len(res)}개** 영상")
    page = st.number_input(f"페이지 (1~{pages})", 1, pages, 1) if pages > 1 else 1
    chunk = res[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    for i in range(0, len(chunk), 4):
        cols = st.columns(4)
        for col, v in zip(cols, chunk[i:i + 4]):
            with col, st.container(border=True):
                vid = v["video_id"]
                st.image(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", use_container_width=True)
                r = v["outlier_ratio"] or 0
                cls = "fire" if r >= 10 else ("hot" if r >= 3 else "")
                kind_txt = "쇼핑" if v["category_type"] == "SHOP" else "일반"
                lbadge = ' <span class="badge learn">학습 카드</span>' if vid in learned else ""
                st.markdown(
                    f'<span class="badge {cls}">🔥 {r:.1f}x</span> <span class="badge">{kind_txt}</span>{lbadge}'
                    f'<div class="vtitle">{(v["title"] or "").replace("<", "&lt;")}</div>'
                    f'<div class="meta">{v["ch_title"]} (구독자 {fmt_n(v["subs"])})<br>'
                    f'👁 {fmt_n(v["view_count"])} · 👍 {fmt_n(v["like_count"])} · {int(v["duration_sec"] or 0)}초<br>'
                    f'{v["dt"].strftime("%Y-%m-%d") if v["dt"] else "날짜 없음"}</div>',
                    unsafe_allow_html=True,
                )
                st.link_button("유튜브에서 보기", f"https://www.youtube.com/shorts/{vid}", use_container_width=True)

# ---------------------------------------------------------------- 채널 보기
with tab_c:
    st.caption("일일 조회수 증가 등 '매일 수집해야 알 수 있는 값'은 DB에 없어 표시하지 않습니다(없음).")
    rows = []
    for c in channels:
        vs = [v for v in videos if v["channel_id"] == c["channel_id"]]
        shop = sum(1 for v in vs if v["category_type"] == "SHOP")
        cat = "쇼핑" if vs and shop * 2 >= len(vs) else ("일반" if vs else "없음")
        recent = [v for v in vs if v["dt"] and v["dt"] >= now - timedelta(days=90)]
        rows.append({
            "채널": c["title"], "핸들": c["handle"], "분류": cat,
            "구독자": c["subscriber_count"] or 0, "평균 조회수(DB 저장값)": c["avg_views"] or 0,
            "수집된 영상 수": len(vs),
            "최근 90일 영상 수": len(recent),
            "최근 90일 평균 조회수": int(sum(v["view_count"] for v in recent) / len(recent)) if recent else None,
            "최고 배수": max([v["outlier_ratio"] or 0 for v in vs], default=None),
            "마지막 수집": (c["last_scanned_at"] or "")[:10] or "없음",
            "일일 증가": "없음",
        })
    c1, c2 = st.columns(2)
    ck = c1.radio("종류", ["전체", "쇼핑", "일반"], horizontal=True, key="ck")
    sk = c2.selectbox("정렬", ["구독자", "평균 조회수(DB 저장값)", "최근 90일 평균 조회수", "최고 배수"], key="cs")
    rows = [r for r in rows if ck == "전체" or r["분류"] == ck]
    rows.sort(key=lambda r: -(r[sk] or 0))
    st.dataframe(rows, use_container_width=True, hide_index=True)
