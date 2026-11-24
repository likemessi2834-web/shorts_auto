"""
Step 3 - Module B2: Contextual SFX & Background Rhythm Synthesizer (`src/sfx_engine.py`)
Implements Top 30 learned SFX & Audio Mixing rules (`DISC-06`):
- Automatically detects 5 narrative contexts from `02_words.json` aligned captions:
  1. `hook_open` (0.0s): Crisp Pop/Snap transient (`-11dB`)
  2. `light_on_reveal` (at chunk 1 start ~1.2s when Dark Spotlight switches to White): Bright Chime/Click (`-12dB`)
  3. `pivot_whoosh` (Stage 2 transition / '하지만', '알고 보니'): Fast Whoosh sweep (`-10dB`)
  4. `proof_ding` (Stage 3 core proof / numbers like '3초', '수만 명'): Clean Bell/Ding (`-12dB`)
  5. `landing_pop` (Stage 4 final punchline / 'ㅋㅋ', 'ㄷㄷ'): Double Pop (`-11dB`)
- Synthesizes clean 44.1kHz PCM waveforms + subtle background rhythm pulse (-22dB ducked) and mixes with `02_audio.wav`.
"""

import math
import wave
from pathlib import Path
from typing import Any, Dict, List
import numpy as np


SAMPLE_RATE = 44100


def _synth_pop(dur: float = 0.09, f_start: float = 520.0, f_end: float = 140.0, amp: float = 0.25) -> np.ndarray:
    t = np.linspace(0, dur, int(SAMPLE_RATE * dur), endpoint=False)
    freqs = np.linspace(f_start, f_end, len(t))
    phase = 2 * np.pi * np.cumsum(freqs) / SAMPLE_RATE
    env = np.exp(-t * 38.0)
    return (np.sin(phase) * env * amp).astype(np.float32)


def _synth_whoosh(dur: float = 0.26, amp: float = 0.22) -> np.ndarray:
    n = int(SAMPLE_RATE * dur)
    t = np.linspace(0, dur, n, endpoint=False)
    # Filtered noise + sine sweep (280Hz -> 920Hz -> 220Hz)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.35, n).astype(np.float32)
    # Simple moving average bandpass
    kernel = np.ones(18, dtype=np.float32) / 18.0
    smooth_noise = np.convolve(noise, kernel, mode="same")
    f_sweep = 260.0 + 580.0 * np.sin(np.pi * t / dur)
    phase = 2 * np.pi * np.cumsum(f_sweep) / SAMPLE_RATE
    env = np.sin(np.pi * t / dur) ** 1.6
    return ((smooth_noise * 0.7 + np.sin(phase) * 0.4) * env * amp).astype(np.float32)


def _synth_ding(dur: float = 0.38, freq: float = 1318.5, amp: float = 0.20) -> np.ndarray:
    t = np.linspace(0, dur, int(SAMPLE_RATE * dur), endpoint=False)
    env = np.exp(-t * 11.0)
    wave_sig = 0.7 * np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * (freq * 2.0) * t)
    return (wave_sig * env * amp).astype(np.float32)


def _read_mono(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        ch, sw = wf.getnchannels(), wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        return np.zeros(0, dtype=np.float32)
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return a.reshape(-1, ch).mean(axis=1) if ch > 1 else a


def _ducked_music(music: np.ndarray, voice: np.ndarray, under_db: float, gap_db: float) -> np.ndarray:
    """T-100 (DEC-071, FD-0021): real music bed under the narration like the references (music under speech:
    reference median -17.7 dB vs voice; ours was -39 dB). Music level follows the voice: `under_db` below the
    voice's loud level while it speaks, `gap_db` below it in pauses. Smooth gain (≈60ms attack, ≈350ms release)."""
    n = len(voice)
    if len(music) == 0 or n == 0:
        return np.zeros(n, dtype=np.float32)
    reps = int(np.ceil(n / len(music)))
    m = np.tile(music, reps)[:n].astype(np.float32)
    hop = SAMPLE_RATE // 50  # 20ms
    nf = int(np.ceil(n / hop))
    v_rms = np.array([np.sqrt(np.mean(voice[i * hop:(i + 1) * hop] ** 2)) + 1e-9 for i in range(nf)])
    m_rms = np.array([np.sqrt(np.mean(m[i * hop:(i + 1) * hop] ** 2)) + 1e-9 for i in range(nf)])
    v_db = 20 * np.log10(v_rms)
    loud = np.percentile(v_db, 95)
    speaking = v_db > loud - 25
    m_ref = 20 * np.log10(np.percentile(m_rms, 75))  # music's own steady level
    target = np.where(speaking, loud + under_db, loud + gap_db)
    g_db = target - m_ref
    out = np.empty(nf)
    cur = g_db[0]
    a_up, a_dn = 1 - np.exp(-1 / 17.5), 1 - np.exp(-1 / 3.0)  # release (gain up) slow, attack (gain down) fast
    for i in range(nf):
        k = a_dn if g_db[i] < cur else a_up
        cur += (g_db[i] - cur) * k
        out[i] = cur
    gain = np.repeat(10 ** (out / 20), hop)[:n].astype(np.float32)
    fade = min(n, int(1.2 * SAMPLE_RATE))
    gain[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    return m * gain


def _place_original_audio(voice: np.ndarray, segments: Any) -> np.ndarray:
    """T-100 (DEC-071 ②, R-40b): put the clips' own sound into the silent original-audio slots of the voice track.
    Each segment = (start_sec, wav_path). Level: the segment's loud frames (p95, 20ms) are matched to the narration's
    loud level so the speaker sounds as present as the narrator; gain capped at +12 dB. 30 ms fades at both ends."""
    out = voice.copy()
    hop = SAMPLE_RATE // 50
    def p95_db(x: np.ndarray) -> float:
        fr = [np.sqrt(np.mean(x[i:i + hop] ** 2)) + 1e-9 for i in range(0, max(len(x) - hop, 1), hop)]
        return float(20 * np.log10(np.percentile(fr, 95))) if fr else -90.0
    v_loud = p95_db(voice[np.abs(voice) > 1e-4]) if np.any(np.abs(voice) > 1e-4) else -20.0
    for start_s, path in segments:
        seg = _read_mono(Path(path))
        i0 = int(float(start_s) * SAMPLE_RATE)
        if len(seg) == 0 or i0 >= len(out):
            continue
        seg = seg[: len(out) - i0]
        g = 10 ** (min(v_loud - p95_db(seg), 12.0) / 20)
        seg = seg * g
        f = min(len(seg) // 2, int(0.03 * SAMPLE_RATE))
        if f > 0:
            seg[:f] *= np.linspace(0, 1, f); seg[-f:] *= np.linspace(1, 0, f)
        out[i0:i0 + len(seg)] += seg.astype(np.float32)
    return out


LAST_MIX_STATS: Dict[str, Any] = {}


def _mix_stats(voice: np.ndarray, music: np.ndarray) -> Dict[str, Any]:
    """T-100 gap scorecard: music under speech, measured on the separate stems before mixing (the references were
    measured after demucs separation, T-095: nonvocal_on_during_speech / under_speech_db_median). Speaking = voice
    frame above its p95 - 25 dB; music 'on' = within 35 dB of the voice in that frame."""
    hop = SAMPLE_RATE // 50
    n = min(len(voice), len(music)) // hop
    if n == 0:
        return {}
    v = np.array([20 * np.log10(np.sqrt(np.mean(voice[i * hop:(i + 1) * hop] ** 2)) + 1e-9) for i in range(n)])
    m = np.array([20 * np.log10(np.sqrt(np.mean(music[i * hop:(i + 1) * hop] ** 2)) + 1e-9) for i in range(n)])
    sp = v > np.percentile(v, 95) - 25
    if not sp.any():
        return {}
    d = m[sp] - v[sp]
    return {"bgm_on_speech": round(float(np.mean(d > -35)), 3), "bgm_under_db": round(float(np.median(d)), 1)}


def build_contextual_sfx_and_bgm_mix(
    voice_wav: Path,
    aligned_captions: List[Dict[str, Any]],
    out_mixed_wav: Path,
    caption_tick: bool = False,
    bgm_wav: Any = None,
    bgm_under_db: float = -18.0,
    bgm_gap_db: float = -10.0,
    orig_segments: Any = None,
    intro_gain_db: float = 0.0,
) -> List[Dict[str, Any]]:
    """
    Reads `voice_wav` (44.1kHz mono PCM), overlays contextual SFX events at exact semantic timestamps
    plus an ultra-clean ducked BGM pulse (-23dB), and writes `out_mixed_wav`.
    Returns the list of triggered SFX events for traceability in `02_words.json`.
    """
    if not voice_wav.exists():
        return []

    with wave.open(str(voice_wav), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        raw_bytes = wf.readframes(n_frames)

    if sampwidth != 2:
        return []

    audio = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        audio = audio.reshape(-1, n_channels).mean(axis=1)

    total_samples = len(audio)
    total_sec = total_samples / float(framerate)
    if orig_segments:
        audio = _place_original_audio(audio, orig_segments)

    # 1. Subtle rhythmic BGM bed (-23dB = amp ~0.065) so video never feels dead or flat
    t_all = np.linspace(0, total_sec, total_samples, endpoint=False, dtype=np.float32)
    # Soft warm marimba/plucky pulse at 124 BPM (beat every 0.483s)
    beat_period = 60.0 / 124.0
    beat_phase = (t_all % beat_period) / beat_period
    beat_env = np.exp(-beat_phase * 7.5)
    # Alternate root notes (C4=261.6Hz, G3=196.0Hz, A3=220.0Hz, F3=174.6Hz)
    bar_idx = ((t_all / (beat_period * 2)).astype(np.int32)) % 4
    freqs = np.choose(bar_idx, [261.63, 196.00, 220.00, 174.61]).astype(np.float32)
    bgm_bed = np.sin(2 * np.pi * freqs * t_all) * beat_env * 0.048
    if bgm_wav is not None and Path(bgm_wav).is_file():
        # T-100: a real track replaces the synthetic 124BPM sine pulse (which the references never had).
        bgm_bed = _ducked_music(_read_mono(Path(bgm_wav)), audio, bgm_under_db, bgm_gap_db)

    sfx_track = np.zeros(total_samples, dtype=np.float32)
    sfx_events: List[Dict[str, Any]] = []
    global LAST_MIX_STATS
    LAST_MIX_STATS = _mix_stats(audio, bgm_bed)

    def _overlay(sig: np.ndarray, start_s: float, event_type: str, reason: str) -> None:
        idx = max(0, int(start_s * framerate))
        if idx >= total_samples:
            return
        end_idx = min(total_samples, idx + len(sig))
        sfx_track[idx:end_idx] += sig[: end_idx - idx]
        sfx_events.append({"time_sec": round(start_s, 2), "sfx_type": event_type, "context_reason": reason})

    # Context 1: 0.0s Hook Open Pop
    _overlay(_synth_pop(0.08, 600, 180, 0.24), 0.02, "hook_pop", "0.0초 첫 프레임 도파민 스크롤 정지 팝 사운드")

    pivot_fired = False
    proof_fired = False

    for i, cap in enumerate(aligned_captions):
        st_s = float(cap.get("start_sec", 0.0))
        txt = cap.get("display_text", "")
        stg = cap.get("stage", "")

        # Context 2: Light-On Reveal (at chunk 1 ~1.2s when Dark Spotlight turns to Clean White)
        if i == 1:
            _overlay(_synth_ding(0.28, 987.77, 0.18), st_s, "light_on_chime", "첫 1.2초 다크 스포트라이트 해제 → 화이트 본문 전환 차임")

        # Context 3: Stage 2 Pivot ('하지만', '알고 보니', '반대로')
        if not pivot_fired and ("하지만" in txt or "알고 보니" in txt or "2단계" in stg):
            _overlay(_synth_whoosh(0.26, 0.24), max(0.0, st_s - 0.04), "pivot_whoosh", f"2단계 반전 전환 ('{txt[:10]}') 모멘텀 전환 후시(Whoosh)")
            pivot_fired = True

        # Context 4: Stage 3 Core Proof / Numeric Evidence ('3초', '수만', '특허', '원리')
        if not proof_fired and ("3초" in txt or "수만" in txt or "원리" in txt or "실제로" in txt):
            _overlay(_synth_ding(0.35, 1318.5, 0.20), st_s, "proof_ding", f"3단계 핵심 팩트/수치 증거 ('{txt[:10]}') 강조 띵(Ding)")
            proof_fired = True

        # T-024 (layout option `tick_sfx`): soft tick on every caption/cut change from chunk 2 on, synced with the
        # caption pop-in. Reference yf_OrRKPkLI measured ~12 transient spikes per 10s; v1 had ~1.4.
        if caption_tick and i >= 2:
            _overlay(_synth_pop(0.045, 1100, 520, 0.075), st_s, "caption_tick", f"자막/컷 전환 틱 ('{txt[:10]}')")

        # Context 5: Slang / Emotional Peak ('ㄷㄷ', 'ㅋㅋ', '개킹받')
        if "ㄷㄷ" in txt or "ㅋㅋ" in txt or "개킹받" in txt:
            _overlay(_synth_pop(0.09, 680, 220, 0.20), st_s + 0.1, "emotion_pop", f"감정/구어체 리액션 ('{txt[:10]}') 타격 팝")

    mixed = audio + bgm_bed + sfx_track
    if intro_gain_db:
        # T-121 (FD-0052): 100만+ refs start ~5 dB quieter than their whole clip; ours started louder.
        # Ramp from intro_gain_db at 0s back to 0 dB at 1.2s (loudnorm later keeps the relative shape).
        n_r = min(len(mixed), int(1.2 * framerate))
        ramp = np.power(10.0, (intro_gain_db * (1.0 - np.arange(n_r) / max(1, n_r))) / 20.0).astype(np.float32)
        mixed[:n_r] *= ramp
    mixed = np.clip(mixed, -0.98, 0.98)
    pcm16 = (mixed * 32767.0).astype(np.int16)

    with wave.open(str(out_mixed_wav), "wb") as wf_out:
        wf_out.setnchannels(1)
        wf_out.setsampwidth(2)
        wf_out.setframerate(framerate)
        wf_out.writeframes(pcm16.tobytes())

    return sfx_events
