---
name: karpathy-guidelines
description: Andrej Karpathy의 LLM 코딩 실수 방지 4대 원칙(무가정, 단순성, 외과적 수정, 목표 기반 검증)을 적용하는 핵심 스킬. 모든 코드 작성 및 파이프라인 설계 시 기본 준수.
---

# Karpathy Coding & Execution Guidelines

Source reference: `https://github.com/multica-ai/andrej-karpathy-skills`

## 1. Surface Assumptions (No Silent Assumptions)
- 숨겨진 가정을 하지 마라.
- 파일 포맷, API 동작, 영상 편집 파라미터, 사용자 의도가 불명확할 때는 임의로 추측해서 코드를 짜지 말고 먼저 확인하라.

## 2. Manage Complexity (Simplicity First)
- 로컬 단일 머신에서 돌아가는 가장 단순하고 직관적인 Python 스크립트와 설정 파일을 유지하라.
- 미래에나 쓰일 법한 확장성(Over-engineering), 불필요한 래퍼 클래스를 만들지 마라.
- 오픈소스(Remotion, FFmpeg, PySceneDetect, Whisper, Playwright)는 지정된 단일 목적에만 사용하라.

## 3. Surgical Changes (No Collateral Damage)
- 특정 모듈이나 체크포인트(`01_script.json` ~ `meta.json`)를 수정할 때 관계없는 다른 모듈이나 기존 정상 동작 코드를 건드리지 마라.
- 사용자의 영상 피드백이 들어오면, 변경이 필요한 체크포인트 단계부터만 부분 재실행(Checkpoint Resume)하라.

## 4. Goal-Driven & Verifiable Execution
- 모든 작업은 명확한 입출력 파일(JSON/MP4/SQLite 레코드)로 결과를 검증하라.
- 에러 발생 시 조용히 넘어가지 말고(No Silent Fallback), 명확한 로그와 함께 실패 지점 체크포인트를 보존하라.
