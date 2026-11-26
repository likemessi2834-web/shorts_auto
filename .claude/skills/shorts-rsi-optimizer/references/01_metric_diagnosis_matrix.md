# 유튜브 스튜디오 지표 진단 매트릭스

`data/shorts_db.sqlite` (`performance_metrics`) 수집 컬럼 기준:

| 지표 신호 (`age_h >= 48` 기준) | 진단 원인 | 패치 대상 파일 |
|---|---|---|
| **계속 시청함 < 55%** | 1~3초 훅 실패 또는 첫 화면 AI 양산형 티 | `scripts/gate1_rule_check.py` (금지 훅 패턴 추가) + `shorts-director/common/02_hook_bank_50.md` |
| **계속 시청함 >= 65%인데 조회수 2,000 미만 정체** | 중반부 리후킹 실패(이탈) 또는 호흡 늘어짐 | `shorts-qa-critic/references/01_hard_kill_switches.md` (중반 이탈 패턴 추가) |
| **조회수 1,000+인데 좋아요 < 0.5%, 댓글 0개** | 저각성 소재 유입 또는 감정선·CTA 부재 | `shorts-scout/references/02_proof_and_arousal_gate.md` (소재 차단 기준 강화) |
| **조회수 50 미만 급락** | 중복 콘텐츠 억제 또는 메타데이터 문제 | 중복 업로드 여부 및 원본 소스 저작권/재사용 체크 |
| **계속 시청함 >= 70% AND 조회수 10,000+ 돌파** | **자체 채널 검증 성공 패턴 (Positive Signal)** | 해당 대본을 `shorts-director/structures/`에 골드 예시로 역수입 (남의 예시 대체) |
