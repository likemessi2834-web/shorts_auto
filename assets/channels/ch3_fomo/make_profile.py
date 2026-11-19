"""ch3 '품절대란템' 채널 프로필 이미지 (T-072a). 코드로 직접 그린 원본 디자인 (ch1·ch4 make_profile.py와 같은 방식).
컨셉: '다들 난리 난 품절템' - 터지는 말풍선(폭발 별) 앞에 '품절' 글자가 박힌 검은 쇼핑백.
색: 노랑 바탕 + 흰 폭발 별 + 검은 쇼핑백(LayoutD 검은 바탕·노랑 강조와 같은 계열).
    ch1 청록 돋보기, ch2 보라 앞치마, ch4 산호·적색 상자와 색·모양이 겹치지 않음.
출력:
  assets/channels/ch3_fomo/profile.png              1024x1024, 원 밖 투명 (영상 속 아바타용, 아직 layouts.json에서 쓰지 않음)
  assets/channels/ch3_fomo/channel_profile_800.png  800x800, 정사각 꽉 찬 그림 (유튜브 채널 프로필 업로드용)
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[3]  # assets/channels/ch3_fomo/ -> project root
OUT_DIR = ROOT / "assets" / "channels" / "ch3_fomo"
FONT = ROOT / "assets" / "fonts" / "Pretendard-Bold.otf"
S = 2048  # supersample

INK, INK_LT = (22, 22, 24), (58, 58, 64)
WHITE = (255, 255, 255)


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def burst(cx, cy, r_out, r_in, n, rot=0.0):
    pts = []
    for k in range(n * 2):
        ang = rot + k * math.pi / n
        r = r_out if k % 2 == 0 else r_in
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def draw_art():
    # 1) background: radial gradient bright yellow -> amber
    bg = Image.new("RGB", (S, S))
    px = bg.load()
    inner, outer = (255, 228, 60), (240, 158, 0)
    cx0, cy0 = S * 0.5, S * 0.45
    maxd = S * 0.78
    for y in range(S):
        for x in range(S):
            t = min(1.0, math.hypot(x - cx0, y - cy0) / maxd)
            px[x, y] = lerp(inner, outer, t ** 1.2)
    d = ImageDraw.Draw(bg, "RGBA")

    # 2) white comic burst behind the bag (the 'frenzy'), irregular spikes
    cx, cy = S * 0.5, S * 0.52
    pts = []
    n = 13
    for k in range(n * 2):
        ang = -math.pi / 2 + k * math.pi / n
        if k % 2 == 0:
            r = S * (0.375 if k % 4 == 0 else 0.335)
        else:
            r = S * 0.255
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    d.polygon(pts, fill=(255, 255, 255, 235))

    # bag geometry
    bx0, bx1 = S * 0.315, S * 0.685
    by0, by1 = S * 0.405, S * 0.775

    # 3) soft shadow of the bag
    sh = Image.new("L", (S, S), 0)
    sd = ImageDraw.Draw(sh)
    off = S * 0.02
    sd.rounded_rectangle([bx0 + off, by0 + off, bx1 + off, by1 + off], radius=S * 0.03, fill=140)
    sh = sh.filter(ImageFilter.GaussianBlur(S * 0.016))
    bg.paste((120, 70, 0), (0, 0), sh)
    d = ImageDraw.Draw(bg, "RGBA")

    # 4) handle (thick arch) + bag body
    hw = int(S * 0.040)
    d.arc([S * 0.395, S * 0.265, S * 0.605, S * 0.505], start=180, end=360, fill=INK, width=hw)
    d.line([(S * 0.395 + hw / 2, S * 0.385), (S * 0.395 + hw / 2, by0 + S * 0.01)], fill=INK, width=hw)
    d.line([(S * 0.605 - hw / 2, S * 0.385), (S * 0.605 - hw / 2, by0 + S * 0.01)], fill=INK, width=hw)
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=S * 0.03, fill=INK)
    # top fold band
    d.rectangle([bx0 + S * 0.01, by0 + S * 0.012, bx1 - S * 0.01, by0 + S * 0.05], fill=INK_LT)
    # handle rivets
    for x in (S * 0.395 + hw / 2, S * 0.605 - hw / 2):
        r = S * 0.014
        d.ellipse([x - r, by0 + S * 0.031 - r, x + r, by0 + S * 0.031 + r], fill=(255, 212, 0))

    # 5) '품절' on the bag (white, large: readable at 40px as a white block on black)
    f = ImageFont.truetype(str(FONT), int(S * 0.150))
    d.text((S * 0.5, (by0 + S * 0.05 + by1) / 2 + S * 0.005), "품절", font=f, fill=WHITE, anchor="mm")

    # 6) small speed lines (people rushing in) on the left and right of the burst
    for (x0, y0, x1, y1) in [(0.115, 0.43, 0.205, 0.45), (0.105, 0.53, 0.200, 0.53), (0.120, 0.63, 0.210, 0.61),
                             (0.885, 0.43, 0.795, 0.45), (0.895, 0.53, 0.800, 0.53), (0.880, 0.63, 0.790, 0.61)]:
        d.line([(x0 * S, y0 * S), (x1 * S, y1 * S)], fill=INK, width=int(S * 0.020))
    return bg


def main():
    art = draw_art()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # (a) in-video avatar: circle mask + thin inner rim, transparent outside (same spec as ch1/ch4 profile.png)
    a = art.copy()
    d = ImageDraw.Draw(a, "RGBA")
    d.ellipse([S * 0.012, S * 0.012, S * 0.988, S * 0.988], outline=(255, 255, 255, 90), width=int(S * 0.012))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, S - 1, S - 1], fill=255)
    out = a.convert("RGBA")
    out.putalpha(mask)
    _atomic_save(out.resize((1024, 1024), Image.LANCZOS), OUT_DIR / "profile.png")

    # (b) YouTube channel profile upload: full square (YouTube crops it to a circle itself)
    _atomic_save(art.convert("RGB").resize((800, 800), Image.LANCZOS), OUT_DIR / "channel_profile_800.png")


def _atomic_save(im, path):
    tmp = path.with_name(path.stem + ".tmp.png")
    im.save(tmp)
    tmp.replace(path)
    print(path, im.size, im.mode)


main()
