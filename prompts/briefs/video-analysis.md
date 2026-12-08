---
id: video-analysis
version: 1
updated: 2026-12-08
owner: prompts
---

# 영상 분석 브리프 (Gemini 웹용)

첨부한 MP4 쇼츠 1편을 분석해 `analysis.json` 초안을 JSON으로만 출력한다.
정확한 스키마는 `schemas/analysis.schema.json`(이슈 #24)이며, 병합 후에는 반드시 그 스키마를 따른다.
이 브리프의 필드명은 스키마 확정 전 임시 기준이다.

## 규칙
- 출력은 JSON 하나. 설명 문장, 마크다운 코드펜스를 붙이지 않는다.
- 시간은 초 단위 숫자(소수 1자리). 영상에서 확인되지 않으면 `null`로 두고 추측하지 않는다.
- 관찰한 사실과 해석을 구분한다. 해석에는 근거 시각을 함께 적는다.
- 길이, 포맷 아키타입, 오디오/TTS 전략, 쇼핑 연결 방식도 간단히 적는다.

## 필수 5개 필드 (하나라도 비면 안 된다)

1. `subject_area_ratio`: 피사체가 화면에서 차지하는 비율(0~1)을 구간별로 적고,
   70% 이상 근접 클로즈업 여부를 `closeup_70plus`(true/false)로 표시한다.
2. `sfx_timeline`: 초 단위 포인트 효과음, ASMR, 사운드 컷(Music Drop) 위치.
   항목마다 `t`(초), `type`, `note`를 적는다.
3. `bgm_mood`: 장르, 지역색, 템포, 분위기, 클라이맥스 급상승(Audio Swell) 전환 시점 `swell_t`.
4. `caption_style_layers`: 자막 스타일 계층.
   발화자별 색 분리, 감정 고조(빨강)와 폭발 SFX 동반 여부, 반전 박스 변주,
   `(괄호)` 초경량 해설, 동작 동기화 팝업을 각각 있음/없음과 시각으로 적는다.
5. `variations`: 요소별 재미 변주.
   보이스·밈 오디오 변주, 자막 변주, 흑백 전환(Desaturate), 2회 줌인 리플레이를
   `element`, `t`, `description`으로 나열한다.

## 출력 형태 (임시, 스키마 병합 후 교체)

```json
{
  "subject_area_ratio": {"segments": [{"start": 0.0, "end": 2.0, "ratio": 0.7}], "closeup_70plus": true},
  "sfx_timeline": [{"t": 0.0, "type": "pop", "note": ""}],
  "bgm_mood": {"genre": "", "regional": "", "tempo": "", "mood": "", "swell_t": null},
  "caption_style_layers": [{"layer": "speaker_color", "present": true, "t": [0.0], "note": ""}],
  "variations": [{"element": "caption", "t": 0.0, "description": ""}]
}
```

## 자체 점검 (출력 전)
- 5개 필수 필드가 모두 있는가.
- 시각이 영상 길이 안에 있는가.
- 근거 없는 수치를 넣지 않았는가.
