# 01_script.json 스키마 (실제로 읽히는 필드만)

기존 필드명을 유지한다. 검증은 `src/pipeline.py:41` `load_and_validate_script`. 목록에 없는 추가 필드(예: 청크별 `visual_query`)는 지우지 않고 통과시킨다.
샘플: `output/ch1_story/20261111_002_SHOP_소리를_막지_않는_귀마개/01_script.json`

## 최상위 필드

| 필드 | 타입 | 필수 | 읽는 곳 |
|---|---|---|---|
| `category_type` | "SHOP" \| "GENERAL" | 필수 (검증) | pipeline.py:335, renderer.py:450(기본값 SHOP) |
| `product_name` | str | 필수 | pipeline.py:308, :353, :447 / dashboard.py:457 |
| `upload_short_title` | str | 필수 | pipeline.py:347 (meta 제목) |
| `selected_banner_title` | str | 필수 | pipeline.py:348-354 / renderer.py:447 / dashboard.py:539,789 |
| `pinned_comment_tmi` | str | 필수 | pipeline.py:349 / dashboard.py:835 |
| `search_keywords` | {ko:[str], en:[str], zh:[str]} | 필수 (`ko`는 비어 있으면 안 됨, en/zh는 있으면 str 리스트) | pipeline.py:280,307 / clip_matcher.py:74-76,110,214 |
| `caption_chunks` | list[chunk] | 필수 (1개 이상) | pipeline.py:295 / tts_sync.py:98 / dashboard.py:626 |
| `banner_highlight_word` | str | 선택 (없으면 하이라이트 없음) | renderer.py:448 |
| `selected_formula` | str | 선택 (없으면 ""; 오프닝 스포트라이트 판정에 영향) | renderer.py:449,148-162 / pipeline.py:449 / dashboard.py:557,789 |
| `title_candidates` | list[{title, formula, rationale?}] | 선택 (있으면 title, formula 필수) | dashboard.py:548-557 |
| `selection_reason` | str | 선택 | dashboard.py:547 |
| `viral_checklist` | dict | 선택 (없으면 S.T.O.R.Y 0/5로 표시) | dashboard.py:534-597 |
| `angle_diff_note` | str | 선택 | pipeline.py:450 (DB 기록) |
| `clean_tts_text` | str | 선택 (대시보드가 저장 시 다시 만듦) | dashboard.py:741 |
| `upload_description` | str | 선택 (있으면 유튜브 설명란에 그대로 사용. 없으면 배너 제목 + 해시태그 + #쇼츠) | pipeline.py `build_osmu_captions` |
| `platform_captions` | {instagram_reels?, tiktok?, threads?, naver_clip?: str} | 선택 (있는 키만 그대로 사용. 없으면 배너 제목 + 해시태그 최소 문구) | pipeline.py `build_osmu_captions` |
| `hashtags` | list[str] | 선택 (`#` 없어도 됨. 최소 문구에 붙음) | pipeline.py `build_osmu_captions` |
| `opening_strip_text` | str | 선택 (레이아웃 `opening_spotlight.mode`가 "strip"일 때 오프닝 흰 띠 안 문구. 없으면 띠만 표시. 배너와 같은 문구는 넣지 않는다, T-058) | renderer.py `create_opening_card_png` |
| `has_affiliate` | bool | 선택 (없거나 false면 수수료 문구 없음. true면 유튜브 설명란 첫 줄 + 고정댓글에 수수료 문구·구매 안내, DEC-032). 타임라인(03)에 있어도 읽음(대본 우선) | pipeline.py `load_affiliate_texts` |
| `affiliate_partner` | "coupang_partners" \| "youtube_shopping" | 선택 (없으면 `config/affiliate_disclosure.json`의 default_partner = youtube_shopping. 목록에 없는 값은 오류) | pipeline.py `load_affiliate_texts` |
| `account_code`, `story_stages`, `bgm_mood`, `all_checklist_passed`, `failed_reasons` | - | 선택 (코드에서 읽히지 않음 확인) | - |

`sfx_engine.py`는 01_script.json 필드를 읽지 않는다(02_words.json의 `aligned_captions`만 사용).

## caption_chunks[] 항목

| 필드 | 타입 | 필수 | 읽는 곳 |
|---|---|---|---|
| `stage` | str (예: "1단계: 후킹 ...") | 필수 (검증) | pipeline.py:213 (`"1단계"` 포함 여부로 스틸컷 금지 판정) / tts_sync.py:188 / renderer.py:511 |
| `sentence_group_id` | str | 필수 (검증). 같은 값이 한 문장의 호흡 | tts_sync.py:105,189 / renderer.py:473 / dashboard.py |
| `full_sentence_tts` | str (그룹 첫 청크 값이 TTS 문장) | 필수 (검증) | tts_sync.py:123 |
| `tts_text` | str | 필수 | tts_sync.py:124,170 |
| `display_text` | str (14자 이내 1줄, CLAUDE.md ④) | 필수 | pipeline.py:232 / tts_sync.py:190 / renderer.py:474 / dashboard.py:662 |
| `highlight_word` | str | 선택 (없으면 하이라이트 없음) | tts_sync.py:191 / renderer.py:490 |
| `visual_stage_tag` | str (hook_impact, hook_problem, pivot_reveal, proof_closeup, proof_still_zoom, landing_use) | 선택 (없으면 proof_closeup) | pipeline.py:211 (장면 배정) |
| `visual_stage_label` | str | 선택 | pipeline.py:212 / dashboard.py:646 |
| 그 외 (`visual_query` 등) | any | 통과 | T-005에서 사용 예정 |

줄 번호는 T-004a 작업 직후 기준이다. pipeline.py의 줄 번호는 코드가 바뀌면 달라진다.

