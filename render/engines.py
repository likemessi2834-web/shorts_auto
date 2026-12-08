"""로컬 보이스 클로닝 TTS 엔진 어댑터 (T-12, #47).

공통 형태(Engine):
  available() -> (bool, reason)
  synthesize(text, voice_profile, out_wav, *, speed=1.0, **opts) -> out_wav 경로 (엔진 원래 샘플레이트)
voice_profile = render.common.load_profile() 결과(ref_text, ref_sample_rate, dir ...).

엔진 (설정: config/tts.json engines.*, 라이선스·설치: docs/tools.md):
  cosyvoice2  기본. CosyVoice2 Python API 제로샷(참조 WAV + 참조 대본). 첫 합성 때 모델을 올리고 재사용.
  gpt_sovits  2순위. 같은 PC에서 띄운 api_v2.py 서버의 POST /tts 호출.
"""

import inspect
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

from analyze.common import missing_modules

from .common import ToolError, atomic_output, engine_settings, ref_wav, resolve_path, setting


class Engine:
    name = ""

    def __init__(self, **overrides):
        self.cfg = dict(engine_settings(self.name), **{k: v for k, v in overrides.items() if v is not None})

    @property
    def ref_sample_rate(self):
        return int(self.cfg.get("ref_sample_rate", 16000))

    def available(self):  # pragma: no cover - 하위 클래스가 구현
        raise NotImplementedError

    def synthesize(self, text, voice_profile, out_wav, *, speed=1.0, **opts):  # pragma: no cover
        raise NotImplementedError

    def _prompt(self, voice_profile):
        text = (voice_profile.get("ref_text") or "").strip()
        if not text:
            raise ToolError(f"보이스 {voice_profile.get('id')}에 참조 대본(ref_text)이 없음 → 다시 등록")
        return ref_wav(voice_profile, self.ref_sample_rate), text


class CosyVoice2Engine(Engine):
    name = "cosyvoice2"

    def __init__(self, **overrides):
        super().__init__(**overrides)
        self._model = None

    def _repo_dir(self):
        return resolve_path(os.environ.get("TTS_COSYVOICE_DIR") or self.cfg.get("repo_dir"))

    def model_dir(self):
        model = os.environ.get("TTS_COSYVOICE_MODEL") or self.cfg.get("model_dir")
        return resolve_path(model, self._repo_dir() or resolve_path("."))

    def _ensure_path(self):
        """CosyVoice는 pip 패키지가 아니라 저장소 clone → repo와 third_party/Matcha-TTS를 sys.path에 넣는다."""
        repo = self._repo_dir()
        if repo and repo.is_dir():
            for p in (repo / "third_party" / "Matcha-TTS", repo):
                if p.is_dir() and str(p) not in sys.path:
                    sys.path.insert(0, str(p))

    def available(self):
        self._ensure_path()
        missing = missing_modules("cosyvoice", "torch")
        if missing:
            return False, (f"{', '.join(missing)} 없음 → CosyVoice clone 후 TTS_COSYVOICE_DIR 또는 "
                           "config/tts.json engines.cosyvoice2.repo_dir 지정 (docs/tools.md)")
        model = self.model_dir()
        if not model or not (model / "cosyvoice2.yaml").is_file():
            return False, f"모델 폴더 없음: {model} ({self.cfg.get('model_id')} 다운로드)"
        return True, f"CosyVoice2 {model.name}"

    def _load(self):
        if self._model is None:
            self._ensure_path()
            from cosyvoice.cli.cosyvoice import CosyVoice2  # 무거운 import (torch)
            self._model = CosyVoice2(str(self.model_dir()), **(self.cfg.get("load_options") or {}))
        return self._model

    def synthesize(self, text, voice_profile, out_wav, *, speed=1.0, **opts):
        ref, prompt_text = self._prompt(voice_profile)
        model = self._load()
        fn = model.inference_zero_shot
        params = inspect.signature(fn).parameters
        if "prompt_wav" in params:  # 최신 CosyVoice: 경로를 받아 안에서 16k로 읽는다
            prompt = str(ref)
        else:  # 구버전: prompt_speech_16k 텐서
            from cosyvoice.utils.file_utils import load_wav
            prompt = load_wav(str(ref), 16000)
        kwargs = dict(self.cfg.get("infer_options") or {}, **opts)
        kwargs = {k: v for k, v in kwargs.items() if k in params}
        chunks = [item["tts_speech"] for item in fn(text, prompt_text, prompt, stream=False,
                                                     speed=float(speed), **kwargs)]
        if not chunks:
            raise ToolError("CosyVoice2 출력 없음")
        write_float_wav(out_wav, chunks, int(model.sample_rate))
        return Path(out_wav)


def write_float_wav(out_wav, chunks, sample_rate):
    """[-1, 1] float 텐서/배열 조각들 → PCM16 모노 WAV (원자적)."""
    import numpy as np  # torch 설치 환경에는 늘 있다

    data = np.concatenate([np.asarray(_to_numpy(c), dtype=np.float32).reshape(-1) for c in chunks])
    pcm = (np.clip(data, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    with atomic_output(out_wav) as tmp:
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sample_rate)
            w.writeframes(pcm)


def _to_numpy(x):
    if hasattr(x, "detach"):
        x = x.detach()
    if hasattr(x, "cpu"):
        x = x.cpu()
    return x.numpy() if hasattr(x, "numpy") else x


def _http(req, timeout):
    """로컬 서버는 시스템 프록시를 거치지 않는다."""
    host = urllib.parse.urlparse(req.full_url).hostname or ""
    handlers = [urllib.request.ProxyHandler({})] if host in ("127.0.0.1", "localhost", "::1") else []
    return urllib.request.build_opener(*handlers).open(req, timeout=timeout)


class GptSovitsEngine(Engine):
    name = "gpt_sovits"

    def base_url(self):
        return str(os.environ.get("TTS_GPT_SOVITS_URL") or self.cfg.get("base_url")).rstrip("/")

    def available(self):
        try:
            with _http(urllib.request.Request(self.base_url() + "/docs"), timeout=3):
                pass
        except urllib.error.HTTPError:
            pass  # 응답이 왔으면 서버는 떠 있다
        except (urllib.error.URLError, OSError) as e:
            return False, (f"서버 연결 안 됨({self.base_url()}): {getattr(e, 'reason', e)} → "
                           "GPT-SoVITS 폴더에서 python api_v2.py -a 127.0.0.1 -p 9880 실행")
        return True, f"GPT-SoVITS api_v2 {self.base_url()}"

    def build_request(self, text, voice_profile, *, speed=1.0, **opts):
        ref, prompt_text = self._prompt(voice_profile)
        dur = float(voice_profile.get("segment", {}).get("duration", 0) or 0)
        lo, hi = float(self.cfg.get("min_ref_sec", 3)), float(self.cfg.get("max_ref_sec", 10))
        if dur and not lo <= dur <= hi:
            raise ToolError(f"GPT-SoVITS 참조 음성은 {lo:g}~{hi:g}초만 받음(현재 {dur:g}초) → "
                            f"python -m render.voices register ... --max-sec {hi:g} 로 다시 등록")
        payload = dict(self.cfg.get("request") or {})
        payload.update(text=text, text_lang=self.cfg.get("text_lang", "ko"),
                       ref_audio_path=str(Path(ref).resolve()), prompt_text=prompt_text,
                       prompt_lang=self.cfg.get("prompt_lang", "ko"), speed_factor=float(speed))
        payload.update(opts)
        return urllib.request.Request(self.base_url() + "/tts", data=json.dumps(payload).encode("utf-8"),
                                      headers={"Content-Type": "application/json"}, method="POST")

    def synthesize(self, text, voice_profile, out_wav, *, speed=1.0, **opts):
        req = self.build_request(text, voice_profile, speed=speed, **opts)
        try:
            with _http(req, timeout=float(self.cfg.get("timeout_sec", 300))) as resp:
                body = resp.read()
        except urllib.error.HTTPError as e:
            raise ToolError(f"GPT-SoVITS {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e
        except (urllib.error.URLError, OSError) as e:
            raise ToolError(f"GPT-SoVITS 서버 연결 실패: {getattr(e, 'reason', e)}") from e
        if not body.startswith(b"RIFF"):
            raise ToolError(f"GPT-SoVITS 응답이 WAV가 아님: {body[:200]!r}")
        with atomic_output(out_wav) as tmp:
            tmp.write_bytes(body)
        return Path(out_wav)


ENGINES = {"cosyvoice2": CosyVoice2Engine, "gpt_sovits": GptSovitsEngine}


def engine_name(name=None):
    name = setting(None, "default_engine", name, "TTS_ENGINE")
    if name not in ENGINES:
        raise ValueError(f"알 수 없는 엔진: {name} (가능: {', '.join(ENGINES)})")
    return name


def get_engine(name=None, **overrides):
    return ENGINES[engine_name(name)](**overrides)


def check_all():
    """[(이름, ok, reason)] — doctor용."""
    out = []
    for name, cls in ENGINES.items():
        try:
            ok, reason = cls().available()
        except Exception as e:  # noqa: BLE001 - 진단은 어떤 실패든 보고만 한다
            ok, reason = False, f"확인 실패: {e}"
        out.append((name, ok, reason))
    return out
