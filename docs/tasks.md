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
| T-048 | 학습 배치 2 후속(사용자 질문 아님): OQ-22 참고 카드 ClEzbmmZOAc(2.04배)를 패턴 사례 수에서 빼고 재집계, OQ-23 C-06(10배 이상) 해당 3개(Vhcte4OLmBg, TR5XMJORBAI, yHnZ8-P1_XY) 분류 확인 후 대기열 편입, OQ-10 DB `pinned_comment`에 상위 댓글 섞임 → C-05 분류 근거 대조, OQ-14 검은 바탕·화면녹화 컷 측정 보정(내용 박스만 측정), OQ-15 ClEzbmmZOAc whisper 재측정 | T-046c | 배치2 피드백 | 대기 |
| T-050 | 강사 가이드 영상(쇼핑 쇼츠 3개)의 대본 스킬 산출물(STORY 원칙·심리 트리거) 역추적 → 우리 대본 스킬(에이전트) 제작·갱신, 학습으로 고도화 + 우리만의 학습·관리 체계 별도 구축. 1a·1b 보류 항목 재판단. AG-22·T-027과 연결. 영상 받음(wjdMe2nimCM: 19:00~22:00 CLIPY 사이트 → 로컬용 제작 희망, 23:59~26:50 대본 스킬, 36:30~39:30 영상 소스; 추가 스킬 장면 H3UG7cY-fTQ 23:20~25:30, sfx8Mhq6bkg 15:25~18:00). T-050a 분석 끝(`learning/lecture/wjdMe2nimCM.md`, 오케스트레이터가 프레임 2장 대조 확인) → 계획 승인(DEC-036) → T-050b·c 대본 스킬 완료(닫힌 작업 참조). 남은 것: 스킬을 학습과 연결하는 우리만의 관리 체계 설계(SKILL.md 5절 제안 기반, T-027 플레이북과 함께), 실제 제작에 스킬 연결. 옛 Gemini 스킬 `.agents/skills/shorts-scriptwriter/` 정리 여부는 T-050b 보고 후. 학습 연동·우리만의 관리 체계 설계는 그다음. `temp/T-050`(187MB)은 T-050b·T-052 끝까지 유지 | 배치 2 피드백 1a | — | 진행(T-050b Opus) |
| T-052c | 로컬 CLIPY 일일 수집: `python src/collector.py --daily` → `daily_stats`·`channel_daily`(6유닛/일), 첫 스냅숏 2026-11-12, 화면 하루 증가량·정렬. 남은 것: 매일 자동 실행(작업 스케줄러 권장, 승인 대기), 2일차 화면 확인, 백업 `temp/T-052c/shorts_db.sqlite` 정리. 기존 `run_step1_collection()`은 view_count·outlier_ratio를 덮어씀(주의). 채널 자동 발굴(DEC-034 ②)은 미구현 → T-055 | T-052 | 스케줄 승인 | 대기 |
| T-055b | 채널 규칙 `data/channel_rules.json`: 쿠팡 Coupang 제외(영상 32 삭제), 칩스 100만+만 저장·CLIPY 배수 제외(44e0bc8). 칩스 저장 경로·CLIPY 화면 실행 확인은 다음 수집 때 | 사용자 지시 | — | 진행 |
| T-057·058 | ch2·ch3 첫 영상. 선택 완료: ch2 브라이언 다이소 청소템 시안 A(② "청소광이 방충망 솔에 1.5점 준 이유" / ⑦ "브라이언이 포기한 방충망 솔", 얼굴 클립 허락), ch3 한성크래미 돈쭐 시안 A('여름' 제거, ② "온 국민이 돈쭐 낸 반찬의 비밀" / ⑦ "온 국민이 돈쭐 낸 반찬"). GEN·③ 업로드. T-058 제작 중(Opus ×2, 인계 `docs/handoff/T-058_ch2ch3_첫영상제작.md`) → 사용자 컨펌 | DEC-041 ⑤ | — | 진행 |
| T-059 | `pipeline.py` 출력 폴더의 SHOP/GEN을 레퍼런스가 아니라 대본 `category_type`에서 정하도록 수정(T-058에서 수동 우회), preview 단계 자동 검색이 아닌 손 고른 클립 흐름(clip_plan → 03_timeline)을 정식 경로로 정리, `layouts.json` LayoutB(미사용) 정리 | T-058 보고 | — | 대기 |
| T-056 | 매일 클라우드 수집 routine `trig_01NdRXUhdUhHA8p4hqRv6tU4`(https://claude.ai/code/routines/trig_01NdRXUhdUhHA8p4hqRv6tU4): 매일 09:07 KST(cron `7 0 * * *` UTC), Sonnet 5.5, 커넥터 없음, `--run-all` 후 DB·channel_rules·discover_keywords만 main 커밋·푸시(거부 시 claude/ 브랜치). 사용자 웹 설정(GitHub 앱 모든 저장소, 환경 변수, 네트워크) 완료. 시험 실행 성공(76초, 새 채널 3·영상 47, 835유닛, main 직접 푸시 9e0de76, 로컬 pull 후 채널 19·영상 797 확인). 남은 것: 내일 정기 실행 결과 확인, 새 채널 3개(안나픽·서로디 lody·봄집사) 적합성은 사용자 검토 시. **로컬에서 수집 전 `git pull` 필수**(DB 충돌 방지) | DEC-033·040 | — | 진행 |
| T-055 | 레퍼런스 수집 확대 1차 완료(c293cf8): `collector.py --run-all/--discover/--add-channel/--daily`, 채널 17·영상 783, 학습 41개 수치 보존 확인. 남은 것: '칩스'(구독 182, 4,814만 영상)·'쿠팡 Coupang'(공식 채널) 제외 여부 사용자 확인, 제외 규칙(구독자 하한 등), 검색어 '쿠팡 꿀템' 쏠림 정리, 롱폼 거의 없음, API 일시 끊김 재시도 없음, 대시보드 '신규 채널 탐색' 버튼 화면 확인(T-036), 백업 `temp/T-055`·`temp/T-052c` 정리 | DEC-034 ②, AG-20 | 사용자 확인 | 진행 |
| T-054 | 고정댓글(⑧)에 클립 출처(채널명/영상 출처) 자동 기재 — `03_timeline.json`·`meta.json`의 출처 기록에서 생성(DEC-037) | DEC-037 | — | 대기 |
| T-053 | 클립 메인 소스 2~3개 조사·제안(워터마크·문구 없는 구간만 사용) → 사용자 확정 → 클립 수집 코드 반영. 조사 끝: 추천 메인 = 유튜브 롱폼 + TikTok(개별 URL, yt-dlp가 워터마크 없는 원본 주소 우선) + 보조 Pexels·Pixabay. 쟁점: 플랫폼 제공 무워터마크 파일 인정 여부, 약관 다운로드 제한 감수, 실제 다운로드·걸러짐 비율 실측 필요 | DEC-036 | 사용자 확정 | 대기 |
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
| T-052·052b | 로컬 CLIPY `src/clipy.py`(8502): 쇼핑/일반을 C-05로 화면에서 재판정(학습 40/40 일치, DB 저장 분류와 247 중 6개 다름, 근거 표시), outlier_ratio 저장값 = 조회수÷수집 당시 채널 평균(247/247 일치, 앞선 1.53은 다른 평균으로 계산한 것), 날짜 UTC→한국 시간, 필터 전부 클릭 확인 |
| T-050b·050c | 대본 스킬 `.claude/skills/shorts-scriptwriter/`(SKILL.md·rules.md): 제목 3·시안 2·점검표, S-1 2단계·3단계 꺾기 승격(R-24·R-25a, 맥락 조건), 4단계 출처 있는 댓글 한 문장(R-29), 목표 270~290자. 개정 시안 A 281자. 옛 `.agents/skills/shorts-scriptwriter/` 삭제 |
| T-049 | 배치 2 피드백 반영(Opus): DEC-034, criteria C-05 보충·C-06(채널 평균 10배 이상 예외) 신설, 승격 P-1·H-5·S-2·C-1·C-6, 보류 S-1·H-4(T-050 대기), 대기열에 YxAfcBsUDXk(44배) / ClEz 2.04배 참고 카드. 가이드 틀 수정 1(채널 2곳+조회수 잘 나온 영상, 오케스트레이터)·2(13절)·3(4절) 반영. 피드백 Top 3 해석은 답 없음 |
| T-051 | 소리 분리: 조사(Sonnet) → Demucs 설치·검증(DEC-035). 실제 음성 분리 품질은 다음 학습 때 확인 |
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
