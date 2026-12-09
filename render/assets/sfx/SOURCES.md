# 효과음 출처·라이선스

지금 `render/sfx.py`는 효과음을 합성해서 쓴다. 실제 녹음 효과음 파일을 이 폴더에 넣을 때는 아래 출처에서만 받고, 맨 아래 '받은 파일' 표에 한 줄씩 적는다.

- 조사: 2026-12-09, Gemini 웹(Task mode, Neon) → 검수: Claude가 각 사이트 라이선스 페이지를 직접 열어 확인 (#79)
- 아래는 요약이다. 파일을 받을 때 그 파일 페이지의 라이선스 표시를 한 번 더 본다.

## 출처 후보

| 이름 | URL | 라이선스 | 소리 종류 | 가입 | 일괄 다운로드 | 확인 결과 |
|---|---|---|---|---|---|---|
| BigSoundBank | https://bigsoundbank.com | **CC0 1.0** (퍼블릭 도메인) | click·pop·bubble·zip·impact·생활·폴리 | 개별 다운로드는 불필요, 인증서 발급은 무료 계정 | 미확인 | 확인됨 — 상업 사용 제한 없음. 'Free and royalty-free' 표시 소리는 Content ID 미등록. 클레임 시 서명 인증서(무료 계정 즐겨찾기 → My account) 발급 가능 |
| Kenney | https://kenney.nl/assets (Interface Sounds 등) | **CC0 1.0** | click·pop·알림음·메뉴 전환·impact(UI 특화) | 불필요 | 가능(팩 ZIP) | 확인됨 — Interface Sounds 페이지 'CC0 License, 100 assets'. whoosh·riser는 적음 |
| Freesound | https://freesound.org | 파일마다 다름 → **CC0 필터로만** | 거의 모든 종류 | 필요(로그인) | 가능(Pack) | 확인됨 — FAQ: 다운로드에 로그인 필요. CC BY·비상업 파일이 섞여 있음 |
| 99Sounds | https://99sounds.org | 자체 무료(로열티 프리) | whoosh/swoosh 전환·riser·impact·glitch·foley | 불필요 | 가능(팩 ZIP) | 확인됨 — 상업·유튜브 사용 가능, 출처표기 의무 없음. 단독 재배포 금지, 노이즈·수면 앱 제작 금지 |
| Sonniss GDC 번들 | https://sonniss.com/gameaudiogdc | 자체 무료(로열티 프리) | whoosh·impact·foley·UI·시네마틱 | 불필요 | 가능(연도별 대용량 ZIP) | 확인됨 — 상업 가능, 출처표기 불필요, 미디어 제작 용도 한정, AI/ML 학습 금지. 2015~2024 합계 약 200GB라 필요한 파트만 받기 |
| Mixkit | https://mixkit.co/free-sound-effects | 자체 무료(Mixkit Sound Effects Free License) | whoosh·swoosh·pop·ding·riser·click·impact·bubble | 불필요 | 불가(개별) | 일부 확인 — 유튜브·SNS·광고·상업 사용 가능, 단독 재배포 금지. 출처표기 불필요 문구는 라이선스 창에서 못 봄 |
| Pixabay | https://pixabay.com/sound-effects | 자체 무료(Pixabay Content License) | whoosh·click·pop·ding·impact·환경음 | 미확인 | 불가(개별) | 확인됨 — 무료·출처표기 불필요·수정 가능. 단독 판매·배포 금지, 상표가 든 콘텐츠 상업 사용 금지 |

## 우선순위
1. BigSoundBank — CC0 + Content ID 미등록 + 클레임 대응 인증서
2. Kenney — UI 계열(click·pop) 팩
3. 99Sounds — 전환(whoosh·riser·impact), 부족하면 Sonniss 번들 일부
4. 개별 보충: Mixkit·Pixabay, Freesound는 CC0 필터로만

## 받은 파일

| 파일 | 출처 | 원본 URL | 라이선스 | 받은 날 |
|---|---|---|---|---|
