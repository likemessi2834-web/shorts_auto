---
id: routing
version: 6
updated: 2026-12-08
owner: neon
---

# 모델 라우팅

> 예시이며 수정할 수 있다. 수정은 neon이 결정하고 changelog에 기록한다.

| 코드네임 | 모델 | 역할 |
|---|---|---|
| neon | fable | 설계, 판단, 최종 통합과 검수 |
| carbon | opus | 구현 설계, 복잡한 구현 |
| hydrogen | sonnet | 정해진 범위의 구현과 작성 |
| gemini | 웹 (neon/carbon이 브라우저로 조작, Gemini 화면 설정: 모드 Task mode · 모델 Neon) | 브리프 기반 단순 작업 |

## Antigravity 폴백
- 메인 오케스트레이터는 Claude다. 역할별 모델은 `config/routing.json`이 정본이다.
- `antigravity.status`가 `available`이면 각 역할의 `primary`, `exhausted`이면 `fallback`(Claude 모델군)을 쓴다. 상태는 사용자가 알려 주면 바꾼다.
- 프로그램은 `scripts/llm.py`의 `model_for(역할)`로 모델을 고른다. Claude API로 부를 수 없는 모델(gemini 웹)은 항상 fallback이 대신한다.
- 대화형 세션에서는 Claude 세션이 neon을 대신하고, carbon·hydrogen 일은 Opus·Sonnet 하위 에이전트에 브리프로 맡긴다.

## Claude API → Claude Code 전환
- `scripts/llm.py`의 `call_json`·`call_text`·`call_research`는 API 키가 없거나(패키지 없음 포함) 인증 실패(401),
  결제·권한 거부(402·403), 한도(429), 크레딧·결제 한도 문구가 든 400이면 같은 요청을 로컬 Claude Code(구독 로그인)로 보낸다.
  그 밖의 400, 거절, max_tokens 잘림은 전환하지 않는다. 한 번 전환하면 그 프로세스 동안 API를 다시 부르지 않는다.
- 설정은 `config/routing.json`의 `claude_code_fallback`(enabled·binary·timeout_sec·max_turns), 실행은 `scripts/llm_fallback.py`.
  모델은 같은 `model_for(역할)`이고, effort·max_tokens는 API에서만 쓴다.
- Claude Code 하위 프로세스에서는 `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN`을 지운다(남으면 소진된 키를 쓴다).
- 사용 PC에서 `claude`가 설치·로그인(`/login`)되어 있어야 한다. 구독 사용량까지 소진되면 한도가 풀릴 때까지 기다린다.

## 공통 원칙
- 결과를 검증하는 비용이 직접 하는 비용보다 작을 때만 아래로 넘긴다.
- 넘길 때는 입력, 출력 형식, 완료 기준을 한 번에 적을 수 있어야 한다.
- 판단은 위에 두고, 실행만 아래로 넘긴다.
- 되돌리기 어렵거나 실패 비용이 큰 작업은 위 모델이 직접 하거나 최종 확인한다.
- 아래 모델이 같은 작업에 두 번 실패하면 한 단계 위로 올린다.

## neon이 쥐는 것
- 목표와 범위 정의, 전체 설계, 작업 분해
- 정답이 없는 판단과 트레이드오프 결정
- 최종 통합과 최종 검수
- 규칙 문서의 수정

## carbon → hydrogen 위임 기준
- 설계가 끝나고 구현이나 작성만 남은 작업
- 범위가 파일 1~2개 또는 한 단계 디렉토리 안에 갇힌 작업
- 예시나 템플릿대로 하면 되는 작업
- 결과를 테스트나 체크리스트로 기계적으로 확인할 수 있는 작업

## hydrogen → gemini 위임 기준
- 맥락을 한 페이지 이내의 고정 브리프로 만들 수 있는 작업
- 작업 중 파일 확인이나 추가 질문이 필요 없는 작업
- 초안, 요약, 형식 변환, 자료 가공, 자료 조사, 이미지 제작, 단순 편집, 작은 코드 재작성
- 틀려도 다시 시키면 되는 작업
- 브라우저 조작 비용보다 작업량이 충분히 큰 작업

## gemini 웹 설정
- Gemini 웹을 쓸 때는 Gemini 화면에서 모드를 **Task mode**, 모델을 **Neon**으로 고른다. 설정값 정본은 `config/routing.json` roles.gemini.web.
- 이 Neon은 Gemini 쪽 모델 이름이다. 조작하는 Claude 세션의 neon 역할과는 별개다.
- 화면에 해당 모드·모델이 없으면 작업을 멈추고 사용자에게 알린다.

## gemini 영상 분석 위임
- 영상 분석을 맡길 때는 명확하고 구체적인 지시서와 MP4로 추출한 영상 파일을 함께 준다. 링크만 주거나 지시서 없이 맡기지 않는다.
- 지시서 정본은 `prompts/briefs/video-analysis.md`다. 새 분석 항목이 필요하거나 결과가 반복해서 어긋나면 지시서를 고치고, 고칠 내용은 필요하면 사용자와 검토한 뒤 반영한다.
- MP4는 `download/`(yt-dlp)로 받은 원본을 쓰고, Gemini 결과는 `python -m analyze.pipeline run ... --route gemini_web --draft`로 병합해 로컬 도구 결과와 대조 검수한다.

## 개발 작업의 gemini 단계적 위임
개발 작업에서도 Gemini 웹을 최대한 쓰고, 결과가 안정되면 다음 단계로 범위를 넓힌다. 단계 전환은 neon이 판단하고 이 문서 changelog에 기록한다.
1. **1단계(현재)**: 자료 조사, 라이브러리·라이선스 비교, 문서 초안·요약, 형식 변환, 테스트 입력 데이터·예시 생성.
2. **2단계**: 고정 브리프 기반 단일 함수·작은 모듈 초안, 테스트 케이스 초안, 리팩터링 제안. 결과 코드는 carbon/hydrogen이 붙여 넣고 테스트로 검수한다.
3. **3단계**: 한 디렉토리 안의 기능 구현 초안(설계·인터페이스는 neon이 브리프로 고정). 검수·통합·커밋은 Claude 쪽이 한다.
- 어느 단계든 비밀값·내부 민감 자료는 넣지 않고, 저장소 전체를 붙여 넣지 않는다(필요한 파일·인터페이스만 발췌).
- 위임한 작업과 결과 품질(그대로 쓴 비율, 고친 양)을 PR 본문에 한 줄 남겨 단계 전환 근거로 쓴다.

## gemini 금지
- 민감한 데이터나 내부 자료가 포함된 작업
- 결과를 검수 없이 최종본으로 쓰는 작업
- 몇 줄짜리 작업

## 브리프
- 브리프는 `prompts/briefs/<작업 유형>.md`에 정본으로 두고 재사용한다.
- 같은 유형의 작업에 새 브리프를 만들지 않고 기존 브리프를 고친다.

## changelog
- v6 (2026-12-08): 개발 작업 Gemini 단계적 위임(1~3단계, 현재 1단계) 추가(#69)
- v5 (2026-12-08): Gemini 웹 설정(모드 Task mode, 모델 Neon) 추가(#66)
- v4 (2026-12-08): Gemini 영상 분석 위임 규칙(지시서 + MP4, 지시서는 필요 시 사용자 검토) 추가(#63)
- v3 (2026-12-08): Claude API 한도 소진 시 Claude Code(구독) 자동 전환 추가(#42)
- v2 (2026-12-08): Antigravity 폴백 규칙과 config/routing.json 추가(T-01)
- v1 (2026-12-07): 최초 작성
