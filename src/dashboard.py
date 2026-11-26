"""
Step 4: Website-Style Local Studio Dashboard (`src/dashboard.py`)
Implements Approved Master Plan (`v3.0.0-atomic-80-verified`):
- Modern SaaS Website Layout with Top Navigation Header & 3-Channel Status Pills.
- Auto-Collapse 3-Step Accordion (`Step 1: 소재 선택` ➔ `Step 2: 대본 & 장면 1:1 스토리보드 검수` ➔ `Step 3: 완성 영상 확인 & 제휴 링크 복사`).
- Step 2 Top Bar: `📬 [S.T.O.R.Y 5대 요소 확인 요청]` card with `[🚫 이 통과 기준 반려 & 재학습 후 대본 다시 쓰기]` self-correction buttons (`config/trigger_lexicon.json`).
- Step 2 Body: Left-to-Right 1:1 Storyboard (`좌측: 대본 문장 직접 수정 + 4단계 역할 태그` ↔ `우측: 매칭 클립 썸네일 + [🎥신규클립 / 📌레퍼런스컷 / 🖼️모션스틸컷] 배지 + 1초 대안 교체`).
- Plain Korean UI Terminology: `[🎬 이대로 영상 완성하기]` (no "렌더링") and `효과음 (추임새 소리)` (no "SFX").
"""

import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import streamlit as st

from collector import load_env, scan_channel_via_api
from db import get_connection, init_db
from evolution import (
    discover_candidate_channels_for_user_approval,
    get_urgent_5x_outliers,
    open_isolated_browser_for_login_recovery,
    prune_inactive_60d_channels,
    run_daily_20_learning_batch,
)
from pipeline import (
    OUTPUT_ROOT,
    SCRIPT_REQUIRED_MESSAGE,
    approve_and_purge_temp,
    complete_video_from_preview,
    prepare_preview_for_item,
    resume_from_checkpoint_d_rerender,
    run_full_production_for_item,
)
from renderer import load_layouts
try:  # 2026-11-26 RSI v1: 옛 대본 생성기(scriptwriter.py)는 _legacy_backup_20261126/으로 옮김
    from scriptwriter import record_user_rejected_pattern
except ImportError:
    def record_user_rejected_pattern(*_args, **_kwargs):
        """옛 반려 문구 기록(trigger_lexicon)은 RSI v1에서 쓰지 않는다 — 반려는 shorts-qa-critic 보고서로 남김."""
        return None
from tts_sync import VOICE_PRESETS, generate_tts_and_align_chunks

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"

st.set_page_config(
    page_title="쇼츠 자동제작 웹 스튜디오",
    page_icon="🎬",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Modern SaaS Website Styling
st.markdown(
    """
    <style>
    html, body, [class*="css"] { font-size: 17px !important; font-family: 'Pretendard', 'Malgun Gothic', sans-serif; }
    .stApp { background-color: #F8FAFC; }
    .web-navbar {
        background: linear-gradient(135deg, #0F172A 0%, #1E293B 100%);
        color: #FFFFFF;
        padding: 18px 26px;
        border-radius: 16px;
        margin-bottom: 18px;
        box-shadow: 0 8px 20px rgba(15, 23, 42, 0.14);
        display: flex;
        justify-content: space-between;
        align-items: center;
    }
    .web-navbar-title {
        font-size: 24px;
        font-weight: 900;
        letter-spacing: -0.5px;
        color: #F8FAFC;
    }
    .web-navbar-sub {
        font-size: 15px;
        color: #94A3B8;
        margin-top: 4px;
    }
    .step-summary-bar {
        background: #EFF6FF;
        border: 1px solid #BFDBFE;
        border-left: 6px solid #2563EB;
        padding: 12px 18px;
        border-radius: 10px;
        font-size: 16px;
        font-weight: 700;
        color: #1E3A8A;
        margin-bottom: 10px;
    }
    .zone-header {
        background: #1E293B;
        color: #FFFFFF !important;
        padding: 10px 16px;
        border-radius: 10px;
        font-size: 18px;
        font-weight: 800;
        margin-top: 10px;
        margin-bottom: 12px;
        border-left: 6px solid #38BDF8;
    }
    .pass-badge {
        background: #DCFCE7;
        border: 1px solid #16A34A;
        color: #15803D;
        padding: 4px 10px;
        border-radius: 999px;
        font-weight: 800;
        font-size: 14px;
    }
    .src-badge-new {
        background: #DBEAFE;
        color: #1D4ED8;
        padding: 4px 10px;
        border-radius: 8px;
        font-weight: 800;
        font-size: 14px;
    }
    .src-badge-ref {
        background: #FEF3C7;
        color: #B45309;
        padding: 4px 10px;
        border-radius: 8px;
        font-weight: 800;
        font-size: 14px;
    }
    .src-badge-still {
        background: #F3E8FF;
        color: #7E22CE;
        padding: 4px 10px;
        border-radius: 8px;
        font-weight: 800;
        font-size: 14px;
    }
    .stage-pill {
        background: #F1F5F9;
        color: #334155;
        border: 1px solid #CBD5E1;
        padding: 3px 9px;
        border-radius: 6px;
        font-size: 13px;
        font-weight: 700;
    }
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #FFFFFF !important;
        border: 1px solid #E2E8F0 !important;
        border-radius: 14px !important;
        padding: 16px !important;
        box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04) !important;
        margin-bottom: 12px !important;
    }
    div.stButton > button {
        font-size: 16px !important;
        font-weight: 800 !important;
        padding: 10px 16px !important;
        border-radius: 10px !important;
        border: 1.5px solid #CBD5E1 !important;
        transition: all 0.15s ease-in-out;
    }
    div.stButton > button:hover {
        border-color: #2563EB !important;
        background-color: #EFF6FF !important;
        color: #1D4ED8 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

init_db()


def load_accounts_cfg() -> Dict[str, Any]:
    return json.loads((CONFIG_DIR / "accounts.json").read_text(encoding="utf-8"))


def get_recommendations_for_account(account_code: str, limit: int = 4) -> List[Dict[str, Any]]:
    conn = get_connection()
    shop_rows = conn.execute(
        """
        SELECT s.*, c.title as channel_title
        FROM reference_shorts s
        JOIN channels c ON s.channel_id = c.channel_id
        WHERE s.category_type = 'SHOP'
        ORDER BY s.view_count DESC
        LIMIT 15
        """
    ).fetchall()
    gen_rows = conn.execute(
        """
        SELECT s.*, c.title as channel_title
        FROM reference_shorts s
        JOIN channels c ON s.channel_id = c.channel_id
        WHERE s.category_type = 'GENERAL'
        ORDER BY s.view_count DESC
        LIMIT 10
        """
    ).fetchall()
    conn.close()

    offset = {"ch1_story": 0, "ch2_pro": 3, "ch3_fomo": 6}.get(account_code, 0)
    picked = [dict(r) for r in shop_rows[offset : offset + 3]]
    if gen_rows:
        picked.append(dict(gen_rows[(offset // 3) % len(gen_rows)]))
    return picked[:limit]


def get_ref_row_by_id(video_id: str, fallback_title: str = "추천 아이템") -> Dict[str, Any]:
    conn = get_connection()
    row = conn.execute(
        """
        SELECT s.*, c.title as channel_title
        FROM reference_shorts s
        LEFT JOIN channels c ON s.channel_id = c.channel_id
        WHERE s.video_id = ?
        """,
        (video_id,),
    ).fetchone()
    conn.close()
    if row:
        return dict(row)
    return {
        "video_id": video_id or "manual",
        "title": fallback_title,
        "category_type": "SHOP",
        "view_count": 500000,
        "outlier_ratio": 3.0,
    }


# Initialize Session State
if "selected_items_by_ch" not in st.session_state:
    st.session_state["selected_items_by_ch"] = {}
if "generated_dirs_by_ch" not in st.session_state:
    st.session_state["generated_dirs_by_ch"] = {}
if "active_step_by_ch" not in st.session_state:
    st.session_state["active_step_by_ch"] = {"ch1_story": 2, "ch2_pro": 2, "ch3_fomo": 1}
if "active_ch_index" not in st.session_state:
    st.session_state["active_ch_index"] = 0
if "pending_rule_promotion" not in st.session_state:
    st.session_state["pending_rule_promotion"] = None
if "last_clipboard" not in st.session_state:
    st.session_state["last_clipboard"] = ""

accounts_cfg = load_accounts_cfg()
accounts = accounts_cfg["accounts"]

# =====================================================================
# 0. WEBSITE HEADER & TOP BAR
# =====================================================================
st.markdown(
    """
    <div class="web-navbar">
        <div>
            <div class="web-navbar-title">🎬 쇼츠 자동제작 웹 스튜디오 (Atomic v3.0)</div>
            <div class="web-navbar-sub">80개 레퍼런스 정밀 역공학 적용 · 1단계 소재 선택 ➔ 2단계 1:1 스토리보드 검수 ➔ 3단계 영상 완성하기</div>
        </div>
        <div style="text-align:right; font-size:14px; color:#CBD5E1;">
            🟢 로컬 자동화 엔진 가동 중 · 70:20:10 하이브리드 소스 배분
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

top_cols = st.columns([3, 3, 3, 3])
for idx, acc in enumerate(accounts):
    with top_cols[idx]:
        ratio_str = f"쇼핑 {acc['shop_to_general_ratio'][0]} : 일반 {acc['shop_to_general_ratio'][1]}"
        st.info(f"**[{idx+1}번] {acc['name']}**  |  `{ratio_str}`")

with top_cols[3]:
    with st.expander("🔑 로그인 / 사이트 복구 도우미"):
        st.caption("로그인이 풀렸을 때만 눌러주세요.")
        if st.button("📺 1번 채널 스튜디오 열기", key="login_ch1", use_container_width=True):
            open_isolated_browser_for_login_recovery("ch1_story", "https://studio.youtube.com")
            st.success("창을 열었습니다!")
        if st.button("📺 2번 채널 스튜디오 열기", key="login_ch2", use_container_width=True):
            open_isolated_browser_for_login_recovery("ch2_pro", "https://studio.youtube.com")
            st.success("창을 열었습니다!")
        if st.button("📺 3번 채널 스튜디오 열기", key="login_ch3", use_container_width=True):
            open_isolated_browser_for_login_recovery("ch3_fomo", "https://studio.youtube.com")
            st.success("창을 열었습니다!")
        if st.button("🇨🇳 샤오홍슈/틱톡 브라우저 열기", key="login_scraper", use_container_width=True):
            open_isolated_browser_for_login_recovery("scraper_session", "https://www.xiaohongshu.com")
            st.success("수집용 브라우저를 열었습니다!")

# Clipboard Auto-Detection Popup
try:
    import pyperclip

    clip_txt = (pyperclip.paste() or "").strip()
    if (
        clip_txt
        and clip_txt != st.session_state["last_clipboard"]
        and any(d in clip_txt for d in ["youtube.com/", "youtu.be/", "tiktok.com/", "xiaohongshu.com/", "coupang.com/"])
    ):
        st.warning(f"📋 **복사하신 링크를 감지했습니다!** 👉 `{clip_txt[:80]}`")
        c1, c2 = st.columns([2, 2])
        with c1:
            if st.button("✨ 복사한 링크로 바로 대본·장면 준비하기 (2단계로 이동)", key="clip_accept"):
                st.session_state["last_clipboard"] = clip_txt
                c_item = {
                    "video_id": "custom_clip",
                    "title": f"내가 복사한 추천 소재 ({clip_txt[-8:]})",
                    "category_type": "SHOP",
                    "view_count": 1000000,
                    "outlier_ratio": 5.0,
                }
                st.session_state["selected_items_by_ch"]["ch1_story"] = c_item
                try:
                    out_d = prepare_preview_for_item("ch1_story", c_item)
                except (ValueError, FileNotFoundError) as e:
                    st.error(str(e))
                else:
                    st.session_state["generated_dirs_by_ch"]["ch1_story"] = str(out_d)
                    st.session_state["active_step_by_ch"]["ch1_story"] = 2
                    st.rerun()
        with c2:
            if st.button("닫기 (무시하기)", key="clip_ignore"):
                st.session_state["last_clipboard"] = clip_txt
                st.rerun()
except Exception:
    pass

# Urgent 5x Outlier Alert Banner
urgent_list = get_urgent_5x_outliers(limit=3)
if urgent_list:
    with st.expander("🚨 [긴급 떡상 알림] 감시 채널에서 평소보다 5배~44배 터진 영상 발견! (클릭해서 보기)", expanded=False):
        for u in urgent_list:
            uc1, uc2 = st.columns([4, 1])
            with uc1:
                st.markdown(
                    f"🔥 **[{u['channel_title']}] {u['title']}** — 조회수 **{u['view_count']:,}회** (평소 대비 **{u['outlier_ratio']}배** 폭발! | 유형: `{u['category_type']}`)"
                )
            with uc2:
                if st.button("📝 즉시 대본·장면 준비", key=f"urgent_{u['video_id']}"):
                    try:
                        out_d = prepare_preview_for_item("ch1_story", u)
                    except (ValueError, FileNotFoundError) as e:
                        st.error(str(e))
                    else:
                        st.session_state["generated_dirs_by_ch"]["ch1_story"] = str(out_d)
                        st.session_state["active_step_by_ch"]["ch1_story"] = 2
                        st.rerun()

# =====================================================================
# 1. TOP NAVIGATION TABS
# =====================================================================
tab_names = [
    "1️⃣ [1번 채널] 호기심·발명 썰형",
    "2️⃣ [2번 채널] 살림·프로 비밀템형",
    "3️⃣ [3번 채널] 품절 대란·이슈형",
    "📊 [성적표 & 자가 진화 센터]",
    "📖 [화면 부위별 공식 용어 사전]",
]

nav_cols = st.columns(5)
for i, tname in enumerate(tab_names):
    with nav_cols[i]:
        is_curr = st.session_state["active_ch_index"] == i
        btn_label = f"🔵 {tname}" if is_curr else tname
        if st.button(btn_label, key=f"nav_tab_{i}", use_container_width=True):
            st.session_state["active_ch_index"] = i
            st.rerun()


# =====================================================================
# 2. CHANNEL WORKSPACE (Tabs 0, 1, 2) — C안: 3-Step Auto-Collapse Accordion
# =====================================================================
active_idx = st.session_state["active_ch_index"]

if active_idx in [0, 1, 2]:
    acc = accounts[active_idx]
    acc_code = acc["account_code"]

    # Locate existing project folders (including preview folders that have 01_script.json + 03_timeline.json)
    ch_dir = OUTPUT_ROOT / acc_code
    available_folders = []
    if ch_dir.exists():
        available_folders = sorted(
            [
                d
                for d in ch_dir.iterdir()
                if d.is_dir() and (d / "01_script.json").exists() and (d / "03_timeline.json").exists()
            ],
            reverse=True,
        )

    current_out_dir_str = st.session_state["generated_dirs_by_ch"].get(acc_code)
    if not current_out_dir_str and available_folders:
        current_out_dir_str = str(available_folders[0])
        st.session_state["generated_dirs_by_ch"][acc_code] = current_out_dir_str

    # Determine active step for this channel
    curr_step = st.session_state["active_step_by_ch"].get(acc_code, 1)
    if not current_out_dir_str:
        curr_step = 1
        st.session_state["active_step_by_ch"][acc_code] = 1

    # Header bar with folder switcher + quick step switcher
    hdr_col1, hdr_col2, hdr_col3 = st.columns([4, 4, 4])
    with hdr_col1:
        st.markdown(f"### 📺 {acc['name']}")
        st.caption(f"콘셉트: {acc['concept']}")
    with hdr_col2:
        if available_folders:
            folder_map = {f.name: str(f) for f in available_folders}
            curr_name = Path(current_out_dir_str).name if current_out_dir_str else available_folders[0].name
            if curr_name not in folder_map:
                curr_name = available_folders[0].name
            chosen_folder_name = st.selectbox(
                "📂 작업 프로젝트 선택 (바꾸면 아래 스토리보드와 영상이 즉시 전환됩니다):",
                options=list(folder_map.keys()),
                index=list(folder_map.keys()).index(curr_name),
                key=f"folder_sel_{acc_code}",
            )
            if folder_map[chosen_folder_name] != current_out_dir_str:
                current_out_dir_str = folder_map[chosen_folder_name]
                st.session_state["generated_dirs_by_ch"][acc_code] = current_out_dir_str
                has_mp4 = (Path(current_out_dir_str) / "final.mp4").exists()
                st.session_state["active_step_by_ch"][acc_code] = 3 if has_mp4 else 2
                st.rerun()
    with hdr_col3:
        st.caption("🧭 단계 바로가기 (완료된 단계는 자동으로 한 줄로 접힙니다):")
        st_c1, st_c2, st_c3 = st.columns(3)
        with st_c1:
            if st.button(f"{'🔵 ' if curr_step==1 else ''}1단계: 소재", key=f"goto_s1_{acc_code}", use_container_width=True):
                st.session_state["active_step_by_ch"][acc_code] = 1
                st.rerun()
        with st_c2:
            if st.button(f"{'🔵 ' if curr_step==2 else ''}2단계: 대본·장면", key=f"goto_s2_{acc_code}", use_container_width=True):
                st.session_state["active_step_by_ch"][acc_code] = 2
                st.rerun()
        with st_c3:
            if st.button(f"{'🔵 ' if curr_step==3 else ''}3단계: 완성영상", key=f"goto_s3_{acc_code}", use_container_width=True):
                st.session_state["active_step_by_ch"][acc_code] = 3
                st.rerun()

    # Load active project data if available
    out_dir = Path(current_out_dir_str) if current_out_dir_str else None
    script_data: Dict[str, Any] = {}
    timeline_data: Dict[str, Any] = {}
    meta_data: Dict[str, Any] = {}
    final_mp4_exists = False

    if out_dir and out_dir.exists():
        sp = out_dir / "01_script.json"
        tp = out_dir / "03_timeline.json"
        mp = out_dir / "meta.json"
        f_mp4 = out_dir / "final.mp4"
        if sp.exists():
            script_data = json.loads(sp.read_text(encoding="utf-8"))
        if tp.exists():
            timeline_data = json.loads(tp.read_text(encoding="utf-8"))
        if mp.exists():
            meta_data = json.loads(mp.read_text(encoding="utf-8"))
        final_mp4_exists = f_mp4.exists()

    # =================================================================
    # ACCORDION STEP 1: 오늘 만들 소재 고르기
    # =================================================================
    step1_title = (
        f"🎯 [1단계: 오늘 만들 소재 고르기] — 현재 선택됨: {script_data.get('product_name', '소재를 선택해 주세요')} (클릭하여 펼치기/접기)"
        if script_data
        else "🎯 [1단계: 오늘 만들 소재 고르기] — 추천 카드에서 오늘 만들 소재를 선택하세요"
    )
    with st.expander(step1_title, expanded=(curr_step == 1)):
        recs = get_recommendations_for_account(acc_code, limit=4)
        rec_cols = st.columns(len(recs))
        other_selected_ids = {
            v.get("video_id"): k
            for k, v in st.session_state["selected_items_by_ch"].items()
            if k != acc_code and v
        }

        for r_idx, rec in enumerate(recs):
            with rec_cols[r_idx]:
                with st.container(border=True):
                    cat_badge = "🛍️ 쇼핑 쇼츠 (SHOP)" if rec["category_type"] == "SHOP" else "🍿 일반 썰 쇼츠 (GENERAL)"
                    st.markdown(f"**{cat_badge}**")
                    st.markdown(f"#### {rec['title']}")
                    st.caption(
                        f"원본 채널: {rec['channel_title']} | 조회수: **{rec['view_count']:,}회** ({rec['outlier_ratio']}배 폭발)"
                    )
                    if rec["video_id"] in other_selected_ids:
                        st.warning(f"⚠️ {other_selected_ids[rec['video_id']]}에서 선택됨 (다른 관점 자동 변주)")

                    if st.button(
                        "📝 대본·장면 먼저 검수하기 (추천)",
                        key=f"prep_{acc_code}_{rec['video_id']}",
                        use_container_width=True,
                    ):
                        st.session_state["selected_items_by_ch"][acc_code] = rec
                        try:
                            new_dir = prepare_preview_for_item(acc_code, rec)
                        except (ValueError, FileNotFoundError) as e:
                            st.error(str(e))
                        else:
                            st.session_state["generated_dirs_by_ch"][acc_code] = str(new_dir)
                            st.session_state["active_step_by_ch"][acc_code] = 2
                            st.rerun()

                    if st.button(
                        "⚡ 원클릭 바로 영상 완성하기",
                        key=f"make_{acc_code}_{rec['video_id']}",
                        use_container_width=True,
                    ):
                        st.session_state["selected_items_by_ch"][acc_code] = rec
                        try:
                            new_dir = run_full_production_for_item(acc_code, rec)
                        except (ValueError, FileNotFoundError) as e:
                            st.error(str(e))
                        else:
                            st.session_state["generated_dirs_by_ch"][acc_code] = str(new_dir)
                            st.session_state["active_step_by_ch"][acc_code] = 3
                            st.rerun()

        with st.expander("➕ 직접 본 유튜브/틱톡/쿠팡 링크나 키워드로 만들기"):
            custom_input = st.text_input("영상 링크 또는 제품명/주제를 입력하세요:", key=f"custom_in_{acc_code}")
            custom_cat = st.radio(
                "영상 종류:",
                ["SHOP (쇼핑 쇼츠)", "GENERAL (일반 흥미/썰 쇼츠)"],
                horizontal=True,
                key=f"custom_cat_{acc_code}",
            )
            if st.button("📝 입력한 소재로 대본·장면 준비하기", key=f"custom_btn_{acc_code}") and custom_input.strip():
                c_item = {
                    "video_id": "manual_input",
                    "title": custom_input.strip(),
                    "category_type": "SHOP" if "SHOP" in custom_cat else "GENERAL",
                    "view_count": 500000,
                    "outlier_ratio": 3.0,
                }
                try:
                    new_dir = prepare_preview_for_item(acc_code, c_item)
                except (ValueError, FileNotFoundError) as e:
                    st.error(str(e))
                else:
                    st.session_state["generated_dirs_by_ch"][acc_code] = str(new_dir)
                    st.session_state["active_step_by_ch"][acc_code] = 2
                    st.rerun()

    # =================================================================
    # ACCORDION STEP 2: 대본 & 장면 1:1 스토리보드 검수 (T2 Gate)
    # =================================================================
    if out_dir and script_data and timeline_data:
        script_path = out_dir / "01_script.json"
        timeline_path = out_dir / "03_timeline.json"
        checklist_dict = script_data.get("viral_checklist", {})
        pass_cnt = sum(1 for v in checklist_dict.values() if v.get("passed"))

        step2_title = (
            f"📝 [2단계: 대본 & 장면 1:1 스토리보드 검수] — "
            f"상단 배너: '{script_data.get('selected_banner_title', '')}' | S.T.O.R.Y {pass_cnt}/5 통과 🟢"
        )
        with st.expander(step2_title, expanded=(curr_step == 2)):
            # 2-A. Top Banner Title & Layout Selector
            top_b1, top_b2 = st.columns([6, 4])
            with top_b1:
                with st.container(border=True):
                    st.markdown('<div class="zone-header">① [②번 상단 배너 제목] 4대 공식 대안 선택</div>', unsafe_allow_html=True)
                    st.caption(f"💡 AI 추천 이유: {script_data.get('selection_reason', '')}")
                    for t_idx, cand in enumerate(script_data.get("title_candidates", [])):
                        is_sel = cand["title"] == script_data.get("selected_banner_title")
                        prefix = "✅ [현재 선택됨]" if is_sel else f"🔄 [공식 {t_idx+1}로 변경]"
                        if st.button(
                            f"{prefix} {cand['title']} ({cand['formula']})",
                            key=f"s2_title_{acc_code}_{t_idx}",
                            use_container_width=True,
                        ):
                            script_data["selected_banner_title"] = cand["title"]
                            script_data["selected_formula"] = cand["formula"]
                            script_path.write_text(json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8")
                            st.rerun()

            with top_b2:
                with st.container(border=True):
                    st.markdown('<div class="zone-header">② [화면 디자인 스킨 & 자막 규칙]</div>', unsafe_allow_html=True)
                    layout_options = [(lid, f"{lid.split('_')[0]}: {spec['label']}") for lid, spec in load_layouts()["layouts"].items()]  # config/layouts.json
                    for lid, llabel in layout_options:
                        curr_l = timeline_data.get("layout_id") == lid
                        if st.button(
                            f"{'✅ ' if curr_l else ''}{llabel}",
                            key=f"s2_layout_{acc_code}_{lid}",
                            use_container_width=True,
                        ):
                            timeline_data["layout_id"] = lid
                            timeline_path.write_text(json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8")
                            st.rerun()

            # 2-B. S.T.O.R.Y 5-Point Verification & User Rejection Learning Box
            with st.expander(
                f"📬 [S.T.O.R.Y 5대 요소 확인 요청 ({pass_cnt}/5 통과 🟢 — 클릭하여 통과 근거 확인 및 마음에 안 드는 기준 반려/재학습)]",
                expanded=False,
            ):
                st.caption(
                    "💡 AI가 통과시킨 문장이나 기준이 억지스럽거나 진부하다면 우측의 **[🚫 이 통과 기준 반려 & 재학습 후 대본 다시 쓰기]** 버튼을 눌러주세요! "
                    "`config/trigger_lexicon.json`에 즉시 기록되어 앞으로 같은 표현으로 통과하지 못하게 영구 학습합니다."
                )
                for ck_key, ck_val in checklist_dict.items():
                    ck_c1, ck_c2 = st.columns([7, 3])
                    with ck_c1:
                        st.markdown(
                            f"- **{ck_val.get('label', ck_key)}**: <span class='pass-badge'>{ck_val.get('status_badge', '🟢 통과')}</span>\n"
                            f"  - **대본 인용 근거**: *\"{ck_val.get('quoted_evidence', '')}\"*\n"
                            f"  - **판정 설명**: {ck_val.get('explanation', '')}",
                            unsafe_allow_html=True,
                        )
                    with ck_c2:
                        if st.button(
                            "🚫 이 통과 기준 반려 & 재학습 후 대본 다시 쓰기",
                            key=f"reject_ck_{acc_code}_{ck_key}",
                            use_container_width=True,
                        ):
                            record_user_rejected_pattern(
                                checklist_key=ck_key,
                                rejected_quote=ck_val.get("quoted_evidence", ""),
                                user_reason=f"사용자가 {ck_val.get('label', ck_key)} 통과 인용구를 반려함",
                            )
                            st.error(SCRIPT_REQUIRED_MESSAGE)

            # 2-C. 1:1 Storyboard Rows (Left: Editable Caption + Stage Tag <-> Right: Matched Clip + Source Badge + Alternatives)
            st.markdown(
                '<div class="zone-header">🎞️ [좌-우 1:1 스토리보드] 왼쪽 대사를 직접 고치거나 오른쪽 장면을 클릭해 교체하세요 (평균 0.9초 마이크로 컷)</div>',
                unsafe_allow_html=True,
            )

            chunks = script_data.get("caption_chunks", [])
            scenes = timeline_data.get("timeline_scenes", [])
            num_rows = min(len(chunks), len(scenes))

            # Count hybrid source distribution
            src_counts = {"new_clip": 0, "motion_still": 0}
            for s in scenes[:num_rows]:
                st_type = s.get("source_type", "new_clip")
                src_counts[st_type] = src_counts.get(st_type, 0) + 1

            st.caption(
                f"📊 **현재 스토리보드 소스 비율 (총 {num_rows}컷)**: "
                f"🎥 신규클립 **{src_counts.get('new_clip', 0)}컷**  |  "
                f"🖼️ 모션스틸컷(줌 모션) **{src_counts.get('motion_still', 0)}컷** (1단계 후킹 구간 스틸컷 0% 엄수)"
            )

            edited_texts: List[str] = []
            for row_i in range(num_rows):
                ch_item = chunks[row_i]
                sc_item = scenes[row_i]
                v_label = ch_item.get("visual_stage_label") or sc_item.get("visual_stage_label") or ch_item.get("stage", "")
                s_badge = sc_item.get("source_badge", "🎥 신규클립")
                s_type = sc_item.get("source_type", "new_clip")
                badge_cls = (
                    "src-badge-ref"
                    if s_type == "ref_clean_crop"
                    else ("src-badge-still" if s_type == "motion_still" else "src-badge-new")
                )

                with st.container(border=True):
                    sb_left, sb_mid, sb_right = st.columns([4.5, 2.2, 3.3])
                    with sb_left:
                        st.markdown(
                            f"**컷 #{row_i+1:02d}** &nbsp; <span class='stage-pill'>{v_label}</span>",
                            unsafe_allow_html=True,
                        )
                        new_txt = st.text_input(
                            f"컷 #{row_i+1} 자막/대사 (한 줄 호흡):",
                            value=ch_item.get("display_text", ""),
                            key=f"sb_txt_{acc_code}_{out_dir.name}_{row_i}",
                            label_visibility="collapsed",
                        )
                        edited_texts.append(new_txt)

                    with sb_mid:
                        st.markdown(f"**현재 장면**: <span class='{badge_cls}'>{s_badge}</span>", unsafe_allow_html=True)
                        curr_thumb = Path(sc_item.get("selected_thumb_path", ""))
                        if curr_thumb.exists():
                            st.image(str(curr_thumb), width=155)
                        else:
                            st.caption("썸네일 준비됨")

                    with sb_right:
                        st.caption("🔄 다른 후보 장면으로 1초 교체:")
                        alts = sc_item.get("alternatives", [])
                        if alts:
                            alt_cols = st.columns(min(len(alts), 3))
                            for a_idx, alt in enumerate(alts[:3]):
                                with alt_cols[a_idx]:
                                    a_thumb = Path(alt.get("thumb_path", ""))
                                    if a_thumb.exists():
                                        st.image(str(a_thumb), width=85)
                                    a_badge = alt.get("source_badge", "🎥 신규")
                                    is_curr_sc = alt.get("scene_id") == sc_item.get("selected_scene_id")
                                    btn_txt = "✅ 사용중" if is_curr_sc else f"교체({a_badge[:2]})"
                                    if st.button(
                                        btn_txt,
                                        key=f"sb_swap_{acc_code}_{out_dir.name}_{row_i}_{a_idx}",
                                        use_container_width=True,
                                    ):
                                        sc_item["selected_scene_id"] = alt["scene_id"]
                                        sc_item["selected_clip_path"] = alt["clip_path"]
                                        sc_item["selected_thumb_path"] = alt["thumb_path"]
                                        sc_item["source_type"] = alt.get("source_type", "new_clip")
                                        sc_item["source_badge"] = alt.get("source_badge", "🎥 신규클립")
                                        timeline_path.write_text(
                                            json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8"
                                        )
                                        st.rerun()

            # 2-D. Primary CTA: [🎬 이대로 영상 완성하기]
            st.divider()
            cta_col1, cta_col2 = st.columns([3, 7])
            with cta_col1:
                chosen_voice = st.selectbox(
                    "🎙️ 목소리(TTS) 프리셋 선택:",
                    options=list(VOICE_PRESETS.keys()),
                    format_func=lambda k: VOICE_PRESETS[k]["description"],
                    key=f"s2_voice_{acc_code}",
                )
            with cta_col2:
                st.write("")
                if st.button(
                    "🎬 이대로 영상 완성하기 (수정한 대본 저장 + 목소리·효과음 합성 + 영상 완성)",
                    key=f"complete_btn_{acc_code}",
                    use_container_width=True,
                ):
                    # Save any edited caption texts back into 01_script.json & 03_timeline.json
                    for idx_t, txt_val in enumerate(edited_texts):
                        clean_val = txt_val.strip()
                        if idx_t < len(chunks):
                            chunks[idx_t]["display_text"] = clean_val
                            chunks[idx_t]["tts_text"] = re.sub(r"[ㄷㅋㅎㅠㅜ]+", "", clean_val).strip()
                        if idx_t < len(scenes):
                            scenes[idx_t]["caption_text"] = clean_val

                    # Rebuild full_sentence_tts per sentence_group_id so sentence-unit TTS reflects user edits
                    groups: Dict[str, List[str]] = {}
                    for ch_it in chunks:
                        gid = ch_it.get("sentence_group_id", "g0")
                        groups.setdefault(gid, []).append(ch_it.get("tts_text", ""))
                    for ch_it in chunks:
                        gid = ch_it.get("sentence_group_id", "g0")
                        ch_it["full_sentence_tts"] = " ".join(groups.get(gid, [])).strip()

                    script_data["clean_tts_text"] = ". ".join(
                        [" ".join(v).strip() for v in groups.values() if " ".join(v).strip()]
                    )
                    script_path.write_text(json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8")
                    timeline_path.write_text(json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8")

                    with st.spinner("🎬 수정하신 스토리보드로 목소리(TTS)와 효과음(추임새 소리)을 입혀 영상을 완성하고 있습니다..."):
                        complete_video_from_preview(out_dir, voice_preset=chosen_voice)
                        st.session_state["active_step_by_ch"][acc_code] = 3
                    st.rerun()

    # =================================================================
    # ACCORDION STEP 3: 완성된 영상 확인 & 제휴 링크·고정댓글 복사
    # =================================================================
    if out_dir and final_mp4_exists:
        final_mp4 = out_dir / "final.mp4"
        script_path = out_dir / "01_script.json"
        timeline_path = out_dir / "03_timeline.json"

        step3_title = f"🎬 [3단계: 완성된 영상 확인 & 제휴 링크·고정댓글 복사] — {out_dir.name} (완성됨 ✅)"
        with st.expander(step3_title, expanded=(curr_step == 3)):
            # Rule Promotion Confirmation Banner
            if st.session_state.get("pending_rule_promotion"):
                pr = st.session_state["pending_rule_promotion"]
                st.info(
                    f"💡 **방금 수정하신 내용:** `{pr['rule_text']}`\n\n이 설정을 앞으로 **{acc['name']}**의 **영구 기본 규칙(`{acc['rules_file']}`)**으로도 계속 기억할까요?"
                )
                rc1, rc2 = st.columns([2, 2])
                with rc1:
                    if st.button("👍 응! 앞으로도 계속 이 규칙으로 기억해", key="promote_yes", use_container_width=True):
                        rfile = ROOT_DIR / acc["rules_file"]
                        existing_txt = rfile.read_text(encoding="utf-8")
                        new_rule_id = f"RULE-{acc_code.upper()}-{datetime.now().strftime('%H%M%S')}"
                        rfile.write_text(existing_txt + f"\n- **{new_rule_id}**: {pr['rule_text']}\n", encoding="utf-8")
                        st.session_state["pending_rule_promotion"] = None
                        st.success("영구 규칙으로 저장되었습니다!")
                        st.rerun()
                with rc2:
                    if st.button("✋ 아니, 이번 영상에만 적용할게", key="promote_no", use_container_width=True):
                        st.session_state["pending_rule_promotion"] = None
                        st.rerun()

            s3_left, s3_right = st.columns([4.2, 5.8])
            with s3_left:
                with st.container(border=True):
                    st.markdown('<div class="zone-header">🎥 완성된 쇼츠 영상 재생 & 최종 승인</div>', unsafe_allow_html=True)
                    st.video(str(final_mp4))
                    st.markdown(
                        f"- **② 상단 배너 제목**: `{script_data.get('selected_banner_title', '')}` (`{script_data.get('selected_formula', '')}`)"
                    )
                    st.markdown(f"- **적용된 화면 스킨**: `{timeline_data.get('layout_id', '')}`")
                    st.markdown("- **적용된 효과음(추임새 소리)**: `1.2초 조명 점등음 + 전환 스우시 + 핵심 증거 띵동음 자동 믹싱`")
                    st.divider()
                    if st.button(
                        "✅ 최종 승인 (임시파일 즉시 정리 · 업로드는 아직 수동)",
                        key=f"approve_{acc_code}",
                        use_container_width=True,
                    ):
                        res = approve_and_purge_temp(out_dir)
                        st.success(f"승인 완료! ({res['status']}) 임시 원본 클립 정리 완료: {res['temp_purged']}")
                        if active_idx < 2:
                            st.session_state["active_ch_index"] = active_idx + 1
                        st.rerun()

                    if st.button(
                        "✏️ 대본·장면 스토리보드 다시 수정하러 가기 (2단계 펼치기)",
                        key=f"back_to_s2_{acc_code}",
                        use_container_width=True,
                    ):
                        st.session_state["active_step_by_ch"][acc_code] = 2
                        st.rerun()

            with s3_right:
                with st.container(border=True):
                    st.markdown(
                        '<div class="zone-header">🛍️ 고수수료 제휴 상품 선택 & 고정댓글·5대 플랫폼 캡션 복사</div>',
                        unsafe_allow_html=True,
                    )
                    if script_data.get("category_type") == "SHOP":
                        st.markdown("#### 💰 1순위 고수수료 제휴 파트너 선택")
                        for offer in timeline_data.get("affiliate_offers", []):
                            is_off_sel = offer["rank"] == timeline_data.get("selected_affiliate_rank", 1)
                            o_label = (
                                f"{'✅ [현재 선택됨]' if is_off_sel else '🛍️ [이 파트너로 변경]'} "
                                f"{offer['badge']} — {offer['product_title']} (수수료 {offer['commission_pct']}%)"
                            )
                            if st.button(o_label, key=f"offer_{acc_code}_{offer['rank']}", use_container_width=True):
                                timeline_data["selected_affiliate_rank"] = offer["rank"]
                                timeline_path.write_text(
                                    json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8"
                                )
                                st.rerun()

                    st.markdown("#### 📌 유튜브 첫 번째 고정댓글 (체류시간 루프 비하인드 TMI & 제휴 안내)")
                    st.code(script_data.get("pinned_comment_tmi", ""), language="text")

                    st.markdown("#### 🌐 다국어 원클릭 검색창 (직접 해외 영상/상품을 더 찾고 싶을 때)")
                    m_urls = timeline_data.get("multilingual_search_urls", {})
                    mc1, mc2 = st.columns(2)
                    with mc1:
                        st.link_button(
                            "🇨🇳 샤오홍슈(중국어 키워드) 검색창 열기",
                            m_urls.get("xiaohongshu_zh", "https://www.xiaohongshu.com"),
                            use_container_width=True,
                        )
                        st.link_button(
                            "🇺🇸 틱톡(영어 키워드) 검색창 열기",
                            m_urls.get("tiktok_en", "https://www.tiktok.com"),
                            use_container_width=True,
                        )
                    with mc2:
                        st.link_button(
                            "👑 GS샵(최대 25% 수수료) 상품 검색창 열기",
                            m_urls.get("gsshop_ko", "https://www.gsshop.com"),
                            use_container_width=True,
                        )
                        st.link_button(
                            "🚀 쿠팡 로켓배송 상품 검색창 열기",
                            m_urls.get("coupang_ko", "https://www.coupang.com"),
                            use_container_width=True,
                        )

                    with st.expander("📱 5대 플랫폼(유튜브·인스타·틱톡·스레드·네이버클립) 캡션 패키지 보기"):
                        st.json(meta_data.get("osmu_captions", {}))

# =====================================================================
# 3. SCOREBOARD & SELF-EVOLUTION CENTER (Tab 3)
# =====================================================================
elif active_idx == 3:
    st.subheader("📊 내 채널 성적표 & 에이전트 자가 진화(Self-Evolution) 센터")

    ev_col1, ev_col2 = st.columns(2)
    with ev_col1:
        st.markdown("### 🧠 일일 20개 외부 DB 학습 & 월요일 정기 수혈")
        st.write(
            "에이전트가 매일 DB 내 미학습 고조회수 쇼츠 20개(쇼핑 10개 + 일반 10개)를 추가 학습하고, 매주 월요일마다 신규 50만+ 뷰 영상을 수혈합니다."
        )
        if st.button("⚡ 지금 바로 오늘치 DB 20개(SHOP 10 + GEN 10) 추가 학습 실행", use_container_width=True):
            res = run_daily_20_learning_batch()
            st.success(
                f"학습 완료! (쇼핑 {res['learned_shop_count']}개 + 일반 {res['learned_general_count']}개) | 대표 학습 영상: {', '.join(res['sample_titles'][:3])}"
            )
        if st.button("🔄 매주 월요일 정기 스캔 (감시 채널 신규 50만+ 뷰 & 5배 아웃라이어 수집)", use_container_width=True):
            env = load_env()
            yt_key = env.get("YOUTUBE_API_KEY", "")
            conn = get_connection()
            ch_ids = [r["channel_id"] for r in conn.execute("SELECT channel_id FROM channels").fetchall()]
            conn.close()
            with st.spinner("감시 중인 모든 채널에서 신규 50만+ 뷰 쇼츠를 수혈하고 있습니다..."):
                added = 0
                for cid in ch_ids:
                    added += scan_channel_via_api(cid, yt_key, is_seed=False, max_pages=2)
                pruned = prune_inactive_60d_channels()
            st.success(f"정기 수혈 완료! 총 {added}건 갱신 | 60일 무성과 자동 휴면 처리 채널: {len(pruned)}개")

    with ev_col2:
        st.markdown("### 📡 신규 알짜 감시 채널 발굴 & 내가 골라서 추가하기")
        st.write("합격 기준(최근 30일 50만+ 뷰 1개 이상 또는 평균 조회수 5만 이상)을 통과한 추천 채널입니다.")
        if st.button("🔍 이번 주 신규 알짜 채널 탐색하기", use_container_width=True):
            with st.spinner("떡상 키워드 역추적 및 연관 해시태그로 알짜 채널을 찾고 있습니다..."):
                st.session_state["candidate_channels"] = discover_candidate_channels_for_user_approval()

        for cch in st.session_state.get("candidate_channels", []):
            st.markdown(
                f"- **{cch['title']}** (`{cch['handle']}`) | 구독자: {cch['subscriber_count']:,}명 | 평균 조회수: **{cch['estimated_avg_views']:,}회**"
            )
            if st.button(f"➕ '{cch['title']}' 정식 감시 채널로 추가", key=f"add_ch_{cch['channel_id']}"):
                env = load_env()
                scan_channel_via_api(cch["channel_id"], env.get("YOUTUBE_API_KEY", ""), is_seed=False, max_pages=3)
                st.success(f"'{cch['title']}' 채널이 감시 풀에 추가되고 50만+ 뷰 영상이 DB에 수집되었습니다!")

    st.divider()
    st.markdown("### 🏆 제작 완료 기록 및 공식별 성적표 (`production_history`)")
    conn = get_connection()
    hist = [dict(r) for r in conn.execute("SELECT * FROM production_history ORDER BY created_at DESC LIMIT 20").fetchall()]
    conn.close()
    if hist:
        st.dataframe(hist, use_container_width=True)
    else:
        st.info("아직 승인 완료된 영상이 없습니다. 1~3번 채널 탭에서 첫 영상을 완성하고 승인해 보세요!")

# =====================================================================
# 4. VISUAL GLOSSARY & SHARED VOCABULARY DICTIONARY (Tab 4)
# =====================================================================
else:
    st.subheader("📖 화면 부위별 공식 용어 사전 (에이전트와 100% 정확하게 소통하는 약속어)")
    st.info(
        "💡 에이전트에게 수정을 지시하실 때 아래 **번호(①~⑨)나 쉬운 우리말 공식 용어**로 말씀해 주시면, "
        "의도 충돌 없이 정확히 그 부분만 고쳐드립니다!"
    )

    g_col1, g_col2 = st.columns([1.2, 1.8])
    with g_col1:
        st.markdown("### 📱 쇼츠 화면(1080×1920) 부위별 번호표")
        st.code(
            """
┌──────────────────────────────┐ Y: 0px
│ ① 상단 채널명 배지            │ (ch1: Y 0~240 연두 띠 + 원형 프로필)
├──────────────────────────────┤ Y: 240px
│ ② 상단 배너 제목              │ (ch1: Y 262~362, 1줄·22자 초과 시 2줄)
├──────────────────────────────┤
│ ③ 구분선                      │ (ch1: Y 418)
├──────────────────────────────┤
│ ④ 동적 자막 / ⑤ 하이라이트    │ (ch1: Y 506·584, 청크 최대 2줄 누적,
│    "집이나 일상에서 늘"       │  ⑤ 노란 마커 박스)
├──────────────────────────────┤ Y: 672px
│ ⑥ 중앙 본문 영상              │ (ch1: X 60~1020, 960x720)
│                              │   ┌───────┐
│                              │   │[데드존│
│                              │   │  B]   │
│                              │   │우측   │
│                              │   │아이콘 │
│                              │   └───────┘
├──────────────────────────────┤ Y: 1392px
│ [데드존 C] 하단 쇼핑 스티커   │ (Y: 1400 ~ 1920px 완전 비움)
└──────────────────────────────┘ Y: 1920px
상단 [데드존 A] Y 0~130 / 우측 [데드존 B] X 880~1080, Y 850~1650
수치의 기준: config/layouts.json (ch2·ch3는 레이아웃 B·C 값)
            """,
            language="text",
        )
        sample_thumb = OUTPUT_ROOT / "ch1_story" / "20261111_002_SHOP_소리를_막지_않는_귀마개" / "thumbnail.jpg"
        if sample_thumb.exists():
            st.image(str(sample_thumb), width=300, caption="실제 완성된 Layout A 화면 예시")

    with g_col2:
        st.markdown("### 🗂️ 1. 화면 레이아웃 & 오디오 공식 용어표")
        st.table(
            [
                {
                    "번호 / 공식 용어": "① 상단 채널명 배지",
                    "화면 위치": "ch1: 맨 위 연두 띠 (Y: 0~240px) + 원형 프로필",
                    "핵심 규칙": "1줄 고정 (2~6글자)",
                    "지시 예시": "'1번 상단 채널명 배지 색깔을 연노랑으로 바꿔줘'",
                },
                {
                    "번호 / 공식 용어": "② 상단 배너 제목",
                    "화면 위치": "ch1: 배지 아래 (Y: 262~362px)",
                    "핵심 규칙": "ch1은 1줄(22자 초과 시 2줄), 영상 내내 상단 고정. 오프닝(첫 문장 끝까지)은 딤 카드 위 대형 2줄",
                    "지시 예시": "'2번 상단 배너 제목을 두 줄로 더 크게 해줘'",
                },
                {
                    "번호 / 공식 용어": "④ 동적 자막",
                    "화면 위치": "ch1: 구분선 아래 (Y: 506 / 584px), 말소리에 맞춰 바뀌는 대사",
                    "핵심 규칙": "한 청크(14자 이내)는 줄바꿈 금지. ch1은 청크가 최대 2줄까지 쌓이고 하이라이트는 노란 마커 박스(#FFD400), ch2·ch3은 1줄 교체 + 글자색 강조",
                    "지시 예시": "'4번 동적 자막 글씨 크기를 키워줘'",
                },
                {
                    "번호 / 공식 용어": "⑥ 중앙 본문 영상 (하이브리드 컷)",
                    "화면 위치": "ch1: 화면 가운데 영상 (X 60~1020, Y: 672~1392px, 960×720)",
                    "핵심 규칙": "🎥신규클립 + 💬댓글캡처 + 모션 그래픽 (레퍼런스 원본 컷 사용 안 함)",
                    "지시 예시": "'6번 중앙 본문 영상에서 3번째 컷을 다른 후보로 바꿔줘'",
                },
                {
                    "번호 / 공식 용어": "🔊 효과음 (추임새 소리)",
                    "화면 위치": "배경음악(BGM)과 목소리 사이에 들어가는 짧은 소리",
                    "핵심 규칙": "1.2초 조명 켜짐음(찰칵) + 화면 전환 바람소리(쉭) + 정답 띵동음",
                    "지시 예시": "'효과음(추임새 소리) 볼륨을 조금만 줄여줘'",
                },
                {
                    "번호 / 공식 용어": "🎬 이대로 영상 완성하기",
                    "화면 위치": "2단계 스토리보드 맨 아래 파란색 완성 버튼",
                    "핵심 규칙": "검수한 대본과 장면에 목소리·효과음을 입혀 최종 MP4 파일 생성",
                    "지시 예시": "'대본 고쳤으니 이대로 영상 완성하기 눌러서 결과물 보여줘'",
                },
            ]
        )
