# T-071 인계: 새 배치(DEC-050)로 ch1~3 정본 다시 렌더 — Windows PC 전용

- 작성: 2026-11-13, 클라우드 세션(오케스트레이터). 사용자 승인: "승인이야. 확정이야."(FB-030 → DEC-050)
- **이 PC(Windows, 원본 클립이 `temp/`에 있는 곳)에서 세션을 시작하면, 사용자의 첫 메시지가 무엇이든 이 작업부터 한다.** 사용자에게 "T-071 새 배치 재렌더부터 합니다"라고 한 줄 알리고 시작한다. 끝나면 원래 요청으로 돌아간다.

## 왜
사용자가 "영상(⑥)이 너무 아래에 있다, 지난번 아래로 옮기자는 제안(FB-020)은 오판"이라고 했다. 실제 프레임 시안을 비교해 고른 값으로 `config/layouts.json`을 고쳤다(DEC-050).
- 흰 카드 LayoutA(ch1·ch4): 자막·영상 100px 위로 → 자막 Y566/644, 영상 Y732~1452, 오프닝 창 538~712
- 검은 배경 LayoutC·D(ch2·ch3·ch4): 120px 위로 → 자막 C Y650·D Y664, 영상 Y762~1370, D 오프닝 창 652~732
- 배지·제목·구분선은 그대로. 클라우드에서 D·A 시험 렌더 qa_check 통과.

## 읽을 것
CLAUDE.md, `docs/decisions.md`의 DEC-050·DEC-027, `docs/lessons/visual.md`, `docs/lessons/orchestration.md`.

## 할 일
1. `git pull --ff-only` (main). `config/layouts.json`에 `"video": [60, 732, 960, 720]`(LayoutA)와 `"video": [0, 762, 1080, 608]`(LayoutC·D)이 있는지 확인. 없으면 멈추고 보고.
2. 대상: `output/ch1_story/*`, `output/ch2_pro/*`, `output/ch3_fomo/*` 중 `final.mp4`가 있는 폴더 전부(약 26개).
   - **`output/ch4_mix/`는 하지 않는다.** ch4는 Mac·클라우드에서 Pretendard 폰트로 만들고 A/B 짝을 맞추므로, 여기서(맑은 고딕) 다시 렌더하면 짝이 깨진다. 굿즈(006·009)는 이미 유튜브에 올라가 옛 배치 그대로 둔다.
3. 폴더마다: `python src/pipeline.py --stage render --out <폴더>` (기존 음성 `02_audio.wav`·`02_words.json` 재사용, 대본·클립 그대로, 배치만 바뀜) → `python src/qa_check.py --out <폴더>`.
   - 클립 파일이 없어 실패하면(03_timeline의 `selected_clip_path`가 `temp/`에 없음) 그 폴더는 건너뛰고 목록에 적는다. 새로 다운로드하지 않는다(사용자 승인 필요).
   - qa_check가 실패하면 그 폴더 결과를 적고 계속한다. 고치지 말고 보고(원인 추정 포함).
4. 정본은 덮어쓴다(DEC-027). 비교본·백업을 만들지 않는다.
5. 끝나면 보고: 성공 폴더 수, 건너뛴 폴더(이유), qa 실패(이유). 대표 1~2개는 0.5·12초 프레임을 사용자에게 보여 준다.
6. 커밋·푸시: 바뀐 체크포인트 JSON만(영상은 .gitignore). 그다음 **이 파일을 지우고, CLAUDE.md 맨 위의 'T-071 우선 작업' 안내 줄도 지운다.** `docs/tasks.md` T-071을 닫는다.
