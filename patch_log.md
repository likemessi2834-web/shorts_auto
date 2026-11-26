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

---

## ref-learner 2026-11-26 — uoWvLVpfhEg ('이 장갑' 하나면 끝! 물 안 튀고 깨끗해지는 역대급 방충망 청소법)
- 판정: APPLICABLE · 구조: 03_tutorial_howto · 훅 공식: 공식 1 ([흔한 행동]하면 [치명적 손해/실패]합니다). 대본 첫 문장이 기존 공식 1의 예시 문장과 사실상 동일하다. 제목('이 장갑' 하나면 끝!)은 공식 6에 해당한다. Merge 프로토콜에 따라 새 줄은 추가하지 않고 공식 1 verified_count 8→9, 공식 6 verified_count 5→6으로 +1 처리를 제안한다. 단, 기존 예시가 이 영상에서 유래했을 가능성이 높으므로, 중복 카운트 방지를 위해 patch_log.md에서 uoWvLVpfhEg가 이미 반영되었는지 먼저 확인해야 한다.
- Merge 제안: 공식 1 ([흔한 행동]하면 [치명적 손해/실패]합니다). 대본 첫 문장이 기존 공식 1의 예시 문장과 사실상 동일하다. 제목('이 장갑' 하나면 끝!)은 공식 6에 해당한다. Merge 프로토콜에 따라 새 줄은 추가하지 않고 공식 1 verified_count 8→9, 공식 6 verified_count 5→6으로 +1 처리를 제안한다. 단, 기존 예시가 이 영상에서 유래했을 가능성이 높으므로, 중복 카운트 방지를 위해 patch_log.md에서 uoWvLVpfhEg가 이미 반영되었는지 먼저 확인해야 한다. verified_count +1 (--apply 시 반영)
- [예외 조건 분기 제안] 없음. 기존 패턴 A(튜토리얼·시연형 추천) 및 공식 1·6과 정합한다. 첫 문장은 공식 1, 제목은 공식 6으로 이중 적용된 사례이다. 예외 조건 분기는 불필요하다.
- 전문 예시 후보(03_tutorial_howto): 이상치 점수 7.1 — 최대 3편 규칙, 교체는 사람 승인
- 와일드카드: NONE
- 분석 리포트 JSON: `temp/rsi_ref/uoWvLVpfhEg.json`

---

<!-- rsi-optimizer 2026-11-26 -->
## 진단 2026-11-26 — rsi-optimizer (age_h ≥ 48, 표본 26편)

- **HOOK_FAIL** 21편 → `PATCH_PROPOSAL` | 계속 시청함 < 55% → 1~3초 훅 실패 또는 첫 화면 AI 양산형 티 | 대상: scripts/gate1_rule_check.py, .claude/skills/shorts-director/common/02_hook_bank_50.md
  - 근거 영상 ID: 20261111_002_SHOP_소리를_막지_않는_귀마개, 20261112_001_GEN_브라이언이_포기한_방충망_솔, 20261112_002_GEN_드라이_맡기면_숨_죽는_패딩, 20261112_002_GEN_원래_벽지였던_뽁뽁이, 20261112_003_GEN_청소_명장의_벽지_곰팡이_비율, 20261112_004_GEN_보쌈집_무생채_54321_비율, 20261113_001_GEN_미쓰라가_6개월_찾은_신발_건조기, 20261113_001_GEN_에어컨_공장이_김치_담근_이유, 20261113_002_GEN_빵_회사가_몰래_만든_겨울_빵, 20261113_003_GEN_추위_타는_사람이_고마워할_낚시꾼 …
  - Diff 초안(미적용, 회귀 테스트·승인 후 적용): `temp/rsi_patches/2026-11-26_HOOK_FAIL.json`
- **MIDROLL_DROP** 4편 → `PATCH_PROPOSAL` | 계속 시청함 ≥ 65%인데 조회수 2,000 미만 → 중반 리후킹 실패·호흡 늘어짐 | 대상: .claude/skills/shorts-qa-critic/references/01_hard_kill_switches.md
  - 근거 영상 ID: 20261113_009_GEN_나올_때마다_품절된_키링, 20261115_001_GEN_청소광이_솔_대신_고른_방충망_청소템, 20261115_002_GEN_패딩_세탁소_맡기기_전에_볼_것, 20261115_003_GEN_택배_상자에_든_망한_벽지
  - Diff 초안(미적용, 회귀 테스트·승인 후 적용): `temp/rsi_patches/2026-11-26_MIDROLL_DROP.json`
- **LOW_AROUSAL** 16편 → `PATCH_PROPOSAL` | 조회수 1,000+인데 좋아요 < 0.5%·댓글 0 → 저각성 소재 또는 감정선·CTA 부재 | 대상: .claude/skills/shorts-scout/references/02_proof_and_arousal_gate.md
  - 근거 영상 ID: 20261112_001_GEN_브라이언이_포기한_방충망_솔, 20261112_002_GEN_드라이_맡기면_숨_죽는_패딩, 20261112_002_GEN_원래_벽지였던_뽁뽁이, 20261112_003_GEN_청소_명장의_벽지_곰팡이_비율, 20261112_004_GEN_보쌈집_무생채_54321_비율, 20261113_001_GEN_미쓰라가_6개월_찾은_신발_건조기, 20261113_001_GEN_에어컨_공장이_김치_담근_이유, 20261113_002_GEN_빵_회사가_몰래_만든_겨울_빵, 20261113_003_GEN_추위_타는_사람이_고마워할_낚시꾼, 20261113_007_GEN_손_베여_본_사람은_다_써_본_물건 …
  - Diff 초안(미적용, 회귀 테스트·승인 후 적용): `temp/rsi_patches/2026-11-26_LOW_AROUSAL.json`
- **SUPPRESSED** 5편 → `PATCH_PROPOSAL` | 조회수 50 미만 → 중복 콘텐츠 억제·메타데이터 문제 | 대상: (중복 업로드·원본 소스 재사용 점검)
  - 근거 영상 ID: 20261113_009_GEN_나올_때마다_품절된_키링, 20261115_001_GEN_청소광이_솔_대신_고른_방충망_청소템, 20261115_001_SHOP_귀_울림_때문에_생긴_귀마개, 20261115_002_GEN_패딩_세탁소_맡기기_전에_볼_것, 20261115_003_GEN_택배_상자에_든_망한_벽지
- 적용한 패치: 없음(제안만). 적용 시 [날짜 | 근거 영상 ID 3개 | 수정 파일 | 변경 전/후 Diff]를 이 파일에 추가하고 커밋.
<!-- /rsi-optimizer 2026-11-26 -->

---

## v1.1.0 (2026-11-26) — 최종 통합 Patch Spec
- **근거:** 사용자 통합 Patch Spec(5개 패치). 성과 데이터 기반 자동 패치 아님(수동 지시).
- **패치 1 인큐베이터:** `shorts-director/structures/00_incubator.md` 신설(`[패턴명 | 핵심 전개 3줄 | verified_count | 예시 URL]`). `shorts-ref-learner` Step 1을 `SCRIPT_NOT_APPLICABLE` / `INCUBATE`로 2분류, `02_merge_protocol.md` 4항(같은 패턴 +1, verified_count ≥ 3 → `06_<구조명>.md` 승격). 코드: `src/rsi_ref_learner.py` incubate·promote, director·scout 구조 목록을 파일에서 읽어 승격 구조 자동 인식.
- **패치 2 Micro-Setup:** `01_product_demo_vs`·`02_curation_listicle`·`03_tutorial_howto` 비트 시트에 Beat 1 직후 `Micro-Setup (1~2s, 10~18자)` 선택 비트.
- **패치 3 어댑터 규칙 5~8:** 2.5초 서브 컷, 끝 무음 ≤ 0.2초, 자막 세이프존(세로 60~75%), 외부 클립 단일 컷 3초 미만·가공 필수. 코드: `rsi_producer.py` 서브 컷 2.5초, `render_hints` 기록. ※ 렌더러 자막 좌표(`config/layouts.json`, CLAUDE.md ④)는 바꾸지 않음 — 세이프존 값과 다름, 사용자 결정 대기.
- **패치 4 packaging:** `01_script.json` 최상단 필수 `packaging`(shorts_pinned_comment·reels_caption·reels_cover_text·reels_dm_keyword). producer가 고정댓글·릴스 캡션으로 연결.
- **패치 5 Prosody:** beats에 `ending_tone`·`transition_pause_ms` 필수. 반전 직전 `DROP_PUNCH` 금지(`common/01_readability_audio.md` 3절). `02_tts_direction.md` 5·6항, producer `apply_prosody`(tts_text 부호 변환) + `tts_beat_plan`(비트별 휴지·배속). `01_extraction_schema_70_30.md` 자유 슬롯 관측 항목 명시. ※ 비트 단위 TTS 분할 생성·FFmpeg 병합은 계획(`tts_beat_plan`)까지만, `tts_sync.py` 연결은 별도 작업.
- **v1.1.0 드라이런 (맥, Claude API):** 같은 소재·ch2_pro → `temp/rsi/dryrun_v110/`(git 제외). scout PASS(03_tutorial_howto) → gate1 PASS ×3 → qa-critic 78 → 81 → 86 PASS(retry 2) → producer 청크 30. `packaging` 최상단·beats `ending_tone`/`transition_pause_ms` 생성, 반전 직전 비트 RISE_SUSPENSE(DROP_PUNCH 없음), `tts_beat_plan` 5비트, 서브 컷 2/3/4/5/2. qa-critic이 '극세사' 장갑 실물 근거가 후기 1건뿐이라 매장 확인 전 송출 금지를 지시함.

---

## v1.1.2 (2026-11-26) — 자막 좌표 동기화 + tts_sync 비트별 TTS 연동
- **근거:** 사용자 Patch Spec v1.1.2(수동 지시).
- **작업 1 세이프존 동기화:** 렌더러 확정 자막 좌표(Y 516~594, 상단 배너 하단 세로 27~31%)는 유지. `shorts-producer/references/01_av_to_local_adapter.md` 7항과 `rsi_producer.py` `render_hints.caption_safezone`을 같은 값으로 고침(v1.1.0의 '세로 60~75%' 폐기).
- **작업 2 `src/tts_sync.py`:** `tts_beat_plan`이 있으면 `_generate_beats_impl` — ① 비트별 `tts_text`·배속(edge rate × speed / Typecast tempo × speed) ② FFmpeg `silenceremove`로 앞·뒤 따로 트리밍(앞에서 깎은 만큼 자막 시작을 당김) ③ 비트 사이 `pause_after_ms` 무음(anullsrc) ④ 마지막 비트 꼬리 ≤ 0.2초, FFmpeg concat 병합. `02_words.json`에 `tts_mode: beats`·`beat_audio` 기록. plan이 없거나 원음 구간이 섞인 대본은 기존 통짜 경로로 폴백. `FFMPEG`/`FFPROBE` 환경변수로 바이너리 경로 지정 가능(기본 bin/ 그대로). `_edge_sentence_wav`의 gap 인자를 실제 값으로 쓰게 함(기존 호출은 같은 0.18초라 결과 동일).
- **검증(맥, edge-tts hyunsu_ml, ffmpeg = imageio-ffmpeg):** `temp/rsi/dryrun_v110/01_script.json` → 비트 5개, 총 28.12초(말 27.53 + 휴지 220/50/100/220ms), 끝 잔여 무음 0.07초, 자막 30개 틈·겹침 0, 첫 비트 2.79초(오프닝 딤 카드 3초 안). 옛 대본(beat_index 없음) → 기존 문장 경로로 정상 생성.

---

## v1.1.3 (2026-11-26) — 100% 자동화 에셋 바인딩 + 시점 검증
- **근거:** 사용자 Patch Spec v1.1.3(수동 지시). 제작은 직접 촬영 없이 CLIP·PHOTO·AI_IMG로만 한다.
- **패치 1 scout:** `00_topic_brief.json`에 `available_assets`([{type: CLIP|PHOTO|AI_IMG, desc, ref}]) 필수. `01_product_demo_vs`·`03_tutorial_howto`인데 CLIP·PHOTO 0개면 DROP(코드로도 강제) 또는 AI 이미지로 되는 구조로 변경.
- **패치 2 director:** 촬영 지시어 금지, visual은 `[CLIP:]`·`[PHOTO:]`·`[AI_IMG:]`로 시작, `[AI_IMG]` 비트에 직접 지시어("보세요/이렇게") 금지, 현재 날짜·계절 확인(프롬프트에 KST 날짜·계절 주입).
- **패치 3 qa-critic:** KS-06(자동화 불가 연출·허위 지시어), KS-07(시점·계절 불일치) 추가. 이전 재시도 `actionable_fixes` 미반영이면 PASS 금지 — `unapplied_previous_fixes`가 비어 있지 않으면 코드가 FAIL로 고정, critic에 이전 지적 목록을 넘김.
- **코드 추가(LLM 없이 반려):** `rsi_loop_a.automation_check` — gate1 뒤 visual 태그·촬영 지시어·AI_IMG 지시어·계절 표현을 검사해 걸리면 critic 호출 없이 director로 반려. producer는 비트·청크에 `source_type`(CLIP/PHOTO/AI_IMG) 기록.
- **드라이런(맥, API):** `temp/rsi/dryrun_v113/`. scout PASS(03_tutorial_howto, 에셋 확보) → retry0 automation_check FAIL([AI_IMG] 비트에 '보세요') → retry1 qa-critic Kill-Switch KS-05(증거 CLIP이 다른 제품) FAIL → retry2 80점 FAIL(이전 지적 8건은 모두 반영, 점수 미달) → 소재 폐기 → scout 재조사 DROP('다이소 극세사 장갑' 상품 미확인, 폐기 각도와 원리 같음). 최종 초안: 촬영 지시어 0, 모든 visual 태그 시작, `#봄맞이대청소` 없음(`#겨울환기`), automation_check 통과.


---

## v1.1.4 (2026-11-26) — 1 Beat = 1 Asset Tag + 증거 실사 강제
- **근거:** 사용자 Patch Spec v1.1.4(수동 지시). Windows PC에서 반영.
- **director:** `SKILL.md` 100% 자동화 규칙 5·6항 — 한 비트 visual에 소스 태그 1개만(유형이 바뀌면 비트를 나눔), 핵심 증거(Proof) 비트는 `available_assets`의 CLIP·PHOTO 사용.
- **코드 `rsi_loop_a.automation_check`:** visual에 `[(CLIP|PHOTO|AI_IMG):` 2개 이상이면 `MULTI_TAG` FAIL, beat_name에 Proof가 있는데 `AI_IMG`면 `PROOF_NOT_REAL` FAIL. 샘플 대본으로 두 규칙 모두 걸리는 것 확인.
- **scout:** 프롬프트·`SKILL.md`에 "증거 비트용 ref 있는 CLIP·PHOTO 최소 1개" 추가. `scout()` 끝 검사를 구조와 상관없이 ref 있는 CLIP·PHOTO 0개면 DROP으로 바꿈(v1.1.3은 01·03 구조만).


---

## v1.1.5 (2026-11-26) — scout 자율 반복 탐색(Auto-Pivot)
- **근거:** 사용자 Patch Spec v1.1.5(수동 지시). v1.1.4 폴딩 스펀지 드라이런이 scout DROP(유력 클립의 제품 일치 미확인)으로 멈춘 뒤.
- **패치 1 유력 클립 시각 검증(1회):** scout가 DROP이고 타임스탬프 있는 유튜브 CLIP이 있으면 앞 2개를 `verify_clip`으로 확인 — `yt-dlp -g`로 스트림 주소만 받고 ffmpeg로 시작+1·4·8초 3컷 캡처(영상 파일 저장 없음) → Claude가 이미지로 MATCH/MISMATCH/UNCERTAIN 판정 → 캡처 폴더 즉시 삭제 → 검증 결과로 brief 재판정(`clip_verification` 기록). `SKILL.md`에 규칙 추가.
- **패치 2 서킷 브레이커 자동 전환:** `MAX_SCOUT_ATTEMPTS = 5`, `excluded_topics`. DROP(또는 qa-critic retry 한도 도달)이면 묻지 않고 `next_seed`가 탈락 소재·사유를 피해 실사 증거 확보가 쉬운 고각성 소재로 씨앗 교체. PASS면 director → gate1 → automation_check → qa-critic → producer. 5회 연속 실패면 중단하고 `circuit_breaker.json`에 5건 사유 기록. 시도별 brief는 `00_topic_brief_try<N>.json`. 기존 `MAX_TOPICS`(2)는 이 루프로 대체.
- **CLI:** `--reuse-brief <00_topic_brief.json>` — 1차 시도에 기존 brief를 다시 써서 시각 검증부터.


---

## v1.2.0 (2026-11-26) — 4대 경로 다각화(YouTube API + 데이터랩 + 멀티소스 웹 탐색)
- **근거:** 사용자 최종 통합 Patch Spec v1.2.0(수동 지시).
- **패치 1 `scripts/yt_outlier_scout.py` 신설:** `.env` `YOUTUBE_API_KEY`와 collector의 하루 쿼터·사용량 기록을 같이 쓴다.
  - `--mode channel`(Route 1 상시): `data/seed_channels.json`의 업로드 목록(playlistItems 1유닛) + videos 50개 일괄(1유닛). 최근 30일·게시 24시간 이상 영상의 `outlier_score = view_count / 채널 최근 업로드 평균`, `views_per_hour`.
  - `--mode trending`(보조): 최근 14일 `order=viewCount`, search 최대 3회(300유닛).
  - `--mode keyword --keywords`(Route 2·3-A): 키워드당 search 1회·최대 5개, 최근 30일, 롱폼 3~20분 또는 쇼츠.
  - 공통 제외: DB `production_history.ref_video_id`, `output/*/*/meta.json`의 유튜브 ID, `data/scout_excluded.json`(DROP된 ID).
  - 상위 5개를 `00_scout_candidates.json`으로 낸다.
  - `--bootstrap-longform`: 롱폼 시드를 채널 검색으로 등록한다.
- **시드:** `data/seed_channels.json`
  - reference: DB 레퍼런스 시드 7개.
  - longform: 부트스트랩 6개(진짜꿀팁 Realtips·꿀팁주부 백살림·축복언니살림꿀팁·1분요리 뚝딱이형·자취요리신·자취요리 cooking alone, 구독 5만+). 사람이 고르지 않은 검색 결과라 바꿔도 된다.
- **패치 2:** `inputs/datalab/` 폴더. `shorts-scout/SKILL.md`·`references/01_source_parsers.md`에 4대 경로 분기 규칙 추가.
  - 코드: `rsi_loop_a.py --route route1|route2|demo|story`, `--candidates <00_scout_candidates.json>`. Route 2는 `datalab_keywords()`(캡처 이미지 → 키워드 3~5개, demo/story 분기)를 거쳐 keyword 모드나 웹 탐색으로 간다.
  - 경로별 지시문(`ROUTE_RULES`)을 scout 프롬프트에 넣는다.
- **패치 3 구조별 에셋 규칙(`asset_rule_check`):**
  - 01~03: ref 있는 CLIP·PHOTO 필수.
  - 04~05: PHOTO+AI_IMG 허용(PROOF_NOT_REAL·시각 검증 제외). 대신 `fact_sources` 서로 다른 도메인 2개 미만이면 DROP. KS-06 허위 지시어는 그대로.
  - DROP이나 qa 한도 도달이면 `excluded_topics`와 `excluded_video_ids`(scout_excluded.json)에 기록하고 다음 후보로 넘어간다. 후보가 다 떨어지면 `next_seed`로 간다. 최대 5회.
- **같이 고친 것(v1.1.5 보완):**
  - 프레임 캡처 포맷을 `bv*[height<=720]/bv*/b`로 바꿨다(기존 progressive 포맷 요청이 유튜브에서 실패).
  - 실사 PHOTO가 없으면 PASS 판정도 시각 검증을 거친다(조건부 PASS 누수 방지).
  - 검증 임시 폴더를 실행 폴더마다 따로 쓴다.


---

## v1.2.0b (2026-11-26) — 렌더러 PHOTO/AI_IMG 연결 + 전문 용어 앵커링
- **근거:** 사용자 Patch Spec v1.2.0b(수동 지시).
- **결정:** ch2 자막은 확정 좌표 Y 1180 유지(데드존 검사 통과), ch1은 Y 516~594 유지.
- **작업 1 렌더러 연결:** `src/image_assets.py` 신설. `pipeline.py`는 렌더 직전(`complete_video_from_preview`·`resume_from_checkpoint_d_rerender`)에 `_with_image_assets`를 부른다.
  - 대상: producer `scenes[].source_type`이 PHOTO/AI_IMG인 비트.
  - 이미지 찾는 순서: 태그 안 `file=<경로>`, 그다음 `<output>/assets/beat<N>.(png|jpg|jpeg|webp)`.
  - 이미지가 있으면 비디오 칸과 같은 비율의 Ken Burns 클립(흐린 배경 위에 이미지 전체, 8% 줌인 + 비트별 패닝)을 만든다. 그 비트의 모든 슬롯에 같은 클립을 걸어 한 컷으로 이어지게 한다. 하단 출처 줄은 태그의 `출처: ...`를 쓴다.
  - 이미지가 없으면 유튜브 클립을 그대로 쓰고 `[FALLBACK_TO_CLIP]`을 로그에 남긴다. 결과는 `03_timeline.json`의 `image_assets`에 기록한다.
  - `renderer.py`: `source_type == "image_asset"` 슬롯은 소스 하단 자르기(DEC-078)·장면별 프레이밍 줌·push-in을 끈다. 이미지 클립이 자체 모션을 가져서다.
- **테스트(두부 ch2 렌더):** 테스트 이미지 2장(가로 1600×1000을 beat0, 세로 900×1400을 beat2)으로 확인.
  - beat0·beat2는 `[IMAGE_ASSET]`: 이미지 전체가 보이고 줌·패닝이 나왔다. 출처 줄 '한국식품과학회지 …'·'다음카페 게시글'이 나왔다.
  - beat1·3·4는 `[FALLBACK_TO_CLIP]`.
  - qa_check 통과. 첫 시도에서 이미지가 잘렸고(1080 정사각 클립 + 하단 자르기 + 프레이밍 줌), 칸 비율 맞춤으로 고쳤다.
  - 사용자 지시("68편에 관여하지마")로 기존 승인 영상의 qa_check 재통과는 하지 않았다.
- **작업 2 전문 용어 앵커링:**
  - `shorts-director/common/01_readability_audio.md` 2-1절: 용어 단독 금지, [정의 → 일반 비교군 수치 → 대상 수치 + 리액션] 3단. 비교군 수치도 brief 사실만 쓴다.
  - `shorts-qa-critic/references/02_scoring_rubric.md` 3번 항목: 설명·비교군 없이 용어·수치만 나열하면 감점.


---

## v1.2.1 (2026-11-26) — 타겟 고객층 선선택(Interactive Targeting) + 타겟별 소싱 분기
- **근거:** 사용자 Patch Spec v1.2.1(수동 지시).
- **패치 1 타겟 게이트:** `shorts-scout/SKILL.md` 규칙과 코드 `rsi_loop_a.target_gate`.
  - Route 2(`--route route2`: 데이터랩 키워드를 뽑은 직후)와 Route 3(`demo`·`story`, `--candidates` 없이 `--seed`)에서 검색 전에 타겟 후보 3개 + '직접 입력'을 번호로 출력한다. 질문은 `00_target_question.json`에 저장하고 종료 코드 5(답 대기)로 끝난다.
  - 답은 `--target <번호|직접 입력>`으로 다시 실행해서 받는다. Claude Code에서는 사람이 앞에 없는 실행이라 '묻고 기다리기'를 질문 출력 → 재실행으로 구현했다.
  - 고른 타겟은 brief의 `target_audience`에 기록하고, 자동 소재 전환(`next_seed`) 때도 유지한다. 데이터랩 키워드는 `00_datalab_keywords.json`에 저장해 재실행 때 다시 뽑지 않는다.
  - Route 1은 무인 그대로다.
- **패치 2 매트릭스:** `shorts-scout/references/03_target_persona_matrix.md` 신설. 타겟이 있으면 scout 시스템 프롬프트에 넣는다.
  - 20~40대 여성: 셀럽 동일 제품이나 유사 스타일 착용 클립 우선, 셀럽 스타일·유사템 비교 훅.
  - 50~60대 시니어: 보온·가벼움·가성비 실사용 리뷰. 키즈 상품이면 '손주 선물' 각도로 자동 전환.
  - 20~30대 남성: 충전재·내구성·가격 대비 스펙 비교.
- **패치 3 정직 프레이밍:**
  - `shorts-director/SKILL.md`: 유사템은 "~ 스타일/핏 느낌의 가성비 대안"으로만 쓴다. 근거 없이 "바로 그 제품"이라고 단정하지 않는다.
  - `shorts-qa-critic/references/01_hard_kill_switches.md`: 유사템이라고 밝혔으면 제품 불일치로 탈락시키지 않는다. 근거 없는 동일 제품 단정은 KS-05로 FAIL.

---

## v1.3.0-w1 (2026-11-26) — 레퍼런스 심리·어휘 라이브러리 + 1주차 사전 확정 스토리보드(HTML)
- **근거:** 사용자 Patch Spec v1.3.0-w1(수동 지시). 영상을 먼저 만들고 고치는 방식에서, 소재·타겟 확정 직후 storyboard.html에서 A~E를 먼저 고르고 그 값으로 렌더하는 방식으로 바꾼다. 1주차는 [제목]·[대본]만 켠다.
- **작업 1 라이브러리:** `learning/patterns/*.md`(레퍼런스 76편+ 분석 결과)를 근거로 Claude API(`rsi_ask.py`)가 정리했다. 인용된 영상 ID는 전수 대조해 원자료에 없는 ID가 0개임을 확인했다.
  - `shorts-director/references/04_ref_title_triggers.md`: 심리 효과 18유형, 원문 예시 60개. 채널별: 선물가게 12유형·25예시, 원정상 7·8, 따봉(백종원 제외) 8·9, 방구석 아웃백 ILIiqCJAOSI 3·3, 백종원 REGFPBJsB3A 2·2 등. 인용 ID 43개.
  - `shorts-director/references/05_ref_script_patterns.md`: 전개 뼈대 11개(S), 이탈 방지 장치 15개(R), 어휘 35줄. 아웃백 1·2·3, 백종원 1·1·1. 인용 ID 58개.
  - `shorts-director/SKILL.md`에 '동적 Top 4' 절을 추가했다. 고정 틀 없이 소재·타겟에 맞는 심리 효과 4개로 제목 A~D를 만들고, 대본 A~D는 제목과 1:1로 연동한다.
- **작업 2·3 `src/rsi_storyboard.py` 신설:**
  - `make`: 제목 A~D와 선별 효과, 대본 A~D를 만들고 후보마다 gate1·자동점검 결과를 붙인 뒤 `storyboard.json`·`storyboard.html`을 쓴다.
  - HTML 구성:
    - 상단에 소재, 타겟, 단계 탭(1·2 활성, 3·6 2주차, 4·5 3주차).
    - 제목 A~D 카드(효과·레퍼런스 태그)와 E(재생성 사유), 대본 A~D 카드(연동 제목·구조·뼈대·장치 태그·전체 비트)와 E.
    - [선택 완료]를 누르면 `selection.json`을 다운로드하고 클립보드에도 복사한다.
  - `apply`:
    - E가 있으면 그 항목만 사유를 반영해 새 A~D로 만든다(제목이 바뀌면 1:1 연동을 위해 대본도 다시). HTML을 갱신하고 종료 코드 6으로 끝난다.
    - 둘 다 A~D면 그대로 확정해 packaging·banner·legacy_meta만 만든다. 이어서 gate1 → 자동점검 → qa-critic(85+) → producer를 거쳐 `01_script.json`을 확정한다.
  - 확장형 구조: `STEPS`의 enabled만 켜면 2·3주차 섹션을 붙일 수 있다.
- **함께 고친 것:**
  - `rsi_llm.call_json`을 스트리밍으로 바꿨다(32k 출력은 SDK가 요구). `rsi_ask.py`에 `--max-tokens` 옵션을 추가했다(스트리밍).
- **검증 — 샘플 소재: 원정상 쇼츠 xKeLd2tjqIE '한국에서 가장 큰 아주머니 모임':**
  - 자막으로 실체를 확인했다: 야쿠르트 아주머니 총집결, 2014-02-22 제43회 야쿠르트대회.
  - 타겟 1~3별로 `temp/rsi/sb_w1/t1~t3/storyboard.html`을 만들었다.
  - 설치된 Chrome 헤드리스로 확인: 콘솔 오류 0, 선택 → selection.json 다운로드 정상, E 사유 누락 차단.
  - 테스트 중 E 카드 클릭이 선택되지 않던 문제를 고쳤다(사유 칸을 누르거나 입력하면 E 선택).
  - scout가 날짜를 지어낸 것('11월 22일', 근거에는 '22일 토요일'만 있음)과 1,400만 원 카트(2022년 3세대)를 2014년 카트와 섞은 것을 오케스트레이터가 잡아 brief를 고쳤다.
- **보완(같은 날):** 스토리보드 `apply`에 Loop A와 같은 재시도 2회를 추가했다. 고른 제목은 고정하고, 대본만 qa-critic·gate1·자동점검 지적대로 고쳐 다시 채점한다. 첫 실전 선택 3건(t1 C/C 64점, t2 A/A 65점, t3 A/A 0점 KS-01·04)이 모두 85점 미만이라 생긴 보완이다. 재시도 실행은 Anthropic API 사용 한도 도달(2026-12-01 00:00 UTC까지)로 못 했다.
