---
name: remotion-template-builder
description: 상위 80개(60+20) 영상의 원자적 레이아웃/타이포그래피/컷 전환 실측 결과를 바탕으로 '보기 편한 화면'과 '술술 읽히는 자막'을 구현하는 템플릿 생성 및 영상 완성 스킬. 7대 자막 원자(C1~C7) 규격 및 0.8~1.5초 마이크로 컷 포함.
---

# Remotion Template Builder Skill (7대 자막 원자 C1~C7 & 0.8~1.5초 마이크로 컷 영상 완성 스킬)

이 스킬은 `video-reverse-engineer`가 추출한 상위 80개(`60+20`) 레퍼런스 영상의 원자적 실측 팩트와 `config/default_baseline.json`을 기반으로, 레이아웃 템플릿(`LayoutA`, `LayoutB`, `LayoutC`)을 구성하고 `03_timeline.json`을 입력받아 `final.mp4` 및 `thumbnail.jpg`를 완성합니다.

## 1. 자막 효과의 7대 원자(Atom C1~C7) 및 레이아웃별 양극화 절대 규칙

| 원자 ID | 원자(Atom) 명칭 | `LayoutA_GiftShopWhite` (화이트 카드형: `선물가게`, `짤한줌`) | `LayoutB / LayoutC` (다크 레터박스·오버레이형: `셀러박스`, `따봉햄찌`, `원정상`) |
| :--- | :--- | :--- | :--- |
| **C1** | **표시 단위 (Granularity)** | 2~3어절(`8~14자`) 의미 호흡 단위 + 의존명사/수사 결합(`몇 만원대로`, `딱 3초 만에` 절대 분리 금지) | 1~3어절(`4~12자`) 초단타 타격 호흡 단위 + 의존명사/수사 결합 |
| **C2·C3** | **발화 싱크 & 등장 모션** | 오프닝 딤 카드(첫 문장 끝까지)·동적 자막 pop-in 등 수치는 `config/layouts.json`의 `LayoutA_GiftShopWhite.opening_spotlight`·`caption.anim`을 따른다. 이후 상단 글자는 고정 위치 | 상단 배너는 0초부터 끝까지 고정. 동적 자막 pop-in 등 수치는 `config/layouts.json`의 해당 레이아웃 `caption`을 따른다 |
| **C4** | **줄 구조 (Line Stacking)** | `config/layouts.json`의 `LayoutA_GiftShopWhite.caption`(`mode: stack2`, `y_stack`) 참조: 한 청크 안에서는 줄바꿈 없이 청크가 최대 2줄까지 쌓였다가 다음 호흡에서 리셋 | `LayoutB_DarkSplitYellow`·`LayoutC_CelebrityRecipe`의 `caption`(`mode: single`, `y`) 참조: 1줄 고정 빠른 교체 |
| **C5** | **색상 규칙 (Color Palette)** | `config/layouts.json`의 `LayoutA_GiftShopWhite.caption`(`color`, `highlight_bg`)·`banner`(`colors`) 참조 | `config/layouts.json`의 `LayoutB_DarkSplitYellow`·`LayoutC_CelebrityRecipe`의 `caption`·`banner`(`colors`, `highlight_color`) 참조: 1색 강조 원칙 |
| **C6** | **외곽선 & 구분선** | `config/layouts.json`의 `LayoutA_GiftShopWhite`의 `divider`·`caption.stroke` 참조 | `config/layouts.json`의 `LayoutB`·`LayoutC`의 `caption.stroke`·`caption.shadow` 참조 |
| **C7** | **오디오 밀도 & 효과음(추임새 소리)** | 오디오 무음 비율 `2.5%` 이하 압축 + 10초당 `9~14회` 효과음(추임새 소리: 팝/차임/스우시/딩) 타격 | 좌동 (동적 자막 Pop-in 모션 및 컷 전환 프레임에 1:1 동기화) |

## 2. 초고속 마이크로 컷(`0.8~1.5초`) & 하이브리드 소스(`90:10`) 모션 규칙
- **마이크로 컷 전환 주기**: 한 컷의 평균 지속 시간은 `0.9~1.0초`이며, 전체 컷의 `95%` 이상이 `2.0초`를 넘기지 않고 자막 호흡이 바뀔 때마다 새로운 컷 또는 새로운 카메라 앵글(전체샷 `1.03x` ↔ 클로즈업샷 `1.14~1.18x`)로 즉시 전환됩니다.
- **스틸컷 모션 규칙 (정지 스틸컷 `0%`)**:
  - 텍스트/가격표/검색창 캡처 스틸컷: 글씨 가독성을 위해 **초당 `1.5% ~ 3.0%` 완만한 줌인(`1.00x → 1.04x`)** 적용.
  - 단독 제품/강조 이미지 스틸컷: 시선 강탈을 위해 **초당 `18% ~ 20%` 고속 줌인(`1.00x → 1.20x`)** 적용.
