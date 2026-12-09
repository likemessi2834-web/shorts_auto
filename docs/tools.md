---
id: tools
version: 4
updated: 2026-12-09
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
| render (TTS 기본) | GPT-SoVITS | github.com/RVC-Boss/GPT-SoVITS | 로컬 api_v2 서버, 한국어 보이스 클로닝(코드 MIT, 공식 v2 사전학습 가중치 lj1995/GPT-SoVITS MIT), `render/engines.py` |
| render (TTS 2순위) | CosyVoice2 | github.com/FunAudioLLM/CosyVoice | 한국어 제로샷 보이스 클로닝(Apache-2.0). CPU에서 느림(RTF 28~95) |
| download | YouTube Data API v3 | — | 레퍼런스 쇼츠·채널 수집(`download/collector.py`) |
| 공통 | Claude API | — | 메인 오케스트레이터, 모델은 `config/routing.json` |
| 업로드 | Playwright + Chrome | — | 유튜브 업로드·고정댓글·성과 수집(`skills/youtube-publisher/`) |

## 규칙
- 같은 역할의 도구는 하나만 기본으로 둔다. 비교가 필요하면 기존 도구를 대체하는지 neon이 결정한다.
- 라이선스가 AGPL인 도구(OpenMontage, OpenChatCut)는 수정본을 외부 서비스로 배포할 때 소스 공개 의무를 확인한다.
- 자체 TTS(T-12)는 엔진 어댑터 하나(`render/engines.py`)로 감싸고 기본 엔진은 `config/tts.json`에서 고른다. 보이스 등록은 `python -m render.voices`, 합성은 `python -m render.tts`.
- F5-TTS(가중치 CC-BY-NC), XTTS v2(CPML)는 비상업 라이선스라 TTS 후보에서 제외한다.

## TTS 설치 (Windows, GPU 없음)
- 두 엔진 모두 저장소 밖 `C:\Users\korea\tools`에 clone하고 각자 Python 3.10 가상환경(.venv, torch CPU)을 쓴다.
- GPT-SoVITS: `GPT_SoVITS/configs/tts_infer.yaml`의 custom device를 cpu로 둔다. C++ 컴파일러(MSVC)가 없어 jieba_fast·eunjeon 대신 jieba·python-mecab-ko를 venv 안 shim으로 쓴다. 합성 전에 GPT-SoVITS 폴더에서 `.venv\Scripts\python api_v2.py -a 127.0.0.1 -p 9880`을 켜 둔다. 점검: `python -m render.tts doctor`.
- GPT-SoVITS 참조 음성은 3~10초만 받는다. 보이스 등록 때 32kHz 참조(`ref_32000.wav`)를 만든다(`--engine gpt_sovits` 또는 기본값).
- CosyVoice2: 환경변수 `TTS_COSYVOICE_DIR`, 합성은 그 venv의 python으로 `python -m render.tts say --engine cosyvoice2 ...`.
- WhisperX·Demucs는 시스템 Python 3.12에 `pip install -r analyze/requirements.txt`(torch 2.8 CPU). torch 2.6+의 VAD 로딩 오류는 `analyze/transcribe.py`가 처리한다(#77).

## changelog
- v4 (2026-12-09): 기본 TTS를 GPT-SoVITS로 교체(A/B 청취·CPU 속도), Windows CPU 설치법 추가(#89)
- v3 (2026-12-08): 자체 TTS 행을 CosyVoice2(기본)·GPT-SoVITS(2순위) 어댑터로 교체, F5-TTS·XTTS v2 라이선스 제외 명시(T-12, #47)
- v2 (2026-12-08): 자체 TTS, YouTube Data API, Claude API, 업로드 도구 추가(T-01)
- v1 (2026-12-07): 최초 작성
