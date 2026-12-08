"""autoclip 9:16 리프레임·렌더(T-15 #58): 피사체 위치(얼굴 → 모션 무게중심 → 중앙) → 크롭 → 1080x1920 H.264/AAC.

모드(설정 reframe, render/autoclip_signals.py DEFAULTS):
  safe  docs/05 Safe Crop 가드레일. 원본 폭의 1/safe_zoom(기본 1.6 → 62.5%)을 피사체 중심으로 잘라 폭에 맞추고,
        위아래는 같은 장면을 흐리게 깐 배경으로 채운다. 확대 배율(원본 폭 / 크롭 폭)이 zoom_cap(1.7)을 넘지 않는다.
  fill  9:16을 꽉 채우는 크롭(16:9 원본이면 폭의 31.6%만 남음 → 배율 3.16x, zoom_over_cap 표시).
원본이 이미 9:16 이하(세로)면 어느 모드든 fill과 같다. 크롭 위치는 클립마다 고정(흔들림 없음).
"""

from pathlib import Path

import numpy as np

from .autoclip_signals import gray_frames
from .common import atomic_output, run_cmd

TARGET = 9 / 16


def _even(v):
    return max(2, int(v) // 2 * 2)


def face_x(video, start, duration, cfg):
    """OpenCV Haar 정면 얼굴. 2장 이상에서 찾으면 가장 큰 얼굴 중심 x의 중앙값(0~1), 아니면 None.
    Haar가 없는 OpenCV(5.x 기본 빌드 등)면 None → 모션 무게중심으로 넘어간다."""
    try:
        import cv2
    except ImportError:
        return None
    data = getattr(cv2, "data", None)
    if not hasattr(cv2, "CascadeClassifier") or data is None:  # OpenCV 5 기본 빌드에는 Haar가 없다
        return None
    casc = cv2.CascadeClassifier(str(Path(data.haarcascades) / "haarcascade_frontalface_default.xml"))
    if casc.empty():
        return None
    cap, xs, n = cv2.VideoCapture(str(video)), [], int(cfg["face_samples"])
    try:
        for k in range(n):
            cap.set(cv2.CAP_PROP_POS_MSEC, (start + duration * (k + 0.5) / n) * 1000.0)
            ok, frame = cap.read()
            if not ok:
                continue
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if g.shape[1] > 640:
                g = cv2.resize(g, (640, int(g.shape[0] * 640 / g.shape[1])))
            side = max(24, g.shape[0] // 12)
            faces = casc.detectMultiScale(g, scaleFactor=1.1, minNeighbors=5, minSize=(side, side))
            if len(faces):
                x, _, w, _ = max(faces, key=lambda f: f[2] * f[3])
                xs.append((x + w / 2) / g.shape[1])
    finally:
        cap.release()
    return float(np.median(xs)) if len(xs) >= 2 else None


def motion_x(video, info, start, duration, cfg):
    """프레임 차 에너지의 열(column) 가중 중앙값 x(0~1). 움직임이 거의 없으면 None."""
    frames, _ = gray_frames(video, info, cfg, start, duration)
    if len(frames) < 2:
        return None
    d = np.abs(np.diff(frames.astype(np.int16), axis=0)).astype(float)
    if d.mean() < cfg["motion_min_energy"]:
        return None
    col = d.sum(axis=(0, 1))
    idx = int(np.searchsorted(np.cumsum(col) / col.sum(), 0.5))
    return (idx + 0.5) / len(col)


def subject(video, info, start, duration, cfg):
    """(중심 x 0~1, 방법 face|motion|center)."""
    for method, fn in (("face", lambda: face_x(video, start, duration, cfg)),
                       ("motion", lambda: motion_x(video, info, start, duration, cfg))):
        x = fn()
        if x is not None:
            return round(float(x), 3), method
    return 0.5, "center"


def crop_box(w, h, cx, mode, cfg):
    """원본 w×h에서 중심 cx(0~1)의 크롭 상자. zoom = 원본 폭 / 크롭 폭."""
    if mode not in ("safe", "fill"):
        raise ValueError(f"reframe 모드는 safe|fill: {mode!r}")
    if w / h <= TARGET + 1e-3:
        mode = "fill"
    if mode == "fill":
        cw, ch = (_even(h * TARGET), _even(h)) if w / h > TARGET else (_even(w), _even(w / TARGET))
    else:
        cw = _even(w / cfg["safe_zoom"])
        ch = min(_even(h), _even(cw / TARGET))
    x = _even(min(max(cx * w - cw / 2, 0), w - cw)) if cw < w else 0
    zoom = round(w / cw, 3)
    return {"mode": mode, "x": x, "y": _even((h - ch) / 2) if ch < h else 0, "w": cw, "h": ch,
            "zoom": zoom, "zoom_over_cap": zoom > cfg["zoom_cap"]}


def plan(video, info, start, duration, mode, cfg):
    cx, method = subject(video, info, start, duration, cfg)
    box = crop_box(info["width"], info["height"], cx, mode, cfg)
    box.update({"center_x": cx, "subject": method})
    return box


def video_graph(box, cfg, fps):
    W, H = int(cfg["out_w"]), int(cfg["out_h"])
    crop = f"crop={box['w']}:{box['h']}:{box['x']}:{box['y']}"
    tail = f"setsar=1,fps={fps},format=yuv420p[v]"
    if box["mode"] == "fill":
        return f"[0:v]{crop},scale={W}:{H}:flags=lanczos,{tail}"
    bw, bh = _even(W // 4), _even(H // 4)
    return (f"[0:v]split=2[a][b];[a]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"boxblur={cfg['bg_blur']},scale={W}:{H},eq=brightness={cfg['bg_dim']}[bg];"
            f"[b]{crop},scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{tail}")


def render(video, info, start, duration, box, out, cfg):
    """[start, start+duration) → out(mp4, 원자적). 원본에 소리가 없으면 무음 AAC를 넣는다."""
    fps = round(min(float(cfg["max_fps"]), info.get("fps") or 30.0), 3)
    d, rate = float(duration), int(cfg["audio_rate"])
    args = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{float(start):.3f}", "-t", f"{d:.3f}", "-i", video]
    graph = video_graph(box, cfg, fps)
    if info.get("has_audio"):
        fo = max(0.0, d - cfg["fade_out_s"])
        graph += (f";[0:a]aresample={rate},aformat=channel_layouts=stereo,afade=t=in:d={cfg['fade_in_s']},"
                  f"afade=t=out:st={fo:.3f}:d={cfg['fade_out_s']}[a]")
        amap = "[a]"
    else:
        args += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", f"anullsrc=r={rate}:cl=stereo"]
        amap = "1:a"
    with atomic_output(out, suffix=".mp4") as tmp:
        run_cmd(args + ["-filter_complex", graph, "-map", "[v]", "-map", amap,
                        "-c:v", "libx264", "-preset", cfg["preset"], "-crf", cfg["crf"], "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", cfg["audio_bitrate"], "-ar", rate, "-movflags", "+faststart",
                        "-t", f"{d:.3f}", tmp])
    return Path(out)
