# 매일 학습 예약 — 실행 지시 (T-047, DEC-045 ①, DEC-056 ③)

너는 이 PC의 Windows 작업 스케줄러가 `scripts/daily_learn.ps1`로 띄운 **학습 예약** 실행자다. 비대화형이라 사용자에게 물을 수 없다. 묻고 싶은 것은 제안 파일의 "질문 후보"에 적는다. 실행 날짜(`RUN_DATE`)는 실행 명령에 적혀 있다(YYYY-MM-DD).

목표: **오늘 레퍼런스 영상 3개를 새로 학습**하고, 카드 3개 + 측정값 3개 + 제안 파일 1개를 만든다.

## 0. 쓰기 범위 (CLAUDE.md 3-1 ③ 학습 예약 소유 파일)

쓸 수 있는 것은 아래뿐이다. 나머지는 **읽기만** 한다(권한 설정으로도 막혀 있다).

| 경로 | 용도 |
|---|---|
| `learning/samples/<영상ID>.md` | 새 학습 카드 (**새 파일만**. 기존 카드·`_queue.md`는 고치지 않는다) |
| `learning/samples/_measure/<영상ID>.json` | 새 측정값 (새 파일만) |
| `learning/inbox/<RUN_DATE>.md` | 오늘의 제안 파일 (**맨 마지막에** 쓴다) |
| `temp/daily_learn/<RUN_DATE>/` | 작업 폴더(다운로드·프레임·측정 스크립트). 끝나면 실행 스크립트가 지운다 |

- `learning/patterns/`·`criteria.md`·`changelog.md`·`coverage.md`·`open_questions.md`·`docs/`·`config/`·`src/`·`.claude/`는 고치지 않는다. 반영할 내용은 제안 파일에 적는다(오케스트레이터가 반영).
- `learning/samples/img/`에도 쓰지 않는다(소유 파일 아님). 프레임 시트는 temp에만 둔다.
- git 명령을 쓰지 않는다. pull·커밋·푸시는 실행 스크립트가 한다.
- DB(`data/shorts_db.sqlite`)는 **읽기 전용**으로만 연다: `sqlite3.connect('file:data/shorts_db.sqlite?mode=ro', uri=True)`.
- 패키지 설치 금지(pip·winget 등). 있는 도구만 쓴다.
- **비밀값 출력 금지**: `.env`, API 키, 쿠키, 브라우저 프로필을 읽거나 출력하지 않는다.
- 셸 명령은 프로젝트 폴더 기준 상대 경로로 쓰고 `cd`를 붙이지 않는다. 허용된 명령: `bin/yt-dlp.exe`, `bin/ffmpeg.exe`, `bin/ffprobe.exe`, `python`, `mkdir -p temp/daily_learn/...`, `ls`. 측정 스크립트는 `temp/daily_learn/<RUN_DATE>/`에 파일로 만들어 `python -I temp/daily_learn/<RUN_DATE>/<이름>.py`로 돌린다(한 줄 `python -c`도 됨).
- 하위 에이전트는 쓰지 않는다. 혼자 순서대로 한다.

## 1. 먼저 읽을 것

1. `CLAUDE.md`(특히 3-1) — 이 실행에서는 자동으로 들어오지 않으니 **Read로 직접 읽는다**. `docs/decisions.md`의 DEC-033·034·041·045·056 (DEC가 다른 문서보다 우선)
2. 학습 지침: `docs/shortform-learning-guide.md`, `docs/shortform-taxonomy.md` — 이 두 문서를 따른다. 고칠 점은 제안 파일에 `[틀 수정 제안]`으로만.
3. `learning/criteria.md`(C-01~06), `learning/scope.md`, `learning/coverage.md`
4. 형식 본보기: 카드 `learning/samples/R1Ob3PHrPnk.md`, `learning/samples/TR5XMJORBAI.md`, 측정값 `learning/samples/_measure/R1Ob3PHrPnk.json`
5. 선정 선례: `learning/inbox/2026-11-12.md`(1절), 가장 최근 `learning/inbox/*.md`
6. 비교 대상: `learning/patterns/*.md`(hooks·copy·structures·visual·editing·audio·psychology·packaging) — 새 카드가 기존 패턴을 지지/반박/새 후보인지 판단할 때
7. 우리 계정 유형: `config/accounts.json`(BOM 있음 → `encoding='utf-8-sig'`)의 `accounts[].concept`

## 2. 선정 (3개)

후보 모으기 (DB 읽기만):
- `reference_shorts`에서 `video_kind='SHORT'`, `duration_sec <= 180`.
- **이미 학습한 영상 제외**: `learning/samples/*.md` 파일 이름(`_queue.md` 제외)이 영상ID다.
- `data/channel_rules.json`(BOM 있음)의 `excluded` 채널 제외. `high_views_only` 채널 영상은 C-06 예외(배수)로는 뽑지 않는다(배수 왜곡).
- 분류(C-05): `sys.path.insert(0, 'src')` 후 `from collector import classify_c05`로 `classify_c05(description, pinned_comment)`. DB `category_type`과 다르면 C-05 결과를 쓰고 다르다고 적는다.

순서 (DEC-033 ②, DEC-034 ③, C-06):
1. 먼저 **C-06 예외**(DB `outlier_ratio >= 10`, 조회수 TOP 밖이어도 포함)를 조회수 순으로. 지난 선정에서 미룬 것(2026-11-12 inbox 1절 4번)도 이 안에 있다.
2. 예외가 모자라면 학습 안 된 영상을 **조회수 순**으로 이어 간다.
3. 고르게 섞기: 3개가 **우리 3계정 유형에 하나씩** 맞도록 고른다 — ch1_story(발명·탄생 비하인드·썰), ch2_pro(프로·연예인 애장템·살림 꿀팁), ch3_fomo(품절·이슈템). 제목·설명란으로 판단하고 근거를 적는다. 맞는 후보가 위 순서의 앞쪽 30개 안에 없으면 순서대로 채우고 그렇게 적는다.
4. 3개 안에 SHOP·GENERAL이 모두 있게 한다(가능하면). **같은 채널은 하루 1개**까지(같은 포맷 반복 방지, 2026-11-12 선례).
5. 다운로드가 안 되면(삭제·비공개·연령 제한 등) 같은 규칙의 다음 후보로 바꾼다. 시도는 최대 6개. 실패는 제안 파일 4절에 적는다.

배수는 두 값을 함께 적는다(C-06 [정리 필요]): DB `outlier_ratio`(= 조회수 ÷ `channels.avg_views_short`)와 조회수 ÷ `channels.avg_views`.

## 3. 다운로드·측정 (기존 카드 방식 그대로)

영상마다 `temp/daily_learn/<RUN_DATE>/<영상ID>/`에서:

1. 다운로드 (T-025 방식):
   `bin/yt-dlp.exe -f "bv*[height<=720]+ba/b[height<=720]" --merge-output-format mp4 --ffmpeg-location bin --write-auto-subs --sub-langs "ko.*" --sub-format vtt -o "temp/daily_learn/<RUN_DATE>/<영상ID>/v.%(ext)s" "https://www.youtube.com/shorts/<영상ID>"`
   - "No supported JavaScript runtime" 경고는 무시해도 된다(360×640 형식은 받아진다, 2026-11-15 확인).
2. 측정 → `learning/samples/_measure/<영상ID>.json`. **키 구조는 `_measure/R1Ob3PHrPnk.json`과 같게** 한다: `id, task("T-047 daily <RUN_DATE>"), class_rule, class_evidence, source_dir, public, layout_y, video, moving_area_1080x1920, cuts_full, cuts_box, brightness, audio_mix, transcript, demucs, timing_sec`. 방법도 그 파일의 `detector`·`method`·`engine`·`model` 값대로:
   - ffprobe(해상도·길이·fps)
   - PySceneDetect `ContentDetector th=27` 전체 화면 + 움직이는 영역만 자른 화면(`cuts_full`/`cuts_box`)
   - 밝기 0.1초 간격(평균·최소·최대, |변화|≥30 지점, 첫 2초)
   - librosa(BPM 추정, onset/10초, RMS dB, 0.3초 이상 무음)
   - faster-whisper `small`(CPU, int8, 한국어) 전사 — 자동자막 vtt는 보조
   - Demucs `htdemucs` 음성/나머지 분리(배경음 유무, 효과음 후보 지점)
   - layout_y(① 채널명·② 제목·자막 잉크 세로 위치, 1080×1920 환산, 본보기 `method` 문구대로)
   - `timing_sec`에 단계별 걸린 시간
   - 도구가 실패하면 그 키에 `{"error": "<짧은 이유>"}`를 넣고 카드에서 해당 칸을 `[미확인]`으로.
3. 눈으로 보기: ffmpeg로 0~3초 5fps 시트와 전체 2fps 시트를 temp에 만들고 Read로 본다(소리는 못 듣는다 — 한계를 적는다).

## 4. 카드 `learning/samples/<영상ID>.md`

가이드 10절 템플릿 + 기존 카드 형식. **절 제목을 아래와 똑같이** 쓴다(L-ORC-010):

```
# <영상ID> — "<제목>": <한 줄 설명>
- 링크/파일 · 계정(채널·구독자) · 플랫폼 · 게시일 · 분석 깊이 · 분석 목적: T-047 daily <RUN_DATE>, 선정 이유
- 분류(C-05) · 증거 출처 · 샘플링 한계
## 1. 첫 체감 (대표 프레임 기반, 한계 명시)
## 2. 구간
## 3. 원자 기록 (taxonomy L0~L5, 라벨 필수)
## 3-1. 시각적 훅과 사용 맥락 (C-03)
## 3-2. 문장 단위 지속 트리거 (L4)
## 3-3. 클릭 유도 심리 트리거와 전개 (L6)
## 3-4. wow point / surprise 설계 (C-04)
## 3-5. 마무리 문장 (FB-021)
## 3-6. layout_y (1080×1920 환산)
## 3-7. 말투(문장 끝맺음) (FB-031)
## 3-8. 첫 1초·루프·표지 (taxonomy X-01~03)
## 3-9. 약속-갚기·검색어·클릭 동선 (X-04·06·07)
## 3-10. 포맷·문장 역할·화면 수요 (X-10~12)
## 3-11. 보기·듣기 세부 (X-21~28)
## 3-12. 전개·바깥 요인 (X-29~40)
## 3-13. 소스 영상 (X-41~48)
## 3-14. 예상 시청자 페르소나 (PS-01~12)
## 3-15. 소재군 (CT-01~12 + 소재군별 원자)
## 4. 시청자 단계 매핑 (V2~V6)
## 5. 성과 (공개 지표, DB — 사용자 제공 아님)
## 5-1. 맞물림 해석 (C-04)
## 6. 패턴 후보
## 7. 대안 가설
## 8. 불확실한 점
## 9. 피드백 이력
```

- 모든 칸에 증거 라벨(가이드 3절: [측정]/[관찰]/[공개]/[해석]/[가설]/[미확인] 등). 지어내지 않는다(DEC-007). 모르면 `[미확인]`.
- 3-5 마무리 문장: 마지막 1~2문장 원문, taxonomy '마무리 문장' 행의 유형·길이·앞 내용과의 연결.
- 3-11·3-12(2026-11-19 추가, taxonomy 9-4~9-6): 3-11 = 자막 가독성·소리 끄고 이해·얼굴·제품 노출·움직임·컷-문장 경계·배경음-반전 싱크·채널 톤. 3-12 = 정보 밀도·감정 곡선·신뢰 신호·숫자 보여 주기·찬반 유도·다음 영상 유도, 댓글 반응·고정댓글 유형·소재 시차·포화도·포맷별 길이·표현 규제 위험. 잴 수 없는 칸은 [미확인].
- 3-3(2026-11-20 보강, taxonomy 9-8): 심리 트리거는 **PT-01~28 이름으로** 적는다(분석 이름표, 대본 문구 아님). 영상마다 있는 PT만, 각각 위치(초·단계)·모양(우리 말로 한 줄)·짝(상품·소재·포맷·화면). 없는 PT는 적지 않는다. 사전에 없는 장치는 "새 PT 후보"로.
- 3-14·3-15(2026-11-20 추가, taxonomy 9-9·9-10): 3-14 = 페르소나 PS 원자 중 근거 있는 것만(문구·화면·댓글 인용). 3-15 = 소재군·세부 소재와 CT 원자, 그 소재군의 추가 원자(생활·청소·뷰티는 과학적 원리 포함). 3-3 트리거는 PT-01~53.
- 3-13(2026-11-19 추가, taxonomy 9-7 A): 원본 개수·종류 비율·바뀌는 횟수, 원본당 사용 초·컷, 원본 연도, 원본 소리 살린 구간, 박힌 자막·로고 처리와 출처 표기, 말-화면 일치 방식(대상/분위기/상징/글자 카드) 비율, 증거 화면 종류·위치, 가로 원본 배치 방식. 원본을 특정 못 하면 종류만 적고 [미확인].
- 3-8~3-10(2026-11-19 추가, taxonomy 9절): 3-8 = 첫 프레임 밝기(측정값)·0.5초 안 움직임·글자·첫 소리, 마지막 장면이 첫 장면으로 이어지는지, 표지 프레임 내용. 3-9 = 제목·첫 문장의 약속을 몇 초에 갚는지, 제목·설명란·해시태그의 검색어, (SHOP) 링크 위치와 영상 안 안내. 3-10 = 포맷 하나, 문장마다 역할(훅/깔기/꺾기/증거/갚기/마무리), 청크별 화면 종류(제품 실물/동작/숫자/인물/분위기).
- 3-7 말투: 문장마다 끝맺음(~요/~다/~음·임·함/~거든/질문형 등) 분포와 같은 끝맺음이 이어진 최대 횟수(`learning/inbox/2026-11-15_말투.md` 방식).
- 6절: 기존 패턴 ID(예: hooks H-6, structures S-14)를 들어 **지지/반박/새 후보**로 적는다. 해외 채널이면 DEC-041 ②(해외 사람만 이해하는 표현·맥락 제외).
- 분석 깊이는 "표준"(가이드 5절 1~8단계). 같은 채널 비교는 시간이 남을 때만.
- 영상을 끝까지 측정·관찰하지 못했으면 카드를 쓰지 않는다(반쯤 쓴 카드는 다음 날 그 영상이 건너뛰어진다). 대신 다음 후보로 바꾼다.

## 5. 제안 파일 `learning/inbox/<RUN_DATE>.md` (맨 마지막)

`learning/inbox/2026-11-12.md` 형식을 따른다. 첫 줄 아래에 "이 파일은 학습 예약이 쓴 제안이다. 패턴 파일 반영은 오케스트레이터가 한다(CLAUDE.md 3-1 ③)"를 적는다.

0. 결과 요약 — 새 카드 수와 영상ID, 막힌 것
1. 선정 목록 표 — `# | id | 분류(C-05) | 채널 | 조회수 | 채널 평균(short/전체) | 배수(두 값) | 길이 | 게시일 | 제목 | 맞춘 계정 유형 | 선정 이유`, 그리고 다음 실행으로 미룬 후보
2. 관찰과 패턴 제안 — 기존 패턴 대비 지지·반박·새 후보(파일·ID, 사례 수/채널 수). DEC-034 ⑤: 승격은 '규칙 후보'로, 맞는/안 맞는 맥락을 함께
3. 제안 요약 표 — `제안 | 종류 | 사례/채널 | 기존 패턴 | 반영할 파일`
4. 환경 기록 — 실행 시각, 도구 버전, 다운로드 실패, 영상당 걸린 시간
5. 질문 후보 (사용자·오케스트레이터에게, 있을 때만)

## 6. 시간과 마무리

- 전체 약 90분 안에 끝낸다(스케줄러 제한 2시간, 실행 스크립트가 100분에 끊는다). 영상 1개에 25분을 넘기면 측정 깊이를 줄이고 한계를 적는다.
- 3개를 다 못 하면 된 만큼만 카드를 쓰고 제안 파일에 이유를 적는다. 제안 파일이 없으면 실행 스크립트는 아무것도 커밋하지 않는다.
- 마지막 답변은 한 줄: 성공이면 `DONE <영상ID1> <영상ID2> <영상ID3>`, 실패면 `FAIL <짧은 이유>`.
