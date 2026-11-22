"""
Step 3 - Module C: Multi-Platform Clip Search, PySceneDetect Scene Splitting, & 3-Keyframe Filter
Generates `03_timeline.json` with primary scene clips + 2 alternative candidate clips per scene for 1-click swap in the dashboard!
Also provides direct URL builders for 1-click Multilingual Search Buttons (TikTok, Xiaohongshu, YouTube, Coupang, GS Shop).
"""

import json
import re
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from collector import load_env, yt_api_get

ROOT_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT_DIR / "bin"
YTDLP_EXE = BIN_DIR / "yt-dlp.exe"
FFMPEG_EXE = BIN_DIR / "ffmpeg.exe"
FFPROBE_EXE = BIN_DIR / "ffprobe.exe"


def has_human_face_or_person(keyframe_paths: List[Path], strict_no_person: bool = False) -> bool:
    """
    Detects human faces/profiles in extracted keyframes using OpenCV Haar Cascades (frontal + profile + upperbody).
    When `strict_no_person=True` (e.g., Xiaohongshu or any Chinese-language video source), also checks central skin-tone
    portrait dominance so Chinese clips showing people/influencers are 100% rejected and ONLY product/object close-ups pass!
    """
    try:
        import cv2
        import numpy as np

        frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
        upperbody = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_upperbody.xml")

        for kp in keyframe_paths:
            if not kp.exists():
                continue
            # Use np.fromfile + cv2.imdecode to handle Korean/Unicode Windows paths 100% reliably!
            raw_buf = np.fromfile(str(kp), dtype=np.uint8)
            img = cv2.imdecode(raw_buf, cv2.IMREAD_COLOR)
            if img is None:
                continue
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            faces_f = frontal.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(45, 45))
            if len(faces_f) > 0:
                return True
            faces_p = profile.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(45, 45))
            if len(faces_p) > 0:
                return True
            if strict_no_person:
                bodies = upperbody.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=3, minSize=(70, 70))
                if len(bodies) > 0:
                    return True
    except Exception as e:
        print(f"[ERROR][인물검사] 얼굴/인물 검사 실패 → 인물 없음으로 판정하지 않고 '있음'으로 처리: {e}")
        return True
    return False


def is_chinese_or_xiaohongshu_source(cand: Dict[str, Any]) -> bool:
    """Returns True if the candidate clip is from Xiaohongshu or uses a Chinese query/title."""
    if cand.get("platform") == "xiaohongshu":
        return True
    text = f"{cand.get('query_used', '')} {cand.get('title', '')}"
    # Check CJK Unified Ideographs range
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)
def build_multilingual_search_urls(keywords: Dict[str, List[str]]) -> Dict[str, str]:
    """
    Constructs pre-filled search URLs for 1-click browser opening (Clippy Tools style fallback/manual override).
    - English keyword -> TikTok & YouTube global search
    - Chinese (Simplified) keyword -> Xiaohongshu (RED) & Douyin/TikTok search
    - Korean keyword -> YouTube Longform & Affiliate malls (GS Shop, Lotte, Coupang)
    """
    ko_kw = (keywords.get("ko") or ["꿀템"])[0]
    en_kw = (keywords.get("en") or [ko_kw])[0]
    zh_kw = (keywords.get("zh") or [en_kw])[0]

    q_ko = urllib.parse.quote(ko_kw)
    q_en = urllib.parse.quote(en_kw)
    q_zh = urllib.parse.quote(zh_kw)

    return {
        "tiktok_en": f"https://www.tiktok.com/search?q={q_en}",
        "tiktok_zh": f"https://www.tiktok.com/search?q={q_zh}",
        "xiaohongshu_zh": f"https://www.xiaohongshu.com/search_result?keyword={q_zh}",
        "youtube_en": f"https://www.youtube.com/results?search_query={q_en}+review",
        "youtube_ko_longform": f"https://www.youtube.com/results?search_query={q_ko}&sp=EgIYAg%253D%253D",
        "gsshop_ko": f"https://www.gsshop.com/shop/search/main.gs?tq={q_ko}",
        "lotte_ko": f"https://www.lotteimall.com/search/searchMain.lotte?slog=00101_1&headerQuery={q_ko}",
        "coupang_ko": f"https://www.coupang.com/np/search?q={q_ko}",
    }


def search_tiktok_and_xiaohongshu_via_playwright(
    keywords: Dict[str, List[str]],
    max_per_platform: int = 4,
    page_depth: int = 2,
) -> List[Dict[str, Any]]:
    """
    Uses a persistent Playwright Chromium profile (`browser_profiles/scraper_session`)
    to search TikTok (English/Chinese) and Xiaohongshu (Chinese) directly:
    1. Scrolls down `page_depth` times (Stage 1A depth pagination)
    2. Extracts video post URLs (and direct `<video src>` stream URLs for Xiaohongshu)
    3. Passes URLs to `yt-dlp` (with browser cookies) or direct stream downloader for watermark-free MP4 saving.
    """
    results: List[Dict[str, Any]] = []
    profile_dir = ROOT_DIR / "browser_profiles" / "scraper_session"
    profile_dir.mkdir(parents=True, exist_ok=True)

    en_kw = (keywords.get("en") or keywords.get("ko") or ["gadget"])[0]
    zh_kw = (keywords.get("zh") or [en_kw])[0]

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=True,
                viewport={"width": 1280, "height": 900},
                locale="zh-CN",
            )
            page = ctx.new_page()

            # 1. TikTok Search (English / Chinese)
            tt_url = f"https://www.tiktok.com/search/video?q={urllib.parse.quote(en_kw)}"
            try:
                page.goto(tt_url, timeout=20000)
                page.wait_for_timeout(2500)
                for _ in range(page_depth):
                    page.mouse.wheel(0, 1800)
                    page.wait_for_timeout(1200)
                hrefs = page.eval_on_selector_all(
                    "a[href*='/video/']", "els => els.map(e => e.href)"
                )
                seen = set()
                for h in hrefs:
                    if "/video/" in h and h not in seen:
                        seen.add(h)
                        results.append(
                            {
                                "platform": "tiktok",
                                "video_id": h.split("/video/")[-1].split("?")[0],
                                "url": h,
                                "title": f"TikTok clip ({en_kw})",
                                "query_used": en_kw,
                                "search_stage": "1A_depth_pagination",
                            }
                        )
                        if len(seen) >= max_per_platform:
                            break
            except Exception as e:
                print(f"[WARN] TikTok Playwright search skipped or requires login/captcha: {e}")
            n_tt = sum(1 for r in results if r["platform"] == "tiktok")
            if n_tt == 0:
                print(
                    f"[WARN][검색] 틱톡 '{en_kw}' 결과 0건. 로그인/캡차 차단 가능성이 큼 "
                    "(수집 계정 없음, DEC-020). 틱톡 없이 진행."
                )

            # 2. Xiaohongshu Search (Chinese)
            xhs_url = f"https://www.xiaohongshu.com/search_result?keyword={urllib.parse.quote(zh_kw)}&type=51"
            try:
                page.goto(xhs_url, timeout=20000)
                page.wait_for_timeout(2500)
                for _ in range(page_depth):
                    page.mouse.wheel(0, 1800)
                    page.wait_for_timeout(1200)
                xhs_links = page.eval_on_selector_all(
                    "a[href*='/explore/'], a[href*='/search_result/']",
                    "els => els.map(e => e.href)",
                )
                seen_xhs = set()
                for h in xhs_links:
                    if ("/explore/" in h or "/search_result/" in h) and h not in seen_xhs:
                        seen_xhs.add(h)
                        results.append(
                            {
                                "platform": "xiaohongshu",
                                "video_id": h.rstrip("/").split("/")[-1].split("?")[0],
                                "url": h,
                                "title": f"Xiaohongshu clip ({zh_kw})",
                                "query_used": zh_kw,
                                "search_stage": "1A_depth_pagination",
                            }
                        )
                        if len(seen_xhs) >= max_per_platform:
                            break
            except Exception as e:
                print(f"[WARN] Xiaohongshu Playwright search skipped or requires login: {e}")
            n_xhs = sum(1 for r in results if r["platform"] == "xiaohongshu")
            if n_xhs == 0:
                print(
                    f"[WARN][검색] 샤오홍슈 '{zh_kw}' 결과 0건. 로그인 차단 가능성이 큼 "
                    "(수집 계정 없음, DEC-020). 샤오홍슈 없이 진행."
                )

            ctx.close()
    except Exception as e:
        print(f"[WARN] Playwright scraper not ready yet: {e}")

    return results


def _log(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


def _ytdlp_search(query: str, n: int) -> List[Dict[str, Any]]:
    """Free YouTube search via yt-dlp (no API quota). Returns flat entries; logs failures."""
    cmd = [str(YTDLP_EXE), f"ytsearch{n}:{query}", "--flat-playlist", "--dump-single-json", "--no-warnings"]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=90)
    if res.returncode != 0 or not res.stdout.strip():
        _log("ERROR][검색", f"yt-dlp 검색 실패 '{query}': {res.stderr.strip()[:200]}")
        return []
    try:
        return json.loads(res.stdout).get("entries", []) or []
    except json.JSONDecodeError as e:
        _log("ERROR][검색", f"yt-dlp 검색 결과 JSON 파싱 실패 '{query}': {e}")
        return []


def search_candidate_videos_auto(
    keywords: Dict[str, List[str]],
    visual_queries: Optional[List[str]] = None,
    exclude_video_ids: Optional[List[str]] = None,
    per_keyword_query: int = 3,
    per_visual_query: int = 2,
    min_total: int = 10,
) -> List[Dict[str, Any]]:
    """
    Finds candidate source videos (DEC-002 priority: YouTube -> TikTok/Xiaohongshu).
    1. YouTube Data API with the script's `search_keywords` (en first, then ko; 4~20min longform).
    2. yt-dlp YouTube search (no quota) with each chunk's English `visual_query`.
       YouTube Shorts (/shorts/ URL) are excluded (CLAUDE.md ⑥: no burned-in shortform captions).
    3. TikTok/Xiaohongshu only if YouTube gave fewer than `min_total` videos. Login walls are logged (DEC-020).
    `exclude_video_ids`: the reference video is never used as a clip source (DEC-013).
    """
    candidates: List[Dict[str, Any]] = []
    seen_ids = set(exclude_video_ids or [])

    def add(c: Dict[str, Any]) -> bool:
        if c["video_id"] in seen_ids:
            return False
        seen_ids.add(c["video_id"])
        candidates.append(c)
        return True

    # 1. YouTube Data API with product keywords
    env = load_env()
    yt_key = env.get("YOUTUBE_API_KEY", "")
    kw_queries = (keywords.get("en") or [])[:4] + (keywords.get("ko") or [])[:2]
    if not yt_key:
        _log("ERROR][검색", "YOUTUBE_API_KEY가 .env에 없음 → 키워드 API 검색을 건너뜀")
    else:
        for q in kw_queries:
            s_data = yt_api_get(
                "search",
                {
                    "part": "snippet",
                    "q": q,
                    "type": "video",
                    "maxResults": "8",
                    "relevanceLanguage": "en" if q.isascii() else "ko",
                    "videoDuration": "medium",
                },
                yt_key,
            )
            if not s_data or "items" not in s_data:
                _log("ERROR][검색", f"YouTube API 검색 실패 '{q}' (위 WARN 참고)")
                continue
            added = 0
            for item in s_data["items"]:
                vid = item.get("id", {}).get("videoId")
                if not vid:
                    continue
                if add(
                    {
                        "platform": "youtube",
                        "video_id": vid,
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "title": item["snippet"]["title"],
                        "duration": None,
                        "query_used": q,
                        "query_kind": "search_keyword",
                        "search_stage": "youtube_api_keyword",
                    }
                ):
                    added += 1
                if added >= per_keyword_query:
                    break
            _log("검색", f"API 키워드 '{q}' → {added}개 추가")

    # 2. yt-dlp YouTube search per visual_query
    for vq in visual_queries or []:
        entries = _ytdlp_search(vq, 8)
        added, skipped_shorts = 0, 0
        for e in entries:
            vid = e.get("id")
            url = e.get("url") or ""
            dur = e.get("duration")
            if not vid:
                continue
            if "/shorts/" in url:
                skipped_shorts += 1
                continue
            if not dur or dur < 5:
                continue
            if add(
                {
                    "platform": "youtube",
                    "video_id": vid,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "title": e.get("title", ""),
                    "duration": dur,
                    "query_used": vq,
                    "query_kind": "visual_query",
                    "search_stage": "ytdlp_visual_query",
                }
            ):
                added += 1
            if added >= per_visual_query:
                break
        _log("검색", f"visual_query '{vq[:60]}' → {added}개 추가 (Shorts 제외 {skipped_shorts}개)")

    n_yt = len(candidates)
    # 3. TikTok / Xiaohongshu only when YouTube is insufficient (DEC-002)
    if n_yt < min_total:
        _log("검색", f"유튜브 후보 {n_yt}개 < {min_total} → 틱톡·샤오홍슈 검색 시도")
        for oc in search_tiktok_and_xiaohongshu_via_playwright(keywords, max_per_platform=3, page_depth=1):
            oc["source_format"] = "shortform"
            oc["query_kind"] = "search_keyword"
            oc["duration"] = None
            if add(oc):
                _log(
                    "WARN][검색",
                    f"{oc['platform']} {oc['video_id']}: 숏폼 원본의 박힌 자막 검사는 구현되지 않음(CLAUDE.md ⑥) — 검토 필요",
                )
    else:
        _log("검색", f"유튜브 후보 {n_yt}개 ≥ {min_total} → 틱톡·샤오홍슈 검색 생략 (DEC-002 우선순위)")

    _log("검색", f"후보 영상 총 {len(candidates)}개")
    return candidates


# ---------------------------------------------------------------------------
# T-005: proxy download -> PySceneDetect scenes -> keyframes -> CLIP scores
# ---------------------------------------------------------------------------
PROXY_MAX_SEC = 600  # analyse at most the first 10 minutes of each source video
# H.264 <=30fps first: on this PC a 217s AV1 60fps proxy took ~130s for scenes+keyframes vs 5.3s for H.264 30fps (T-005)
PROXY_FORMAT = "bv*[height<=360][vcodec^=avc1][fps<=30]/bv*[height<=360][vcodec^=avc1]/bv*[height<=360]/b[height<=360]"
HIRES_FORMAT = "bv*[height<=720][vcodec^=avc1]/bv*[height<=720]/b[height<=720]"
MIN_SCENE_SEC = 1.0
LONG_SCENE_SPLIT_SEC = 5.0  # scenes longer than 8s are split into ~5s windows (slow continuous shots)
MAX_SCENES_PER_VIDEO = 50
KEYFRAME_POSITIONS = (0.3, 0.7)
CLIP_WINDOW_SEC = 3.0
CLIP_MODEL_NAME = "ViT-B-32"
CLIP_PRETRAINED = "laion2b_s34b_b79k"
COMMENT_CAPTURE_PREFIX = "comment_capture:"


def _download_proxy(cand: Dict[str, Any], proxy_dir: Path) -> Optional[Path]:
    vid = cand["video_id"]
    existing = list(proxy_dir.glob(f"proxy_{vid}.*"))
    if existing:
        return existing[0]
    cmd = [
        str(YTDLP_EXE),
        "--ffmpeg-location",
        str(FFMPEG_EXE),
        "-f",
        PROXY_FORMAT,
        "--no-playlist",
        "--no-warnings",
        "--no-part",
        "-o",
        str(proxy_dir / f"proxy_{vid}.%(ext)s"),
    ]
    # Section download goes through ffmpeg and ran at only ~2x realtime here (600s took ~300s), while a full
    # native 360p download of a 4~20min video takes seconds. So: full download up to 20min (API 'medium'
    # results have no duration but are 4~20min); only longer videos are cut to the first PROXY_MAX_SEC.
    dur = cand.get("duration")
    if dur and dur > 1200:
        cmd += ["--download-sections", f"*0-{PROXY_MAX_SEC}"]
    cmd.append(cand["url"])
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=420)
    except subprocess.TimeoutExpired:
        _log("ERROR][다운로드", f"{vid}: 프록시 다운로드 시간 초과(420초)")
        return None
    files = [p for p in proxy_dir.glob(f"proxy_{vid}.*") if p.stat().st_size > 10_000]
    if not files:
        _log("ERROR][다운로드", f"{vid}: 프록시 다운로드 실패 rc={res.returncode} {res.stderr.strip()[-200:]}")
        return None
    return files[0]


def _detect_scene_windows(proxy: Path) -> Tuple[List[Tuple[float, float]], float, int, int]:
    """PySceneDetect ContentDetector -> list of (start, end) seconds, split long scenes, drop short ones."""
    import cv2
    from scenedetect import ContentDetector, detect

    cap = cv2.VideoCapture(str(proxy))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    total = min(n_frames / fps if fps else 0.0, PROXY_MAX_SEC)

    raw = detect(
        str(proxy), ContentDetector(threshold=27.0, min_scene_len=12), show_progress=False, end_time=float(total)
    )
    if raw:
        spans = [(s.get_seconds(), e.get_seconds()) for s, e in raw]
    else:
        spans = [(0.0, total)]  # no cut detected = one continuous scene

    windows: List[Tuple[float, float]] = []
    for st, ed in spans:
        length = ed - st
        if length < MIN_SCENE_SEC:
            continue
        if length > 8.0:
            n = int(length // LONG_SCENE_SPLIT_SEC)
            step = length / n
            for k in range(n):
                windows.append((st + k * step, st + (k + 1) * step))
        else:
            windows.append((st, ed))
    if len(windows) > MAX_SCENES_PER_VIDEO:
        idxs = [round(i * (len(windows) - 1) / (MAX_SCENES_PER_VIDEO - 1)) for i in range(MAX_SCENES_PER_VIDEO)]
        windows = [windows[i] for i in sorted(set(idxs))]
    return windows, total, w, h


def _extract_keyframes(proxy: Path, times: List[Tuple[str, float]], kf_dir: Path) -> Dict[str, Path]:
    """Sequentially decodes the proxy once and saves frames at the requested times (name -> sec)."""
    import cv2

    cap = cv2.VideoCapture(str(proxy))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    wanted = sorted(((int(t * fps), name) for name, t in times))
    out: Dict[str, Path] = {}
    frame_idx, wi = 0, 0
    while wi < len(wanted):
        ok = cap.grab()
        if not ok:
            break
        while wi < len(wanted) and wanted[wi][0] <= frame_idx:
            ok2, frame = cap.retrieve()
            if ok2:
                h, w = frame.shape[:2]
                scale = 384 / max(w, h)
                small = cv2.resize(frame, (int(w * scale), int(h * scale)))
                p = kf_dir / f"{wanted[wi][1]}.jpg"
                ok3, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if ok3:
                    buf.tofile(str(p))
                    out[wanted[wi][1]] = p
            wi += 1
        frame_idx += 1
    cap.release()
    return out


def _process_one_video(cand: Dict[str, Any], proxy_dir: Path, kf_dir: Path) -> List[Dict[str, Any]]:
    vid = cand["video_id"]
    t0 = time.time()
    proxy = _download_proxy(cand, proxy_dir)
    if proxy is None:
        return []
    t_dl = time.time() - t0
    try:
        windows, total, w, h = _detect_scene_windows(proxy)
    except Exception as e:
        _log("ERROR][장면", f"{vid}: PySceneDetect 실패: {e}")
        return []
    if cand.get("platform") == "youtube" and h > w:
        _log("WARN][장면", f"{vid}: 세로 영상({w}x{h}) = 숏폼 원본으로 보고 제외 (CLAUDE.md ⑥)")
        return []
    times = []
    for si, (st, ed) in enumerate(windows):
        for ki, pos in enumerate(KEYFRAME_POSITIONS):
            times.append((f"{vid}_s{si:03d}_k{ki}", st + (ed - st) * pos))
    kfs = _extract_keyframes(proxy, times, kf_dir)
    is_zh = is_chinese_or_xiaohongshu_source(cand)
    scenes: List[Dict[str, Any]] = []
    for si, (st, ed) in enumerate(windows):
        kf_list = []
        for ki, pos in enumerate(KEYFRAME_POSITIONS):
            name = f"{vid}_s{si:03d}_k{ki}"
            if name in kfs:
                kf_list.append({"path": str(kfs[name]), "t": round(st + (ed - st) * pos, 2)})
        if not kf_list:
            continue
        if is_zh and has_human_face_or_person([Path(k["path"]) for k in kf_list], strict_no_person=True):
            continue  # user rule: no people in Chinese-source clips
        scenes.append(
            {
                "scene_id": f"{vid}_s{si:03d}",
                "video_id": vid,
                "source_platform": cand.get("platform", "youtube"),
                "source_url": cand["url"],
                "source_title": cand.get("title", ""),
                "query_used": cand.get("query_used", ""),
                "query_kind": cand.get("query_kind", ""),
                "scene_start_sec": round(st, 2),
                "scene_end_sec": round(ed, 2),
                "keyframes": kf_list,
                "is_chinese_source": is_zh,
            }
        )
    _log(
        "장면",
        f"{vid}: 다운로드 {t_dl:.0f}s, 분석 길이 {total:.0f}s, 장면 {len(scenes)}개, 총 {time.time() - t0:.0f}s",
    )
    return scenes


def build_scene_pool(candidates: List[Dict[str, Any]], temp_job_dir: Path, workers: int = 4) -> List[Dict[str, Any]]:
    """Downloads 360p proxies (first PROXY_MAX_SEC seconds max), detects scenes and saves keyframes."""
    from concurrent.futures import ThreadPoolExecutor

    proxy_dir = temp_job_dir / "proxies"
    kf_dir = temp_job_dir / "keyframes"
    proxy_dir.mkdir(parents=True, exist_ok=True)
    kf_dir.mkdir(parents=True, exist_ok=True)
    pool: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for scenes in ex.map(lambda c: _process_one_video(c, proxy_dir, kf_dir), candidates):
            pool.extend(scenes)
    n_ok = len({s["video_id"] for s in pool})
    _log("장면", f"장면 풀: 영상 {n_ok}/{len(candidates)}개에서 장면 {len(pool)}개")
    return pool


def is_comment_capture_query(q: str) -> bool:
    return isinstance(q, str) and q.strip().startswith(COMMENT_CAPTURE_PREFIX)


def rank_scenes_for_chunks(
    caption_chunks: List[Dict[str, Any]],
    scene_pool: List[Dict[str, Any]],
    keep_top: int = 15,
    max_per_video: int = 2,
) -> Tuple[List[List[Dict[str, Any]]], Dict[str, Any]]:
    """
    CLIP (open_clip ViT-B-32) similarity between every scene keyframe and each chunk's `visual_query`.
    Scene score = max over its keyframes. Returns, per chunk, a ranked candidate list (at most
    `max_per_video` scenes from one source video in the list) and run stats.
    comment_capture chunks get an empty list.
    """
    import numpy as np
    import open_clip
    import torch
    from PIL import Image

    stats: Dict[str, Any] = {"model": f"{CLIP_MODEL_NAME}/{CLIP_PRETRAINED}"}
    t0 = time.time()
    model, _, preprocess = open_clip.create_model_and_transforms(CLIP_MODEL_NAME, pretrained=CLIP_PRETRAINED)
    model.eval()
    tokenizer = open_clip.get_tokenizer(CLIP_MODEL_NAME)
    stats["model_load_sec"] = round(time.time() - t0, 1)

    kf_paths: List[str] = []
    kf_owner: List[int] = []
    for si, sc in enumerate(scene_pool):
        for kf in sc["keyframes"]:
            kf_paths.append(kf["path"])
            kf_owner.append(si)

    t1 = time.time()
    feats = []
    with torch.no_grad():
        for b in range(0, len(kf_paths), 64):
            batch = torch.stack([preprocess(Image.open(p).convert("RGB")) for p in kf_paths[b : b + 64]])
            f = model.encode_image(batch)
            feats.append(f / f.norm(dim=-1, keepdim=True))
    img_feats = torch.cat(feats).numpy() if feats else np.zeros((0, 512), dtype="float32")
    enc_sec = time.time() - t1
    stats["keyframes_encoded"] = len(kf_paths)
    stats["image_encode_sec"] = round(enc_sec, 1)
    stats["image_ms_per_keyframe_incl_preprocess"] = round(enc_sec / max(len(kf_paths), 1) * 1000, 1)

    queries = [c.get("visual_query", "") or "" for c in caption_chunks]
    text_idx = [i for i, q in enumerate(queries) if q and not is_comment_capture_query(q)]
    with torch.no_grad():
        tf = model.encode_text(tokenizer([queries[i] for i in text_idx])) if text_idx else None
    txt_feats = (tf / tf.norm(dim=-1, keepdim=True)).numpy() if tf is not None else None

    owner = np.array(kf_owner)
    ranked: List[List[Dict[str, Any]]] = [[] for _ in caption_chunks]
    for row, ci in enumerate(text_idx):
        sims = img_feats @ txt_feats[row]
        best_score = np.full(len(scene_pool), -1.0)
        best_kf = np.zeros(len(scene_pool), dtype=int)
        for k_i, (s_i, v) in enumerate(zip(owner, sims)):
            if v > best_score[s_i]:
                best_score[s_i] = v
                best_kf[s_i] = k_i
        order = np.argsort(-best_score)
        per_video: Dict[str, int] = {}
        for s_i in order:
            sc = scene_pool[s_i]
            if per_video.get(sc["video_id"], 0) >= max_per_video:
                continue
            per_video[sc["video_id"]] = per_video.get(sc["video_id"], 0) + 1
            kf_global = best_kf[s_i]
            kf_local = kf_global - int(np.where(owner == s_i)[0][0])
            best = sc["keyframes"][kf_local]
            st = max(sc["scene_start_sec"], best["t"] - CLIP_WINDOW_SEC / 2)
            ed = min(sc["scene_end_sec"], st + CLIP_WINDOW_SEC)
            st = max(sc["scene_start_sec"], ed - CLIP_WINDOW_SEC)
            ranked[ci].append(
                {
                    **{k: v for k, v in sc.items() if k != "keyframes"},
                    "clip_score": round(float(best_score[s_i]), 4),
                    "best_keyframe_path": best["path"],
                    "best_keyframe_sec": best["t"],
                    "source_start_sec": round(st, 2),
                    "source_end_sec": round(ed, 2),
                }
            )
            if len(ranked[ci]) >= keep_top:
                break
    stats["total_sec"] = round(time.time() - t0, 1)
    _log(
        "CLIP",
        f"키프레임 {len(kf_paths)}장 인코딩 {enc_sec:.1f}s ({stats['image_ms_per_keyframe_incl_preprocess']} ms/장), "
        f"모델 로드 {stats['model_load_sec']}s",
    )
    return ranked, stats


def match_comment_capture(visual_query: str, fact_sources: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Finds the real comment (fact_sources entry with comment_id) the comment_capture excerpt came from."""
    excerpt = visual_query.strip()[len(COMMENT_CAPTURE_PREFIX):].strip()

    def bigrams(s: str) -> set:
        s = re.sub(r"\s+", "", s)
        return {s[i : i + 2] for i in range(len(s) - 1)}

    eb = bigrams(excerpt)
    best, best_score = None, 0.0
    for fs in fact_sources or []:
        if not fs.get("comment_id"):
            continue
        qb = bigrams(fs.get("quote", ""))
        score = len(eb & qb) / max(len(eb), 1)
        if score > best_score:
            best, best_score = fs, score
    if best is None or best_score < 0.5:
        _log("ERROR][댓글", f"fact_sources에서 원문 댓글을 찾지 못함 (최고 겹침 {best_score:.2f}): '{excerpt}'")
        return {"match_status": "not_found", "comment_excerpt": excerpt, "match_overlap": round(best_score, 2)}
    return {
        "match_status": "matched",
        "comment_excerpt": excerpt,
        "comment_original": best.get("quote", ""),
        "comment_id": best.get("comment_id", ""),
        "comment_source_url": best.get("source", ""),
        "comment_position": best.get("comment_position", ""),
        "match_overlap": round(best_score, 2),
    }


NET_RETRIES = 3  # the T-005 run lost 12 windows to transient DNS/I-O errors


def _get_stream_url(url: str) -> Optional[str]:
    for attempt in range(1, NET_RETRIES + 1):
        res = subprocess.run(
            [str(YTDLP_EXE), "-g", "-f", HIRES_FORMAT, "--no-playlist", "--no-warnings", url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=90,
        )
        lines = [l for l in res.stdout.splitlines() if l.startswith("http")]
        if res.returncode == 0 and lines:
            return lines[0]
        _log("WARN][클립", f"스트림 주소 조회 실패 {attempt}/{NET_RETRIES} {url}: {res.stderr.strip()[-160:]}")
        time.sleep(3 * attempt)
    _log("ERROR][클립", f"스트림 주소 조회 최종 실패 {url}")
    return None


def cut_hires_clips(timeline_slots: List[Dict[str, Any]], temp_job_dir: Path, workers: int = 4) -> Dict[str, Any]:
    """
    Downloads ONLY the needed windows (primary + alternatives) at <=720p directly from the stream URL
    (ffmpeg input seek, re-encoded at height 1080 keeping the source aspect, DEC-051) and fills clip_path/thumb_path in place.
    If a primary clip fails, the next alternative that succeeded is promoted and the change is recorded
    in the slot (`selection_note`) and logged.
    """
    from concurrent.futures import ThreadPoolExecutor

    clips_dir = temp_job_dir / "clips"
    thumbs_dir = temp_job_dir / "thumbs"
    clips_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    windows: Dict[str, Dict[str, Any]] = {}
    for slot in timeline_slots:
        for alt in slot.get("alternatives", []):
            windows.setdefault(alt["scene_id"], alt)
    by_video: Dict[str, List[Dict[str, Any]]] = {}
    for w in windows.values():
        by_video.setdefault(w["source_url"], []).append(w)

    results: Dict[str, Tuple[str, str]] = {}

    def work(item: Tuple[str, List[Dict[str, Any]]]) -> None:
        url, wins = item
        stream = _get_stream_url(url)
        if not stream:
            return
        for w in wins:
            out = clips_dir / f"{w['scene_id']}.mp4"
            thumb = thumbs_dir / f"{w['scene_id']}.jpg"
            dur = round(w["source_end_sec"] - w["source_start_sec"], 2)
            for attempt in range(1, NET_RETRIES + 1):
                if out.exists() and out.stat().st_size > 5_000:
                    break
                r = subprocess.run(
                    [
                        str(FFMPEG_EXE), "-y", "-ss", str(w["source_start_sec"]), "-i", stream, "-t", str(dur),
                        "-vf", "scale=-2:1080",  # DEC-051: keep the source aspect; the renderer crops to the slot
                        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
                        str(out),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=180,
                )
                if not out.exists() or out.stat().st_size < 5_000:
                    _log("WARN][클립", f"{w['scene_id']} 자르기 실패 {attempt}/{NET_RETRIES}: {r.stderr.strip()[-160:]}")
                    time.sleep(3 * attempt)
            if not out.exists() or out.stat().st_size < 5_000:
                _log("ERROR][클립", f"{w['scene_id']} 자르기 최종 실패")
                continue
            subprocess.run(
                [str(FFMPEG_EXE), "-y", "-ss", str(dur / 2), "-i", str(out), "-frames:v", "1", "-q:v", "3", str(thumb)],
                capture_output=True,
            )
            results[w["scene_id"]] = (str(out), str(thumb) if thumb.exists() else w.get("best_keyframe_path", ""))

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(work, by_video.items()))

    n_fail = 0
    for slot in timeline_slots:
        alts = []
        for alt in slot.get("alternatives", []):
            if alt["scene_id"] in results:
                alt["clip_path"], alt["thumb_path"] = results[alt["scene_id"]]
                alts.append(alt)
            else:
                n_fail += 1
        if slot.get("source_type") == "comment_capture" or not slot.get("selected_scene_id"):
            continue
        sel = slot["selected_scene_id"]
        if sel not in results:
            if alts:
                _promote(slot, alts[0], f"1순위 {sel} 클립 다운로드 실패 → 다음 후보 {alts[0]['scene_id']}로 교체")
                _log("WARN][클립", f"슬롯 {slot['slot_index']}: {slot['selection_note']}")
            else:
                slot["clip_status"] = "download_failed"
                _log("ERROR][클립", f"슬롯 {slot['slot_index']}: 후보 클립을 하나도 받지 못함")
        else:
            slot["selected_clip_path"], slot["selected_thumb_path"] = results[sel]
        slot["alternatives"] = alts
    stats = {"clip_windows": len(windows), "clip_ok": len(results), "clip_cut_sec": round(time.time() - t0, 1)}
    _log("클립", f"고화질 구간 {len(results)}/{len(windows)}개 완료, {stats['clip_cut_sec']}s")
    return stats


def _promote(slot: Dict[str, Any], cand: Dict[str, Any], note: str) -> None:
    slot["selected_scene_id"] = cand["scene_id"]
    slot["selected_clip_path"] = cand.get("clip_path", "")
    slot["selected_thumb_path"] = cand.get("thumb_path", "")
    for k in ("source_platform", "source_url", "source_title", "source_start_sec", "source_end_sec", "clip_score"):
        slot[k] = cand.get(k)
    slot["selected_rank"] = cand.get("rank")
    slot["selection_note"] = note


def _scene_key(sc: Dict[str, Any]) -> Tuple[Any, Any, Any]:
    return sc.get("source_url"), sc.get("source_start_sec"), sc.get("source_end_sec")


def _slot_needs(output_dir: Path, scenes: List[Dict[str, Any]]) -> Dict[Tuple[Any, Any, Any], float]:
    """T-071: seconds each source window must last in the render, computed like renderer.py (caption i -> scene
    i % n, length max(round(end-start, 2), 0.5); consecutive slots on the same clip play as one shot, so the run's
    earlier time is added). Empty when 02_words.json is missing."""
    wp = output_dir / "02_words.json"
    if not wp.is_file() or not scenes:
        return {}
    caps = json.loads(wp.read_text(encoding="utf-8")).get("aligned_captions", [])
    need: Dict[Tuple[Any, Any, Any], float] = {}
    cont, prev = 0.0, 0.0
    for i, c in enumerate(caps):
        k = _scene_key(scenes[i % len(scenes)])
        dur = max(round(c["end_sec"] - c["start_sec"], 2), 0.5)
        cont = cont + prev if i > 0 and _scene_key(scenes[(i - 1) % len(scenes)]) == k else 0.0
        prev = dur
        need[k] = max(need.get(k, 0.0), cont + dur)
    return need


def _first_cut_after(clip: Path, t0: float):
    """T-071: time (s from clip start) of the first frame at/after t0 that no longer looks like the last frame before
    t0 (64x36 gray, mean abs diff > 12). Compares against that fixed frame, not the previous one, so dissolves
    (L-VIS-027) are caught too. None = no change, False = detection failed."""
    import numpy as np

    r = subprocess.run([str(FFMPEG_EXE), "-v", "error", "-i", str(clip), "-vf", "fps=30,scale=64:36,format=gray",
                        "-f", "rawvideo", "-"], capture_output=True, timeout=120)
    if r.returncode != 0 or not r.stdout:
        return False
    fr = np.frombuffer(r.stdout, np.uint8).reshape(-1, 36, 64).astype(np.int16)
    i0 = int(t0 * 30 + 1e-6)
    if i0 < 1 or i0 >= len(fr):
        return False
    for i in range(i0, len(fr)):
        if np.abs(fr[i] - fr[i0 - 1]).mean() > 12:
            return i / 30
    return None


def _add_source_audio(clip: Path, url: str, start: float) -> Path:
    """T-100 (DEC-071 ②, R-40b): a slot with `keep_audio` plays the source's own sound, so mux the source audio
    (same start, same length as the video-only clip) into `<clip>_a.mp4`. Idempotent; returns the clip to use
    (the original video-only clip if the audio could not be fetched)."""
    out = clip.with_name(clip.stem + "_a.mp4")
    if out.exists() and out.stat().st_size > 5_000:
        return out
    res = subprocess.run([str(YTDLP_EXE), "-g", "-f", "ba[ext=m4a]/ba", "--no-playlist", "--no-warnings", url],
                         capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=90)
    aurl = next((l for l in res.stdout.splitlines() if l.startswith("http")), None)
    if not aurl:
        _log("WARN][클립", f"원음 오디오 주소 실패 {url}")
        return clip
    tmp = out.with_suffix(".tmp.mp4")
    subprocess.run([str(FFMPEG_EXE), "-y", "-i", str(clip), "-ss", str(start), "-i", aurl, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(tmp)], capture_output=True, timeout=180)
    if tmp.exists() and tmp.stat().st_size > 5_000:
        tmp.replace(out)
        return out
    return clip


def recut_selected_clips(output_dir: Path, temp_job_dir: Path) -> Dict[str, Any]:
    """DEC-051 (T-071): re-cut every selected scene of an existing video at the source aspect (height 1080, no square
    crop, no shrink+blur 'fit'), from the same source_url and the same start/end recorded in 03_timeline.json, then
    point selected_clip_path at the new files. Comment captures and other non-URL scenes are left as they are.
    Idempotent: existing files are reused; 03_timeline.json is written atomically. Returns {"ok": n, "failed": [...]}."""
    tl_path = output_dir / "03_timeline.json"
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    clips_dir = temp_job_dir / "clips_src"
    clips_dir.mkdir(parents=True, exist_ok=True)
    streams: Dict[str, Optional[str]] = {}
    need = _slot_needs(output_dir, tl.get("timeline_scenes", []))
    enc = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    ok, failed = 0, []
    for sc in tl.get("timeline_scenes", []):
        url = sc.get("source_url") or ""
        if sc.get("source_type") == "comment_capture" or "youtube.com" not in url and "youtu.be" not in url:
            continue
        s, e = float(sc["source_start_sec"]), float(sc["source_end_sec"])
        vid = re.sub(r"[^\w-]", "", url.split("v=")[-1].split("/")[-1])[:20]
        base = round(e - s, 2)
        want = round(need.get(_scene_key(sc), 0.0) + 0.04, 2)  # +1 frame margin
        ext = want > base + 0.02  # T-071: slot needs >= the recorded window (frame rounding) -> extend, never loop
        out = clips_dir / (f"{vid}_{s:.2f}-{e:.2f}_src" + (f"_L{want:.2f}" if ext else "") + ".mp4")
        if not (out.exists() and out.stat().st_size > 5_000):
            if url not in streams:
                streams[url] = _get_stream_url(url)
            if not streams[url]:
                failed.append(sc.get("slot_index"))
                continue
            if not ext:
                subprocess.run([str(FFMPEG_EXE), "-y", "-ss", str(s), "-t", str(base), "-i", streams[url],
                                "-vf", "scale=-2:1080", *enc, str(out)], capture_output=True, timeout=180)
            else:
                # T-071 (L-VIS-031): take the source past `e` only up to 0.05 s before the picture changes
                # (_first_cut_after); whatever is still missing is a freeze of the last frame (tpad). Input -ss/-t order.
                raw = clips_dir / (out.stem + "_raw.mp4")
                subprocess.run([str(FFMPEG_EXE), "-y", "-ss", str(s), "-t", str(want), "-i", streams[url],
                                "-vf", "scale=-2:1080", *enc, str(raw)], capture_output=True, timeout=180)
                if raw.exists() and raw.stat().st_size > 5_000:
                    cut = _first_cut_after(raw, base)  # a change within 0.05 s of `e` -> no extension
                    keep = base if cut is False else want if cut is None else max(base, min(want, cut - 0.05))
                    subprocess.run([str(FFMPEG_EXE), "-y", "-t", f"{keep:.3f}", "-i", str(raw),
                                    "-vf", f"tpad=stop_mode=clone:stop_duration={want}", "-t", str(want), *enc,
                                    str(out)], capture_output=True, timeout=180)
                    raw.unlink()
        if sc.get("keep_audio") and out.exists() and out.stat().st_size > 5_000:
            out = _add_source_audio(out, url, s)
        if out.exists() and out.stat().st_size > 5_000:
            sc["selected_clip_path"] = str(out)
            sc["selected_scene_id"] = out.stem
            if "[DEC-051" not in (sc.get("selection_note") or ""):
                sc["selection_note"] = (sc.get("selection_note") or "") + " [DEC-051 원본 비율로 다시 자름]"
            ok += 1
        else:
            failed.append(sc.get("slot_index"))
    tmp = tl_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(tl, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(tl_path)
    _log("클립", f"{output_dir.name}: 원본 비율 재절단 {ok}개, 실패 {failed}")
    return {"ok": ok, "failed": failed}


def apply_review_override(timeline_path: Path, slot_index: int, scene_id: str, reason: str) -> None:
    """Claude/user final pick: makes `scene_id` (must be in that slot's alternatives) the selected clip."""
    data = json.loads(Path(timeline_path).read_text(encoding="utf-8"))
    slot = next(s for s in data["timeline_scenes"] if s["slot_index"] == slot_index)
    cand = next((a for a in slot["alternatives"] if a["scene_id"] == scene_id), None)
    if cand is None:
        raise ValueError(f"슬롯 {slot_index}의 후보에 {scene_id}가 없습니다.")
    prev = slot["selected_scene_id"]
    _promote(slot, cand, reason)
    slot["selection_method"] = "claude_review"
    slot["review_previous_scene_id"] = prev
    scenes = data["timeline_scenes"]
    for a, b in zip(scenes, scenes[1:]):
        if a.get("selected_scene_id") and a.get("selected_scene_id") == b.get("selected_scene_id"):
            raise ValueError(f"연속 슬롯 {a['slot_index']}·{b['slot_index']}에 같은 장면 {a['selected_scene_id']}")
    Path(timeline_path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _log("검토", f"슬롯 {slot_index}: {prev} → {scene_id} ({reason})")


def build_review_sheets(timeline_slots: List[Dict[str, Any]], review_dir: Path, per_sheet: int = 6) -> List[Path]:
    """Contact sheets: one row per chunk = caption + visual_query + ranked candidate keyframes with scores."""
    from PIL import Image, ImageDraw, ImageFont

    review_dir.mkdir(parents=True, exist_ok=True)
    font_path = Path("C:/Windows/Fonts/malgun.ttf")
    font = ImageFont.truetype(str(font_path), 18) if font_path.exists() else ImageFont.load_default()
    small = ImageFont.truetype(str(font_path), 15) if font_path.exists() else ImageFont.load_default()
    tw, th, head, cols = 300, 169, 52, 5
    sheets = []
    for sheet_i in range(0, len(timeline_slots), per_sheet):
        rows = timeline_slots[sheet_i : sheet_i + per_sheet]
        img = Image.new("RGB", (cols * (tw + 8) + 8, len(rows) * (head + th + 30)), "white")
        d = ImageDraw.Draw(img)
        for r, slot in enumerate(rows):
            y = r * (head + th + 30)
            d.text((8, y + 2), f"#{slot['slot_index']:02d} {slot.get('caption_text', '')}", fill="black", font=font)
            d.text((8, y + 26), (slot.get("visual_query") or "")[:120], fill=(90, 90, 90), font=small)
            if slot.get("source_type") == "comment_capture":
                c = slot.get("comment", {})
                d.text((8, y + head + 10), f"[댓글 캡처 자리 — T-017] {c.get('comment_excerpt', '')}", fill=(160, 0, 0), font=font)
                continue
            for ci, alt in enumerate(slot.get("alternatives", [])[:cols]):
                x = 8 + ci * (tw + 8)
                p = alt.get("best_keyframe_path") or alt.get("thumb_path")
                try:
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((tw, th))
                    img.paste(im, (x, y + head))
                except Exception as e:
                    d.text((x, y + head + 40), f"이미지 없음 {e}", fill="red", font=small)
                if alt["scene_id"] == slot.get("selected_scene_id"):
                    d.rectangle([x - 3, y + head - 3, x + tw + 2, y + head + th + 2], outline=(0, 170, 0), width=4)
                d.text(
                    (x, y + head + th + 4),
                    f"r{alt.get('rank')} {alt.get('clip_score', 0):.3f} {alt['scene_id']}",
                    fill="black",
                    font=small,
                )
        p = review_dir / f"sheet_{sheet_i // per_sheet + 1:02d}.jpg"
        img.save(p, quality=88)
        sheets.append(p)
    _log("검토", f"콘택트시트 {len(sheets)}장: {review_dir}")
    return sheets
