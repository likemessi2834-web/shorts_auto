# 발견 대장 (FND-)

코드와 산출물을 실제로 확인한 사실만 적는다. 원본 진단 ID(D-xx)는 `docs/handoff/00_인계_클로드앱세션.md` 2절의 번호다.

| ID | 날짜 | 발견 | 근거 위치 | 상태 |
|---|---|---|---|---|
| FND-001 | 2026-11-11 | (D-01) 대본을 고정 문장 틀로 쓴다("딱 3초 만에", "수만 명의", "몇천 원에서 만 원대로" 반복). scriptwriter docstring에는 "Gemini를 호출한다"고 적혀 있지만 호출 코드가 없다. | `src/scriptwriter.py:31,502,506` | 열림 |
| FND-002 | 2026-11-11 | (D-02) 유튜브 롱폼을 먼저 찾고, 틱톡·샤오홍슈는 부족할 때만 쓴다. 로그인이나 캡차에 막히면 WARN만 남기고 건너뛴다. docstring에는 순서가 반대로 적혀 있다. | `src/clip_matcher.py:193-252` | 열림 |
| FND-003 | 2026-11-11 | (D-03) 모든 영상에서 25초~1분15초 구간만 받고, 고정된 8구간으로 자른다. 자막에 장면을 붙이는 것은 `i % len` 순번이다. ch1 004 영상의 8프레임 중 4개가 같은 컷이었다. | `src/clip_matcher.py:324,338`, `src/pipeline.py:139-149` | 열림 |
| FND-004 | 2026-11-11 | (D-04) 레퍼런스 원본을 크롭하고 좌우반전해서 넣는다. | `src/clip_matcher.py:437-525` | 열림 → DEC-013 |
| FND-005 | 2026-11-11 | (D-05) Remotion은 쓰지 않는다. tsx 파일에 텍스트를 써넣기만 한다. | `src/renderer.py:388` | 기록 |
| FND-006 | 2026-11-11 | (D-06) 영상 속 동적 자막이 2줄이다. 하이라이트 색은 영상에 없고, 썸네일 배너에만 초록이 있다(파랑은 확인 안 됨). 썸네일 배지에 글자가 없고 회색 띠가 제목과 겹친다. 썸네일과 영상의 레이아웃이 다르다. 하단 1400~1920px이 비어 있다. | `output/ch1_story/..._004_.../` | 열림 |
| FND-007 | 2026-11-11 | (D-07) 레이아웃 정의 세 곳이 이름부터 다르다. 실제 렌더에는 pipeline 값이 쓰인다. | `config/accounts.json:52,72,92`, `src/pipeline.py:208`, `data/analysis_report.md:32-36` | 열림 |
| FND-008 | 2026-11-11 | (D-08) 업로드 제목과 폴더명을 18자에서 자른다. 업로드 설명란 문장도 깨져 있다("이 이유만 품절 대란인 진짜 이유"). | `src/scriptwriter.py:658`, `src/pipeline.py:32` | 열림 |
| FND-009 | 2026-11-11 | (D-09) 제휴 상품 가격이 하드코딩되어 있다. | `src/pipeline.py:76-110` | 열림 |
| FND-010 | 2026-11-11 | (D-10) 업로드 기능이 없다. 승인하면 상태만 바뀌고, 기본값은 `warmup_stock_queued`다. | `src/pipeline.py:320-342` | 열림 |
| FND-011 | 2026-11-11 | (D-11) ch2의 001과 002는 파일 9개의 해시가 모두 같다. ch1의 001과 002는 같은 소재다. | `output/` | 열림 |
| FND-012 | 2026-11-11 | (D-12) `temp/`에 파일 787개가 지워지지 않고 남아 있다(인계 문서의 817개와 다름). | `temp/` | 열림 |
| FND-013 | 2026-11-11 | (D-13 정정) 웜업 봇은 **구현되어 있지 않다**. docstring과 `accounts.json`의 `warmup_status` 필드에만 있다. | `src/evolution.py:2,9`, `config/accounts.json` | 열림 → DEC-014 |
| FND-015 | 2026-11-11 | 대시보드에 클립보드 감지 기능("내가 복사한 추천 소재")이 이미 있다. 가짜 조회수(`view_count: 1000000`)를 넣고, 블록 전체가 `except Exception: pass`로 감싸여 있어 오류가 조용히 묻힌다. T-010 버튼 설계 때 대체하거나 정리할 대상이다. | `src/dashboard.py:~295-323` | 열림 |
| FND-017 | 2026-11-12 | Antigravity 기록(T-038): Gemini 키가 HTTP 402(결제 필요)를 반환해서 `scriptwriter`가 고정 틀 대본으로 계속 떨어졌다. D-01의 배경 원인이다. 대화 기록은 `C:\Users\korea\.gemini\antigravity\conversations\c69a2876….db`(sqlite, 사용자 발화 39건)와 `brain\c69a2876…\master_plan.md`(v3.0)에 있다. | `.gemini\antigravity` 요약 idx 660 | 기록 |
| FND-016 | 2026-11-11 | 레퍼런스 실측(T-006): 화이트카드형은 자막 2줄 누적·색 강조 없음, 초록은 첫 약 1초 오프닝에만 있음. 다크·셀럽형은 1줄·노랑/시안 강조. 모든 레퍼런스가 하단 약 20~28%를 비움. 이 결과로 CLAUDE.md ④("무조건 1줄")·⑤("청록/노랑")는 레퍼런스와 다름 | `temp/atomic_20_study/contact_01_yf_OrRKPkLI.jpg` 외 | 반영됨(DEC-028) |
| FND-014 | 2026-11-11 | 실행 환경: Python 3.12.8, ffmpeg 9.0.2, yt-dlp 2026.10.26, node 22.14.0, Claude Code CLI 2.1.322(`C:\Users\korea\.local\bin\claude.exe`). `.env`에는 YOUTUBE·GEMINI 키가 있고 ANTHROPIC 키는 없다. 확인 안 됨: 키 유효성, Playwright 브라우저 설치 여부. | — | 기록 |
