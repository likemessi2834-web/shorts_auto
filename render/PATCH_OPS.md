---
id: render-patch-ops
version: 1
updated: 2026-12-09
owner: render
---

# timeline op별 params (T-17, #92)

`schemas/timeline.schema.json`의 `edits[].params`는 op별 세부 규격을 render/에 맡긴다. 이 표가 그 규격이다.
값의 정본은 코드 `render/patch_ops.py`의 `OPS`(범위·기본값)와 `TERMS`(표준 용어 → op)이며, 이 문서는 요약이다.
패치 엔진(`python -m render.patch`)은 새로 넣거나 고치는 edit에만 이 규격을 검사한다(모르는 params·범위 밖·필수 누락 → 거부).

- `*` = 필수. 범위는 docs/04 §1 표의 숫자를 따른다. `ref` = 타임라인의 scene/line/caption id.
- 시간: `start`·`end`는 초. "start 필수"가 아니면 기본값이 있고, `end` 기본 = start + 길이(영상 끝을 넘지 않음).
- 모든 op는 `target`(scene/line/caption id)을 받을 수 있다. 전체 목록: `python -m render.patch terms`.

| op | 표준 용어 (스키마 title) | 별칭 | 시간 | params |
|---|---|---|---|---|
| `jump_cut` | 점프 컷 | - | 기본 0 ~ 영상 끝 | `min_silence_sec` (0.1~2.0, 기본 0.25) |
| `fast_cut` | 패스트 컷 | - | start 필수 | `cut_interval_sec` (0.5~1.5, 기본 0.8), `cut_count` (정수 1~10) |
| `pattern_interrupt` | 패턴 인터럽트 | - | start 필수 | `interval_sec` (1~30, 기본 5), `count` (정수 1~10), `mode` (zoom/sfx/transition/zoom_sfx, 기본 zoom) |
| `match_cut` | 매치 컷 | - | start 필수 (보통 장면 경계) | `to_target`* (ref, 이어질 장면), `from_target` (ref) |
| `before_after_split` | 비포/애프터 분할 | 비포애프터 | start 필수 | `layout` (top_bottom/left_right, 기본 top_bottom), `before`, `after` (문자열) |
| `punch_in` | 펀치인 (줌인) | 펀치인, 줌인 | start 필수, 길이 0.6 | `scale_pct` (15~25, 기본 20) |
| `zoom_out` | 줌아웃 | - | start 필수, 길이 0.4 | `easing` (smooth/linear, 기본 smooth) |
| `b_roll` | B-roll 삽입 | B-roll, 비롤 | start 필수 | `source` (파일·media/ 참조) 또는 `clip_topic` (찾을 자료 주제) 중 하나 필수 |
| `callout` | 콜아웃 강조 | 콜아웃 | start 필수, 길이 1.5 | `shape` (circle/arrow/box/circle_arrow, 기본 circle), `target_text`, `color` |
| `motion_card` | 모션 카드 | - | start 필수 | `kind` (rank_countdown/comparison_table/chart/counter/text, 기본 text), `text`, `from`·`to` (정수, rank_countdown) |
| `pop_in_bounce` | 팝인 / 스케일 바운스 | 팝인, 스케일 바운스 | 기본 0 ~ 영상 끝 | `trigger` (caption_change/once, 기본 caption_change), `amp_pct` (1~10, 기본 4) |
| `top_caption` | 상단 고정 캡션 | 상단 캡션 | 기본 0 ~ 영상 끝 | `text`*, `word_count` (정수 1~10) |
| `accent_color` | 보색 강조 | - | start 필수 | `text`* (강조할 단어), `preset` (채널 프리셋 id, 예: preset-2) |
| `caption_invert` | 자막 반전 | - | start 필수 | 없음 (`target`으로 cap_ 지정) |
| `keyword_popup` | 키워드 팝업 | - | start 필수, 길이 1.0 | `text`*, `position` (center/top/bottom, 기본 center) |
| `voice_switch` | 보이스 변주 | - | start 필수 | `voice` (A/B, 기본 B). 이중 합성(voice.mode=dual)에서만 (스키마 규칙) |
| `pause_insert` | 휴지 삽입 | 휴지 | start 필수 | `duration_sec` (0.3~0.5, 기본 0.4) |
| `speed_adjust` | 속도 조절 | 배속 | start 필수 | `speed`* (config/tts.json speed.min~max, 지금 0.95~1.18) |
| `ducking` | 덕킹 (Ducking) | 덕킹, Ducking | 기본 0 ~ 영상 끝 | `gain_db` (-30~-3, 기본 -14) |
| `whoosh_pop` | 후쉬 / 팝 | 후쉬 | start 필수 | `sound` (whoosh/pop, 기본 pop: start 한 지점), `transition_sfx`·`number_sfx` (whoosh/pop/none: 장면 전환·숫자마다) |
| `sound_cut` | 사운드 컷 | - | start 필수, 길이 = duration_sec | `duration_sec` (0.2~1.0, 기본 0.5) |
| `hook_swap` | 초두 훅 교체 | 훅 교체 | 기본 0 ~ 2초 | `candidate_index`* (정수 1~10, 훅 후보 번호), `hook_type` (예: loss) |
| `soft_bridge` | 소프트 브릿지 | - | start 필수 | `text` (브릿지 문장), `bridge_style` (예: daily_solution) |
| `social_proof_badge` | 사회적 증거 배지 | 리뷰 배지 | start 필수, 길이 = duration_sec | `badge_type` (review_rating/sales_count/other, 기본 review_rating), `text` (예: 리뷰 4.8), `duration_sec` (1~5, 기본 2), `position` (top_right/top_left/bottom, 기본 top_right) |

이름의 근거: 비전문가 지시 40선 검수표(media/gemini/t17_patch_cases.md)를 초안으로 삼았다. 다른 모듈이 이미 읽는 이름은 유지했다:
`speed_adjust.speed`(표 초안 speed_rate, render/voice_track·script/timeline_build), `motion_card.kind`(표 초안 card_type, render/compose_plan·script/abtest).
`ducking`은 샘플·표의 `gain_db`로 통일했다(render/mixer.py도 gain_db로 기록, 옛 이름 db는 덮어쓸 때 지운다).

## 되묻기 (needs clarification)
엔진은 모호한 지시를 추측하지 않는다. 아래면 아무것도 쓰지 않고 `{"status": "needs_clarification", "questions": [...]}`
를 돌려준다(CLI 종료 코드 2): op 후보가 여럿(`"op": ["fast_cut", "whoosh_pop"]`), start·필수 params 누락,
지시 방향과 값이 어긋남(예: '늦춰'인데 배속이 지금보다 빠름), 최신이 아닌 승인 패치 Rollback(`--yes`로 확인).
범위 밖 값(3배속)·스키마 위반(단일 보이스에 voice_switch)은 되묻지 않고 거부(오류)한다.

편집 edit가 아닌 op:
- `ab_variant` (A/B 버전(B) 생성, 별칭 B버전): B버전은 `python -m script.abtest` → ab_test.schema.json 레코드.
- `patch_decision` (승인 / 수정 / 거부): 패치 결정. 승인 → `approve`, 수정 → `revise`, 거부·Revoke·Rollback·롤백·복원 → `reject`.

## 패치 op 형식 (`--ops` JSON)

```json
[{"term": "펀치인", "start": 1.0, "target": "sc_01", "params": {"scale_pct": 20}},
 {"action": "update", "edit": "ed_02", "params": {"scale_pct": 25}},
 {"action": "remove", "edit": "ed_05"}]
```

`op`(op id) 또는 `term`(표준 용어·별칭) 중 하나. `action`: add(기본) / update / remove. update·remove는 `edit` id 필수.

## changelog
- v1 (2026-12-09): 최초 작성 (T-17, #92)
