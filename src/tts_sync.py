"""
Step 3 - Module B: TTS Generation + FFmpeg Silence Trimming + 0.1s Precision Alignment
Generates `02_audio.wav`, `02_words.json`, and `script.srt`.
"""

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT_DIR / "bin"
FFMPEG_EXE = BIN_DIR / "ffmpeg.exe"
FFPROBE_EXE = BIN_DIR / "ffprobe.exe"

# High-conversion Korean male/female voices for Edge-TTS (with speed & pitch tuning)
VOICE_PRESETS = {
    "jihoon_energetic": {
        "voice": "ko-KR-InJoonNeural",
        "rate": "+44%",
        "pitch": "+4Hz",
        "description": "힘 있고 속도감 있게 몰아치는 남성 쇼츠 특화 보이스 (1.2배속 프리셋)",
    },
    # FB-037/039 (T-094): InJoon reads questions with a falling end (-4.6 semitones measured); Hyunsu rises (+4.7).
    "hyunsu_ml": {
        "voice": "ko-KR-HyunsuMultilingualNeural",
        "rate": "+65%",
        "pitch": "+0Hz",
        "description": "의문문 끝이 올라가는 남성 보이스(T-094 측정). 쉼 보존 정렬과 함께 약 7.0글자/초",
    },
    "sunhi_bright": {
        "voice": "ko-KR-SunHiNeural",
        "rate": "+45%",
        "pitch": "+2Hz",
        "description": "또렷하고 친근하게 썰을 풀어주는 여성 쇼츠 특화 보이스 (1.2배속 프리셋)",
    },
    "fast_punchy": {
        "voice": "ko-KR-InJoonNeural",
        "rate": "+53%",
        "pitch": "+6Hz",
        "description": "초고속 도파민 몰입형 보이스 (1.3배속 프리셋)",
    },
    # T-075: Typecast backend (src/tts_typecast.py). voice_id is filled after the user picks a voice.
    "typecast_default": {
        "engine": "typecast",
        "voice_id": None,
        "model": "ssfm-v31",
        "tempo": 1.36,
        "pitch": 0,
        "remove_silence_ms": None,  # None = no server-side pause trimming (keeps timestamps simple)
        "description": "타입캐스트 시험 보이스 (smart 감정, 1.15배속) — voice_id 선택 후 사용",
    },
    # DEC-079 (2026-11-24, user "이정도 속도로 항상 전체 적용"): EVERY preset ~1.18x faster than before (edge rate and typecast
    # tempo). Old "약 8.2음절/초" notes are pre-DEC-079; the user-approved pace is now ~1.18x that (~9.7 syl/s).
    # T-074: account voices (orchestrator pick from the user's shortlist). tempo = measured on the hotpack new A
    # paragraph at tempo 1.0, scaled to ~8.2 syllables/s (learning/patterns/audio.md A-5: refs 7.39~9.10), then corrected
    # by the first rendered videos (ch1 8.95, ch2 8.59, ch3 8.69 syl/s at the first tempos). Spare voices: same average factor.
    # emotion None = smart emotion with prev/next sentence context.
    "typecast_ch1": {
        "engine": "typecast", "fallback": "hyunsu_ml", "voice_id": "tc_632293f759d649937b97f323", "model": "ssfm-v31",
        "tempo": 1.39, "pitch": 0, "remove_silence_ms": None,
        "description": "ch1 발견상점: 진우(다큐·스토리텔링), 약 8.2음절/초",
    },
    "typecast_ch2": {
        "engine": "typecast", "fallback": "sunhi_bright", "voice_id": "tc_68f9c6a72f0f04a417bb136f", "model": "ssfm-v31",
        "tempo": 1.80, "pitch": 0, "remove_silence_ms": None,
        "description": "ch2 프로의비밀템: 문정(설명형), 약 8.2음절/초",
    },
    "typecast_ch3": {
        "engine": "typecast", "fallback": "hyunsu_ml", "voice_id": "tc_6059dad0b83880769a50502f", "model": "ssfm-v31",
        "tempo": 1.46, "pitch": 0, "remove_silence_ms": None,
        "description": "ch3 품절대란템: 박창수(쇼츠), 약 8.2음절/초",
    },
    "typecast_piljae": {
        "engine": "typecast", "voice_id": "tc_68257f68bc6e3c161ab5078d", "model": "ssfm-v31",
        "tempo": 1.72, "pitch": 0, "remove_silence_ms": None,
        "description": "예비: 필재, 약 8.2음절/초",
    },
    "typecast_seohyun": {
        "engine": "typecast", "voice_id": "tc_69f2e455ea79fd197aa0476f", "model": "ssfm-v31",
        "tempo": 1.49, "pitch": 0, "remove_silence_ms": None,
        "description": "예비: 서현, 약 8.2음절/초",
    },
}

# Lead/tail silence kept around speech when trimming a Typecast sentence (mirrors edge path's silenceremove).
TC_LEAD_KEEP = 0.03
TC_TAIL_KEEP = 0.12
MIN_CHUNK_SEC = 0.25


def _spoken(s: str) -> str:
    """Characters that are actually pronounced: drop whitespace and punctuation."""
    return "".join(ch for ch in (s or "") if ch.isalnum())


def align_chunks_to_characters(
    chunk_texts: List[str], characters: List[Dict[str, Any]], sent_dur: float, offset: float = 0.0
) -> List[Tuple[float, float]]:
    """Chunk (start, end) inside one sentence from Typecast char timestamps.

    Each boundary between chunk i-1 and i = onset time of chunk i's first spoken character.
    First chunk starts at 0, last ends at sent_dur, so captions stay continuous (same as edge path).
    `offset` is subtracted from character times (leading trim). Spaces/punctuation are ignored on
    both sides; if the texts differ (e.g. full_sentence_tts wording), difflib maps positions.
    """
    import difflib

    n = len(chunk_texts)
    if n == 0:
        return []

    # Expand Typecast entries into spoken chars with their onset times
    s_chars: List[str] = []
    s_start: List[float] = []
    for c in characters:
        t = _spoken(str(c.get("text", "")))
        for ch in t:
            s_chars.append(ch)
            s_start.append(float(c.get("start", 0.0)) - offset)
    S = "".join(s_chars)

    norm = [_spoken(t) for t in chunk_texts]
    C = "".join(norm)
    first_idx: List[int] = []
    pos = 0
    for t in norm:
        first_idx.append(pos)
        pos += len(t)

    bounds = [0.0]
    if S and C:
        if S == C:
            c2s = list(range(len(C)))
        else:
            c2s = [-1] * len(C)
            sm = difflib.SequenceMatcher(None, C, S, autojunk=False)
            for a, b, size in sm.get_matching_blocks():
                for k in range(size):
                    c2s[a + k] = b + k
            # unmatched positions: next matched position, else proportional
            nxt = -1
            for k in range(len(C) - 1, -1, -1):
                if c2s[k] >= 0:
                    nxt = c2s[k]
                else:
                    c2s[k] = nxt if nxt >= 0 else min(int(k * len(S) / len(C)), len(S) - 1)
        for i in range(1, n):
            k = first_idx[i]
            if k >= len(C):  # trailing chunks with no spoken chars
                bounds.append(sent_dur)
            else:
                bounds.append(max(s_start[c2s[k]], 0.0))
    else:  # no usable timestamps: fall back to spoken-char weights
        weights = [max(len(t), 1) for t in norm]
        acc = 0
        for i in range(1, n):
            acc += weights[i - 1]
            bounds.append(sent_dur * acc / sum(weights))
    bounds.append(sent_dur)

    # Monotonic + minimum readable duration, clamped inside [0, sent_dur]
    min_d = min(MIN_CHUNK_SEC, sent_dur / n)
    for i in range(1, n):
        bounds[i] = max(bounds[i], bounds[i - 1] + min_d)
    for i in range(n - 1, 0, -1):
        bounds[i] = min(bounds[i], bounds[i + 1] - min_d)
    return [(round(bounds[i], 3), round(bounds[i + 1], 3)) for i in range(n)]


def _typecast_sentence_wav(
    text: str, prev_text: str, next_text: str, preset: Dict[str, Any], raw_wav: Path, out_wav: Path
) -> Tuple[List[Dict[str, Any]], float]:
    """Synthesize one sentence with Typecast, trim lead/tail silence by timestamps, 44100Hz mono.
    Returns (characters, trim_offset_sec)."""
    from tts_typecast import synthesize_with_timestamps

    wav_bytes, chars = synthesize_with_timestamps(
        text,
        preset.get("voice_id") or "",
        prev_text=prev_text,
        next_text=next_text,
        tempo=preset.get("tempo", 1.0),
        pitch=preset.get("pitch", 0),
        model=preset.get("model", "ssfm-v31"),
        emotion=preset.get("emotion"),
        remove_silence_ms=preset.get("remove_silence_ms"),
    )
    raw_wav.write_bytes(wav_bytes)
    spoken = [c for c in chars if _spoken(str(c.get("text", "")))]
    af = []
    offset = 0.0
    if spoken:
        offset = max(float(spoken[0]["start"]) - TC_LEAD_KEEP, 0.0)
        end = float(spoken[-1]["end"]) + TC_TAIL_KEEP
        af = ["-af", f"atrim=start={offset:.3f}:end={end:.3f},asetpts=PTS-STARTPTS"]
    subprocess.run(
        [str(FFMPEG_EXE), "-y", "-i", str(raw_wav), *af, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
        capture_output=True,
    )
    return chars, offset


def get_audio_duration(audio_path: Path) -> float:
    cmd = [
        str(FFPROBE_EXE),
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return round(float(res.stdout.strip()), 2)
    except Exception:
        return 0.0


async def _synthesize_chunk(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    import edge_tts

    last_err = None
    for attempt in range(4):
        try:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch, boundary="WordBoundary")
            audio = bytearray()
            words: List[Dict[str, Any]] = []
            async for part in communicate.stream():
                if part["type"] == "audio":
                    audio += part["data"]
                elif part["type"] == "WordBoundary":
                    words.append({"text": part["text"], "start": part["offset"] / 1e7,
                                  "end": (part["offset"] + part["duration"]) / 1e7})
            out_mp3.write_bytes(bytes(audio))
            out_mp3.with_suffix(".words.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
            return
        except Exception as e:
            last_err = e
            await asyncio.sleep(1.2 * (attempt + 1))
    if last_err:
        raise last_err


def format_srt_time(seconds: float) -> str:
    ms = int(round((seconds - int(seconds)) * 1000))
    s = int(seconds) % 60
    m = (int(seconds) // 60) % 60
    h = int(seconds) // 3600
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


EDGE_SENT_GAP = 0.18      # pause after each sentence (s)
EDGE_FIRST_SENT_MAX = 2.95  # first sentence + its gap must fit the opening dim card (qa_check, max 3.0s)


def _edge_sentence_wav(raw_mp3: Path, words: List[Dict[str, Any]], chunk_texts: List[str], out_wav: Path,
                       gap: Any) -> Tuple[float, Any]:
    """FB-039: lead/tail trim + long-pause shortening for one edge-tts sentence. Writes out_wav (44.1kHz mono,
    sentence + trailing gap). Returns (duration incl. gap, chunk start times or None when word boundaries
    do not match the chunks). gap=None means the first sentence (gap clamped so it ends by EDGE_FIRST_SENT_MAX)."""
    import wave
    import numpy as np

    sr = 44100
    raw = subprocess.run([str(FFMPEG_EXE), "-loglevel", "error", "-i", str(raw_mp3), "-ac", "1", "-ar", str(sr),
                          "-f", "s16le", "-"], capture_output=True).stdout
    y = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    words = [w for w in words if any(ch.isalnum() for ch in w.get("text", ""))]
    hop = sr // 100
    db = 20 * np.log10(np.array([np.sqrt(np.mean(y[i:i + hop] ** 2)) + 1e-9 for i in range(0, len(y), hop)]))
    top = float(db.max()) if len(db) else 0.0
    if words:
        s0 = max(words[0]["start"] - 0.04, 0.0)
        k = int(words[-1]["end"] * 100)
    else:
        loud = np.where(db > top - 40)[0]
        s0 = max(loud[0] / 100 - 0.04, 0.0) if len(loud) else 0.0
        k = int(loud[-1]) if len(loud) else len(db) - 1
    while k < len(db) - 1 and db[k] > top - 45:
        k += 1
    e0 = min(k / 100 + 0.10, len(y) / sr)
    seg = y[int(s0 * sr):int(e0 * sr)].copy()
    nf = min(int(0.04 * sr), len(seg))
    if nf:
        seg[-nf:] *= np.linspace(1, 0, nf)
    sdb = db[int(s0 * 100):int(e0 * 100)]
    runs, i = [], 0
    while i < len(sdb):
        if sdb[i] < top - 40:
            j = i
            while j < len(sdb) and sdb[j] < top - 40:
                j += 1
            if (j - i) / 100 > 0.25 and i > 0 and j < len(sdb):
                runs.append((i / 100, j / 100))
            i = j
        else:
            i += 1
    cuts = []
    xf = int(0.015 * sr)
    for a, b in reversed(runs):
        ca, cb = a + 0.1, b - 0.1
        ia, ib = int(ca * sr), int(cb * sr)
        if ib - ia <= 2 * xf:
            continue
        mid = seg[ia - xf:ia] * np.linspace(1, 0, xf) + seg[ib - xf:ib] * np.linspace(0, 1, xf)
        seg = np.concatenate([seg[:ia - xf], mid, seg[ib:]])
        cuts.append((ca, cb - ca))

    def nt(t: float) -> float:
        return t - sum(L for c0, L in cuts if t >= c0 + L) - sum(t - c0 for c0, L in cuts if c0 <= t < c0 + L)

    seg_len = len(seg) / sr
    g = EDGE_SENT_GAP if gap is not None else max(0.05, min(EDGE_SENT_GAP, EDGE_FIRST_SENT_MAX - seg_len))
    full = np.concatenate([seg, np.zeros(int(g * sr), np.float32)])
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(full, -1, 1) * 32767).astype(np.int16).tobytes())
    total = round(len(full) / sr, 2)
    counts = [len((t or "").split()) for t in chunk_texts]
    if not words or sum(counts) != len(words):
        return total, None
    starts, wi = [], 0
    for n in counts:
        starts.append(round(nt(words[wi]["start"] - s0), 2))
        wi += n
    starts[0] = 0.0
    # the renderer stretches slots under 0.5s, so move boundaries inside the sentence to keep each >= 0.5s
    ends = starts[1:] + [total]
    for c in range(len(starts) - 1):
        if ends[c] - starts[c] < 0.5:
            ends[c] = round(starts[c] + 0.5, 2)
            starts[c + 1] = ends[c]
    return total, starts



def _typecast_out_of_credits() -> bool:
    """True only when the Typecast subscription says the plan credits are used up (unknown -> False)."""
    try:
        from tts_typecast import _request
        c = (_request("GET", "/v1/users/me/subscription") or {}).get("credits") or {}
        return float(c.get("used_credits", 0)) >= float(c.get("plan_credits", 0)) > 0
    except Exception:
        return False


def generate_tts_and_align_chunks(
    script_data: Dict[str, Any],
    work_dir: Path,
    preset_key: str = "jihoon_energetic",
) -> Dict[str, Any]:
    """User 2026-11-23: when the Typecast credits run out, switch to the preset's free `fallback` voice
    (edge-tts) automatically. The whole video uses one voice: checked before synthesis, and if credits run out
    mid-video (HTTP 402) the video is redone from the start with the fallback. 02_words.json records it."""
    preset = VOICE_PRESETS.get(preset_key, {})
    fb = preset.get("fallback") if preset.get("engine") == "typecast" else None
    if fb and _typecast_out_of_credits():
        print(f"[TTS] Typecast 크레딧 소진 -> 무료 대체 목소리 '{fb}'로 전환 ({preset_key})")
        return _generate_tts_impl(script_data, work_dir, fb, fallback_from=preset_key)
    try:
        return _generate_tts_impl(script_data, work_dir, preset_key)
    except Exception as e:
        msg = str(e)
        if fb and ("402" in msg or "크레딧" in msg):
            print(f"[TTS] Typecast 크레딧이 중간에 떨어짐 -> 처음부터 '{fb}'로 다시 ({preset_key})")
            return _generate_tts_impl(script_data, work_dir, fb, fallback_from=preset_key)
        raise


def _generate_tts_impl(
    script_data: Dict[str, Any],
    work_dir: Path,
    preset_key: str = "jihoon_energetic",
    fallback_from: str = "",
) -> Dict[str, Any]:
    """
    Synthesizes FULL sentences (clause groups) together so Korean prosody, intonation, and compound words
    ('몇 만원대로', '딱 3초 만에', '수만 명의') flow 100% naturally without robotic mid-sentence chops!
    Then trims inter-sentence silence via FFmpeg and proportionally aligns each <=15 char single-line
    `caption_chunk` by character weight so `02_words.json` and `script.srt` stay 100% synchronized.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    temp_audio_dir = work_dir / "tts_chunks"
    temp_audio_dir.mkdir(parents=True, exist_ok=True)

    preset = VOICE_PRESETS.get(preset_key, VOICE_PRESETS["jihoon_energetic"])
    chunks = script_data.get("caption_chunks", [])

    # Group chunks by sentence_group_id so each full sentence is synthesized in one natural breath
    groups: List[List[Dict[str, Any]]] = []
    cur_group: List[Dict[str, Any]] = []
    cur_gid = None
    for ch in chunks:
        gid = ch.get("sentence_group_id") or f"single_{len(groups)}"
        if gid != cur_gid and cur_group:
            groups.append(cur_group)
            cur_group = [ch]
            cur_gid = gid
        else:
            cur_group.append(ch)
            cur_gid = gid
    if cur_group:
        groups.append(cur_group)

    aligned_chunks: List[Dict[str, Any]] = []
    concat_list_path = temp_audio_dir / "concat.txt"
    concat_lines: List[str] = []
    current_time = 0.0
    global_idx = 0

    group_texts = [
        (
            g[0].get("full_sentence_tts")
            or " ".join([c.get("tts_text", "").strip() for c in g if c.get("tts_text", "").strip()])
        ).strip()
        for g in groups
    ]
    use_typecast = preset.get("engine") == "typecast"
    if use_typecast and not preset.get("voice_id"):
        raise RuntimeError(f"Typecast 프리셋 '{preset_key}'의 voice_id가 비어 있습니다. 보이스를 고른 뒤 채우세요.")

    for g_idx, g_chunks in enumerate(groups):
        full_tts = group_texts[g_idx]
        orig_sec = float(g_chunks[0].get("original_audio_sec") or 0)
        if orig_sec > 0:
            # T-100 (DEC-071 ②, R-40b, DEC-066 20s cap): original-audio group. No narration: the voice track gets
            # silence of the clip's length and the renderer plays the slot's own sound there (timeline keep_audio).
            # Chunks are the transcription captions, spread by `original_audio_starts` (sec from group start) when
            # given, else by text length.
            orig_sec = min(orig_sec, 20.0)
            sil_wav = temp_audio_dir / f"sent_{g_idx:03d}.wav"
            subprocess.run([str(FFMPEG_EXE), "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t",
                            f"{orig_sec:.3f}", "-c:a", "pcm_s16le", str(sil_wav)], capture_output=True)
            starts = g_chunks[0].get("original_audio_starts")
            if not (isinstance(starts, list) and len(starts) == len(g_chunks)):
                w = [max(len((c.get("display_text") or "").replace(" ", "")), 1) for c in g_chunks]
                acc, starts = 0.0, []
                for x in w:
                    starts.append(round(orig_sec * acc / sum(w), 2)); acc += x
            for c_i, ch in enumerate(g_chunks):
                st = round(current_time + float(starts[c_i]), 2)
                en = round(current_time + (float(starts[c_i + 1]) if c_i + 1 < len(g_chunks) else orig_sec), 2)
                aligned_chunks.append({
                    "index": global_idx, "stage": ch.get("stage", ""),
                    "sentence_group_id": ch.get("sentence_group_id", f"g_{g_idx}"),
                    "display_text": ch.get("display_text", ""), "highlight_word": ch.get("highlight_word", ""),
                    "start_sec": st, "end_sec": en, "duration_sec": round(en - st, 2), "original_audio": True,
                })
                global_idx += 1
            current_time = round(current_time + orig_sec, 2)
            concat_lines.append(f"file '{str(sil_wav.resolve()).replace(chr(92), '/')}'")
            continue
        if not full_tts:
            continue

        if use_typecast:
            raw_wav = temp_audio_dir / f"sent_{g_idx:03d}_raw.wav"
            trimmed_wav = temp_audio_dir / f"sent_{g_idx:03d}.wav"
            prev_text = next((t for t in reversed(group_texts[:g_idx]) if t), "")
            next_text = next((t for t in group_texts[g_idx + 1 :] if t), "")
            chars, offset = _typecast_sentence_wav(full_tts, prev_text, next_text, preset, raw_wav, trimmed_wav)
            sent_dur = get_audio_duration(trimmed_wav)
            if sent_dur <= 0.15:
                raise RuntimeError(f"Typecast 문장 {g_idx} 오디오가 비었습니다: {full_tts[:30]}")
            spans = align_chunks_to_characters(
                [c.get("tts_text", "") or c.get("display_text", "") for c in g_chunks], chars, sent_dur, offset
            )
            for c_i, ch in enumerate(g_chunks):
                start_sec = round(current_time + spans[c_i][0], 2)
                end_sec = round(current_time + spans[c_i][1], 2)
                aligned_chunks.append(
                    {
                        "index": global_idx,
                        "stage": ch.get("stage", ""),
                        "sentence_group_id": ch.get("sentence_group_id", f"g_{g_idx}"),
                        "display_text": ch.get("display_text", ""),
                        "highlight_word": ch.get("highlight_word", ""),
                        "start_sec": start_sec,
                        "end_sec": end_sec,
                        "duration_sec": round(end_sec - start_sec, 2),
                    }
                )
                global_idx += 1
            current_time = round(current_time + sent_dur, 2)
            safe_wav_path = str(trimmed_wav.resolve()).replace("\\", "/")
            concat_lines.append(f"file '{safe_wav_path}'")
            continue

        raw_mp3 = temp_audio_dir / f"sent_{g_idx:03d}_raw.mp3"
        trimmed_wav = temp_audio_dir / f"sent_{g_idx:03d}.wav"

        asyncio.run(
            _synthesize_chunk(
                full_tts,
                preset["voice"],
                preset["rate"],
                preset["pitch"],
                raw_mp3,
            )
        )

        # FB-039 (T-094): keep the natural pauses inside a sentence. Old silenceremove(stop_periods=-1) cut every
        # internal pause to ~0.1s and clipped sentence tails, which sounded choppy. Now: trim only lead/tail
        # (tail decays to -45dB + 0.1s, 0.04s fade), shorten only pauses > 0.25s to 0.2s (15ms crossfade),
        # add EDGE_SENT_GAP after each sentence, and time chunks by edge-tts word boundaries when available.
        words_path = raw_mp3.with_suffix(".words.json")
        words = json.loads(words_path.read_text(encoding="utf-8")) if words_path.is_file() else []
        gap = EDGE_SENT_GAP if g_idx else None
        sent_dur, chunk_starts = _edge_sentence_wav(raw_mp3, words, [c.get("tts_text", "") or c.get("display_text", "") for c in g_chunks], trimmed_wav, gap)

        for c_i, ch in enumerate(g_chunks):
            if chunk_starts is not None:
                st = chunk_starts[c_i]
                en = chunk_starts[c_i + 1] if c_i + 1 < len(g_chunks) else sent_dur
                c_dur = round(en - st, 2)
            else:
                weights = [max(len(c.get("tts_text", "").replace(" ", "")), 1) for c in g_chunks]
                if c_i == len(g_chunks) - 1:
                    c_dur = max(round(sent_dur - sum(round(sent_dur * w / sum(weights), 2) for w in weights[:-1]), 2), 0.25)
                else:
                    c_dur = max(round(sent_dur * (weights[c_i] / sum(weights)), 2), 0.25)

            start_sec = round(current_time, 2)
            end_sec = round(current_time + c_dur, 2)
            current_time = end_sec

            aligned_chunks.append(
                {
                    "index": global_idx,
                    "stage": ch.get("stage", ""),
                    "sentence_group_id": ch.get("sentence_group_id", f"g_{g_idx}"),
                    "display_text": ch.get("display_text", ""),
                    "highlight_word": ch.get("highlight_word", ""),
                    "start_sec": start_sec,
                    "end_sec": end_sec,
                    "duration_sec": round(end_sec - start_sec, 2),
                }
            )
            global_idx += 1

        safe_wav_path = str(trimmed_wav.resolve()).replace("\\", "/")
        concat_lines.append(f"file '{safe_wav_path}'")

    concat_list_path.write_text("\n".join(concat_lines), encoding="utf-8")
    final_wav = work_dir / "02_audio.wav"

    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list_path),
            "-c",
            "copy",
            str(final_wav),
        ],
        capture_output=True,
    )

    # Clean up chunk files immediately
    for f in temp_audio_dir.glob("*"):
        try:
            f.unlink()
        except Exception:
            pass
    try:
        temp_audio_dir.rmdir()
    except Exception:
        pass

    # Write 02_words.json (Checkpoint B)
    words_payload = {
        "voice_preset": preset_key,
        **({"voice_fallback_from": fallback_from} if fallback_from else {}),
        "total_duration_sec": round(current_time, 2),
        "aligned_captions": aligned_chunks,
    }
    (work_dir / "02_words.json").write_text(
        json.dumps(words_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Write script.srt (100% continuous, zero flicker gaps)
    srt_lines: List[str] = []
    for i, c in enumerate(aligned_chunks, 1):
        srt_lines.append(str(i))
        srt_lines.append(f"{format_srt_time(c['start_sec'])} --> {format_srt_time(c['end_sec'])}")
        srt_lines.append(c["display_text"])
        srt_lines.append("")
    (work_dir / "script.srt").write_text("\n".join(srt_lines), encoding="utf-8")

    return words_payload
