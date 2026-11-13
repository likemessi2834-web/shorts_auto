# T-071 인계: 새 배치(DEC-051)로 ch1~3 정본 다시 렌더 — Windows PC 전용

- 작성: 2026-11-13, 클라우드 세션(오케스트레이터). 사용자 확정: 여백 2차 시안 + 규칙 ⑨ 예외 2가지 + 출처 줄 36px (DEC-051, 앞선 DEC-050을 대체).
- **이 PC(Windows, ch1~3 원본이 있는 곳)에서 세션을 시작하면, 사용자의 첫 메시지가 무엇이든 이 작업부터 한다.** 사용자에게 "T-071 새 배치 재렌더부터 합니다"라고 한 줄 알리고 시작한다. 끝나면 원래 요청으로 돌아간다.

## 왜
우리 쇼츠가 레퍼런스보다 빈 공간이 많았다(영상 내내 빈 공간 54% vs 36%, FND-022). 레퍼런스 측정값(V-6)대로 영상 칸을 키우고(가로 끝까지, 아래끝 Y1500), 검은 배경 제목을 키워 위로 올리고, 영상 아래에 장면별 출처 줄을 넣었다. 클립은 정사각형으로 먼저 자르지 않고 **원본 비율**로 두어 칸을 꽉 채운다(소스 자막·방송사 로고가 잘려도 됨).
- 검은 배경(LayoutC·D): 배지 Y≈185~200, 제목 Y235~475(D 글씨 112, C 108), 자막 Y530, 영상 1080×872(Y628~1500), 출처 줄 Y1522
- 흰 카드(LayoutA): 띠·제목·구분선 그대로, 자막 Y516/594, 영상 1080×820(Y680~1500), 출처 줄 Y1522
- 클라우드에서 D·C·A 시험 렌더 qa_check 통과.

## 읽을 것
CLAUDE.md, `docs/decisions.md`의 DEC-051·DEC-027, `docs/lessons/visual.md`, `docs/lessons/orchestration.md`.

## 할 일
1. `git pull --ff-only` (main). `config/layouts.json`에 `"video": [0, 628, 1080, 872]`(C·D)와 `"video": [0, 680, 1080, 820]`(A), `"source_line"`이 있는지 확인. 없으면 멈추고 보고.
2. 대상: `output/ch1_story/*`, `output/ch2_pro/*`, `output/ch3_fomo/*` 중 `final.mp4`가 있는 폴더 전부(약 26개). **`output/ch4_mix/`는 하지 않는다**(Mac·클라우드에서 Pretendard로 A/B 짝을 맞춤. 굿즈 006·009는 이미 게시됨).
3. 폴더마다:
   - 원본 비율 클립 다시 자르기(사용자 승인됨, 필요한 구간만 받음):
     `python -c "import sys; sys.path.insert(0,'src'); from pathlib import Path; from clip_matcher import recut_selected_clips as r; print(r(Path('<폴더>'), Path('temp/T-071/<폴더이름>')))"`
     → `03_timeline.json`의 `selected_clip_path`가 새 파일로 바뀐다. 댓글 캡처 등 URL이 없는 장면은 그대로.
   - `python src/pipeline.py --stage render --out <폴더>` (음성 재사용, 대본 그대로, 배치·클립만 바뀜)
   - `python src/qa_check.py --out <폴더>`
   - 실패(다운로드 실패 장면, qa 실패)는 고치지 말고 목록에 적고 다음 폴더로.
4. 정본은 덮어쓴다(DEC-027). 비교본·백업을 만들지 않는다.
5. 보고: 성공 수, 실패(폴더·장면·이유). 대표 2개는 6·12·20초 프레임을 사용자에게 보여 준다.
6. 커밋·푸시: 바뀐 체크포인트 JSON(`03_timeline.json`, `meta.json` 등)만. 끝나면 `temp/T-071/` 클립을 지우고(업로드 전이면 남겨도 됨, 사용자에게 물음), **이 파일과 CLAUDE.md 맨 위 'T-071 우선 작업' 줄을 지우고** `docs/tasks.md` T-071을 닫는다.
