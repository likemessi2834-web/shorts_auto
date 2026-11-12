"""
로컬 CLIPY — 레퍼런스 영상·채널 탐색 화면 (T-052). 읽기 전용, 배포 안 함.
실행: $env:PYTHONPATH='src'; python -m streamlit run src/clipy.py --server.port 8502
DB(data/shorts_db.sqlite)는 읽기 전용으로만 연다. 새로 수집하는 기능은 없다(수집: python src/collector.py --run-all).
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

from collector import classify_c05, load_rules  # 쇼핑 판정(C-05)·채널 규칙 정본은 collector.py 하나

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
            "published_at, category_type, outlier_ratio, created_at, description, pinned_comment, video_kind FROM reference_shorts")]
        try:  # T-052c 일일 스냅숏 (없으면 빈 값)
            ds = [tuple(r) for r in conn.execute("SELECT video_id, date_kst, views FROM daily_stats ORDER BY date_kst")]
            cd = [tuple(r) for r in conn.execute("SELECT channel_id, date_kst, subscribers FROM channel_daily ORDER BY date_kst")]
            snap_at = conn.execute("SELECT MAX(collected_at) FROM daily_stats").fetchone()[0]
        except sqlite3.Error:
            ds, cd, snap_at = [], [], None
    finally:
        conn.close()
    return ch, vd, ds, cd, snap_at


def daily_gain(rows):
    """rows: (id, date, value) 날짜 오름차순 → {id: (하루 증가량, 현재값)}. 스냅숏 2일 미만이면 증가량 None.
    마지막 두 스냅숏의 차이를 날짜 간격으로 나눈 값(수집을 며칠 거르면 평균)."""
    by = {}
    for i, d, x in rows:
        if x is not None:
            by.setdefault(i, []).append((d, x))
    out = {}
    for i, s in by.items():
        if len(s) >= 2:
            gap = (datetime.fromisoformat(s[-1][0]) - datetime.fromisoformat(s[-2][0])).days or 1
            out[i] = ((s[-1][1] - s[-2][1]) / gap, s[-1][1])
        else:
            out[i] = (None, s[-1][1])
    return out


def fmt_gain(g):
    if g is None:
        return "내일부터 계산"
    return f"{'+' if g >= 0 else ''}{fmt_n(int(round(g)))}/일"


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


if not DB_PATH.exists():
    st.error("데이터 파일(data/shorts_db.sqlite)이 없습니다.")
    st.stop()

channels, videos, daily_rows, ch_daily_rows, snap_at = load_data()
v_gain = daily_gain(daily_rows)
c_gain = daily_gain(ch_daily_rows)
snap_days = len({r[1] for r in daily_rows})
learned = {p.stem for p in SAMPLES.glob("*.md")} if SAMPLES.exists() else set()
_rules = load_rules()
no_ratio = set(_rules["high_views_only"])  # 구독자 대비 조회수가 왜곡된 채널: 배수 제외(T-055b)
channels = [c for c in channels if c["channel_id"] not in _rules["excluded"]]   # 제외 목록 채널은 보이지 않게
videos = [v for v in videos if v["channel_id"] not in _rules["excluded"]]
ch_by_id = {c["channel_id"]: c for c in channels}
for v in videos:
    if v["channel_id"] in no_ratio:
        v["outlier_ratio"] = None
    v["dt"] = parse_dt(v["published_at"])
    c = ch_by_id.get(v["channel_id"], {})
    v["ch_title"] = c.get("title", "?")
    v["subs"] = c.get("subscriber_count") or 0
    v["cls"], v["why"] = classify_c05(v["description"], v["pinned_comment"])
    v["gain"], v["cur_views"] = v_gain.get(v["video_id"], (None, None))
now = datetime.utcnow()

last_collect = max([parse_dt(v["created_at"]) for v in videos if v["created_at"]] or [None], default=None)
st.title("🔎 로컬 CLIPY")
st.caption(
    f"레퍼런스 영상 {len(videos)}개 · 채널 {len(channels)}개 · 마지막 수집일(한국 시간) "
    f"{kst(last_collect).strftime('%Y-%m-%d') if last_collect else '확인 안 됨'} (이 화면은 수집하지 않고 저장된 데이터만 보여 줍니다)"
)
st.caption(
    f"일일 수치 마지막 수집(한국 시간): {snap_at[:16].replace('T', ' ') if snap_at else '없음'} · 쌓인 날짜 {snap_days}일 · "
    + ("하루 증가량 표시 중" if snap_days >= 2 else "하루 증가량은 내일부터 계산")
    + " · 수집 명령: python src/collector.py --run-all"
)

tab_v, tab_c = st.tabs(["🎞️ 영상 보기", "📺 채널 보기"])

# ---------------------------------------------------------------- 영상 보기
with tab_v:
    top = st.columns([1, 1, 1, 1])
    kind = top[0].radio("종류", ["전체", "쇼핑", "일반"], horizontal=True,
                     help="학습 분류 규칙 C-05: 설명란/고정댓글에 쇼핑 링크·구매 안내·수수료 고지가 있으면 쇼핑. 카드의 쇼핑/일반 배지에 마우스를 올리면 근거가 보임.")
    view_rng = top[1].selectbox("조회수", ["전체", "~10만", "10~50만", "50~100만", "100만+"])
    mut_opt = top[2].selectbox("돌연변이 배수(채널 평균 대비)", ["전체", "2x 이상", "3x 이상", "5x 이상", "10x 이상", "직접 입력"],
                              help="수집 때 계산해 저장한 값(outlier_ratio) = 영상 조회수 ÷ 수집 당시 그 채널의 평균 조회수(같은 종류, 쇼츠는 180초 이하·롱폼은 그 초과 영상 평균). 이후 조회수·평균이 바뀌어 지금 계산값과 다를 수 있음.")
    sort = top[3].selectbox("정렬", ["조회수 높은 순", "배수 높은 순", "최신순", "하루 증가량 높은 순"],
                        help="하루 증가량은 매일 수집한 조회수 스냅숏이 2일 이상 있어야 계산됨. 없는 영상은 맨 뒤.")
    row2 = st.columns([1, 1, 1, 1])
    mut_min, mut_max = 0.0, 9999.0
    if mut_opt == "직접 입력":
        mut_min = row2[0].number_input("최소 배수", 0.0, 9999.0, 1.0, 0.5)
        mut_max = row2[0].number_input("최대 배수", 0.0, 9999.0, 9999.0, 0.5)
    elif mut_opt != "전체":
        mut_min = float(mut_opt.split("x")[0])
    vkind = row2[1].selectbox("영상 종류", ["전체", "쇼츠 (180초 이하)", "롱폼 (180초 초과)"])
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
        if (mut_min > 0 or mut_max < 9999.0) and v["outlier_ratio"] is None:   # 배수 제외 채널은 배수 필터에서 빠짐
            return False
        if not (mut_min <= r <= mut_max):
            return False
        if vkind.startswith("쇼츠") and v["video_kind"] != "SHORT":
            return False
        if vkind.startswith("롱폼") and v["video_kind"] != "LONG":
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
           "최신순": lambda v: -(v["dt"].timestamp() if v["dt"] else 0),
           "하루 증가량 높은 순": lambda v: (v["gain"] is None, -(v["gain"] or 0))}[sort]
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
                ratio_txt = "배수 제외(소채널)" if v["outlier_ratio"] is None else f"🔥 {r:.1f}x"
                kind_txt = "쇼핑" if v["cls"] == "SHOP" else "일반"
                why = v["why"].replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
                lbadge = ' <span class="badge learn">학습 카드</span>' if vid in learned else ""
                st.markdown(
                    f'<span class="badge {cls}">{ratio_txt}</span> <span class="badge" title="판정 근거(C-05) {why}">{kind_txt}</span> <span style="font-size:11px;color:#64748B">{why[:26]}</span>{lbadge}'
                    f'<div class="vtitle">{(v["title"] or "").replace("<", "&lt;")}</div>'
                    f'<div class="meta">{v["ch_title"]} (구독자 {fmt_n(v["subs"])})<br>'
                    f'👁 {fmt_n(v["view_count"])} · 👍 {fmt_n(v["like_count"])} · {"쇼츠" if v["video_kind"] == "SHORT" else "롱폼"} {int(v["duration_sec"] or 0)}초<br>'
                    f'📈 하루 {fmt_gain(v["gain"])}' + (f' (현재 {fmt_n(v["cur_views"])})' if v["cur_views"] is not None else '') + '<br>'
                    f'{kst(v["dt"]).strftime("%Y-%m-%d") if v["dt"] else "날짜 없음"}</div>',
                    unsafe_allow_html=True,
                )
                st.link_button("유튜브에서 보기", f"https://www.youtube.com/{'shorts/' if v['video_kind'] == 'SHORT' else 'watch?v='}{vid}", use_container_width=True)

# ---------------------------------------------------------------- 채널 보기
with tab_c:
    st.caption("하루 증가는 매일 수집한 스냅숏 2일치 이상이 있어야 계산됩니다. 1일뿐이면 '내일부터 계산'. 영상 하루 증가 = 수집된 영상들의 하루 조회수 증가 합.")
    cc1, cc2 = st.columns(2)
    ckind = cc1.selectbox("영상 종류(채널 안에서 센 영상)", ["전체", "쇼츠", "롱폼"], key="ckind")
    via_opts = {"seed": "시드(처음 6개+직접 지정)", "link": "링크로 직접 추가", "unknown": "이전 자동 확장"}
    cvia = cc2.selectbox("발굴 경로", ["전체", "시드", "링크 직접 추가", "키워드 검색", "이전 자동 확장"], key="cvia")
    by_ch = {}
    for v in videos:
        if ckind == "전체" or (ckind == "쇼츠") == (v["video_kind"] == "SHORT"):
            by_ch.setdefault(v["channel_id"], []).append(v)
    rows = []
    for c in channels:
        via = c.get("added_via") or "unknown"
        via_txt = "키워드 검색: " + via[8:] if via.startswith("keyword:") else {"seed": "시드", "link": "링크 직접 추가"}.get(via, "이전 자동 확장")
        if cvia != "전체" and not via_txt.startswith(cvia):
            continue
        vs = by_ch.get(c["channel_id"], [])
        shop = sum(1 for v in vs if v["cls"] == "SHOP")
        cat = "쇼핑" if vs and shop * 2 >= len(vs) else ("일반" if vs else "없음")
        recent = [v for v in vs if v["dt"] and v["dt"] >= now - timedelta(days=90)]
        rows.append({
            "채널": c["title"], "핸들": c["handle"], "분류": cat,
            "발굴일": kst(parse_dt(c.get("added_at"))).strftime("%Y-%m-%d") if parse_dt(c.get("added_at")) else "없음",
            "발굴 경로": via_txt,
            "구독자": c["subscriber_count"] or 0, "평균 조회수(DB 저장값)": c["avg_views"] or 0,
            "수집된 영상 수": len(vs),
            "최근 90일 영상 수": len(recent),
            "최근 90일 평균 조회수": int(sum(v["view_count"] for v in recent) / len(recent)) if recent else None,
            "최고 배수": max([v["outlier_ratio"] or 0 for v in vs if v["outlier_ratio"] is not None], default=None),
            "마지막 수집": (c["last_scanned_at"] or "")[:10] or "없음",
            "구독자 하루 증가": fmt_gain(c_gain.get(c["channel_id"], (None, 0))[0]),
            "영상 조회수 하루 증가 합": fmt_gain(sum(g for g in (v["gain"] for v in vs) if g is not None) if any(v["gain"] is not None for v in vs) else None),
            "_sg": c_gain.get(c["channel_id"], (None, 0))[0],
            "_vg": sum(v["gain"] or 0 for v in vs) if any(v["gain"] is not None for v in vs) else None,
        })
    c1, c2 = st.columns(2)
    ck = c1.radio("종류", ["전체", "쇼핑", "일반"], horizontal=True, key="ck")
    sk = c2.selectbox("정렬", ["구독자", "평균 조회수(DB 저장값)", "최근 90일 평균 조회수", "최고 배수", "구독자 하루 증가", "영상 조회수 하루 증가 합"], key="cs")
    rows = [r for r in rows if ck == "전체" or r["분류"] == ck]
    skey = {"구독자 하루 증가": "_sg", "영상 조회수 하루 증가 합": "_vg"}.get(sk, sk)
    rows.sort(key=lambda r: (r[skey] is None, -(r[skey] or 0)))
    st.dataframe([{k: x for k, x in r.items() if not k.startswith("_")} for r in rows], use_container_width=True, hide_index=True)
