---
id: shorts-architecture-tickets
version: 5
updated: 2026-12-08
owner: neon
---

# 03. 모듈 분할 아키텍처 & 7일(70시간) 개발 이슈 티켓

> 브랜치·잠금·이슈 규칙은 [branching.md](branching.md), [tickets.md](tickets.md), [routing.md](routing.md), [tools.md](tools.md)를 따른다. 메인 오케스트레이터는 **Claude**이며, **Antigravity 토큰 한도 소진 시 Claude 모델군으로 자동 전환**한다.

## 1. 단계별 디렉토리 소유권 & 핵심 규칙
```text
download/    # yt-dlp + 네이버 데이터랩·네이버/유튜브 크리에이터 어드바이저·뉴스 제목 수집
analyze/     # WhisperX, PySceneDetect, Qwen3-VL, Demucs + 개발 전용 레퍼런스 공동 분석 CLI
script/      # 동적 심리 규칙·포맷별 전개 구조·A/B 변주(B버전) 생성
render/      # 로컬 TTS(단일/이중), autoclip, OpenMontage/MoneyPrinterTurbo, OpenChatCut(MCP), FFmpeg
studio/      # 로컬 웹 UI(순차 위자드·네비바·뒤로가기) + FastAPI + 캡처본 RSI 보드
skills/      # 3회 이상 반복 작업의 스킬화 저장소 + 에이전트 스킬 업데이트 감지기
schemas/     # [잠금] analysis.json, timeline.json, job 상태 계약
config/      # [잠금] channels.json(채널당 2~4 프리셋), 모델 폴백·어댑터 설정
prompts/     # [잠금] prompts/briefs/ + prompts/knowledge/(동적 DB, 하드코딩 금지)
docs/        # [잠금] 규칙·설계 정본 (200줄 이하)
media/       # [git 제외] media/index.json + media/<job id>/<요소>/{candidates/, selected.*}
```
- **AGPL 배포 분리**: `OpenMontage`·`OpenChatCut`은 소스 결합 없이 독립 CLI/MCP 프로세스로만 호출하며, 추후 외부 판매·배포 시 에이전트가 사용자 로컬 기기에 자동 설치하는 별도 인스톨러(`scripts/install_local_deps.py`)로 분리한다.
- **동적 지식 DB(`prompts/knowledge/`)**: `narrative_structures.json`(스토리·랭킹·실험·속보 분리), `hook_triggers.json`(거울 뉴런·초두효과 동적 적립), `sensory_sfx.json`(감각 효과음 동적 적립), `avoid_sources.json`(출처 워터마크·하단 기입 허용).

## 2. 7일(70시간) GitHub 개발 이슈 티켓 (T-01 ~ T-28)
> 착수 전 `gh issue create`, 브랜치(`feat/<번호>-<요약>`), WIP(진행+일시정지) 최대 3개, 머지 시 `Closes #<번호>` + `LOCKS.md` 해제 + 브랜치 삭제.

| Day | ID | 이슈 제목 (브랜치 요약) | 범위 (잠금) | 담당 | 완료 기준 (DoD) |
| :---: | :---: | :--- | :--- | :---: | :--- |
| **D1** | T-01 | 모노레포·`LOCKS.md`·`skills/`·Claude 오케스트레이터 | 루트, `docs/` 🔒 | `neon` | 디렉토리 11종 생성, Antigravity→Claude 자동 폴백 설정 |
| D1 | T-02 | `config/channels.json`(채널당 2~4 프리셋) & 어댑터 | `config/` 🔒 | `neon` | 4채널 × 멀티 보색·폰트·템플릿 프리셋 로드 통과 |
| D1 | T-03 | `schemas/` 계약(`analysis`, `timeline`, `job`, `ab_test`) | `schemas/` 🔒 | `carbon` | 샘플 JSON 스키마 검증 100% 통과 |
| D1 | T-04 | `prompts/knowledge/` 동적 DB(하드코딩 제거) & 브리프 | `prompts/` 🔒 | `hydrogen` | 전개구조·훅·SFX 동적 DB 분리, 출처 워터마크 허용 반영 |
| **D2** | T-05 | `media/index.json` Job 상태 머신·`스타일 바꾸기`·Rollback | `studio/` | `carbon` | 2회 반려→`스타일 바꾸기` 전환·Revoke·Rollback 테스트 |
| D2 | T-06 | `download/` yt-dlp + 데이터랩·크리에이터 어드바이저·뉴스 | `download/` | `hydrogen` | 네이버/유튜브 어드바이저·데이터랩·뉴스 제목 수집 통과 |
| D2 | T-07 | `analyze/` WhisperX + PySceneDetect + Qwen3-VL + Demucs | `analyze/` | `carbon` | 테스트 MP4→`analysis.json` + 클린 보컬 WAV 출력 |
| D2 | T-08 | `analyze/` 개발 전용 레퍼런스 공동 분석(Co-Analysis) 도구 | `analyze/` | `neon` | 4단계(분석→의견→검토/반박→결정) CLI 동작(배포 제외 플래그) |
| **D3** | T-09 | `script/` 포맷별 전개 엔진(랭킹 Build 생략·3단어 기본) | `script/` | `carbon` | 랭킹 즉시 카운트다운·T.M.I 제목·카피 변주 생성 통과 |
| D3 | T-10 | `script/` 대본(단일/이중 보이스)·`timeline.json` 생성기 | `script/` | `carbon` | 단일 기본 + 이중 합성 태그 포함 `timeline.json` 통과 |
| D3 | T-11 | `script/` `스타일 바꾸기` 재브리프 & 상시 A/B(B버전) 생성 | `script/` | `neon` | 승인 후 랭킹 순서·전개 구조 변주 B버전 제안·생성 통과 |
| D3 | T-12 | `render/` MP4 보이스 추출 & 원클릭 로컬 TTS 프로필 | `render/` | `carbon` | 경고 생략 즉시 등록·로컬 TTS 한국어 3문장 합성 성공 |
| **D4** | T-13 | `render/` 단일/이중 보이스 합성 & WhisperX 자막 정렬 | `render/` | `hydrogen` | 50초 대본 음성-자막 싱크 오차 0.15초 이내 |
| D4 | T-14 | `render/` 동적 SFX 배치 & BGM 자동 덕킹 믹서 | `render/` | `hydrogen` | `sensory_sfx.json` 연동·-14dB 덕킹 WAV 출력 |
| D4 | T-15 | `render/` `autoclip` 롱폼 Peak-End 추출기 | `render/` | `carbon` | 10분 롱폼→Peak 1+End 1 9:16 클립 자동 추출 |
| D4 | T-16 | `render/` FFmpeg·멀티 프리셋 모션 템플릿(9:16 MP4) | `render/` | `carbon` | 채널별 2~4 프리셋 전환 렌더링 및 썸네일 PNG 출력 |
| **D5** | T-17 | `render/` `OpenChatCut` MCP 연동 & 3지선다 패치 엔진 | `render/` | `carbon` | 표준 용어 패치 후 `승인/수정/거부` 상태 처리 통과 |
| D5 | T-18 | `studio/` FastAPI 서버(위자드·Rollback·캡처 업로드·SSE) | `studio/` | `carbon` | OpenAPI 전 엔드포인트 및 스냅샷 복원 통과 |
| D5 | T-19 | `studio/` 채널·프리셋 스위처 & 소재 인박스(`/inbox`) | `studio/` | `hydrogen` | 데이터랩·어드바이저·뉴스 추천 카드 & URL 투입 확인 |
| D5 | T-20 | `studio/` 순차 위자드(6대 연출 선제안·교체·뒤로가기) | `studio/` | `carbon` | 자막·SFX·BGM·배경·화면효과 선제안→불만족 항목만 교체·이력 기록 통과 |
| **D6** | T-21 | `studio/` 9:16 프리뷰·3지선다(`승인/수정/거부`)·A/B 배너 | `studio/` | `hydrogen` | 승인 직후 B버전 생성 제안·Revoke 원복 확인 |
| D6 | T-22 | `studio/` 보이스 라이브러리(`/voices`) 원클릭 등록 UI | `studio/` | `hydrogen` | MP4 드래그앤드롭→즉시 프로필 등록·미리듣기 성공 |
| D6 | T-23 | `studio/` Studio 캡처본 RSI 분석기 & 지속률 진단 | `studio/` | `carbon` | 캡처 지표+연출 수락/교체 이력 분석→`style_preferences.json` RSI 갱신 |
| D6 | T-24 | `skills/` 3회 반복 스킬화 & 스킬 업데이트 자동 감지기 | `skills/`, `prompts/` 🔒 | `neon` | 반복 패턴 3회 감지→스킬 생성·기존 스킬 수정 제안 통과 |
| **D7** | T-25 | 4개 채널 파일럿 4편 + A/B 버전 1편 E2E 제작 검증 | 전체(검수) | `neon` | 4채널 각 1편 + B버전 1편 완성 MP4·싱크 검증 통과 |
| D7 | T-26 | 장애 롤백 가드 & 30일 경과 중간 미디어 자동 정리 | `studio/`, `render/` | `hydrogen` | 오류 주입 시 스냅샷 보존·30일 경과 파일 삭제 확인 |
| D7 | T-27 | `start_studio.sh` & AGPL 로컬 자동 설치 분리 스크립트 | 루트, `scripts/` | `hydrogen` | 1줄 기동 및 배포용 외부 의존성 로컬 설치 분리 검증 |
| D7 | T-28 | API 어댑터 전환 점검 & 1주차 실전 운영 최종 승인 | `config/` 🔒, `docs/` 🔒 | `neon` | 전체 테스트 통과, 개발 전용 모드 분리 확인 후 완료 |

## changelog
- v5 (2026-12-08): T-02·T-25 완료 기준을 기존 채널 4개 기준으로 수정
- v4 (2026-12-08): T-20(6대 연출 선제안·교체 UI) 및 연출 제안 RSI(`style_preferences.json`) 반영
- v3 (2026-12-07): Claude 오케스트레이터·Antigravity 폴백, `skills/` 자동 감지, 네이버 데이터랩·네이버/유튜브 어드바이저·뉴스 수집, 개발 전용 공동 분석(T-08), 순차 위자드·3지선다·A/B 테스트, AGPL 로컬 자동 설치 분리(T-27), `스타일 바꾸기` 반영
- v2 (2026-12-07): `CLAUDE.md`, `tools.md`, `tickets.md`, `branching.md`, `routing.md` 반영
- v1 (2026-12-06): 최초 작성
