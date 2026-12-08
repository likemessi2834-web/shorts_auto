# CLAUDE.md — 임시 (2026-12-08 전면 초기화)

프로젝트 규칙을 처음부터 새로 쓰는 중이다. 사용자가 새 규칙 파일을 주면 이 파일을 그 내용으로 바꾼다.
그 전까지는 아래 '남긴 것'만 있고, 제작 규칙·대본·렌더·TTS 규칙은 없다. 추측해서 만들지 말고 사용자에게 묻는다.

## 남긴 것

- **채널 4개**: `config/accounts.json`(계정 코드 + `youtube` 설정), `assets/channels/ch1~ch4/`(프로필·배너)
- **Claude API**: `src/rsi_llm.py`, `src/rsi_ask.py` — 열쇠 `ANTHROPIC_API_KEY`
- **유튜브 데이터 API**: `src/collector.py`, `src/db.py`, `scripts/yt_outlier_scout.py` — 열쇠 `YOUTUBE_API_KEY`
  - 수집 대상: `data/channel_rules.json`, `data/seed_channels.json`, `data/discover_keywords.json`, `data/scout_excluded.json`
  - 레퍼런스 DB `data/shorts_db.sqlite`(2026-12-08 기준 3,470편, 채널 117개)
  - 클라우드 예약 수집(매일 09:07 KST)은 2026-12-08 사용자 결정으로 중단했다(Claude 사용량을 줄이려고). 더 모을 때만 `PYTHONPATH=src python src/collector.py --run-all`을 손으로 돌린다.
- **업로드 도구**: `src/yt_publisher.py`, `.claude/skills/youtube-publisher/`
- **WORST_REFERENCE/**: 초기화 전에 업로드한 82편의 기록(`meta.json` 등). 성과가 낮았던 비교용 사례다. 성과 수집(`yt_publisher.py collect`)은 계속 이 폴더도 읽는다.
- **배경음악·글꼴**: `assets/bgm/`, `assets/fonts/` (새 규칙에서 쓸지 미정)
- `.claude/settings.json`(권한·시작 시 `git pull`), `.env.example`, `.gitignore`

## 지킬 것

- API 열쇠 값은 `.env`(git 제외)와 클라우드 환경 변수에만 있다. 화면·로그·커밋에 출력하지 않는다.
- 지운 옛 규칙·코드·학습 기록은 git 기록에 남아 있다. 되살릴 때는 사용자에게 먼저 묻는다.
