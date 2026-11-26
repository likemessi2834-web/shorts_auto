"""
Step 3 & 4 - End-to-End Atomic Pipeline & Partial Checkpoint Re-Executor
Manages the 5 atomic checkpoints (`01_script.json` -> `02_audio.wav`/`02_words.json` -> `03_timeline.json` -> `final.mp4`/`thumbnail.jpg` -> `meta.json`)
and supports instant partial re-execution (Checkpoint Resume) when the user selects an alternative title, scene clip, layout, or voice speed in the dashboard.
Also handles immediate purging of `temp/{job_id}/` upon upload approval.
"""

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from clip_matcher import (
    build_multilingual_search_urls,
    build_review_sheets,
    build_scene_pool,
    cut_hires_clips,
    is_comment_capture_query,
    match_comment_capture,
    rank_scenes_for_chunks,
    search_candidate_videos_auto,
)
from db import get_connection
from renderer import get_channel_layout, render_final_short
from image_assets import apply_image_assets
from tts_sync import generate_tts_and_align_chunks

ROOT_DIR = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = ROOT_DIR / "output"
TEMP_ROOT = ROOT_DIR / "temp"


FOLDER_KEYWORD_MAX = 30  # 윈도우 경로 길이 여유용 상한 (단어 경계에서만 끊음)


def sanitize_folder_keyword(text: str, max_len: int = FOLDER_KEYWORD_MAX) -> str:
    """단어 경계에서 끊는다. 단어 중간에서 자르지 않고, 끝에 `_`가 남지 않는다."""
    words = [w for w in re.sub(r"[^\w가-힣]+", "_", text or "").split("_") if w]
    if not words:
        return "쇼츠아이템"
    out = words[0][:max_len]  # 첫 단어 하나가 상한보다 길 때만 예외적으로 자름
    for w in words[1:]:
        if len(out) + 1 + len(w) > max_len:
            break
        out += "_" + w
    return out


AFFILIATE_CONFIG_PATH = ROOT_DIR / "config" / "affiliate_disclosure.json"


def load_affiliate_texts(script_data: Dict[str, Any], timeline_data: Optional[Dict[str, Any]] = None) -> Optional[Tuple[str, str]]:
    """
    DEC-032: `has_affiliate`(대본 또는 타임라인)가 true일 때만 (수수료 문구, 구매 안내 문구)를 돌려준다.
    아니면 None. 문구는 config/affiliate_disclosure.json에서만 읽는다. `affiliate_partner`가 없으면 default_partner.
    """
    src = {**(timeline_data or {}), **script_data}  # 대본 값이 우선
    if not src.get("has_affiliate"):
        return None
    cfg = json.loads(AFFILIATE_CONFIG_PATH.read_text(encoding="utf-8"))
    partner = src.get("affiliate_partner") or cfg["default_partner"]
    if partner not in cfg["disclosures"]:
        raise ValueError(f"affiliate_partner '{partner}'는 config/affiliate_disclosure.json에 없습니다: {sorted(cfg['disclosures'])}")
    return cfg["disclosures"][partner], cfg["purchase_guide"]


def bgm_credit(timeline_data: Optional[Dict[str, Any]]) -> str:
    """Credit text of the background track the renderer will use (timeline bgm.track, else layout audio.bgm_default)."""
    if not timeline_data:
        return ""
    key = ((timeline_data.get("bgm") or {}).get("track") or "").strip()
    if not key:
        try:
            spec = json.loads((Path(__file__).resolve().parent.parent / "config" / "layouts.json").read_text(encoding="utf-8"))
            key = ((spec["layouts"].get(timeline_data.get("layout_id", ""), {}).get("audio") or {}).get("bgm_default") or "")
        except Exception:
            key = ""
    if not key or key == "none":
        return ""
    cat = json.loads((Path(__file__).resolve().parent.parent / "assets" / "bgm" / "catalog.json").read_text(encoding="utf-8"))
    return (cat["tracks"].get(key) or {}).get("credit", "")


def build_osmu_captions(script_data: Dict[str, Any], timeline_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    meta.json 플랫폼별 문구 (T-007). 대본의 `upload_description` / `platform_captions` / `hashtags`가
    있으면 그 값을 쓰고, 없으면 제목·배너 제목·해시태그만으로 최소 문구를 만든다.
    문장을 지어내지 않고, product_name은 노출하지 않으며, 제휴 유도 문구는 넣지 않는다(DEC-018).
    예외(DEC-032): `has_affiliate`가 true면 유튜브 설명란 첫 줄에 수수료 문구, 고정댓글 앞에 구매 안내 + 수수료 문구.
    """
    title = script_data["upload_short_title"]
    banner = " ".join(str(script_data.get("selected_banner_title", "")).split())
    tags = [t if t.startswith("#") else f"#{t}" for t in (script_data.get("hashtags") or []) if str(t).strip()]
    tag_line = " ".join(tags)

    def minimal(extra_tag: str = "") -> str:
        parts = [banner or title]
        line = " ".join(x for x in (tag_line, extra_tag if extra_tag not in tags else "") if x)  # no duplicate #쇼츠
        if line:
            parts.append(line)
        return "\n".join(parts)

    desc = script_data.get("upload_description") or minimal("#쇼츠")
    pinned = script_data["pinned_comment_tmi"]
    affiliate = load_affiliate_texts(script_data, timeline_data)
    if affiliate:
        disclosure, guide = affiliate
        desc = f"{disclosure}\n{desc}"
        pinned = f"{guide}\n{disclosure}\n\n{pinned}"
    # T-100 (DEC-071): background music is CC BY 4.0 (incompetech) — its credit must be in the description.
    credit = bgm_credit(timeline_data)
    if credit and credit not in desc:
        desc = f"{desc}\n\n🎵 {credit}"
    platform = script_data.get("platform_captions") or {}
    return {
        "youtube_shorts": {
            "title": title,
            "description": desc,
            "pinned_comment": pinned,
        },
        "instagram_reels": platform.get("instagram_reels") or minimal("#릴스"),
        "tiktok": platform.get("tiktok") or minimal(),
        "threads": platform.get("threads") or banner or title,
        "naver_clip": platform.get("naver_clip") or minimal(),
    }


SCRIPT_REQUIRED_MESSAGE = (
    "대본 파일이 필요합니다. 대본(01_script.json)은 Claude가 작성한 파일을 받아서 씁니다 "
    "(DEC-012). 고정 문장 틀로 대본을 자동 생성하지 않습니다."
)


def load_and_validate_script(script_path: Optional[Path]) -> Dict[str, Any]:
    """
    Loads an externally written `01_script.json` and validates the fields the pipeline,
    tts_sync, renderer and dashboard actually read (see docs/script_schema.md).
    Fails loudly with the list of missing/invalid fields. Extra fields (e.g. per-chunk `visual_query`)
    are passed through untouched.
    """
    if script_path is None:
        raise ValueError(SCRIPT_REQUIRED_MESSAGE)
    script_path = Path(script_path)
    if not script_path.is_file():
        raise FileNotFoundError(f"대본 파일을 찾을 수 없습니다: {script_path}")
    try:
        data = json.loads(script_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"대본 파일이 올바른 JSON이 아닙니다: {script_path} ({e})") from e
    if not isinstance(data, dict):
        raise ValueError(f"대본 파일의 최상위는 객체(dict)여야 합니다: {script_path}")

    problems: List[str] = []
    for key in (
        "category_type",
        "product_name",
        "upload_short_title",
        "selected_banner_title",
        "pinned_comment_tmi",
    ):
        if not isinstance(data.get(key), str) or not data[key].strip():
            problems.append(f"{key} (비어 있지 않은 문자열)")
    if isinstance(data.get("category_type"), str) and data["category_type"] not in ("SHOP", "GENERAL"):
        problems.append("category_type ('SHOP' 또는 'GENERAL'만 허용)")

    kw = data.get("search_keywords")
    if not isinstance(kw, dict):
        problems.append("search_keywords ({'ko': [...], 'en': [...], 'zh': [...]} 객체)")
    else:
        if not isinstance(kw.get("ko"), list) or not kw["ko"]:
            problems.append("search_keywords.ko (비어 있지 않은 문자열 리스트)")
        for lang in ("ko", "en", "zh"):
            v = kw.get(lang)
            if v is not None and (not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v)):
                problems.append(f"search_keywords.{lang} (문자열 리스트여야 함)")

    chunks = data.get("caption_chunks")
    if not isinstance(chunks, list) or not chunks:
        problems.append("caption_chunks (비어 있지 않은 리스트)")
    else:
        for i, ch in enumerate(chunks):
            if not isinstance(ch, dict):
                problems.append(f"caption_chunks[{i}] (객체여야 함)")
                continue
            for key in ("stage", "sentence_group_id", "display_text", "tts_text", "full_sentence_tts"):
                if not isinstance(ch.get(key), str) or not ch[key].strip():
                    problems.append(f"caption_chunks[{i}].{key} (비어 있지 않은 문자열)")
            if len(problems) > 30:
                problems.append("... (이후 생략)")
                break

    cands = data.get("title_candidates")
    if cands is not None:
        if not isinstance(cands, list) or any(
            not isinstance(c, dict) or "title" not in c or "formula" not in c for c in cands
        ):
            problems.append("title_candidates (있다면 각 항목에 title, formula 필요)")

    if problems:
        raise ValueError(
            f"대본 파일 검증 실패: {script_path}\n누락/잘못된 필드:\n- " + "\n- ".join(problems)
        )
    return data


def get_next_prod_id(account_code: str) -> Tuple[str, str]:
    today = datetime.now().strftime("%Y%m%d")
    acc_dir = OUTPUT_ROOT / account_code
    acc_dir.mkdir(parents=True, exist_ok=True)
    existing = list(acc_dir.glob(f"{today}_*"))
    seq = len(existing) + 1
    return f"{today}_{seq:03d}", today


def match_high_commission_affiliate_offers(product_keyword: str) -> List[Dict[str, Any]]:
    """
    Matches 1st-choice (highest commission: GS Shop 25% / Lotte / OliveYoung 10-15%)
    and 2nd-choice (Coupang YouTube Shopping 9% / Partners 3%) affiliate offers with direct search links.
    """
    urls = build_multilingual_search_urls({"ko": [product_keyword]})
    return [
        {
            "rank": 1,
            "partner_name": "GS샵 / 공식 브랜드 제휴 (1순위 고수수료)",
            "commission_pct": 25,
            "product_title": f"[공식제휴 특가] {product_keyword} 베스트셀러",
            "estimated_price_krw": 18900,
            "search_url": urls["gsshop_ko"],
            "badge": "👑 최대 25% 수수료 (1순위 자동 선택)",
        },
        {
            "rank": 2,
            "partner_name": "쿠팡 로켓배송 (유튜브 쇼핑 9% + 24시간 장바구니 3% 연쇄수익)",
            "commission_pct": 9,
            "product_title": f"[로켓배송 1위] {product_keyword} (월 1,000개+ 판매 검증)",
            "estimated_price_krw": 14500,
            "search_url": urls["coupang_ko"],
            "badge": "🚀 24시간 장바구니 연쇄수익 특화 (대안 2번)",
        },
        {
            "rank": 3,
            "partner_name": "롯데홈쇼핑 / 오늘의집 제휴",
            "commission_pct": 10,
            "product_title": f"[인기 대란템] {product_keyword} 모음전",
            "estimated_price_krw": 16900,
            "search_url": urls["lotte_ko"],
            "badge": "✨ 홈쇼핑/리빙 특화 10% 수수료 (대안 3번)",
        },
    ]


def assign_hybrid_scenes_to_captions(
    caption_chunks: List[Dict[str, Any]],
    ranked_per_chunk: List[List[Dict[str, Any]]],
    fact_sources: Optional[List[Dict[str, Any]]] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """
    One timeline slot per caption chunk (DEC-003: meaning-based, no modulo order).
    - `ranked_per_chunk[i]`: CLIP-ranked scenes for chunk i's `visual_query` (clip_matcher.rank_scenes_for_chunks).
    - Primary = best-ranked scene not already used as a primary in an earlier slot (no repeated cut).
    - `alternatives` = primary + next candidates, top_k in total, each with `rank` and `clip_score`.
    - `comment_capture:` chunks get a `source_type: "comment_capture"` placeholder with the original
      comment from `fact_sources` (capture + mosaic is T-017, DEC-023).
    Reference-original cuts were removed by DEC-013.
    """
    timeline_scenes: List[Dict[str, Any]] = []
    used_primary: set = set()
    for i, ch in enumerate(caption_chunks):
        vq = ch.get("visual_query", "") or ""
        slot: Dict[str, Any] = {
            "slot_index": i,
            "caption_text": ch.get("display_text", ""),
            "visual_stage_tag": ch.get("visual_stage_tag", "proof_closeup"),
            "visual_stage_label": ch.get("visual_stage_label", "🔬 본문 시연 장면"),
            "visual_query": vq,
            "selected_scene_id": "",
            "selected_clip_path": "",
            "selected_thumb_path": "",
            "source_platform": "",
            "source_url": "",
            "source_start_sec": None,
            "source_end_sec": None,
            "alternatives": [],
        }
        if is_comment_capture_query(vq):
            comment = match_comment_capture(vq, fact_sources or [])
            slot.update(
                {
                    "source_type": "comment_capture",
                    "source_badge": "💬 댓글캡처 (T-017에서 제작)",
                    "source_platform": "youtube_comment",
                    "source_url": comment.get("comment_source_url", ""),
                    "comment": comment,
                    "selection_method": "comment_capture_placeholder",
                }
            )
            timeline_scenes.append(slot)
            continue

        slot["source_type"] = "new_clip"
        slot["source_badge"] = "🎥 신규클립"
        if not vq:
            print(f"[ERROR][배정] 슬롯 {i}: visual_query가 없어 의미 매칭을 할 수 없음 → 빈 슬롯")
            slot["selection_method"] = "no_visual_query"
            timeline_scenes.append(slot)
            continue
        ranked = ranked_per_chunk[i] if i < len(ranked_per_chunk) else []
        if not ranked:
            print(f"[ERROR][배정] 슬롯 {i}: 후보 장면 0개 → 빈 슬롯")
            slot["selection_method"] = "no_candidate"
            timeline_scenes.append(slot)
            continue
        for r, cand in enumerate(ranked, start=1):
            cand["rank"] = r
            cand["source_type"] = "new_clip"
            cand["source_badge"] = "🎥 신규클립"
        primary = next((c for c in ranked if c["scene_id"] not in used_primary), None)
        note = ""
        if primary is None:
            prev_id = timeline_scenes[-1].get("selected_scene_id") if timeline_scenes else ""
            primary = next((c for c in ranked if c["scene_id"] != prev_id), ranked[0])
            note = "후보가 모두 앞 슬롯에서 쓰여 재사용(연속 슬롯은 피함)"
            print(f"[WARN][배정] 슬롯 {i}: {note} → {primary['scene_id']}")
        elif primary["rank"] > 1:
            note = f"상위 {primary['rank'] - 1}개가 앞 슬롯에서 이미 쓰여 {primary['rank']}순위 선택"
        used_primary.add(primary["scene_id"])
        alts = [primary] + [c for c in ranked if c is not primary][: top_k - 1]
        slot.update(
            {
                "selected_scene_id": primary["scene_id"],
                "source_platform": primary["source_platform"],
                "source_url": primary["source_url"],
                "source_title": primary.get("source_title", ""),
                "source_start_sec": primary["source_start_sec"],
                "source_end_sec": primary["source_end_sec"],
                "clip_score": primary["clip_score"],
                "selected_rank": primary["rank"],
                "selection_method": "clip_top1" if primary["rank"] == 1 else "clip_dedup",
                "selection_note": note,
                "alternatives": alts,
            }
        )
        timeline_scenes.append(slot)
    return timeline_scenes


def prepare_preview_for_item(
    account_code: str,
    ref_row: Dict[str, Any],
    layout_override: Optional[str] = None,
    script_path: Optional[Path] = None,
) -> Path:
    """
    Step 1 -> Step 2 (T1/T2 Gate):
    Takes an externally written `01_script.json` (`script_path`, required; DEC-012), validates it,
    copies it unchanged (extra fields pass through) and builds `03_timeline.json`
    (Hybrid Micro-Cut Storyboard with `🎥/📌/🖼️` badges) BEFORE rendering video,
    so the user can inspect/edit the 1:1 Storyboard in Step 2 and click `[🎬 이대로 영상 완성하기]`!
    Raises ValueError/FileNotFoundError if the script is missing or invalid (no silent fallback).
    """
    script_data = load_and_validate_script(script_path)

    prod_seq, _ = get_next_prod_id(account_code)
    cat_type = ref_row.get("category_type", "SHOP")
    kw_slug = sanitize_folder_keyword(script_data.get("upload_short_title") or ref_row.get("title", "item"))
    folder_name = f"{prod_seq}_{cat_type}_{kw_slug}"
    output_dir = OUTPUT_ROOT / account_code / folder_name
    temp_job_dir = TEMP_ROOT / f"{account_code}_{prod_seq}"

    output_dir.mkdir(parents=True, exist_ok=True)
    temp_job_dir.mkdir(parents=True, exist_ok=True)

    (output_dir / "01_script.json").write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # T-005: meaning-based clip matching (search -> proxy scenes -> CLIP rank -> hi-res windows -> review sheets)
    import time as _time

    _t0 = _time.time()
    chunks = script_data.get("caption_chunks", [])
    visual_queries = []
    for ch in chunks:
        vq = ch.get("visual_query", "")
        if vq and not is_comment_capture_query(vq) and vq not in visual_queries:
            visual_queries.append(vq)
    candidates = search_candidate_videos_auto(
        script_data["search_keywords"], visual_queries, exclude_video_ids=[ref_row.get("video_id", "")]
    )
    _t_search = _time.time() - _t0
    scene_pool = build_scene_pool(candidates, temp_job_dir)
    _t_pool = _time.time() - _t0 - _t_search
    ranked_per_chunk, clip_stats = rank_scenes_for_chunks(chunks, scene_pool)
    (temp_job_dir / "clip_scores.json").write_text(
        json.dumps(ranked_per_chunk, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    channel_layout = get_channel_layout(account_code)  # config/layouts.json (single definition)
    chosen_layout = layout_override or channel_layout["layout_id"]

    timeline_scenes = assign_hybrid_scenes_to_captions(
        chunks, ranked_per_chunk, fact_sources=script_data.get("fact_sources", [])
    )
    cut_stats = cut_hires_clips(timeline_scenes, temp_job_dir)
    build_review_sheets(timeline_scenes, temp_job_dir / "review")
    clip_matching_info = {
        "method": "T-005 CLIP rank + Claude review",
        "candidate_videos": len(candidates),
        "candidate_videos_with_scenes": len({s["video_id"] for s in scene_pool}),
        "scene_pool_size": len(scene_pool),
        "search_sec": round(_t_search, 1),
        "scene_pool_sec": round(_t_pool, 1),
        **clip_stats,
        **cut_stats,
        "total_clip_matching_sec": round(_time.time() - _t0, 1),
        "review_dir": str(temp_job_dir / "review"),
    }
    print(f"[클립매칭] {json.dumps(clip_matching_info, ensure_ascii=False)}")

    timeline_data = {
        "prod_id": folder_name,
        "account_code": account_code,
        "ref_video_id": ref_row.get("video_id", ""),
        "temp_job_dir": str(temp_job_dir),
        "layout_id": chosen_layout,
        "channel_badge": channel_layout["channel_badge"],
        "multilingual_search_urls": build_multilingual_search_urls(script_data["search_keywords"]),
        "affiliate_offers": match_high_commission_affiliate_offers(script_data["product_name"]),
        "selected_affiliate_rank": 1,
        "timeline_scenes": timeline_scenes,
        "clip_matching": clip_matching_info,
    }
    (output_dir / "03_timeline.json").write_text(
        json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return output_dir


def _with_image_assets(output_dir: Path, script_data: Dict[str, Any], words_data: Dict[str, Any],
                       timeline_data: Dict[str, Any]) -> None:
    """v1.2.0b: [PHOTO:]/[AI_IMG:] beats -> Ken Burns image clips (or [FALLBACK_TO_CLIP]); saves 03_timeline.json."""
    report = apply_image_assets(script_data, words_data, timeline_data, output_dir)
    if report:
        timeline_data["image_assets"] = report
        tmp = output_dir / "03_timeline.json.tmp"
        tmp.write_text(json.dumps(timeline_data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(output_dir / "03_timeline.json")


def complete_video_from_preview(
    output_dir: Path,
    voice_preset: Optional[str] = None,
    regen_tts: bool = False,
) -> Path:
    """
    Step 2 -> Step 3 (`[🎬 이대로 영상 완성하기]`):
    Takes the user-confirmed `01_script.json` and `03_timeline.json`, mixes contextual 효과음(추임새 소리),
    and completes `final.mp4`, `thumbnail.jpg`, and `meta.json`!
    Voice (T-033): if `02_audio.wav` + `02_words.json` already exist they are reused as-is, so re-rendering never
    changes the voice. TTS is synthesized only when those files are missing, `regen_tts=True`, or `voice_preset`
    is given and differs from the stored one. A reused `02_words.json` must match the script's caption chunks,
    otherwise this fails (use `regen_tts=True`).
    """
    script_data = json.loads((output_dir / "01_script.json").read_text(encoding="utf-8"))
    timeline_data = json.loads((output_dir / "03_timeline.json").read_text(encoding="utf-8"))

    audio_path, words_path = output_dir / "02_audio.wav", output_dir / "02_words.json"
    words_data = None
    if audio_path.is_file() and words_path.is_file() and not regen_tts:
        stored = json.loads(words_path.read_text(encoding="utf-8"))
        if voice_preset is None or voice_preset == stored.get("voice_preset"):
            want = [c.get("display_text", "") for c in script_data.get("caption_chunks", [])]
            have = [c.get("display_text", "") for c in stored.get("aligned_captions", [])]
            if want != have:
                raise ValueError(
                    "02_words.json이 01_script.json의 자막과 다릅니다. 음성을 새로 만들려면 --regen-tts(regen_tts=True)를 쓰세요."
                )
            words_data = stored
    if words_data is None:
        words_data = generate_tts_and_align_chunks(script_data, output_dir, preset_key=voice_preset or "jihoon_energetic")
    _with_image_assets(output_dir, script_data, words_data, timeline_data)
    render_final_short(output_dir, script_data, words_data, timeline_data)

    account_code = timeline_data.get("account_code", "ch1_story")
    cat_type = script_data.get("category_type", "SHOP")
    timeline_scenes = timeline_data.get("timeline_scenes", [])

    meta_data = {
        "prod_id": output_dir.name,
        "account_code": account_code,
        "ref_video_id": timeline_data.get("ref_video_id", ""),
        "category_type": cat_type,
        "status": "ready_for_review",
        "created_at": datetime.now().isoformat(),
        "osmu_captions": build_osmu_captions(script_data, timeline_data),
        "applied_rules": [f"RULE-{account_code.upper()}-001", "DISC-01", "DISC-02", "DISC-03", "ATOMIC-80"],
        "scene_lineage": [
            {
                "slot": s["slot_index"],
                "source_badge": s.get("source_badge", "🎥 신규클립"),
                "source_url": s["source_url"],
                "start_sec": s["source_start_sec"],
                "end_sec": s["source_end_sec"],
                **({"captured_at": s.get("captured_at", ""), "mosaic_applied": bool(s.get("mosaic_applied"))}
                   if s.get("source_type") == "comment_capture" else {}),
                **({"replaced_from": s["replaced_from"]} if s.get("replaced_from") else {}),  # T-030 traceability
            }
            for s in timeline_scenes
        ],
    }
    (output_dir / "meta.json").write_text(
        json.dumps(meta_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return output_dir


def run_full_production_for_item(
    account_code: str,
    ref_row: Dict[str, Any],
    layout_override: Optional[str] = None,
    voice_preset: str = "jihoon_energetic",
    script_path: Optional[Path] = None,
) -> Path:
    """
    Runs Checkpoints A -> B -> C -> D -> E for one selected item and returns the output folder path.
    """
    output_dir = prepare_preview_for_item(
        account_code, ref_row, layout_override=layout_override, script_path=script_path
    )
    return complete_video_from_preview(output_dir, voice_preset=voice_preset)


def resume_from_checkpoint_d_rerender(output_dir: Path) -> Path:
    """
    10-Second Surgical Re-Render (Checkpoint Resume):
    When user swaps a title candidate, layout skin, or scene clip in the dashboard,
    skips script/TTS/download and immediately re-renders `final.mp4`!
    """
    script_data = json.loads((output_dir / "01_script.json").read_text(encoding="utf-8"))
    words_data = json.loads((output_dir / "02_words.json").read_text(encoding="utf-8"))
    timeline_data = json.loads((output_dir / "03_timeline.json").read_text(encoding="utf-8"))
    _with_image_assets(output_dir, script_data, words_data, timeline_data)
    return render_final_short(output_dir, script_data, words_data, timeline_data)


def approve_and_purge_temp(output_dir: Path) -> Dict[str, Any]:
    """
    Marks video as `approved` (upload is NOT implemented yet — FND-010/T-011), records it in SQLite
    `production_history`, and IMMEDIATELY purges `temp/{job_id}/` raw clips to protect disk space.
    Warmup-bot status values were removed by DEC-014.
    """
    meta_path = output_dir / "meta.json"
    script_path = output_dir / "01_script.json"
    timeline_path = output_dir / "03_timeline.json"

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    script = json.loads(script_path.read_text(encoding="utf-8"))
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))

    new_status = "approved"
    meta["status"] = new_status
    meta["approved_at"] = datetime.now().isoformat()
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Purge temp job directory immediately
    temp_job_dir = Path(timeline.get("temp_job_dir", ""))
    purged = False
    if temp_job_dir.exists() and "temp" in str(temp_job_dir).lower():
        shutil.rmtree(temp_job_dir, ignore_errors=True)
        purged = True

    offers = timeline.get("affiliate_offers", [])
    sel_rank = timeline.get("selected_affiliate_rank", 1)
    chosen_offer = next((o for o in offers if o["rank"] == sel_rank), offers[0] if offers else {})

    conn = get_connection()
    conn.execute(
        """
        INSERT INTO production_history (
            prod_id, account_code, ref_video_id, category_type, product_keyword,
            hook_title, angle_summary, angle_diff_note, layout_template_id,
            applied_rule_ids_json, affiliate_partner, affiliate_url, output_dir, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(prod_id) DO UPDATE SET status=excluded.status
        """,
        (
            meta["prod_id"],
            meta["account_code"],
            meta.get("ref_video_id", ""),
            meta.get("category_type", "SHOP"),
            script.get("product_name", ""),
            script.get("selected_banner_title", ""),
            script.get("selected_formula", ""),
            script.get("angle_diff_note", ""),
            timeline.get("layout_id", ""),
            json.dumps(meta.get("applied_rules", []), ensure_ascii=False),
            chosen_offer.get("partner_name", ""),
            chosen_offer.get("search_url", ""),
            str(output_dir),
            new_status,
        ),
    )
    conn.commit()
    conn.close()

    return {"status": new_status, "temp_purged": purged}


def _main() -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Claude가 쓴 01_script.json으로 파이프라인 실행")
    parser.add_argument("--account", help="예: ch1_story (preview/full에서 필수)")
    parser.add_argument("--ref", help="reference_shorts.video_id (preview/full에서 필수)")
    parser.add_argument("--script", help="01_script.json 경로 (preview/full에서 필수)")
    parser.add_argument("--stage", choices=["preview", "full", "render"], default="preview",
                        help="preview: 03_timeline.json까지 / full: final.mp4까지 / render: 기존 output 폴더로 렌더만")
    parser.add_argument("--out", help="render stage: 기존 output 폴더 경로")
    parser.add_argument("--regen-tts", action="store_true",
                        help="render stage: 02_audio.wav/02_words.json이 있어도 음성을 새로 합성 (기본은 기존 음성 재사용)")
    args = parser.parse_args()

    if args.stage == "render":
        if not args.out:
            sys.exit("오류: --stage render에는 --out <output_dir>가 필요합니다.")
        out_dir = Path(args.out)
        if not out_dir.is_dir():
            sys.exit(f"오류: output 폴더가 없습니다: {out_dir}")
        try:
            out = complete_video_from_preview(out_dir, regen_tts=args.regen_tts)
        except (ValueError, FileNotFoundError) as e:
            sys.exit(f"오류: {e}")
        print(f"완료: {out}")
        return
    if not (args.account and args.ref and args.script):
        sys.exit("오류: preview/full stage에는 --account, --ref, --script가 필요합니다.")

    conn = get_connection()
    row = conn.execute("SELECT * FROM reference_shorts WHERE video_id=?", (args.ref,)).fetchone()
    conn.close()
    if row is None:
        sys.exit(f"오류: reference_shorts에 video_id '{args.ref}'가 없습니다.")
    ref_row = dict(row)

    try:
        if args.stage == "full":
            out = run_full_production_for_item(args.account, ref_row, script_path=Path(args.script))
        else:
            out = prepare_preview_for_item(args.account, ref_row, script_path=Path(args.script))
    except (ValueError, FileNotFoundError) as e:
        sys.exit(f"오류: {e}")
    print(f"완료: {out}")


if __name__ == "__main__":
    _main()
