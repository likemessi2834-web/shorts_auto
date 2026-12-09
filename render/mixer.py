"""BGM 자동 덕킹 + 효과음 믹서 (FR-06 음향, T-14 #57).

  python -m render.mixer mix JOB_ID [--duck-db -14] [--bgm TRACK_ID] [--loudnorm] [--record] [--index media/index.json]
  python -m render.mixer sfx-preview [--out DIR]

입력(정본 docs/production.md §5): 음성 selected.wav + alignment.json(T-13), 타임라인(있으면), 연출 요소 'BGM'·'효과음'의 선택
  (선택 완료 → 에이전트 1순위 → style_preferences.json first_choice 순). BGM 옵션 id(mood_*)는 MOOD_TRACKS로 render/assets/bgm/catalog.json
  곡에 짝짓는다. 효과음 옵션 id는 render/sfx_cues.py의 배치 규칙을 정한다.
출력: media/<job>/믹스/mix.wav(config/tts.json output.sample_rate, 스테레오) · mix.json(곡·덕킹 구간·효과음 큐와 이유·크레딧).
덕킹: 음성 줄 구간(정렬 시각)에서 BGM 이득을 duck_db(기본 -14dB)만큼 내리는 명시적 곡선(짧은 attack·release). 결정적이라 -14dB를 그대로 검증한다.
loudnorm은 덕킹과 별개의 마지막 선택 단계(--loudnorm)이며 전 구간에 같은 이득이라 덕킹 차이를 바꾸지 않는다.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import sfx, sfx_cues
from .audio_io import db_to_gain, read_wav, write_wav
from .common import ROOT, ToolError, atomic_output, atomic_write_json, run_cmd, settings, to_wav, wav_info

for _p in (ROOT / "studio",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import jobs  # noqa: E402  (studio/jobs.py)
import timeline as studio_timeline  # noqa: E402  (studio/timeline.py)
from job_store import JobError, media_root  # noqa: E402

from . import voice_track  # noqa: E402

BGM_BASE = ROOT / "render"  # catalog.json의 file 경로 기준(assets/bgm/<곡>.mp3)
BGM_DIR = BGM_BASE / "assets" / "bgm"
STYLE_PREFS = ROOT / "prompts" / "knowledge" / "style_preferences.json"
BGM_EL, SFX_EL, MIX = "BGM", "효과음", "믹스"

DUCK_DB = -14.0       # 음성 구간 BGM 감쇠 (docs/03 T-14)
BGM_GAIN_DB = -6.0    # 덕킹 전 BGM 기본 이득(음성 대비 뒤에 깔리게). 타임라인 audio.bgm.gain_db가 있으면 그 값
ATTACK_S, RELEASE_S = 0.08, 0.4
MERGE_GAP_S = 0.35    # 줄 사이 이보다 짧은 틈은 BGM을 올리지 않는다(펌핑 방지)
FADE_IN_S, FADE_OUT_S, LOOP_XFADE_S = 0.5, 1.5, 0.5
DROP_GAIN_DB = -60.0  # 사운드 컷: BGM 완전 정지에 가까운 값
DEFAULT_MOOD = "mood_comic"
DEFAULT_TRACK = "carefree"
# bgm_mood_taxonomy 무드 → catalog.json 곡 후보(앞이 우선). px_*(Pixabay, 크레딧 불필요)는 들어 보고 순서 조정(#81). 계절 태그(season_*)에 맞는 곡은 catalog에 아직 없다.
MOOD_TRACKS = {
    "mood_flutter": ["carefree", "life_of_riley", "dreamy_flashback"],
    "mood_premium": ["wallpaper", "local_forecast__elevator", "inspired", "px_upbeat_corporate"],
    "mood_urgent": ["cut_and_run", "investigations", "px_chase_rooftop", "px_mysterious_fog"],
    "mood_comic": ["monkeys_spinning_monkeys", "fluffing_a_duck", "pixel_peeker_polka__faster", "px_comedy"],
    "mood_regional": ["hep_cats", "the_builder"],
    "mood_swell": ["inspired", "mining_by_moonlight", "px_inspiring_emotional"],
}


def load_catalog():
    return json.loads((BGM_DIR / "catalog.json").read_text(encoding="utf-8"))["tracks"]


def pick_track(mood_id, catalog=None):
    """(곡 id, 메모). 무드에 곡이 없으면 DEFAULT_TRACK."""
    catalog = catalog or load_catalog()
    for tid in MOOD_TRACKS.get(mood_id, []):
        if tid in catalog:
            return tid, None
    return DEFAULT_TRACK, f"무드 {mood_id!r}에 맞는 곡이 없어 기본곡 {DEFAULT_TRACK}"


def selected_option(job, element, fallback):
    """(옵션 id, 근거). 선택 완료 → 에이전트 1순위 → style_preferences first_choice."""
    el = job["elements"].get(element) or {}
    if el.get("selected"):
        return el["selected"]["id"], "선택 완료"
    pick = (el.get("preselection") or {}).get("agent_pick")
    if pick:
        return pick["id"], "에이전트 1순위(아직 선택 전)"
    return fallback, "요소 없음 → 기본 first_choice"


def first_choice(item_id):
    for item in json.loads(STYLE_PREFS.read_text(encoding="utf-8"))["items"]:
        if item["id"] == item_id:
            return item.get("first_choice")


# ---- 신호 처리 (numpy) ----

def duck_regions(alignment, merge_gap=MERGE_GAP_S):
    """음성 활동 구간 [(시작, 끝)]: 정렬된 줄 구간, 틈이 merge_gap 이하면 합친다."""
    spans = sorted((ln["start"], ln["end"]) for ln in alignment["lines"] if ln["end"] > ln["start"])
    out = []
    for s, e in spans:
        if out and s - out[-1][1] <= merge_gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(round(s, 3), round(e, 3)) for s, e in out]


def gain_envelope(n, sr, regions, duck_db=DUCK_DB, attack=ATTACK_S, release=RELEASE_S, drops=()):
    """BGM에 곱할 선형 이득 곡선. 음성 구간 안에서는 정확히 duck_db, attack만큼 먼저 내려가 release 동안 올라온다.
    drops: 사운드 컷 구간(DROP_GAIN_DB까지)."""
    t = np.arange(n) / sr
    g = np.ones(n)
    for lo_db, spans, a, r in ((duck_db, regions, attack, release), (DROP_GAIN_DB, drops, 0.03, 0.08)):
        low = db_to_gain(lo_db)
        for s, e in spans:
            if e > s:
                g = np.minimum(g, np.interp(t, [s - a, s, e, e + r], [1.0, low, low, 1.0], left=1.0, right=1.0))
    return g


def loop_to(bgm, n, sr, xfade=LOOP_XFADE_S):
    """[샘플, 채널] BGM을 n 샘플로: 짧으면 크로스페이드로 이어 붙이고, 길면 자른다."""
    x = int(xfade * sr)
    out = bgm
    while len(out) < n and len(bgm) > 2 * x:
        ramp = np.linspace(0.0, 1.0, x)[:, None]
        out = np.concatenate([out[:-x], out[-x:] * (1 - ramp) + bgm[:x] * ramp, bgm[x:]])
    if len(out) < n:
        out = np.concatenate([out, np.zeros((n - len(out), out.shape[1]), out.dtype)])
    return out[:n]


def fades(n, sr, fade_in=FADE_IN_S, fade_out=FADE_OUT_S):
    t = np.arange(n) / sr
    return np.minimum(np.minimum(t / max(fade_in, 1e-3), 1.0), np.maximum((n / sr - t) / max(fade_out, 1e-3), 0.0))


def mix_audio(voice, bgm, sr, regions, cues, sfx_audio, duck_db=DUCK_DB, bgm_gain_db=BGM_GAIN_DB):
    """voice 모노 [n], bgm [n, 2](길이 n으로 맞춘 것). 반환: dict(mix, voice, bgm, sfx, envelope) — 스템도 돌려줘 검사한다."""
    n = len(voice)
    drops = [tuple(c["bgm_drop"]) for c in cues if c.get("bgm_drop")]
    env = gain_envelope(n, sr, regions, duck_db, drops=drops)
    bgm_t = bgm * (db_to_gain(bgm_gain_db) * fades(n, sr) * env)[:, None]
    sfx_t = np.zeros((n, 1))
    for c in cues:
        clip, i = sfx_audio[c["sfx"]] * db_to_gain(c["gain_db"]), int(round(c["at"] * sr))
        sfx_t[i:i + len(clip), 0] += clip[:max(0, n - i)]
    voice_t = voice[:, None]
    return {"mix": voice_t + bgm_t + sfx_t, "voice": voice_t, "bgm": bgm_t, "sfx": sfx_t, "envelope": env}


def decode_stereo(src, sr, tmp):
    return read_wav(to_wav(src, Path(tmp) / "bgm.wav", sr, channels=2))[0]


def loudnorm(src, out, target=-14.0):
    """ffmpeg loudnorm(적분 라우드니스 target LUFS, 단일 패스). 덕킹 측정과 따로 둔 선택 단계."""
    with atomic_output(out) as tmp:
        run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", src, "-af",
                 f"loudnorm=I={target}:TP=-1.5:LRA=11", "-ar", int(wav_info(src)["sample_rate"]),
                 "-c:a", "pcm_s16le", "-f", "wav", tmp])
    return Path(out)


# ---- job 단위 ----

def mix_dir(job_id, index=None):
    return media_root(index) / job_id / MIX


def build_mix(job_id, duck_db=DUCK_DB, bgm_override=None, do_loudnorm=False, index=None, log=print):
    """voice+덕킹 BGM+효과음 → media/<job>/믹스/mix.wav·mix.json. manifest를 돌려준다."""
    sr = int(settings("output")["sample_rate"])
    job = jobs.get_job(job_id, index)
    vwav, _ = voice_track.find_track(job_id, index)
    apath = voice_track.voice_dir(job_id, index) / "alignment.json"
    if not apath.is_file():
        raise ToolError(f"{job_id}: alignment.json 없음 — python -m render.voice_track align {job_id}")
    alignment = json.loads(apath.read_text(encoding="utf-8"))
    timeline = voice_track.read_timeline(job_id, index)
    notes = []
    mood, mood_why = selected_option(job, BGM_EL, first_choice("bgm") or DEFAULT_MOOD)
    sfx_opt, sfx_why = selected_option(job, SFX_EL, first_choice("sfx") or sfx_cues.DEFAULT_OPTION)
    catalog = load_catalog()
    ref = ((timeline or {}).get("audio") or {}).get("bgm") or {}
    if bgm_override:
        track, track_why = bgm_override, "--bgm 지정"
    elif ref.get("ref") in catalog:
        track, track_why = ref["ref"], "타임라인 audio.bgm.ref"
    else:
        track, track_why = pick_track(mood, catalog)
        track_why = track_why or f"무드 {mood} → catalog 곡"
    if track not in catalog:
        raise ToolError(f"catalog.json에 없는 곡: {track}")
    bgm_gain = float(ref.get("gain_db", BGM_GAIN_DB)) if ref else BGM_GAIN_DB

    voice, vsr = read_wav(vwav)
    if vsr != sr or voice.shape[1] != 1:
        with tempfile.TemporaryDirectory(prefix="mix-voice-") as tmp:
            voice = read_wav(to_wav(vwav, Path(tmp) / "v.wav", sr))[0]
    voice, n = voice[:, 0], len(voice)
    with tempfile.TemporaryDirectory(prefix="mix-bgm-") as tmp:
        bgm = loop_to(decode_stereo(str(BGM_BASE / catalog[track]["file"]), sr, tmp), n, sr)
    cues, cue_notes = sfx_cues.derive_cues(timeline, alignment, sfx_opt, n / sr, sfx.knowledge_items())
    cache = media_root(index) / "sfx_cache"
    audio = {c["sfx"]: sfx.load(c["sfx"], cache, sr) for c in cues}
    regions = duck_regions(alignment)
    parts = mix_audio(voice, bgm, sr, regions, cues, audio, duck_db, bgm_gain)
    mix = parts["mix"]
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    trim_db = 0.0
    if peak > 0.98:  # 클리핑 방지(전 구간 같은 이득이라 덕킹 차이는 그대로)
        trim_db = round(20 * np.log10(0.98 / peak), 2)
        mix = mix * db_to_gain(trim_db)
        notes.append(f"피크 {peak:.2f} → 전체 {trim_db}dB 낮춤")
    out = mix_dir(job_id, index) / "mix.wav"
    write_wav(out, mix, sr)
    if do_loudnorm:
        loudnorm(out, out)
    manifest = {
        "job_id": job_id, "audio": "mix.wav", "sample_rate": sr, "channels": 2, "duration_sec": round(n / sr, 3),
        "voice": {"file": str(Path(vwav).relative_to(media_root(index))) if media_root(index) in Path(vwav).parents else str(vwav),
                  "alignment_source": alignment.get("source")},
        "bgm": {"element_option": mood, "option_source": mood_why, "track": track, "track_source": track_why,
                "title": catalog[track]["title"], "credit": catalog[track]["credit"], "gain_db": bgm_gain,
                "fade_in_sec": FADE_IN_S, "fade_out_sec": FADE_OUT_S, "license": catalog[track].get("license", "CC BY 4.0 (설명란 크레딧 필수)")},
        "duck": {"db": duck_db, "attack_sec": ATTACK_S, "release_sec": RELEASE_S, "merge_gap_sec": MERGE_GAP_S,
                 "regions": [list(r) for r in regions]},
        "sfx": {"element_option": sfx_opt, "option_source": sfx_why, "limit": sfx_cues.cue_limit(n / sr),
                "cues": cues, "skipped": cue_notes, "generator": "procedural (render/sfx.py)"},
        "bgm_drops": [c["bgm_drop"] for c in cues if c.get("bgm_drop")],
        "loudnorm": {"applied": bool(do_loudnorm), "target_lufs": -14.0 if do_loudnorm else None},
        "peak_trim_db": trim_db, "notes": notes,
    }
    atomic_write_json(mix_dir(job_id, index) / "mix.json", manifest)
    log(f"믹스 완료: {out} ({manifest['duration_sec']}초, BGM {track}, 덕킹 {duck_db}dB {len(regions)}구간, 효과음 {len(cues)}개)")
    return manifest


def record_to_timeline(job_id, manifest, index=None):
    """믹스 선택(BGM 곡·효과음 큐·덕킹)을 타임라인 audio·edits에 패치로 남긴다(propose_patch → approve). 바뀐 게 없으면 None."""
    tl = voice_track.read_timeline(job_id, index, required=True)
    new = json.loads(json.dumps(tl))
    new["audio"] = {"bgm": {"ref": manifest["bgm"]["track"], "gain_db": manifest["bgm"]["gain_db"]},
                    "sfx": [{"at": c["at"], "ref": c["sfx"], "label": c["reason"][:60]} for c in manifest["sfx"]["cues"]]}
    duck = [e for e in new["edits"] if e["op"] == "ducking"]
    if duck:
        old = {k: v for k, v in (duck[0].get("params") or {}).items() if k != "db"}  # 옛 이름 db → gain_db
        duck[0]["params"] = {**old, "gain_db": manifest["duck"]["db"]}
    else:
        new["edits"].append({"id": f"ed_{len(new['edits']) + 1:02d}", "op": "ducking", "start": 0,
                             "end": new["duration_sec"], "params": {"gain_db": manifest["duck"]["db"]}})
    if {k: v for k, v in new.items() if k not in studio_timeline.HISTORY} == studio_timeline._content(tl):
        return None
    patch = studio_timeline.propose_patch(
        job_id, f"BGM·효과음 믹스 반영(자동): {manifest['bgm']['track']}, 효과음 {len(manifest['sfx']['cues'])}개, "
                f"덕킹 {manifest['duck']['db']}dB", new, ops=["ducking"], index=index)
    return studio_timeline.approve(job_id, patch["id"], index)


def sfx_preview(out_dir, sr=None, log=print):
    """모든 절차 효과음을 WAV로 만들어 한 곳에 모은다(들어 보고 고르기용)."""
    sr = int(sr or settings("output")["sample_rate"])
    for sid in sfx.GENERATORS:
        path = write_wav(sfx.cache_path(out_dir, sid, sr), sfx.generate(sid, sr), sr)
        log(f"{sid}: {path} ({wav_info(path)['duration_sec']}초)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.mixer", description="BGM 덕킹·효과음 믹서 (T-14)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mix", help="음성 + 덕킹 BGM + 효과음 → media/<job>/믹스/mix.wav")
    m.add_argument("job_id")
    m.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    m.add_argument("--duck-db", type=float, default=DUCK_DB, help=f"음성 구간 BGM 감쇠 dB (기본 {DUCK_DB})")
    m.add_argument("--bgm", default=None, help="catalog.json 곡 id를 직접 지정(기본: 선택된 BGM 요소의 무드)")
    m.add_argument("--loudnorm", action="store_true", help="마지막에 -14 LUFS 라우드니스 정규화")
    m.add_argument("--record", action="store_true", help="BGM·효과음·덕킹을 타임라인 패치로 남김(승인 포함)")
    p = sub.add_parser("sfx-preview", help="절차 효과음 전부를 WAV로 저장")
    p.add_argument("--out", type=Path, default=ROOT / "media" / "sfx_preview")  # sfx_cache(실제 효과음)를 덮어쓰지 않게
    args = ap.parse_args(argv)
    try:
        if args.cmd == "sfx-preview":
            sfx_preview(args.out)
            return 0
        man = build_mix(args.job_id, args.duck_db, args.bgm, args.loudnorm, args.index)
        if args.record:
            patch = record_to_timeline(args.job_id, man, args.index)
            print(("타임라인 패치 승인: " + patch["id"]) if patch else "타임라인 이미 일치(패치 없음)")
    except (ToolError, JobError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
