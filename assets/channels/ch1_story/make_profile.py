"""ch1 '발견상점' 채널 프로필 이미지 (T-024). 코드로 직접 그린 원본 디자인.
컨셉: '이 신기한 걸 보여줄게' - 돋보기 렌즈 속에서 반짝이는 발견.
출력:
  assets/channels/ch1_story/profile.png              1024x1024, 원 밖 투명 (영상 속 ① 배지 아바타)
  assets/channels/ch1_story/channel_profile_800.png  800x800, 정사각 꽉 찬 그림 (유튜브 채널 프로필 업로드용, T-072a)
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[3]  # assets/channels/ch1_story/ -> project root (T-072a: parents[2] 버그 수정)
OUT_DIR = ROOT / "assets" / "channels" / "ch1_story"
OUT = OUT_DIR / "profile.png"
S = 2048  # supersample, downscale to 1024
FINAL = 1024


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def star4(cx, cy, r_long, r_short, rot=0.0):
    pts = []
    for k in range(8):
        ang = rot + k * math.pi / 4
        r = r_long if k % 2 == 0 else r_short
        pts.append((cx + r * math.sin(ang), cy - r * math.cos(ang)))
    return pts


def main():
    # 1) background: radial gradient deep teal -> navy (contrasts with the lime channel band)
    bg = Image.new("RGB", (S, S))
    px = bg.load()
    inner, outer = (34, 120, 128), (16, 38, 66)
    cx0, cy0 = S * 0.42, S * 0.38
    maxd = math.hypot(S, S) * 0.62
    for y in range(S):
        for x in range(S):
            t = min(1.0, math.hypot(x - cx0, y - cy0) / maxd)
            px[x, y] = lerp(inner, outer, t ** 0.9)

    d = ImageDraw.Draw(bg, "RGBA")

    # 2) confetti dots (discovery / surprise)
    for (fx, fy, fr, col) in [
        (0.20, 0.24, 0.018, (255, 212, 0, 255)),
        (0.80, 0.22, 0.014, (120, 230, 200, 255)),
        (0.16, 0.66, 0.012, (255, 140, 120, 255)),
        (0.84, 0.50, 0.020, (255, 140, 120, 255)),
        (0.30, 0.86, 0.010, (120, 230, 200, 255)),
    ]:
        r = fr * S
        d.ellipse([fx * S - r, fy * S - r, fx * S + r, fy * S + r], fill=col)

    # 3) magnifier
    lx, ly, lr = S * 0.44, S * 0.42, S * 0.235
    ring_w = S * 0.055
    # handle (drawn first, lens ring covers its base)
    ang = math.radians(45)
    hx0 = lx + (lr + ring_w * 0.3) * math.cos(ang)
    hy0 = ly + (lr + ring_w * 0.3) * math.sin(ang)
    hx1 = lx + (lr + S * 0.25) * math.cos(ang)
    hy1 = ly + (lr + S * 0.25) * math.sin(ang)
    hw = S * 0.075
    # soft shadow of the whole magnifier
    sh = Image.new("L", (S, S), 0)
    sd = ImageDraw.Draw(sh)
    off = S * 0.018
    sd.ellipse([lx - lr - ring_w / 2 + off, ly - lr - ring_w / 2 + off, lx + lr + ring_w / 2 + off, ly + lr + ring_w / 2 + off], fill=110)
    sd.line([(hx0 + off, hy0 + off), (hx1 + off, hy1 + off)], fill=110, width=int(hw))
    sh = sh.filter(ImageFilter.GaussianBlur(S * 0.012))
    bg.paste((5, 15, 30), (0, 0), sh)
    d = ImageDraw.Draw(bg, "RGBA")

    d.line([(hx0, hy0), (hx1, hy1)], fill=(255, 196, 0, 255), width=int(hw))
    d.ellipse([hx1 - hw / 2, hy1 - hw / 2, hx1 + hw / 2, hy1 + hw / 2], fill=(255, 196, 0, 255))
    # handle highlight stripe
    d.line([(hx0 + hw * 0.18, hy0 - hw * 0.18), (hx1 + hw * 0.05, hy1 - hw * 0.3)], fill=(255, 232, 120, 255), width=int(hw * 0.18))
    # lens glass tint
    d.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill=(255, 255, 255, 34))
    # glass glare arc
    d.arc([lx - lr * 0.78, ly - lr * 0.78, lx + lr * 0.78, ly + lr * 0.78], start=200, end=250, fill=(255, 255, 255, 150), width=int(S * 0.018))
    # lens ring
    d.ellipse([lx - lr - ring_w / 2, ly - lr - ring_w / 2, lx + lr + ring_w / 2, ly + lr + ring_w / 2], outline=(255, 255, 255, 255), width=int(ring_w))

    # 4) sparkle inside the lens (the 'discovery')
    glow = Image.new("L", (S, S), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse([lx - lr * 0.55, ly - lr * 0.55, lx + lr * 0.55, ly + lr * 0.55], fill=150)
    glow = glow.filter(ImageFilter.GaussianBlur(S * 0.04))
    bg.paste((255, 225, 90), (0, 0), glow)
    d = ImageDraw.Draw(bg, "RGBA")
    d.polygon(star4(lx + lr * 0.04, ly + lr * 0.04, lr * 0.62, lr * 0.15), fill=(255, 212, 0, 255))
    d.polygon(star4(lx + lr * 0.04, ly + lr * 0.04, lr * 0.40, lr * 0.09), fill=(255, 244, 190, 255))
    d.polygon(star4(lx + lr * 0.52, ly - lr * 0.50, lr * 0.20, lr * 0.05), fill=(255, 255, 255, 255))
    d.polygon(star4(lx - lr * 0.50, ly + lr * 0.46, lr * 0.13, lr * 0.035), fill=(255, 255, 255, 230))

    # (b) YouTube channel profile upload: full square, no rim (YouTube crops it to a circle itself)
    sq = bg.convert("RGB").resize((800, 800), Image.LANCZOS)

    # 5) circular mask + thin inner rim
    d.ellipse([S * 0.012, S * 0.012, S * 0.988, S * 0.988], outline=(255, 255, 255, 60), width=int(S * 0.012))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, S - 1, S - 1], fill=255)
    out = bg.convert("RGBA")
    out.putalpha(mask)
    out = out.resize((FINAL, FINAL), Image.LANCZOS)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _atomic_save(out, OUT)
    _atomic_save(sq, OUT_DIR / "channel_profile_800.png")


def _atomic_save(im, path):
    tmp = path.with_name(path.stem + ".tmp.png")
    im.save(tmp)
    tmp.replace(path)
    print(path, im.size, im.mode)


main()
