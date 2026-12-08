---
id: video-analysis
version: 2
updated: 2026-12-08
owner: prompts
---

# 영상 분석 브리프 (Gemini 웹용)

첨부한 MP4 쇼츠 1편을 분석해 `analysis.json` 초안을 JSON으로만 출력한다.
필드명과 형태는 `schemas/analysis.schema.json`과 같다. 초안은 `python -m analyze.pipeline run <mp4> --id <id> --route gemini_web --draft <초안.json>`으로 병합하며, `source`·`route`·대사·장면은 로컬 도구가 채우므로 쓰지 않는다.

## 규칙
- 출력은 JSON 하나. 설명 문장, 마크다운 코드펜스를 붙이지 않는다.
- 시간은 초 단위 숫자(소수 1자리), 비율은 0~1. 관찰한 사실만 적고 추측하지 않는다.
- 확인했는데 없으면 빈 배열(`[]`)로 둔다. 판단할 수 없으면 빈 값(`subject_area_ratio`는 `null`)으로 두고 필드 이름을 `pending`에 적는다.
- 아래 예시에 없는 키를 만들지 않는다. 영문 이름(`role`·`element`)은 snake_case.

## 필수 5개 필드 (키는 늘 있어야 한다)

1. `subject_area_ratio`: 피사체 화면 점유율 `overall`, 70% 이상 근접 클로즈업 여부 `closeup`(true/false),
   장면별 `per_scene`(`scene`은 `sc_01`부터, `ratio`).
2. `sfx_timeline`: 포인트 효과음·ASMR·사운드 컷(Music Drop). 항목마다 `at`(초),
   `kind`(`point_sfx`|`asmr`|`sound_cut`), `label`(예: 폭발, 시동음), 길이가 있으면 `duration_sec`.
3. `bgm_mood`: `segments`(구간별 `start`·`end`·`genre`·`moods`, 있으면 `region` 지역색·`tempo_bpm`)와
   클라이맥스 급상승(Audio Swell) 시점 배열 `swell_points`.
4. `caption_style_hierarchy`: 자막 스타일 계층. `tier`(1 = 최상위), `role`, `style`(색·박스·위치),
   있으면 `speaker`(발화자별 색), `paired_sfx`(예: 감정 고조 빨강 + 폭발), `examples`(`at`, `text`).
   role 예: `speaker_color`, `emotion_peak`, `twist_box`, `bracket_note`(괄호 초경량 해설), `motion_sync_popup`.
5. `variations`: 요소별 재미 변주. `element`, `start`, 있으면 `end`, `description`.
   element 예: `voice`, `meme_audio`, `caption`, `desaturate`(흑백 전환), `zoom_replay`(2회 줌인 리플레이).

선택: `summary`에 포맷 아키타입(`archetype`)·오디오/TTS 전략(`audio_tts_strategy`)·리텐션 장치(`retention_devices`)·쇼핑 연결 방식(`shopping_strategy`)을 짧게 적는다.

## 출력 형태

```json
{
  "subject_area_ratio": {"overall": 0.78, "closeup": true, "per_scene": [{"scene": "sc_01", "ratio": 0.64}]},
  "sfx_timeline": [{"at": 9.6, "kind": "point_sfx", "label": "시동음"}],
  "bgm_mood": {"segments": [{"start": 0.0, "end": 9.8, "genre": "시네마틱 앰비언트", "tempo_bpm": 90, "moods": ["고급", "설렘"]}],
               "swell_points": [9.8]},
  "caption_style_hierarchy": [{"tier": 1, "role": "emotion_peak", "style": "중앙 빨강 굵은 글자", "paired_sfx": "폭발",
                               "examples": [{"at": 9.6, "text": "부릉"}]}],
  "variations": [{"element": "zoom_replay", "start": 9.6, "end": 10.6, "description": "시동 순간 2회 줌인 리플레이"}],
  "summary": {"archetype": "초단기 언베일링 가젯형", "audio_tts_strategy": "TTS + 시동음 ASMR + Audio Swell",
              "retention_devices": ["기능 치환 유머", "타겟 로망 의례"], "shopping_strategy": "무대사 쇼핑 스티커"},
  "pending": []
}
```

## 자체 점검 (출력 전)
- 5개 필드 키가 모두 있고, 판단 못 한 필드는 `pending`에 적었는가.
- 시각이 영상 길이 안에 있는가.
- 근거 없는 수치를 넣지 않았는가.
