# 다른 PC에서 이어 하기 (2026-11-25 작성)

사용자 지시: "이 작업들을 다른 pc터미널에서 이어서 하고 싶어". 사용자 지시(11/25): **새 영상은 만들지 말고 진행 중인 것만 끝낸다.**

> **2026-11-26 사용자 지시: 다른 PC는 사양이 낮아서 이 Windows PC(바탕화면\shorts_auto)를 메인으로 쓴다.** 제작·업로드·예약 재시도는 이 PC에서만 한다. 아래 내용은 다른 PC로 옮길 때만 참고한다.

## 0. 스크립트
- 원래 PC: `powershell -ExecutionPolicy Bypass -File scripts\이PC_내보내기.ps1` → 바탕화면 `shorts_이동` 폴더(bin·.env·미업로드 final.mp4)
- 새 PC: **바탕화면\shorts_auto**에 `git clone`(업로드 Chrome 프로필 경로가 `~/Desktop/shorts_auto/.browser`) → `powershell -ExecutionPolicy Bypass -File scripts\다른PC_설정.ps1 -From "<shorts_이동 경로>"`

- **11/25 GitHub 정리(사용자 지시)**: 이동용 릴리스 `move-20261125`는 삭제했다. 저장소 기록에서 영상 파일(mp4 등)도 모두 지우고 강제로 올렸다. **이전에 clone한 PC는 지우고 새로 clone한다**(pull 하면 꼬임). 미업로드 final.mp4와 bin은 이제 GitHub에 없으므로 USB·클라우드 드라이브로 옮겨야 한다. 이 PC 바탕화면 `shorts_이동` 폴더에 그대로 있다. `.env`도 따로 옮긴다.

## 1. 새 PC에서 시작할 때
1. `git pull --ff-only` (CLAUDE.md 0절). 대장·대본·타임라인·메타·학습 기록은 모두 git에 있다.
2. **git에 없는 것**(PC마다 따로 필요):
   - `final.mp4`·`02_audio.wav`·썸네일(영상 파일, `.gitignore`)
   - `temp/`(원본 클립)
   - `.env`(API 키)
   - `bin/`(ffmpeg·ffprobe·yt-dlp)
   - `.venv/`(playwright)
   - `.browser/`(업로드용 Chrome 로그인)
3. 업로드를 새 PC에서 하려면:
   - 아래 '업로드 대기' 폴더의 `final.mp4`를 이 PC에서 같은 경로로 복사해 온다(USB·클라우드 드라이브).
   - 업로드용 Chrome을 `--remote-debugging-port=9222`로 띄워 **사용자가 직접 구글 로그인**한다.
4. Claude Code의 예약(크론)은 **세션 전용**이라 이 PC 세션이 꺼지면 사라진다. 새 PC 세션에서 아래 업로드를 직접 돌리거나 다시 예약한다.

## 2. 업로드 대기 (프로의비밀템, 하루 10편 한도)
먼저 확인한다:
- 각 폴더 `meta.json`의 `youtube.video_id` — 있으면 이미 올라간 것이라 건너뛴다.
- Studio '임시보관' 초안이 있는지.

명령: `.venv\Scripts\python.exe src/yt_publisher.py publish --account ch2_pro --a <A폴더> --b <B폴더> --date <날짜>` (PYTHONIOENCODING=utf-8)

**11/25 현황: 수건 B·귤은 업로드·예약 완료. 사용자 지시('일단 다 취소해')로 이 PC의 자동 업로드 예약은 모두 취소했다. 나머지(창문 결로·전기장판·타이어·보조배터리)는 사용자가 다시 지시할 때만 올린다.**

| 영상 | 폴더(output/ch2_pro/) | 공개일 | 이 PC 예약 시각 |
|---|---|---|---|
| 수건 B만 | `--b 20261124_004_*` (A는 이미 11/28 예약) | 11/28 | 완료 -PvmQmKJiXQ |
| 귤 | `20261124_005_*` / `006_*` | 11/29 | 완료 rcn2vWL3x50·YWRb-A9L1fU |
| 창문 결로 | `20261124_007_*` / `008_*` | 11/30 | 취소(대기) |
| 전기장판 | `20261124_009_*` / `010_*` | 12/1 | 취소(대기) |
| 타이어 | `20261124_011_*` / `012_*` | 12/2 | 취소(대기) |
| 보조배터리 | `20261125_001_*` / `002_*` | 12/3 | 취소(대기) |

- 'NOT_SCHEDULED: 공개 상태 대기 중' 경고는 Studio 처리 지연일 수 있다. 1분 뒤 `read_back_schedule`로 다시 읽고, 예약이 맞으면 meta.json의 `needs_check`를 지운다(T-125 청바지 A 사례).
- 다 올라가면 업로드가 끝난 작업의 `temp/T-117*`~`temp/T-125*`를 지우고 `docs/tasks.md`를 닫는다.

## 3. 진행 중 제작 (T-126)
- **사용자가 중단시켰다(11/25).** 사용자가 다시 지시할 때만 이어 한다.
- ch1 비닐봉지 A(`output/ch1_story/20261125_003_*`)만 렌더됐고 검수 전이다. 영상은 GitHub 릴리스 tar에 들어 있다.
- ch1 비닐봉지 B, ch2 충전 80% A/B는 미완성이다(폴더만 있음).

## 4. 사용자 답 대기
- 품절대란템(@품절대란템, UCeBmECPYJ8Lrsi2Qj5kyLqA)은 채널 개설·설정까지 끝났다. 미업로드 9편을 예약할지 묻는 중이다.
- 잘못된 채널로 달린 댓글 2개(c0ukHUjd1kk, J68B8BZWj1w)는 그대로 둔다(사용자 "그대로 두고").

## 5. 예약 현황
- **발견상점**: 12/4까지 예약 완료.
  - 축음기 12/1
  - 볼펜 12/2
  - 비행기 창문 12/3
  - 청바지 12/4
- **프로의비밀템**: 11/28 수건 A까지 예약 완료. 나머지는 위 2절 표를 따른다.
