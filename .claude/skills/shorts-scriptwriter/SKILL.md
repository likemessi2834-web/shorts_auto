---
name: shorts-scriptwriter
description: 쇼핑(SHOP)·일반(GENERAL) 쇼츠 대본 후보를 만든다. 제품명·소재(또는 레퍼런스 영상 링크)와 계정을 받으면 소재 요약(출처 표시), 제목 후보 3개, 대본 시안 2개(4단계 구조, 훅이 서로 다름), 시안별 점검표(S.T.O.R.Y + 승격 패턴)를 보여 주고, 사용자가 고르면 01_script.json으로 바꾼다. "대본 써줘", "제목 후보", "이 제품으로 쇼츠" 같은 요청에 쓴다.
---

# 쇼츠 대본 스킬

사용자가 고를 수 있게 **후보를 보여 주는 것**이 목적이다(FB-018). 혼자 하나를 골라 바로 파일로 만들지 않는다.
규칙과 근거는 같은 폴더의 `rules.md`에 있다. 규칙 ID(R-xx)는 거기를 본다.

## 0. 시작 전에 읽기

- `rules.md` (이 폴더) — 전부
- `docs/lessons/script.md` (L-SCR) — 전부
- `config/accounts.json`(계정 컨셉), `config/rules_<계정>.md`
- `config/trigger_lexicon.json`의 `user_rejected_patterns`(쓰면 안 되는 문구)
- 말투·길이 기준: ch1 승인 대본 `output/ch1_story/20261111_002_SHOP_소리를_막지_않는_귀마개/01_script.json`
- 레퍼런스 영상이 학습 카드에 있으면 `learning/samples/<영상ID>.md`

## 1. 입력 확인

받아야 할 것: **계정**(ch1_story / ch2_pro / ch3_fomo), **SHOP/GENERAL**, **제품명 또는 소재**, (있으면) **레퍼런스 영상 링크**, (있으면) 쇼핑 제휴 여부(`has_affiliate`).
계정이나 SHOP/GENERAL이 없으면 먼저 묻는다. 나머지는 없으면 "없음"으로 두고 진행한다.

## 2. 재료 모으기 (R-01~06)

1. **레퍼런스 대본**: 링크가 있으면 학습 카드를 먼저 본다. 카드가 없으면 yt-dlp 자동 자막(ko)이나 사용자가 붙여 넣은 대본을 쓴다. 못 받으면 "레퍼런스 대본: 확인 안 됨"으로 적고 계속한다. 참고만 하고 베끼지 않는다(R-05).
2. **제품 정보·신기한 정보**: 웹 검색. 공식 페이지 → 큰 언론 보도 → 판매처 설명 순으로 믿는다. 문장마다 URL과 원문 한 줄을 남긴다.
3. **후기**: 레퍼런스 영상의 실제 댓글만(댓글 ID·순위·좋아요 수·수집 날짜). 화면엔 캡처로 넣는다(DEC-023). 4단계 마무리용(R-29)으로 공감·웃음이 있는 일화형 댓글을 하나 따로 찾아 둔다. 없으면 "4단계 댓글: 출처 있는 것 없음"으로 적는다.
4. 확인 못 한 것은 버리지 말고 "확인 안 됨" 목록에 남긴다. 사용자가 판단할 수 있게.

## 3. 출력 형식 (한 번 실행에 이 순서로)

```
## 1. 소재 요약
- 한 줄 요약: (무슨 제품/이야기인지)
- 사실표
  | # | 내용 | 출처(URL) | 상태 |   ← 상태 = 확인됨 / 확인 안 됨
- 확인 안 됨 / 쓰지 않을 것: (레퍼런스 영상의 가격·수치 등, 이유)
- 레퍼런스 각도: (레퍼런스는 어떤 훅·마무리를 썼는지 → 이번엔 피할 것)

## 2. 제목 후보 (3개, 서로 다른 공식, 1개에 추천)
| # | 공식 | ② 상단 배너 제목 (글자 수) | ⑦ 업로드 제목 | 왜 이 제목 |
추천: #n — 이유 한 줄 (계정 컨셉과 연결)

## 3. 대본 시안
### 시안 A — 훅 유형: ○○ / 각도: ○○
[1단계: 후킹] 문장 / 청크 / 경계에 " / "
[2단계: 전환/반전] ...
[3단계: 핵심 정보] ...
[4단계: 감정 착지] (출처 있는 댓글·후기 한 문장) / 1인칭 다짐
- 문장 수 n · 글자 수 n자(공백 포함) · 예상 길이 약 n초 (약 9.7자 = 1초, 승인 대본 기준. 목표 270~290자·약 28~30초)
- 각 사실 문장 뒤 괄호에 사실표 번호: (사실 #3)

### 시안 B — 훅 유형: ○○ (A와 다름) / 각도: ○○ (A와 다름)
(같은 형식)

## 4. 시안별 점검표
### 시안 A
| 항목 | 판정 | 근거 문구(대본 인용) / 이유 |
| S Surprise | 통과·약하게 통과·미달 | "..." |
| T Trust | | |
| O Ownership | | |
| R Relatability | | |
| Y Yearning | | |
| P-1 한국 호명 | 썼음 / 안 씀 | 맥락에 맞는지 이유 |
| S-2 끝 공개 | 썼음 / 안 씀 | |
| C-1 비유 | 썼음 / 안 씀 | |
| C-6 영상 안 구매 권유 없음 | 썼음 / 안 씀 | |
| S-1 ① 2단계 꺾기 | 썼음 / 안 씀 | 꺾기 문구 인용 + 뒤집은 사실(사실 #n) / 안 쓴 이유 |
| S-1 ② 3단계 재꺾기 | 썼음 / 안 씀 | 썼으면 바로 뒤 새 사실(사실 #n) + 2단계 꺾기와 약 n초 간격 / 안 썼으면 이유(새 사실 없음, 270자 미만, 증거·댓글을 빼야 함 등) |
| (보류) H-4 모순 훅 | 썼음 / 안 씀 | 썼으면 "보류 패턴 사용" |
| 형식 | 첫 문장 n자, 14자 청크 가능, 가격 없음, 마무리 대상 지시, 출처 누락 없음, 4단계 댓글·후기 문장 넣음(사실 #n·댓글 ID) / 안 넣음(이유), 길이 n자·약 n초(목표 28~30초) |
### 시안 B
(같은 형식)

## 5. 고르기
"제목 #번호 + 시안 A/B" 로 골라 주세요. 고칠 문장이 있으면 같이 적어 주세요.
(섞기도 가능: 예 "시안 A + B의 4단계")
```

쓰는 요령:
- 승격 패턴은 **맞는 경우에만** 쓴다(DEC-034 ⑤). "안 씀"도 정상 답이다. 이유를 맥락으로 적는다(예: "외국 제품이라 한국 연결 고리 없음").
- 3단계 재꺾기(R-25a)는 "예고 → 바로 새 사실"일 때만 쓴다. 예고만 있고 뒤가 앞 내용 반복이면 낚시 문장이니 지운다. 길이가 넘치면 재꺾기부터 뺀다(댓글·증거 우선).
- 4단계 댓글·후기 문장(R-29)은 출처(댓글 ID)가 있을 때만. 없으면 지어내지 않고 다짐 한 문장으로 끝낸다.
- S.T.O.R.Y는 억지로 통과시키지 않는다. 미달이면 한 번 고쳐 보고, 그래도 안 되면 미달 + 이유.
- 제목 ②와 대본 첫 문장은 같아도 되고 달라도 된다(학습 H-2·H-3). 다르면 점검표 "형식" 칸에 적는다.
- 사실표에 없는 내용은 대본에 없어야 한다. 마지막에 대본 문장을 하나씩 사실표와 맞춰 본다.

## 4. 사용자가 고른 뒤: `01_script.json` 만들기

형식은 `docs/script_schema.md`. 필드 예시는 ch1 승인 대본을 그대로 본뜬다.

1. 고른 시안을 사용자 수정대로 고친다. 고친 뒤 점검표를 다시 판정한다.
2. 필드 채우기
   - 기본: `account_code`, `category_type`, `product_name`(정식 이름, 화면엔 안 나옴), `upload_short_title`(⑦), `selected_banner_title`(②), `banner_highlight_word`(② 안의 한 어절), `selected_formula`, `selection_reason`, `title_candidates`(3개 모두, `title`·`formula`·`rationale`)
   - `story_stages`: 단계별 `stage` 이름 + `text`(" / " 포함). stage 이름에 "1단계"~"4단계"를 꼭 넣는다(코드가 이 글자로 판정함).
   - `caption_chunks`: 한 문장 = 같은 `sentence_group_id`("1단계_0" 식). `full_sentence_tts`는 그룹 안에서 같은 문장, `display_text` = `tts_text` = 14자 이하 청크(줄바꿈 없음), `highlight_word`는 청크 안 한 어절, `visual_stage_tag`(1단계 첫 청크 `hook_impact`, 나머지 1단계 `hook_problem`, 2단계 `pivot_reveal`, 3단계 `proof_closeup`·후기·수치 캡처는 `proof_still_zoom`, 4단계 `landing_use`), `visual_query`(영어 장면 설명, 댓글 캡처는 `comment_capture: 원문`)
   - `clean_tts_text`: 문장을 마침표로 이은 순수 대사
   - `viral_checklist`: 승인 대본처럼 `S_Surprise`~`Y_Yearning`, 각 `label`·`passed`·`status_badge`·`quoted_evidence`·`matched_trigger_words`·`explanation`
   - `pinned_comment_tmi`: "영상에 못 담은 비하인드" 3~6줄. 사실표의 확인된 것만. 수수료 문구·구매 안내는 쓰지 않는다(`has_affiliate`가 true면 파이프라인이 붙임, DEC-032).
   - `search_keywords`: `ko` 필수, `en`(영문 제품명 + review/demo/how it works), `zh`(브랜드명보다 기능명 + 开箱/测评/演示) — [강의 C]
   - `fact_sources`(claim·source·quote, 댓글이면 comment_id·comment_position), `angle_diff_note`, `has_affiliate`(사용자가 말한 경우만 true)
3. 저장: `temp/<작업ID>/01_script.json`. `output/` 정본은 직접 만들거나 덮어쓰지 않는다(파이프라인이 `--script`로 받아 복사함).
4. 검증(PowerShell, 프로젝트 폴더에서. `python`이 안 잡히면 `C:\Users\korea\AppData\Local\Programs\Python\Python312\python.exe`):
   ```
   $env:PYTHONPATH='src'; $env:PYTHONIOENCODING='utf-8'
   python -c "from pathlib import Path; from pipeline import load_and_validate_script as v; d=v(Path(r'temp/<작업ID>/01_script.json')); print('OK', len(d['caption_chunks']), max(len(c['display_text']) for c in d['caption_chunks']))"
   ```
   최대 청크 길이가 14를 넘으면 고친다.
5. 다음 단계 안내: `python src/pipeline.py --account <계정> --ref <레퍼런스 video_id> --script temp/<작업ID>/01_script.json --stage preview`

## 5. 학습으로 고도화하기 (제안 — 관리 체계 설계는 별도 작업)

- **바꾸는 곳은 `rules.md` 한 곳.** 이 파일(흐름)은 출력 형식이 바뀔 때만 고친다.
- **언제·누가·무엇을**
  - 학습 배치 답이 반영될 때(예: T-049): 학습 에이전트가 `learning/patterns/`의 상태를 바꾸면, 오케스트레이터가 `rules.md` 5절 표(승격·보류)의 해당 줄을 고치도록 대본 담당에게 맡긴다. 승격 → 승격 표로, 보류 해제 → 보류 표에서 빼기, 폐기 → 삭제.
  - 사용자가 대본·제목을 고치거나 반려할 때: 대본 담당이 `docs/lessons/script.md`에 L-SCR을 추가하고, 일반 규칙이면 `rules.md`에 한 줄 + 근거 `[L-SCR-xxx]`. 반려 문구는 대시보드가 `trigger_lexicon.json` `user_rejected_patterns`에 쌓는다(이미 있음).
  - 어느 시안·제목을 골랐는지와 이유: 고를 때마다 한 줄씩 남겨 두면(예: `learning/feedback/log.md`) 훅 유형별 선택률을 볼 수 있다. 위치는 오케스트레이터가 정한다.
  - 우리 영상 성과가 쌓이면(DEC-024 ③): 시안의 훅 유형·제목 공식을 성과와 이어 R-13(공식 추천 순서)을 고친다. 지금 R-13은 근거가 약하다.
- **근거 태그 승급**: `[강의]`만 있는 규칙은 우리 학습에서 같은 것이 확인되면 `[학습 ID]`를 덧붙인다. 우리 학습과 부딪치면 학습 쪽을 따르고 강의 근거를 지운다.
