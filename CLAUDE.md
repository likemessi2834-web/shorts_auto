---
id: claude-root
version: 6
updated: 2026-12-08
owner: neon
---

# 쇼츠 자동화 프로그램 — 작업 규칙

이 파일은 핵심 규칙과 링크만 둔다. 세부 규칙은 아래 문서에 있고, 해당 작업을 할 때만 읽는다.

> **참고:** 이 문서와 `docs/`의 디렉토리 이름, 도구 목록, 잠금 경로, 숫자 기준, 형식은 모두 예시다.
> 프로젝트 상황이나 모델 성능 변화에 맞춰 수정할 수 있다.
> 수정은 neon이 결정하고, 해당 정본을 직접 고친 뒤 그 문서의 changelog에 기록한다.

## 세부 문서

| 문서 | 내용 | 읽는 시점 |
|---|---|---|
| [docs/routing.md](docs/routing.md) | 모델 배치와 위임 기준 | 작업을 나누거나 넘길 때 |
| [docs/tools.md](docs/tools.md) | 단계별 사용 도구 | 도구를 고르거나 바꿀 때 |
| [docs/files.md](docs/files.md) | 정본, 메타데이터, 크기 기준, 미디어 관리 | 파일을 만들거나 고칠 때 |
| [docs/branching.md](docs/branching.md) | 브랜치, 충돌, 잠금 | 브랜치를 만들거나 merge할 때 |
| [docs/tickets.md](docs/tickets.md) | 개발 이슈 관리 | 프로그램을 고치는 작업을 시작할 때 |
| [docs/production.md](docs/production.md) | 제작 job, 후보 선택, 재생성 | 매일 영상을 만들 때 |
| [docs/01_shorts_strategy_and_channel_playbook.md](docs/01_shorts_strategy_and_channel_playbook.md) | 쇼츠 전략, 채널 플레이북, RSI | 기획·전략 확인 시 |
| [docs/02_prd_requirements_and_ux_spec.md](docs/02_prd_requirements_and_ux_spec.md) | 요구사항 정의서(PRD) & 위자드 UX | 기능·UI 설계 시 |
| [docs/03_architecture_and_atomic_tickets.md](docs/03_architecture_and_atomic_tickets.md) | 모듈 분할 & 7일 개발 티켓(T-01~28) | 티켓 착수·개발 시 |
| [docs/04_non_expert_editing_glossary_and_manual.md](docs/04_non_expert_editing_glossary_and_manual.md) | 비전문가 표준 편집 용어 & 매뉴얼 | 미세 수정·운영 시 |
| [docs/05_reference_co_analysis_playbook.md](docs/05_reference_co_analysis_playbook.md) | 레퍼런스 10편 공동 분석 정본 | 분석·규칙 반영 시 |

## 디렉토리와 소유권

```
download/   # yt-dlp·소재 수집, YouTube Data API 레퍼런스 수집기와 DB(download/data/)
analyze/    # 대본, 컷, 화면 분석
script/     # 대본, 훅, 구성안
render/     # 편집과 렌더링, 소재(render/assets/: 채널 이미지·BGM·글꼴)
studio/     # 로컬 웹 UI
skills/     # 반복 작업 스킬 (skills/<이름>/SKILL.md, 예: youtube-publisher 업로드)
schemas/    # 단계 간 데이터 스키마 (잠금)
config/     # 설정, 채널, 모델 라우팅 routing.json (잠금)
prompts/    # 프롬프트, 브리프 (잠금)
docs/       # 규칙 문서 (잠금)
media/      # 생성 미디어 (git 제외)
scripts/    # 공통 도구: Claude API 창구 llm.py·ask.py, 설치 스크립트
WORST_REFERENCE/  # 2026-12-08 이전 업로드 82편 기록(성과 낮은 비교용)
```

- 에이전트 하나는 한 단계 디렉토리만 맡고, 그 디렉토리만 수정한다.
- 다른 단계를 바꿔야 하면 직접 고치지 말고 상위 모델에 보고한다.

## 항상 지킬 핵심 규칙

1. **새로 만들기 전에 검색한다.** 같은 목적의 파일이나 브랜치가 있으면 그것을 고친다.
2. **목적마다 정본은 하나.** 파일명에 v2, final, 날짜를 붙이지 않는다.
3. **판단은 위에, 실행은 아래에.** 넘길 때는 입력, 출력, 완료 기준을 적는다.
4. **충돌은 미루지 않는다.** 발견 즉시 해결하고, 피하려고 새 브랜치나 사본을 만들지 않는다.
5. **열린 브랜치는 단계당 하나.** 기존 브랜치를 끝내기 전에 같은 단계의 새 브랜치를 만들지 않는다.
6. **문서가 기준 길이를 넘으면 나눈다.** 나뉜 파일은 각자 자기 주제의 정본이 된다.
7. **되돌리기 어려운 작업은 neon이 확인한다.**
8. **개발과 제작을 섞지 않는다.** 프로그램 수정은 GitHub 이슈로, 매일 영상 제작은 job 데이터로 관리한다. 이슈 없이 브랜치를 만들지 않는다.

## changelog
- v6 (2026-12-08): 채널 플레이북 링크 문구에서 '3채널' 삭제(기존 4채널 유지, T-02)
- v5 (2026-12-08): 디렉토리 11종 + scripts/·WORST_REFERENCE/ 확정, 기존 자산 위치 반영(T-01)
- v4 (2026-12-08): docs/01~05 설계·전략·레퍼런스 정본 링크 추가
- v3 (2026-12-07): tickets.md, production.md 추가. 개발/제작 분리 규칙 추가
- v2 (2026-12-07): 세부 규칙을 docs/로 분리. 충돌 즉시 해결, 단계당 브랜치 1개 규칙 추가
- v1 (2026-12-07): 최초 작성
