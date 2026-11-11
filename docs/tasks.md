# 작업 대장 (T-)

- 상태: `대기` / `진행(담당)` / `보류(사유)`. 끝난 작업은 '닫힌 작업'에 한 줄로 남긴다. 상세 결과는 FND/DEC와 코드에 있다.
- 하위 에이전트 인계 노트는 `docs/handoff/T-xxx.md`에 쓰고, 작업을 닫으면 지운다.
- 정본 하나만 유지한다(DEC-027).

## 열린 작업

| ID | 작업 | 근거 | 선행 | 상태 |
|---|---|---|---|---|
| T-035 | 남은 정리: `scriptwriter.py`의 호출처 없는 보조 함수 7개, 미사용 import 몇 개 — 대본 작업 정비 때 함께 | T-033 보고 | — | 대기 |
| T-036 | 대시보드 화면 확인(T-033 라벨·번호표 변경, 음성 재사용) — Streamlit 실행해 눈으로 확인 | T-033 보고 | — | 대기 |
| T-044 | `has_affiliate`를 대본 생성·대시보드에서 채우고 보여주기(지금은 JSON에 직접 적어야 함). 옛 Gemini 산출물 `output/*/20261027_*` 정리 여부 결정 | T-042 보고 | 제휴 승인 | 대기 |
| T-048 | 학습 배치 2 후속(사용자 질문 아님): OQ-10 DB `pinned_comment`에 상위 댓글 섞임 → C-05 분류 근거 대조, OQ-14 검은 바탕·화면녹화 컷 측정 보정(내용 박스만 측정), OQ-15 ClEzbmmZOAc whisper 재측정 | T-046c | 배치2 피드백 | 대기 |
| T-049 | 배치 2 피드백 답 반영(`learning/feedback/requests.md` 배치 2, 질문 5개 + 틀 수정 제안 3개) | T-046c | 사용자 답 | 대기 |
| T-047 | 매일 3~5개 추가 학습 클라우드 예약 | DEC-033 | AG-29(GitHub) | 대기 |
| T-039 | 대시보드 제작(다른 사용자용, 단순·안정). 기존 `dashboard.py` 재검토 포함 | DEC-010·011 | T-038 | 대기 |
| T-016 | 스키마 보완: 댓글 캡처용 `visual_stage_tag`, `display_text` 14자(공백 포함) 확정, `fact_sources`·`visual_query` 정식 등재 | T-004b | — | 대기 |
| T-029 | 대본 첫 장면을 약 1.5초 한 컷으로 설계(오프닝 딤 해제와 첫 컷 일치, 레퍼런스 6/6) | T-026 | — | 대기 |
| T-020 | 클립 수집 속도: 20분 넘는 영상 구간 다운로드가 병목(33분 중 24분). 길이 상한·정책 결정 | T-005 | — | 대기 |
| T-021 | 빠진 기능: 모션스틸, 중국어 외 출처 인물 검사, 숏폼 번인 자막 검사 | T-005 | — | 대기 |
| T-022 | 클립 워터마크·로고 검사 | T-005 | — | 대기 |
| T-028 | 음량: −20.3 LUFS vs 레퍼런스 −13.9. 청취 검수 필요 | T-026 | 사용자 청취 | 대기 |
| T-008 | 제휴 상품 하드코딩 제거(승인 전까지 비움) | DEC-018 | — | 대기 |
| T-010 | 대시보드 [내가 찾은 소재로 만들기] → 요청 파일 → 새 창 Claude Code | DEC-011 | — | 대기 |
| T-011 | 업로드 기능 | DEC-019 | — | 대기 |
| T-027 | 플레이북 정식화(DEC-024) — 학습 설계 논의(DEC-025)와 함께 | DEC-024 | — | 대기 |
| T-025b | GENERAL 레퍼런스 원자 분석 | FB-012 | — | 보류(쇼핑 먼저). 선정·다운로드 완료(`data/reference_analysis/selection_GENERAL.json`, `temp/T-025/`) |
| T-013 | 파이프라인 완성 후 Claude Cowork 운영 검토 | 사용자 요청 | T-010·T-011 | 대기 |

## 닫힌 작업 (2026-11-11)

| ID | 결과 한 줄 |
|---|---|
| T-000·001 | 인계 진단 재확인, 환경 확인, Q1~Q12 답 → DEC-010~020 |
| T-002·003 | 레퍼런스컷 제거, 웜업 봇 흔적 제거, 승인 상태값 `approved` |
| T-004a·b | 외부 대본 입력 경로·CLI·`docs/script_schema.md` / ch1 첫 대본(Opus) |
| T-005 | 의미 기반 클립 매칭(PySceneDetect + CLIP + 에이전트 검토) |
| T-006 | 레이아웃 단일 정의 `config/layouts.json` |
| T-007 | 폴더명 단어 경계 절단, meta 문구 정리 |
| T-009·034 | **ch1 첫 영상 최종 승인**(DEC-028). 마무리 멘트 "이거부터" 수정·제품 컷 교체 후 재렌더, qa_check 통과. temp 클립은 업로드 승인 때 삭제(L-ORC-004) |
| T-012·014 | 중복 산출물·옛 temp·레퍼런스 스터디 폴더 삭제 |
| T-017 | 실제 댓글 캡처 + 모자이크(원본은 정본 폴더 `comment_clips/`에 모자이크본만 보관) |
| T-019 | `CLAUDE.md` ①~⑥ 컨펌 규격으로 갱신(스킬 문구는 T-033) |
| T-023 | 원리 장면 모션 그래픽, 흐린 컷 교체 |
| T-024·026·030 | ch1 화면 v2→v3→v4: 레퍼런스 실측 레이아웃, 딤 오프닝(첫 문장 끝 해제), 마커·pop-in·push-in·틱, 프로필, 댓글 연속 노출 |
| T-025a | SHOP 레퍼런스 20개 원자 분석 → `data/reference_analysis/` |
| T-046 | 학습 배치 2(쇼핑·일반 TOP 20): 측정 40개(Sonnet, 대체 0) → 카드 40개(Opus ×4, 파일럿 2개 보강) → 종합(Opus): 패턴 8파일(audio·psychology 신규), 사례·채널 수 병기, 승격 제안 대본 6·화면 9, 피드백 요청 배치 2. 한계: 6채널뿐(선물가게 16/20). `temp/T-046` 삭제, `temp/T-025`는 재사용 위해 유지. 오케스트레이터 검수: 카드 41개 존재, 요청서 질문을 DEC-009·4절과 대조 |
| T-045 | 학습 배치 1 피드백 반영: 원문 13건 `learning/feedback/log.md`, 기준 C-01~05 `learning/criteria.md`, 승인된 틀 수정(가이드 `[공개]` 라벨·상대 성과 맥락, taxonomy 고정 프레임·문장 단위 트리거·클릭 유도 트리거), faster-whisper·librosa 설치 |
| T-043 | 학습 파일럿(Opus): `learning/` 구조, scope [가설], 환경 점검(Whisper·librosa·OCR 없음), 파일럿 3개(yf_OrRKPkLI, HluEhh1YCZ4, ClEzbmmZOAc), 패턴 후보 16개, 피드백 요청서(질문 7개, 6번은 오케스트레이터가 전제 오류로 취소) |
| T-040·042 | 수수료 표시: 레퍼런스 조사(FND-018·019) → DEC-032('방구석친구들' 방식 + 설명란 첫 줄). `config/affiliate_disclosure.json`, `pipeline.load_affiliate_texts`·`build_osmu_captions`, `has_affiliate`일 때만. 오케스트레이터 재검증: 정본 대본으로 꺼짐/켜짐 출력 확인 |
| T-041 | 로컬 git 도입: Git 2.56 설치(winget), `main` 저장소, `.gitignore`(.env·browser_profiles·settings.local·bin·temp·DB·영상 제외), 로컬 작성자 `shorts_auto <shorts-auto@local>`. GitHub 연결은 AG-29 |
| T-038 | Antigravity 기록 분석(사용자 발화 39건·master_plan) → 미정 안건을 `docs/agenda.md`(AG-01~31)로 정본화, FND-017, FB-016·017 |
| T-033 | 정본화: 렌더 시 음성 재사용(`--regen-tts`로만 재합성, 자막 불일치 시 멈춤), 일반 슬롯 크롭 흐름 수정, 고정 틀 대본 함수·렌더러 미사용 코드 삭제, 대시보드 라벨을 `layouts.json`에서 읽음, 정본 도구 `src/qa_check.py`·`src/comment_capture.py`, 스킬 문서 정합. 오케스트레이터 재검증: ast 통과, 승인 영상 qa_check 통과, 잔여 참조 0 |
