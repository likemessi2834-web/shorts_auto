# T-090 쇼츠 표지(커버·썸네일, taxonomy X-03 / L4 커버·썸네일) 받기. 멱등.
# 사용: .venv/bin/python upload/T-084/covers.py life beauty food tech biz
# 결과: <소재군>/covers/<id>.jpg (세로 표지 oardefault, 없으면 hq720) + <소재군>/covers_sheet_<n>.jpg (10장씩 묶음, 표지 + 0초 프레임 나란히)
import subprocess, sys, time, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw

D = Path(__file__).resolve().parent
FF = str(D.parents[1] / ".venv/lib/python3.11/site-packages/imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v9.0")


def get(url, path):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=20).read()
        if len(data) > 3000:
            path.write_bytes(data)
            return True
    except Exception:
        pass
    return False


for cat in sys.argv[1:]:
    cd = D / cat
    cov = cd / "covers"
    cov.mkdir(exist_ok=True)
    ids = (cd / "ids.txt").read_text().split()
    for v in ids:
        f = cov / f"{v}.jpg"
        if f.exists():
            continue
        ok = get(f"https://i.ytimg.com/vi/{v}/oardefault.jpg", f) or get(f"https://i.ytimg.com/vi/{v}/hq720.jpg", f)
        print(cat, v, "ok" if ok else "FAIL", flush=True)
        time.sleep(0.5)
        # 0초 프레임(비교용)
        fr = cov / f"{v}_f0.jpg"
        mp4 = cd / "vid" / f"{v}.mp4"
        if mp4.exists() and not fr.exists():
            subprocess.run([FF, "-loglevel", "error", "-y", "-ss", "0", "-i", str(mp4), "-frames:v", "1", str(fr)])
    # 묶음 시트: 한 줄에 [표지 | 0초 프레임] 5쌍, 2줄 = 10편
    W, H = 180, 320
    for n in range(0, len(ids), 10):
        sheet = Image.new("RGB", (W * 2 * 5, (H + 24) * 2), "white")
        dr = ImageDraw.Draw(sheet)
        for k, v in enumerate(ids[n:n + 10]):
            x0, y0 = (k % 5) * W * 2, (k // 5) * (H + 24)
            for j, p in enumerate([cov / f"{v}.jpg", cov / f"{v}_f0.jpg"]):
                if p.exists():
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((W, H))
                    sheet.paste(im, (x0 + j * W, y0 + 24))
            dr.text((x0 + 4, y0 + 4), f"{n + k + 1}. {v}  [표지 | 0초]", fill="black")
        sheet.save(cd / f"covers_sheet_{n // 10 + 1}.jpg", quality=85)
print("DONE")
