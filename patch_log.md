# RSI Patch Log

모든 자동/수동 스킬 패치 이력을 기록합니다. 롤백 시 이 로그의 날짜와 근거 영상 ID를 기준으로 Git 커밋을 되돌립니다.

---

## v1.0.0 (2026-11-26) — Initial Bootstrap
- **근거 데이터:** 기존 실패작 101편 전수 진단 + 고성과 레퍼런스 50편 구조 분류
- **주요 변경 사항:**
  - `gate1_rule_check.py` 도입: 백과사전 질문형 훅(`~한 이유?`), 3인칭 중계체(`~라고 함/~했대`), 어미 혼용, 기계적 질문 결말 원천 차단
  - `shorts-director`: 5대 구조별 선택적 로딩 + 4열 AV 스크립트 출력 강제
  - `shorts-qa-critic`: 독립 컨텍스트 편집장 + 5대 Kill-Switch + 100점 채점표(85점 합격) 도입
  - `shorts-scout`: 저각성 잡학 소재 입구 컷 + 1차 증거(Proof) 필수 게이트 도입
  - B버전 중복 재업로드 영구 비활성화

### v1.0.0 드라이런 (2026-11-26, 맥, Claude API)
- 소재 씨앗 "다이소 극세사 방충망 청소 장갑" / ch2_pro → `temp/rsi/dryrun_20261126/` (git 제외)
- scout PASS(03_tutorial_howto, 1차 증거 3개, 출처 URL 8개) → gate1 3회 모두 PASS → qa-critic 78 FAIL → 76 FAIL → 86 PASS(retry 2) → producer 청크 31개·최대 14자
- 하위 호환: 새 01_script.json이 `pipeline.load_and_validate_script` 통과, 옛 01_script.json도 그대로 통과(렌더 가능). 옛 형식은 gate1에서 EMPTY_BEATS(beats 없음)로 걸림 — 새 루프로 만든 대본만 gate1 대상.
