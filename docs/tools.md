---
id: tools
version: 2
updated: 2026-12-08
owner: neon
---

# 사용 도구

> 예시이며 수정할 수 있다. 도구 추가와 교체는 neon이 결정하고 changelog에 기록한다.

| 단계 | 도구 | 주소 | 용도 |
|---|---|---|---|
| 기반 | FFmpeg | github.com/FFmpeg/FFmpeg | 변환, 자르기, 합치기, 크롭, 합성 |
| download | yt-dlp | github.com/yt-dlp/yt-dlp | mp4, 자막, 메타데이터 다운로드 |
| analyze | WhisperX | github.com/m-bain/whisperX | 단어 단위 타임스탬프 대본, 화자 구분 |
| analyze | PySceneDetect | github.com/Breakthrough/PySceneDetect | 컷 전환 감지, 장면 분할 |
| analyze | Qwen3-VL | github.com/QwenLM/Qwen3-VL | 화면 내용 이해 |
| analyze (선택) | Demucs | github.com/facebookresearch/demucs | BGM, 효과음 분리 |
| script / render | OpenMontage | github.com/calesthio/OpenMontage | 에이전트 기반 제작 파이프라인 |
| render | MoneyPrinterTurbo | github.com/harry0703/MoneyPrinterTurbo | 주제 기반 쇼츠 자동 생성 |
| render | autoclip | github.com/zhouxiaoka/autoclip | 긴 영상에서 하이라이트 추출 |
| render | OpenChatCut | github.com/0xsline/OpenChatCut | MCP 기반 타임라인 편집 |
| render | 자체 TTS (개발 예정, T-12) | — | 레퍼런스에서 추출한 음성으로 만드는 자체 음성 합성 |
| download | YouTube Data API v3 | — | 레퍼런스 쇼츠·채널 수집(`download/collector.py`) |
| 공통 | Claude API | — | 메인 오케스트레이터, 모델은 `config/routing.json` |
| 업로드 | Playwright + Chrome | — | 유튜브 업로드·고정댓글·성과 수집(`skills/youtube-publisher/`) |

## 규칙
- 같은 역할의 도구는 하나만 기본으로 둔다. 비교가 필요하면 기존 도구를 대체하는지 neon이 결정한다.
- 라이선스가 AGPL인 도구(OpenMontage, OpenChatCut)는 수정본을 외부 서비스로 배포할 때 소스 공개 의무를 확인한다.

## changelog
- v2 (2026-12-08): 자체 TTS, YouTube Data API, Claude API, 업로드 도구 추가(T-01)
- v1 (2026-12-07): 최초 작성
