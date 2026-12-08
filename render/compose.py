"""FFmpeg 멀티 프리셋 모션 템플릿 렌더러 (FR-07, T-16 #59): 타임라인 → 9:16 MP4 + 썸네일 PNG.

  python -m render.compose render JOB_ID [--preset ID | --all-presets] [--draft] [--out DIR] [--index media/index.json]
  python -m render.compose thumb  JOB_ID [--preset ID | --all-presets] [--out DIR] [--index media/index.json]

출력(정본 docs/production.md §5):
  media/<job>/렌더/<preset_id>.mp4 · .json       1080x1920 30fps H.264 yuv420p + AAC 48k, faststart · 렌더 manifest
  media/<job>/렌더/draft/<preset_id>.mp4 · .json  --draft: 540x960 ultrafast 미리보기(스튜디오용)
  media/<job>/렌더/<preset_id>_thumb.png · _thumb_wide.png   썸네일 1080x1920 · 1280x720
레이어(FFmpeg 한 번): 프리셋 배경(color) → 카드 테두리·보색 바(drawbox) → 영상 소스(fps·crop·scale·zoompan: Safe Crop
  ≤1.7x, 펀치인·바운스·Ken Burns) → overlay → 글자(ass: 상단 캡션·자막 단어 보색·모션 카드) → 소리(mix.wav > 음성 > 무음).
템플릿 배치·상수는 render/templates.py 한 곳. AGPL 도구(OpenMontage 등)는 쓰지 않는다(순수 FFmpeg, FR-07).
job 요소 중 렌더 결과를 받을 요소가 아직 없어 파일만 쓴다(job 상태는 바꾸지 않는다).
"""

import argparse
import sys
import tempfile
from pathlib import Path

from . import compose_ass, compose_plan as P, thumbnail
from .common import ToolError, atomic_output, atomic_write_json, run_cmd
from .templates import (AUDIO, BOUNCE_AMP, BOUNCE_LEN_S, BOUNCE_MAX, ENCODE, FONTS_DIR, FPS, H, KENBURNS_PCT,
                        KENBURNS_S, PUNCH_RAMP_S, SAFE_CROP_CAP, W, TemplateError, bar_rect, channel_image, even, ff_color,
                        fit_video, get_template, video_box)

FILTERS = ["color", "drawbox", "fps", "crop", "scale", "setsar", "zoompan", "overlay", "ass", "format",
           "aresample", "aformat", "apad", "anullsrc"]
T = f"(on/{FPS})"  # zoompan 출력 프레임 번호 → 초(입력을 fps로 맞춘 뒤라 영상 시각과 같다)


def render_dir(job_id, index=None, draft=False, out=None):
    base = Path(out) if out else P.media_root(index) / job_id / P.RENDER_DIR
    return base / "draft" if draft and not out else base


def _rel(path, index):
    if path is None:
        return None
    root = P.media_root(index)
    return str(Path(path).relative_to(root)) if root in Path(path).parents else str(path)


def zoom_motion(plan, bounces, kenburns, cap=SAFE_CROP_CAP):
    """(zoompan z 식, 최대 추가 배율, 메모). 펀치인+바운스+Ken Burns 최대 합이 cap을 넘으면 펀치인을 줄인다."""
    notes = []
    other = (BOUNCE_AMP if bounces else 0.0) + (KENBURNS_PCT if kenburns else 0.0)
    limit = max(0.0, (cap - 1.0 - other) * 100)
    terms = []
    for p in plan["punches"]:
        pct = p["pct"]
        if pct > limit:
            notes.append(f"펀치인 {pct:g}% → {limit:.0f}% (Safe Crop 상한 {cap}x)")
            pct = limit
        p["applied_pct"] = round(pct, 2)
        terms.append(f"{pct / 100:.4f}*clip(({T}-{p['start']:.3f})/{PUNCH_RAMP_S},0,1)"
                     f"*between({T},{p['start']:.3f},{p['end']:.3f})")
    terms += [f"{BOUNCE_AMP}*sin(PI*clip(({T}-{t:.3f})/{BOUNCE_LEN_S},0,1))" for t in bounces]
    if kenburns:
        terms.append(f"{KENBURNS_PCT}*clip({T}/{KENBURNS_S},0,1)")
    extra = 1.0 + max([p["applied_pct"] / 100 for p in plan["punches"]] + [0.0]) + other
    return ("1+" + "+".join(terms)) if terms else "1", round(extra, 3), notes


def still_source(preset, tpl, account_code, tmp):
    """영상 소스가 없을 때: 프리셋 배경 위 채널 프로필 이미지(영상 칸 크기 PNG)."""
    from PIL import Image

    v = tpl["video"]
    bg = preset["colors"]["background"] if not v.get("frame") else "#F4F4F4"
    img = Image.new("RGB", (v["w"], v["h_max"]), bg)
    prof = channel_image(account_code)
    if prof:
        logo = Image.open(prof).convert("RGBA")
        side = int(v["h_max"] * 0.7)
        logo = logo.resize((side, side))
        img.paste(logo, ((v["w"] - side) // 2, (v["h_max"] - side) // 2), logo)
    path = Path(tmp) / "still.png"
    img.save(path)
    return path


def _q(path):
    s = str(path)
    if "'" in s:
        raise ToolError(f"작은따옴표가 든 경로는 FFmpeg 필터에 쓸 수 없음: {s}")
    # FFmpeg 필터 옵션은 ':'를 구분자로 쓴다. Windows 드라이브 콜론(C:)과 역슬래시를 이스케이프한다.
    s = s.replace("\\", "/").replace(":", "\\:")
    return f"'{s}'"


def build_graph(tpl, preset, fit, box, scale, z, extra, ass_path):
    sc = lambda v: even(v * scale)  # noqa: E731
    bx, by, bw, bh = sc(box["x"]), sc(box["y"]), sc(box["w"]), sc(box["h"])
    zw, zh = even(bw * extra), even(bh * extra)  # 줌 여유만큼 크게 넣어 펀치인 화질을 지킨다
    bg = ["[0:v]format=yuv420p"]
    frame = tpl["video"].get("frame")
    if frame:
        px = max(2, sc(frame["px"]))
        bg.append(f"drawbox=x={bx - px}:y={by - px}:w={bw + 2 * px}:h={bh + 2 * px}:color={ff_color(frame['color'])}:t=fill")
    b = bar_rect(tpl, box)
    if b:
        bg.append(f"drawbox=x={sc(b['x'])}:y={sc(b['y'])}:w={sc(b['w'])}:h={max(2, sc(b['h']))}"
                  f":color={ff_color(preset['colors']['accent'])}:t=fill")
    vid = (f"[1:v]fps={FPS},crop={fit['crop_w']}:{fit['crop_h']}:{fit['crop_x']}:{fit['crop_y']},"
           f"scale={zw}:{zh}:flags=bicubic,setsar=1,format=yuv420p,"
           f"zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={bw}x{bh}:fps={FPS}[vid]")
    return ";".join([
        ",".join(bg) + "[bg]", vid,
        f"[bg][vid]overlay=x={bx}:y={by}:shortest=1,ass=filename={_q(ass_path)}:fontsdir={_q(FONTS_DIR)},"
        f"format=yuv420p[vout]",
        f"[2:a]aresample={AUDIO['rate']},aformat=channel_layouts=stereo,apad[aout]"])


def render_preset(job_id, preset, draft=False, out=None, index=None, log=print):
    """프리셋 1개 렌더 → manifest(dict). 템플릿을 모르면 TemplateError."""
    tpl = get_template(preset["template"])
    tl = P.read_timeline(job_id, index)
    channel = P.channel_for(job_id)
    dur = float(tl["duration_sec"])
    enc = ENCODE["draft" if draft else "full"]
    source = P.find_source(job_id, index)
    audio, audio_kind = P.find_audio(job_id, index)
    alignment = P.read_alignment(job_id, index)
    direction, flags = P.direction(job_id, index)
    plan = P.plan_ops(tl, audio_kind == "mix")
    bounces = P.bounce_times(tl, BOUNCE_MAX) if flags["screen_bounce"] else []
    notes = []
    out_dir = render_dir(job_id, index, draft, out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compose-") as tmp:
        still = source is None
        if still:
            source = still_source(preset, tpl, channel["account_code"], tmp)
            notes.append("영상 소스 없음 → 채널 프로필 이미지(Ken Burns)")
        info = P.probe(source)
        z, extra, znotes = zoom_motion(plan, bounces, flags["kenburns"] or still)
        notes += znotes
        fit = fit_video(info["w"], info["h"], tpl["video"], extra)
        if fit["capped"]:
            notes.append(f"원본이 넓어 Safe Crop 상한 때문에 영상 칸을 {fit['h']}px로 낮춤")
        box = video_box(tpl, fit["h"])
        ass_text, stats = compose_ass.build(tl, preset, tpl, plan, alignment, flags, box)
        ass_path = Path(tmp) / "layers.ass"
        ass_path.write_text(ass_text, encoding="utf-8")
        size = f"{even(W * enc['scale'])}x{even(H * enc['scale'])}"
        src_in = (["-loop", "1", "-framerate", FPS, "-i", source] if still
                  else ["-stream_loop", "-1", "-i", source])
        aud_in = (["-i", audio] if audio else
                  ["-f", "lavfi", "-i", f"anullsrc=r={AUDIO['rate']}:cl=stereo"])
        if not audio:
            notes.append("음성·믹스 없음 → 무음")
        graph = build_graph(tpl, preset, fit, box, enc["scale"], z, extra, ass_path)
        mp4 = out_dir / f"{preset['preset_id']}.mp4"
        with atomic_output(mp4, suffix=".mp4") as tmp_mp4:
            run_cmd(["ffmpeg", "-nostdin", "-y", "-v", "error",
                     "-f", "lavfi", "-i", f"color=c={ff_color(preset['colors']['background'])}:s={size}:r={FPS}:d={dur:.3f}",
                     *src_in, *aud_in, "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                     "-c:v", "libx264", "-preset", enc["preset"], "-crf", enc["crf"], "-pix_fmt", "yuv420p", "-r", FPS,
                     "-c:a", AUDIO["codec"], "-b:a", AUDIO["bitrate"], "-ar", AUDIO["rate"], "-ac", AUDIO["channels"],
                     "-movflags", "+faststart", "-t", f"{dur:.3f}", "-f", "mp4", tmp_mp4])
    w, h = (int(v) for v in size.split("x"))
    manifest = {
        "job_id": job_id, "channel": channel["channel_name"], "preset_id": preset["preset_id"],
        "preset_label": preset.get("label"), "template": preset["template"], "draft": bool(draft),
        "file": mp4.name, "width": w, "height": h, "fps": FPS, "duration_sec": round(dur, 3),
        "timeline_revision": tl.get("revision"),
        "audio": {"source": audio_kind or "silence", "file": _rel(audio, index)},
        "video_source": {"kind": "channel_image" if still else "video", "file": None if still else _rel(source, index),
                         "src_size": [info["w"], info["h"]], "looped": (not still) and info["duration"] < dur - 0.05,
                         "crop": {k: fit[k] for k in ("crop_w", "crop_h", "crop_x", "crop_y")},
                         "box_1080": box, "base_zoom": fit["base_zoom"], "max_zoom": fit["max_zoom"],
                         "safe_crop_cap": SAFE_CROP_CAP},
        "direction": direction, "ops": {"applied": plan["applied"], "skipped": plan["skipped"]},
        "screen_bounces": len(bounces), "text": stats, "notes": notes, "ffmpeg_filters": FILTERS,
        "encode": {"video": "libx264", "preset": enc["preset"], "crf": enc["crf"], "pix_fmt": "yuv420p",
                   "audio": f"{AUDIO['codec']} {AUDIO['bitrate']} {AUDIO['rate']}Hz", "faststart": True},
        "rendered_at": P.now(),
    }
    atomic_write_json(mp4.with_suffix(".json"), manifest)
    log(f"{preset['preset_id']} ({preset['template']}{', draft' if draft else ''}): {mp4} {w}x{h} {dur:.2f}초, "
        f"op 적용 {len(plan['applied'])}·건너뜀 {len(plan['skipped'])}")
    return manifest


def render(job_id, preset_id=None, all_presets=False, draft=False, out=None, index=None, log=print):
    tl = P.read_timeline(job_id, index)
    return [render_preset(job_id, p, draft, out, index, log)
            for p in P.presets_for(P.channel_for(job_id), preset_id, tl, all_presets)]


def thumbs(job_id, preset_id=None, all_presets=False, out=None, index=None, log=print):
    tl = P.read_timeline(job_id, index)
    out_dir = render_dir(job_id, index, False, out)
    return [thumbnail.make(job_id, p, out_dir, index, log)
            for p in P.presets_for(P.channel_for(job_id), preset_id, tl, all_presets)]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m render.compose", description="FFmpeg 멀티 프리셋 9:16 렌더 (T-16)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render", help="타임라인 → media/<job>/렌더/<preset>.mp4 + manifest")
    t = sub.add_parser("thumb", help="썸네일 PNG(1080x1920·1280x720)")
    for p in (r, t):
        p.add_argument("job_id")
        g = p.add_mutually_exclusive_group()
        g.add_argument("--preset", default=None, help="프리셋 id (기본: 타임라인 preset → 채널 기본)")
        g.add_argument("--all-presets", action="store_true", help="채널의 모든 프리셋(2~4종)")
        p.add_argument("--out", type=Path, default=None, help="출력 폴더(기본 media/<job>/렌더)")
        p.add_argument("--index", type=Path, default=None, help="media/index.json 경로(기본 저장소 media/)")
    r.add_argument("--draft", action="store_true", help="540x960 ultrafast 미리보기(렌더/draft/)")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "render":
            render(args.job_id, args.preset, args.all_presets, args.draft, args.out, args.index)
        else:
            thumbs(args.job_id, args.preset, args.all_presets, args.out, args.index)
    except (ToolError, TemplateError, P.JobError, ValueError, FileNotFoundError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
