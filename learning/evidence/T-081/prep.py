# T-081: 레퍼런스 72개 소스 분석 재료. 360p 받기 -> 1초 간격 프레임 시트 + 장면 전환 시각.
# 다시 돌리면 이미 만든 영상은 건너뜀(멱등). 사용: .venv/bin/python upload/T-081/prep.py
import json, re, subprocess, sys, time
from pathlib import Path

D = Path(__file__).resolve().parent
VID, SHEET, CUT = D / "vid", D / "sheets", D / "cuts"
for p in (VID, SHEET, CUT):
    p.mkdir(exist_ok=True)
FF = "/Users/omin/Projects/shorts_auto/.venv/lib/python3.11/site-packages/imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v9.0"
YT = "/Users/omin/Projects/shorts_auto/.venv/bin/yt-dlp"
IDS = (D / "ids.txt").read_text().split()
log = open(D / "prep.log", "a")


def say(*a):
    print(*a, flush=True)
    print(*a, file=log, flush=True)


for i, v in enumerate(IDS, 1):
    mp4 = VID / f"{v}.mp4"
    if not mp4.exists():
        r = subprocess.run([YT, "--ffmpeg-location", FF, "-f", "bv*[height<=480]+ba/b[height<=480]/bv*+ba/b", "--merge-output-format", "mp4", "--no-playlist", "--write-info-json", "--sleep-requests", "2",
                            "-o", str(VID / f"{v}.%(ext)s"), f"https://www.youtube.com/shorts/{v}"],
                           capture_output=True, text=True)
        if not mp4.exists():
            say(i, v, "DL FAIL", r.stderr.strip().splitlines()[-1:] if r.stderr else "")
            time.sleep(5)
            continue
        time.sleep(3)
    sheet = SHEET / f"{v}_1.jpg"
    if not sheet.exists():
        # 1초마다 1장, 가로 160px, 6열 x 5행 = 30초씩 한 장
        subprocess.run([FF, "-loglevel", "error", "-y", "-i", str(mp4), "-vf",
                        "fps=1,scale=160:-2,drawtext=text='%{pts\\:gmtime\\:0\\:%M\\\\\\:%S}':x=4:y=4:fontsize=14:fontcolor=yellow:box=1:boxcolor=black@0.6,tile=6x5",
                        str(SHEET / f"{v}_%d.jpg")])
    cut = CUT / f"{v}.txt"
    if not cut.exists():
        r = subprocess.run([FF, "-hide_banner", "-i", str(mp4), "-vf", "select='gt(scene,0.3)',showinfo",
                            "-an", "-f", "null", "-"], capture_output=True, text=True)
        ts = re.findall(r"pts_time:([0-9.]+)", r.stderr)
        cut.write_text(" ".join(f"{float(t):.2f}" for t in ts) + "\n")
    say(i, v, "ok", len(list(SHEET.glob(f"{v}_*.jpg"))), "sheets")
say("DONE")
