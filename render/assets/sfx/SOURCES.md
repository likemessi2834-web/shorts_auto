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
| `media/sfx_cache/whoosh_48000.wav` | BigSoundBank "Whoosh #4" | https://bigsoundbank.com/whoosh-4-s1796.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/pop_48000.wav` | BigSoundBank "Champagne cork #1" | https://bigsoundbank.com/champagne-cork-s0211.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/sound_cut_music_drop_48000.wav` | BigSoundBank "Punch #1" | https://bigsoundbank.com/punch-s0105.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/crunch_48000.wav` | BigSoundBank "Eating potato chips #1" | https://bigsoundbank.com/eating-potato-chips-s1430.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/asmr_water_engine_48000.wav` | BigSoundBank "Water bubbles" | https://bigsoundbank.com/water-bubbles-s0150.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/explosion_red_caption_48000.wav` | BigSoundBank "Explosion #1" | https://bigsoundbank.com/explosion-s1807.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/carbonation_sound_48000.wav` | BigSoundBank "Can of soda (opening)" | https://bigsoundbank.com/can-of-soda-opening-s0116.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/knife_chop_48000.wav` | BigSoundBank "Cutting board, zucchini #1" | https://bigsoundbank.com/cutting-board-zucchini-s2068.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/click_48000.wav` | BigSoundBank "Raspberry Mouse, single click" | https://bigsoundbank.com/raspberry-mouse-single-s1735.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/point_sfx_contextual_48000.wav` | BigSoundBank "Raspberry Mouse, single click" | https://bigsoundbank.com/raspberry-mouse-single-s1735.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_cache/ding_48000.wav` | BigSoundBank "Small Bell #1" | https://bigsoundbank.com/small-bell-s0292.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |

- 원본은 `media/downloads/sfx_cc0/`(git 제외)에 그대로 두고, 48kHz 모노로 바꾼 뒤 가장 센 지점 앞에서 잘라 최대 진폭 0.8로 맞췄다(#81).
- `riser`·`audio_swell`은 아직 합성음이다. 후보는 Freesound CC0 "Riser sound effect short"(https://freesound.org/people/syntheffects/sounds/685256/)인데, 다운로드에 로그인이 필요하다.
- 주의: `python -m render.mixer sfx-preview`는 기본 출력이 `media/sfx_cache/`라서 받은 파일을 합성음으로 덮어쓴다. 받은 파일을 넣은 뒤에는 `--out`으로 다른 폴더를 주고 돌린다.
| `media/sfx_cache/riser_48000.wav` | Mixkit "Cinematic trailer riser" (sfx 790, 2.6초) | https://mixkit.co/free-sound-effects/riser/ | Mixkit Sound Effects Free License (상업·유튜브 가능, 단독 재배포 금지) | 2026-12-09 |
| `media/sfx_alt/whoosh_b_48000.wav` | BigSoundBank "Whoosh #3" | https://bigsoundbank.com/whoosh-3-s1795.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_alt/pop_b_48000.wav` | BigSoundBank "Bubbles Burst" 1.48~1.78초 한 번만 잘라 씀 | https://bigsoundbank.com/bubbles-burst-s1074.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_alt/ding_b_48000.wav` | BigSoundBank "Microwave Bell" | https://bigsoundbank.com/microwave-bell-s1631.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |
| `media/sfx_alt/click_b_48000.wav` | BigSoundBank "Apple Magic Mouse, Single Click" | https://bigsoundbank.com/apple-magic-mouse-single-click-s1742.html | CC0 1.0 (Free and royalty-free) | 2026-12-09 |

`media/sfx_alt/`는 같은 종류의 두 번째 소리(후보)다. 믹서는 아직 `sfx_cache/<id>_48000.wav` 하나만 쓴다 — 들어 보고 더 나은 쪽을 `sfx_cache`로 복사하면 바로 적용된다. 바꾸기 전 합성 riser는 `media/downloads/sfx_bgm_1209/riser_synthetic_backup_48000.wav`에 남겨 둠. 원본 파일 전부 `media/downloads/sfx_bgm_1209/`.
