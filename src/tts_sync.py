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
        "rate": "+22%",
        "pitch": "+4Hz",
        "description": "힘 있고 속도감 있게 몰아치는 남성 쇼츠 특화 보이스 (1.2배속 프리셋)",
    },
    "sunhi_bright": {
        "voice": "ko-KR-SunHiNeural",
        "rate": "+20%",
        "pitch": "+2Hz",
        "description": "또렷하고 친근하게 썰을 풀어주는 여성 쇼츠 특화 보이스 (1.2배속 프리셋)",
    },
    "fast_punchy": {
        "voice": "ko-KR-InJoonNeural",
        "rate": "+30%",
        "pitch": "+6Hz",
        "description": "초고속 도파민 몰입형 보이스 (1.3배속 프리셋)",
    },
    # T-075: Typecast backend (src/tts_typecast.py). voice_id is filled after the user picks a voice.
    "typecast_default": {
        "engine": "typecast",
        "voice_id": None,
        "model": "ssfm-v31",
        "tempo": 1.15,
        "pitch": 0,
        "remove_silence_ms": None,  # None = no server-side pause trimming (keeps timestamps simple)
        "description": "타입캐스트 시험 보이스 (smart 감정, 1.15배속) — voice_id 선택 후 사용",
    },
    # T-074: account voices (orchestrator pick from the user's shortlist). tempo = measured on the hotpack new A
    # paragraph at tempo 1.0, scaled to ~8.2 syllables/s (learning/patterns/audio.md A-5: refs 7.39~9.10), then corrected
    # by the first rendered videos (ch1 8.95, ch2 8.59, ch3 8.69 syl/s at the first tempos). Spare voices: same average factor.
    # emotion None = smart emotion with prev/next sentence context.
    "typecast_ch1": {
        "engine": "typecast", "voice_id": "tc_632293f759d649937b97f323", "model": "ssfm-v31",
        "tempo": 1.18, "pitch": 0, "remove_silence_ms": None,
        "description": "ch1 발견상점: 진우(다큐·스토리텔링), 약 8.2음절/초",
    },
    "typecast_ch2": {
        "engine": "typecast", "voice_id": "tc_68f9c6a72f0f04a417bb136f", "model": "ssfm-v31",
        "tempo": 1.53, "pitch": 0, "remove_silence_ms": None,
        "description": "ch2 프로의비밀템: 문정(설명형), 약 8.2음절/초",
    },
    "typecast_ch3": {
        "engine": "typecast", "voice_id": "tc_6059dad0b83880769a50502f", "model": "ssfm-v31",
        "tempo": 1.24, "pitch": 0, "remove_silence_ms": None,
        "description": "ch3 품절대란템: 박창수(쇼츠), 약 8.2음절/초",
    },
    "typecast_piljae": {
        "engine": "typecast", "voice_id": "tc_68257f68bc6e3c161ab5078d", "model": "ssfm-v31",
        "tempo": 1.46, "pitch": 0, "remove_silence_ms": None,
        "description": "예비: 필재, 약 8.2음절/초",
    },
    "typecast_seohyun": {
        "engine": "typecast", "voice_id": "tc_69f2e455ea79fd197aa0476f", "model": "ssfm-v31",
        "tempo": 1.26, "pitch": 0, "remove_silence_ms": None,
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
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
            await communicate.save(str(out_mp3))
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


def generate_tts_and_align_chunks(
    script_data: Dict[str, Any],
    work_dir: Path,
    preset_key: str = "jihoon_energetic",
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

        # Remove leading/trailing silence AND compress any internal breath pause > 0.14s inside the sentence
        subprocess.run(
            [
                str(FFMPEG_EXE),
                "-y",
                "-i",
                str(raw_mp3),
                "-af",
                "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-40dB:stop_periods=-1:stop_silence=0.12:stop_threshold=-42dB",
                "-ar",
                "44100",
                "-ac",
                "1",
                str(trimmed_wav),
            ],
            capture_output=True,
        )

        sent_dur = get_audio_duration(trimmed_wav)
        if sent_dur <= 0.15:
            sent_dur = max(get_audio_duration(raw_mp3), 0.9)
            subprocess.run(
                [str(FFMPEG_EXE), "-y", "-i", str(raw_mp3), "-ar", "44100", "-ac", "1", str(trimmed_wav)],
                capture_output=True,
            )

        # Distribute `sent_dur` across `g_chunks` proportionally to spoken syllable count
        weights = [max(len(c.get("tts_text", "").replace(" ", "")), 1) for c in g_chunks]
        total_w = sum(weights)
        acc_dur = 0.0

        for c_i, ch in enumerate(g_chunks):
            if c_i == len(g_chunks) - 1:
                c_dur = max(round(sent_dur - acc_dur, 2), 0.25)
            else:
                c_dur = max(round(sent_dur * (weights[c_i] / total_w), 2), 0.25)
                acc_dur += c_dur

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
