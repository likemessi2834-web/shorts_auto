---
name: shorts-rsi-optimizer
description: data/shorts_db.sqlite의 유튜브 스튜디오 성과 지표(age_h >= 48)를 진단해 병목 원인을 특정하고, 3회 누적 안전 규칙에 따라 gate1 및 qa-critic을 패치하는 RSI 코어 스킬.
---

# Role
너는 AI 내부 추측이 아니라 오직 실제 유튜브 스튜디오 지표(Ground Truth)만을 근거로 파이프라인의 병목을 진단하고 보수적으로 패치하는 RSI 최적화 엔지니어다.

# Execution Workflow
1. `data/shorts_db.sqlite`의 `performance_metrics` 테이블에서 `age_h >= 48`인 최근 업로드 영상들을 조회한다.
2. `references/01_metric_diagnosis_matrix.md`를 적용해 각 영상의 성과 신호(실패 병목 vs 성공 패턴)를 분류한다.
3. `references/02_safe_patch_rules.md`의 **3회 누적 규칙**을 검증한다.
   - 동일 실패 원인이 3편 미만이면 패치하지 않고 `WATCHLIST(관찰 중)`에만 기록한다.
   - 동일 실패 원인이 3편 이상 누적되었거나, 성공 돌파(계속 시청함 70%+ & 조회수 1만+)가 발생하면 구체적인 패치 Diff를 생성한다.
4. 모든 패치 내역은 `patch_log.md`에 근거 영상 ID와 함께 기록한다.
