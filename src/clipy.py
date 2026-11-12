"""
로컬 CLIPY — 레퍼런스 영상·채널 탐색 화면 (T-052). 읽기 전용, 배포 안 함.
실행: $env:PYTHONPATH='src'; python -m streamlit run src/clipy.py --server.port 8502
DB(data/shorts_db.sqlite)는 읽기 전용으로만 연다. 새로 수집하는 기능은 없다.
"""

import re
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
            "published_at, category_type, outlier_ratio, created_at, description, pinned_comment FROM reference_shorts")]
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
    """문자열 → UTC 기준 naive datetime. 시간대 표시가 없으면 UTC로 본다(DB created_at = SQLite CURRENT_TIMESTAMP = UTC)."""
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).replace(tzinfo=None)
    except Exception:
        return None


def kst(d):
    """UTC naive → 한국 시간(UTC+9). 화면에 날짜를 보일 때는 항상 이걸 거친다."""
    return d + timedelta(hours=9) if d else None


# 쇼핑 판정: learning/criteria.md C-05. 설명란 또는 고정댓글 칸에 쇼핑 링크·구매 안내·수수료 고지 문구가 있으면 SHOP.
# 키워드는 learning/samples/_measure 40개와 대조해 40/40 일치하도록 맞춤. src/collector.py의 저장 분류(category_type)와는 다르다.
C05_WORDS = ["링크", "스티커", "쿠팡", "제휴", "수수료", "파트너스", "좌측이미지", "이미지 클릭", "이미지클릭",
             "구매 가능", "구매가능", "구매하", "구매 링크"]
SOCIAL = ["youtube.com", "youtu.be", "instagram.com", "tiktok.com", "facebook.com", "twitter.com", "x.com",
          "threads.net", "discord.gg", "chzzk", "soop", "twitch", "cafe.naver.com"]


def _evidence(text):
    hits = [w for w in C05_WORDS if w in text]
    if any(not any(s in u.lower() for s in SOCIAL) for u in re.findall(r"https?://[^\s)\]>\"']+", text)):
        hits.append("쇼핑 링크 주소")
    return hits


def classify_c05(desc, pinned):
    """(SHOP/GENERAL, 근거 문장). 고정댓글 칸에는 일반 상위 댓글이 섞여 있을 수 있다(OQ-10)."""
    d, p = _evidence(desc or ""), _evidence(pinned or "")
    if not d and not p:
        return "GENERAL", "설명란·고정댓글 칸에 링크·구매 안내 문구 없음"
    parts = []
    if d:
        parts.append("설명란: " + ", ".join(d))
    if p:
        parts.append("고정댓글 칸: " + ", ".join(p) + " (일반 댓글 섞임 가능)")
    return "SHOP", " / ".join(parts)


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
    v["cls"], v["why"] = classify_c05(v["description"], v["pinned_comment"])
now = datetime.utcnow()

last_collect = max([parse_dt(v["created_at"]) for v in videos if v["created_at"]] or [None], default=None)
st.title("🔎 로컬 CLIPY")
st.caption(
    f"레퍼런스 영상 {len(videos)}개 · 채널 {len(channels)}개 · 마지막 수집일(한국 시간) "
    f"{kst(last_collect).strftime('%Y-%m-%d') if last_collect else '확인 안 됨'} (이 화면은 수집하지 않고 저장된 데이터만 보여 줍니다)"
)

tab_v, tab_c = st.tabs(["🎞️ 영상 보기", "📺 채널 보기"])

# ---------------------------------------------------------------- 영상 보기
with tab_v:
    top = st.columns([1, 1, 1, 1])
    kind = top[0].radio("종류", ["전체", "쇼핑", "일반"], horizontal=True,
                     help="학습 분류 규칙 C-05: 설명란/고정댓글에 쇼핑 링크·구매 안내·수수료 고지가 있으면 쇼핑. 카드의 쇼핑/일반 배지에 마우스를 올리면 근거가 보임.")
    view_rng = top[1].selectbox("조회수", ["전체", "~10만", "10~50만", "50~100만", "100만+"])
    mut_opt = top[2].selectbox("돌연변이 배수(채널 평균 대비)", ["전체", "2x 이상", "3x 이상", "5x 이상", "10x 이상", "직접 입력"],
                              help="수집 때 계산해 저장한 값(outlier_ratio) = 영상 조회수 ÷ 수집 당시 그 채널의 평균 조회수(120초 이하 영상 전체 평균). 이후 조회수·평균이 바뀌어 지금 계산값과 다를 수 있음.")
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
        if kind == "쇼핑" and v["cls"] != "SHOP":
            return False
        if kind == "일반" and v["cls"] != "GENERAL":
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
                kind_txt = "쇼핑" if v["cls"] == "SHOP" else "일반"
                why = v["why"].replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
                lbadge = ' <span class="badge learn">학습 카드</span>' if vid in learned else ""
                st.markdown(
                    f'<span class="badge {cls}">🔥 {r:.1f}x</span> <span class="badge" title="판정 근거(C-05) {why}">{kind_txt}</span> <span style="font-size:11px;color:#64748B">{why[:26]}</span>{lbadge}'
                    f'<div class="vtitle">{(v["title"] or "").replace("<", "&lt;")}</div>'
                    f'<div class="meta">{v["ch_title"]} (구독자 {fmt_n(v["subs"])})<br>'
                    f'👁 {fmt_n(v["view_count"])} · 👍 {fmt_n(v["like_count"])} · {int(v["duration_sec"] or 0)}초<br>'
                    f'{kst(v["dt"]).strftime("%Y-%m-%d") if v["dt"] else "날짜 없음"}</div>',
                    unsafe_allow_html=True,
                )
                st.link_button("유튜브에서 보기", f"https://www.youtube.com/shorts/{vid}", use_container_width=True)

# ---------------------------------------------------------------- 채널 보기
with tab_c:
    st.caption("일일 조회수 증가 등 '매일 수집해야 알 수 있는 값'은 DB에 없어 표시하지 않습니다(없음).")
    rows = []
    for c in channels:
        vs = [v for v in videos if v["channel_id"] == c["channel_id"]]
        shop = sum(1 for v in vs if v["cls"] == "SHOP")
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
