# RSI v1.1.x — Windows PC로 이어하기 (2026-11-26, 맥에서 넘김)

> 이 노트를 읽는 Windows 세션은 **아래 순서대로** 한다. 끝나면 이 노트와 CLAUDE.md 맨 위 'RSI Windows 이어하기' 줄을 지우고 커밋한다.
> 근거 기록: `patch_log.md` (v1.0.0 → v1.1.0 → v1.1.2 → v1.1.3). 파이프라인 설명: CLAUDE.md 0절 'RSI v1'.

## 지금 상태
- `main` = v1.1.0까지(PR #19 병합됨): 6대 스킬(`.claude/skills/shorts-*`), `scripts/gate1_rule_check.py`, `src/rsi_*.py`, 레거시는 `_legacy_backup_20261126/`, B버전 업로드 비활성.
- **이 브랜치 `feat/rsi-v1.1.2` = v1.1.2 + v1.1.3 (PR #20, 초안, 아직 미병합)**
  - v1.1.2: 자막 세이프존 문서를 렌더러 확정 좌표(Y 516~594)로 동기화, `src/tts_sync.py` 비트별 TTS(`tts_beat_plan`) 생성·silenceremove·휴지 병합·끝 무음 ≤0.2초, 구버전 대본 폴백.
  - v1.1.3: 100% 자동화 — `available_assets`, visual `[CLIP:]/[PHOTO:]/[AI_IMG:]` 태그, 촬영 지시어·AI_IMG 허위 지시어·계절 불일치 차단(KS-06·07, `rsi_loop_a.automation_check`), 이전 지적 미반영 시 PASS 금지.
- 맥에서 검증한 것: v1.1.0 드라이런 PASS 86점, v1.1.2 tts_sync 비트별 생성(edge-tts) 28.12초·끝 무음 0.07초, v1.1.3 드라이런(소재 폐기·DROP으로 끝남 — 아래 3단계에서 씨앗 교체).
- **맥에서 못 한 것:** 렌더·qa_check(맥에 bin/ffmpeg·렌더 환경 없음), Typecast 경로 TTS 테스트.

## 1. 준비 (한 번만)
1. 이 브랜치 받기: `git fetch origin feat/rsi-v1.1.2` → `git checkout feat/rsi-v1.1.2` (main의 최신 커밋과 충돌하면 `git merge origin/main`으로 맞추고 사용자에게 보고).
2. Anthropic SDK: 프로젝트 Python으로 `python -m pip install anthropic` (설치는 사용자 승인 필요 — CLAUDE.md 설정).
3. **API 키**: 이 PC `.env`(git 제외)에 `ANTHROPIC_API_KEY=` 한 줄. 키를 채팅에 붙이게 하지 말고, 사용자에게 입력 창을 띄워 받는다. 예(PowerShell, 화면에 안 보이게 입력·출력 금지):
   `$k = Read-Host "Anthropic API 키" -AsSecureString` → 평문으로 바꿔 `.env`에 `ANTHROPIC_API_KEY=...`로 덧붙이고, 확인은 길이·앞 7자(`sk-ant-`)만 출력.
4. 확인: `python -c "import sys;sys.path.insert(0,'src');import rsi_llm as L;print(L.MODEL)"`.

## 2. v1.1.4 미세 보정 (사용자 Patch Spec, 아직 미반영)
1. `.claude/skills/shorts-director/SKILL.md` '100% 자동화 제작 규칙'에 추가:
   - **1 Beat = 1 Asset Tag**: 한 비트 안에는 소스 태그(`[CLIP:]`·`[PHOTO:]`·`[AI_IMG:]`) 1개만. 비트 중간에 소스 유형이 바뀌면 태그를 섞지 말고 비트를 2개로 나눈다.
   - (맥 세션이 덧붙이려던 보조 규칙) 핵심 증거(Proof) 비트의 visual은 `available_assets`의 `[CLIP]`·`[PHOTO]`를 쓴다.
2. `src/rsi_loop_a.py` `automation_check`(gate1 직후 결정론 점검)에 추가: 한 비트 visual에 `\[(CLIP|PHOTO|AI_IMG)\s*:` 가 2개 이상이면 즉시 FAIL(`MULTI_TAG`). (보조) beat_name에 Proof가 있고 태그가 `AI_IMG`면 FAIL(`PROOF_NOT_REAL`).
3. scout: 핵심 증거 비트에 쓸 실제 `[PHOTO]`(리뷰 실사 URL) 또는 `[CLIP]`(URL+타임스탬프)을 `available_assets`에 **최소 1개** 확보하도록 프롬프트에 넣고, `scout()` 끝의 코드 검사를 "구조와 상관없이 ref 있는 CLIP·PHOTO 0개면 DROP"으로 바꾼다.
4. `patch_log.md`에 `v1.1.4 (2026-11-26)` 기록.

## 3. 씨앗 교체 드라이런 (사용자 지시)
- `python src/rsi_loop_a.py --seed "다이소 극세사 폴딩 스펀지 방충망 청소" --account ch2_pro --source shopping --out temp/rsi/dryrun_v114`
- 최종 합격(85점+)한 `01_script.json`(packaging·ending_tone·transition_pause_ms·visual 태그 포함)과 `02_qa_report.json`, gate1·automation_check 로그를 사용자에게 보여 준다. 사실 미확인(다이소 상품 실물·가격) 지적은 그대로 전한다.
- 참고: 지난 맥 드라이런에서 확인된 다이소 상품 — 극세사 폴딩 청소 스펀지(1050256), 핑거 타입 장갑(1063495), 부직포 장갑(1028928). '극세사 방충망 청소 장갑'은 다이소몰에서 확인 안 됨.

## 4. 렌더·검수 뒤 병합 (사용자: "합쳐는 렌더 PC에서")
1. 3단계 합격 대본으로 `python src/pipeline.py --account ch2_pro --ref <레퍼런스 video_id> --script temp/rsi/dryrun_v114/01_script.json --stage preview`(비트별 TTS가 실제 렌더에서 도는지 확인).
2. CLAUDE.md 3-1 ②: `tts_sync.py`를 고쳤으므로 **승인된 정본 영상의 qa_check 재통과** 확인.
3. 사용자가 "합쳐"라고 하면 PR #20을 main에 병합(그 전에 병합하지 않는다).

## 주의
- 업로드 없음(드라이런은 업로드 직전에서 멈춤). B버전 업로드는 영구 비활성.
- `data/shorts_db.sqlite`는 읽기만(rsi_optimizer는 읽기 전용으로 엶). 09:00~09:30 KST 로컬 DB 쓰기 금지.
- 일반 작업도 API로: `python src/rsi_ask.py "지시" [--file …] [--stdin] [--web]`.
