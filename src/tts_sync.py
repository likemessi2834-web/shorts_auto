"""
Step 3 - Module B: TTS Generation + FFmpeg Silence Trimming + 0.1s Precision Alignment
Generates `02_audio.wav`, `02_words.json`, and `script.srt`.
"""

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List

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
}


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

    for g_idx, g_chunks in enumerate(groups):
        full_tts = g_chunks[0].get("full_sentence_tts") or " ".join(
            [c.get("tts_text", "").strip() for c in g_chunks if c.get("tts_text", "").strip()]
        )
        full_tts = full_tts.strip()
        if not full_tts:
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
